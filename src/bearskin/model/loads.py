"""SOFiLOAD: load cases."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable, Mapping, NoReturn, Sequence

from ..settings import load_kind, superposition_rule
from ..values import Kw, Str
from ._bindings import _bare, sofiload
from .core import ModelCore
from .handles import ActionRef, BrickRef, LoadCaseRef, _coordinates, _position

if TYPE_CHECKING:
    from ..emit import Node, Record
    from ..settings import LoadKind, NodeLoadVector, SuperpositionRule
    from ..values import Keyword, Number, Raw
    from .handles import AreaRef, AtPoint, GroupLike, NodeRef, Point, PointRef
    from .structure import Area


# --------------------------------------------------------------------------
# SOFILOAD: load cases
# --------------------------------------------------------------------------


#: The longest line a record of a load may take: CADINP reads 255
#: characters, and this leaves a margin (error 12147 past it).
_LINE = 250


def _no_magnitude() -> NoReturn:
    """Refuse a load without a magnitude, which no load method may leave out.

    A load of nothing is an omission rather than an answer; write ``value=0``
    where a deck really wants one.
    """
    raise TypeError("give the load magnitude as value")


def _vector3(value: Any, name: str) -> list[Any]:
    """Validate a three-component (x, y, z) vector."""
    if isinstance(value, (str, bytes, Mapping)):
        raise ValueError(
            f"{name} must be three components (x, y, z), got {value!r}"
        )
    try:
        items = list(value)
    except TypeError:
        raise ValueError(
            f"{name} must be three components (x, y, z), got {value!r}"
        ) from None
    if len(items) != 3:
        raise ValueError(
            f"{name} must be three components (x, y, z), got {value!r}"
        )
    return items


def _spatial_variation(
    reference: "Point | None",
    gradient: "Iterable[Number | None] | None",
    extra: dict[str, Any],
) -> dict[str, Any]:
    """Encode ``X Y Z`` and ``DPX DPY DPZ`` for spatially varying loads."""
    params: dict[str, Any] = {}
    if reference is not None:
        if any(key in extra for key in ("x", "y", "z")):
            raise TypeError("give reference, or x/y/z, not both")
        here = _position(reference, "reference")
        params.update(x=here.x, y=here.y, z=here.z)
    if gradient is not None:
        if any(key in extra for key in ("dpx", "dpy", "dpz")):
            raise TypeError("give gradient, or dpx/dpy/dpz, not both")
        for key, component in zip(("dpx", "dpy", "dpz"), _vector3(gradient, "gradient")):
            if component is None:
                continue
            if (
                isinstance(component, (int, float))
                and not isinstance(component, bool)
                and component == 0
            ):
                continue
            params[key] = component
    return params


@dataclass(eq=False)
class LoadCase:
    """One load case and the loads applied in it.

    A handle, so it compares and hashes by identity: two cases with the same
    loads are still two cases, and a case may key a mapping, as the factors
    of :meth:`Model.analyse_case` do.

    Loads are added after the case is declared. The deck expands the case when
    it is built, so the case keeps the position where it was declared however
    many loads are added to it later.

    Every load method takes the same three leading arguments, in the same
    order: what is loaded, kind, and value. kind defaults to ``"gravity"``,
    along gravity, and value is the magnitude and is always required::

        case.line_load(span, value=30)            # along gravity
        case.line_load(span, "global_y", 3.5)     # wind, along global +Y
        case.area_load(slab, value=5)

    See :data:`~bearskin.settings.LoadKind` for the others, and for why
    ``PZZ`` is not a synonym for ``PG``.
    """

    ref: LoadCaseRef
    action: "ActionRef | Keyword | None"
    title: str
    dead_load_factor: float | None = None
    loads: list[Record] = field(default_factory=list)
    indent: int = 3

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return str(self.ref.no)

    def __int__(self) -> int:
        return self.ref.no

    def line_load(
        self,
        line: Any = None,
        kind: LoadKind | Keyword = "gravity",
        value: Number | None = None,
        *,
        start: "Point | AtPoint | PointRef | NodeRef | None" = None,
        end: "Point | AtPoint | PointRef | NodeRef | None" = None,
        value_end: Number | None = None,
        group: "GroupLike | None" = None,
        reference: str | None = None,
        **extra: Any,
    ) -> "LoadCase":
        """Add a line load on one or more structural lines, or a group of beams.

        Without start and end the load covers the whole line, which is how a
        full-length load is written by hand. line may be a list, to load
        several structural lines with one record.

        start and end are :class:`Point` positions, and they carry both ends
        of the loaded part: ``x`` is the station along the line, in metres,
        and ``y`` and ``z`` are the transverse offsets of the load from it.
        So ``start=Point(0), end=Point(5)`` loads the first five metres on the
        line itself, and ``end=Point(5, z=0.2)`` lifts that end off it.

        Each may be a structural point instead, as the handle
        :meth:`Model.point` returned, which names the point rather than
        giving three numbers (``GPT``); a :class:`NodeRef` names a node
        (``SPT``), and :func:`at_point` spells either explicitly. A load
        between two named points is free of the mesh, so it names no line,
        and the record carries no reference at all::

            case.line_load(kind="global_x", value=12.0, start=left, end=right)

        value and value_end may be an expression rather than a number, which
        keeps the arithmetic in the .dat for SOFiSTiK to do. That is worth
        doing where both operands mean something to the reader, as in
        ``Expr("62.0/1.35")``: a design load over its partial safety factor.
        A station may be an expression in the same way.

        value_end (``P2``) is the load at end. Leave it out for a load of one
        magnitude: CADINP then takes ``P2`` from ``P1`` itself.

        group loads every beam of a group at once (``REF BGRP``), as a
        handle, a number or the name of a secondary group, the way
        :meth:`area_load` takes one. Give a line or a group, not both.

        reference (``REF``) says what line names: ``"SLN"``, a structural
        line, unless it is given. It is refused with group, which says
        ``BGRP`` itself.

        A load names a line, a group, or its two ends; one with none of
        them would be written as a load on nothing, so it raises.
        Manual: ``sofiload_1.pdf`` 3.18.
        """
        if value is None:
            _no_magnitude()
        if (start is None) != (end is None):
            raise ValueError("give both start and end, or neither")
        if group is not None:
            if line is not None:
                raise TypeError("give a line, or a group, but not both")
            if reference is not None:
                raise TypeError("group= writes REF BGRP; leave reference= out")
            line, reference = group, "BGRP"
        elif line is None and start is None and "ref" not in extra:
            raise TypeError(
                "a line load names a line, a group= or its start= and end="
            )

        span: dict[str, Any] = {}
        if start is not None and end is not None:
            span = {**_coordinates(start, "start", "1"),
                    **_coordinates(end, "end", "2")}

        leading: list[Any] = [] if line is None else [Kw(reference or "SLN"), line]
        self.loads.append(
            sofiload.line(
                *leading,
                type=load_kind(kind, temperature="DT"),
                p1=value,
                p2=value_end,
                **span,
                **extra,
                _indent=self.indent,
            )
        )
        return self

    def surface_pressure(
        self, value: Number, *, group: Any = None, **extra: Any
    ) -> "LoadCase":
        """Add a pressure over a group of quads: ``QUAD TYPE PG``.

        ``PG`` acts along global gravity, which is what surfacing, ballast and
        a snow load all are. A pressure normal to the element face is a
        different type; pass ``kind="local_z"`` to :meth:`quad_load`.
        """
        return self.quad_load(kind="gravity", value=value, group=group, **extra)

    def uniform_temperature(
        self,
        value: Number,
        *,
        elements: Any = None,
        group: Any = None,
        **extra: Any,
    ) -> "LoadCase":
        """Add a uniform temperature change on quads: ``QUAD TYPE DTXY``.

        The value is the change in degrees Celsius, positive for expansion and
        negative for contraction. For a difference between the two faces, see
        :meth:`temperature_gradient`.
        """
        return self.quad_load(
            elements, kind="temperature", value=value, group=group, **extra
        )

    def temperature_gradient(
        self,
        value: Number,
        *,
        elements: Any = None,
        group: Any = None,
        **extra: Any,
    ) -> "LoadCase":
        """Add a temperature difference through the thickness: ``QUAD TYPE DTZ``.

        The value is the difference between the two faces, in degrees, and the
        sign says which face is warmer. A deck in the sun is warmer on top and
        wants to curl; restrained, it does not curl and carries the moment
        instead, which is why this is one of the cases the cracked-stiffness
        run of :meth:`Model.group_stiffness_reduction` exists for.
        """
        return self.quad_load(
            elements, kind="temperature_gradient", value=value, group=group, **extra
        )

    def point_load(
        self,
        line: Any = None,
        kind: LoadKind | Keyword = "gravity",
        value: Number | None = None,
        *,
        at: "Point | None" = None,
        title: str = "",
    ) -> "LoadCase":
        """Add a point load on a structural line or at a global coordinate.

        at is a :class:`Point`, and it means one of two things. With line
        given it is a position on that line: ``x`` is the station along it and
        ``y`` and ``z`` are the transverse offsets of the load from it.
        Without a line it is a global coordinate. Any of the three may be an
        expression, as for :meth:`line_load`.

        value is required, because a load of nothing is an omission rather
        than an answer; write it out where a deck really wants one, as
        ``value=0``.
        """
        if value is None:
            _no_magnitude()
        place: dict[str, Any] = {}
        if at is not None:
            here = _position(at, "at")
            place = {"x": here.x, "y": here.y, "z": here.z}
        extra: dict[str, Any] = {"titl": Str(title)} if title else {}
        encoded = load_kind(kind)
        if line is not None:
            self.loads.append(
                sofiload.poin(
                    ref=Kw("SLN"),
                    no=line,
                    type=encoded,
                    p=value,
                    **place,
                    **extra,
                    _indent=self.indent,
                )
            )
        else:
            self.loads.append(
                sofiload.poin(
                    type=encoded,
                    p=value,
                    **extra,
                    **place,
                    _indent=self.indent,
                )
            )
        return self

    def node_load(
        self,
        nodes: "NodeRef | Sequence[NodeRef]",
        kind: "LoadKind | NodeLoadVector | Keyword | None" = None,
        value: "Number | Sequence[Number] | None" = None,
        *,
        force: "Iterable[Number] | None" = None,
        moment: "Iterable[Number] | None" = None,
        eccentricity: "Point | None" = None,
    ) -> "LoadCase":
        """Load finite-element nodes directly: ``NODE``.

        nodes is one node or a list of them, as :meth:`Model.node` returned
        them; each node carries the whole value. This is the load for a model
        given as elements, where :meth:`point_load` would have to find the
        node again from a coordinate.

        Give either a 3D global vector via force / moment::

            case.node_load(node, force=(fx, fy, fz))
            case.node_load(node, moment=(mx, my, mz))
            case.node_load(node, force=(fx, fy, fz), moment=(mx, my, mz))

        or a kind and scalar/vector value::

            case.node_load(node, "global_x", -330)
            case.node_load(node, "PP", [fx, fy, fz])

        ``force`` and ``moment`` are always in global axes: ``force`` writes
        ``TYPE PP``, ``moment`` writes ``TYPE MM``, and both together write
        ``TYPE VV``. For local nodal force/moment vectors, pass
        ``kind="P"``, ``"M"`` or ``"V"`` with ``value=[...]``.

        eccentricity (``EXX``, ``EYY``, ``EZZ``) is where the force acts, as
        a :class:`Point` relative to the node, in global axes. SOFiSTiK
        turns it into the moments the force has about the node at once, so
        a force acting a lever arm above a shell's centre plane is one
        record, not a force and two moments worked out by hand.

        Manual: ``sofiload_1.pdf`` 3.6.
        """
        if force is not None or moment is not None:
            if kind is not None or value is not None:
                raise TypeError("give force/moment, or kind and value, not both")
            if force is not None and moment is not None:
                resolved_kind: Any = Kw("VV")
                values = _vector3(force, "force") + _vector3(moment, "moment")
            elif force is not None:
                resolved_kind = Kw("PP")
                values = _vector3(force, "force")
            else:
                resolved_kind = Kw("MM")
                values = _vector3(moment, "moment")
        else:
            if value is None:
                _no_magnitude()
            resolved_kind = load_kind("gravity" if kind is None else kind)
            values = list(value) if isinstance(value, (list, tuple)) else [value]
        if not 1 <= len(values) <= 7:
            raise ValueError(
                f"a nodal load has one to seven values, not {len(values)}"
            )
        params: dict[str, Any] = {
            f"p{index}": part for index, part in enumerate(values, start=1)
        }
        if eccentricity is not None:
            offset = _position(eccentricity, "eccentricity")
            params.update(exx=offset.x, eyy=offset.y, ezz=offset.z)
        target = list(nodes) if isinstance(nodes, Sequence) else nodes
        self.loads.append(
            sofiload.node(target, type=resolved_kind, **params, _indent=self.indent)
        )
        return self

    def copy(
        self,
        case: "LoadCase | LoadCaseRef | int",
        *,
        factor: Number | None = None,
        **extra: Any,
    ) -> "LoadCase":
        """Add the loads of another load case to this one: ``COPY``.

        ::

            weight = model.load_case(title="Self weight")
            combination.copy(weight, factor=1.0)

        writes ``COPY 9 FACT 1.0`` in the combination's case: a self weight
        defined once and carried by every case that needs it. SOFILOAD
        copies the loads the other case has when it reads the record, so
        declare the case that is copied first.

        Manual: ``sofiload_1.pdf`` 3.24.
        """
        self.loads.append(
            sofiload.copy(case, fact=factor, **extra, _indent=self.indent)
        )
        return self

    # -- surface loads ---------------------------------------------------
    #
    # ``kind`` is encoded with ``settings.load_kind``, accepting readable
    # names such as ``"gravity"`` or ``"global_z"`` as well as CADINP tokens.

    def area_load(
        self,
        target: "Area | AreaRef | None" = None,
        kind: LoadKind | Keyword = "gravity",
        value: Number | None = None,
        *,
        group: "GroupLike | None" = None,
        title: str = "",
        **extra: Any,
    ) -> "LoadCase":
        """Load a whole structural area or element group: ``AREA``.

        The load covers everything the target names, so no coordinates are
        written. Give the target as a positional argument or as group; which
        reference keyword is used follows from what it is:

        * an :class:`Area`, as :meth:`Model.area` returned it --
          ``AREA SAR <no>``
        * a group, as a handle or a number -- ``AREA QGRP <no>``

        See the note above this method for kind.

        Manual: ``sofiload_1.pdf`` 3.19.
        """
        if value is None:
            _no_magnitude()
        if (target is None) == (group is None):
            raise TypeError("give an area, or a group, but not both")
        reference, number = ("QGRP", group) if target is None else ("SAR", target)
        self.loads.append(
            sofiload.area(
                Kw(reference),
                number,
                titl=Str(title) if title else None,
                type=load_kind(kind),
                p1=value,
                **extra,
                _indent=self.indent,
            )
        )
        return self

    def quad_load(
        self,
        elements: Any = None,
        kind: LoadKind | Keyword = "gravity",
        value: Number | None = None,
        *,
        group: Any = None,
        reference: "Point | None" = None,
        gradient: "Iterable[Number | None] | None" = None,
        **extra: Any,
    ) -> "LoadCase":
        """Load QUAD elements directly: ``QUAD``.

        Give elements to load them by number, or group to load a whole group,
        which writes the literal ``GRP`` in the element slot. Unlike
        :meth:`area_load` this reaches the elements themselves, so the load is
        not redistributed.

        reference (``X``, ``Y``, ``Z``) and gradient (``DPX``, ``DPY``, ``DPZ``)
        make the load vary linearly in space: at ``(x, y, z)`` the value is
        ``value + dpx*(x - rx) + dpy*(y - ry) + dpz*(z - rz)``. Zero or
        ``None`` components of gradient are omitted::

            case.quad_load(
                kind="global_x", value=0, group=wall,
                reference=Point(0, 0, road_level),
                gradient=(0, 0, -k0 * gamma),
            )

        See the note above :meth:`area_load` for kind.

        Manual: ``sofiload_1.pdf`` 3.12.
        """
        if value is None:
            _no_magnitude()
        if (elements is None) == (group is None):
            raise TypeError("give elements, or a group, but not both")
        variation = _spatial_variation(reference, gradient, extra)
        leading = (Kw("GRP"), group) if elements is None else (elements,)
        self.loads.append(
            sofiload.quad(
                *leading,
                type=load_kind(kind),
                p=value,
                **variation,
                **extra,
                _indent=self.indent,
            )
        )
        return self

    def quad_patch_load(
        self,
        corners: "Sequence[Point]",
        kind: LoadKind | Keyword = "gravity",
        value: "Number | Sequence[Number] | None" = None,
        *,
        target: Any = None,
        group: Any = None,
        **extra: Any,
    ) -> "LoadCase":
        """A free area load over a patch given by its corners: ``AREA``.

        corners are up to six :class:`Point` positions, in global
        coordinates; value is one load value per corner, or one value for all
        of them. SOFiSTiK interpolates between the corners, so four corners give
        a bilinear distribution. The patch is independent of the mesh.

        target or group narrows which elements the patch may load, and may be
        left out to load whatever lies under it.

        Manual: ``sofiload_1.pdf`` 3.19.
        """
        if len(corners) > 6:
            raise ValueError(
                f"one AREA record holds six corners, got {len(corners)}; "
                "further points need a TYPE CONT continuation record"
            )
        if value is None:
            _no_magnitude()
        values = (
            list(value) if isinstance(value, (list, tuple))
            else [value] * len(corners)
        )
        if len(values) != len(corners):
            raise ValueError(
                f"{len(corners)} corners but {len(values)} load values; "
                "give one value per corner, or one value for all of them"
            )
        leading: list[Any] = []
        if target is not None or group is not None:
            reference, number = (
                ("QGRP", group) if target is None else ("SAR", target)
            )
            leading = [Kw(reference), number]

        params: dict[str, Any] = {"type": load_kind(kind)}
        for index, (corner, magnitude) in enumerate(zip(corners, values), start=1):
            here = _position(corner, f"corner {index}")
            params[f"p{index}"] = magnitude
            params[f"x{index}"] = here.x
            params[f"y{index}"] = here.y
            params[f"z{index}"] = here.z
        params.update(extra)
        self.loads.append(
            sofiload.area(*leading, **params, _indent=self.indent)
        )
        return self

    def circular_load(
        self,
        centre: "Point",
        radius: float,
        kind: LoadKind | Keyword = "gravity",
        value: "Number | None" = None,
        *,
        segments: int = 16,
        angles: "tuple[float, float]" = (0.0, 360.0),
        target: Any = None,
        group: Any = None,
        **extra: Any,
    ) -> "LoadCase":
        """A uniform load on a circle, or a sector of one: ``AREA``.

        ::

            wheel.circular_load(Point(0, 0), 0.17, "gravity", 1100.0)
            wheel.circular_load(Point(0, 0), 0.17, "gravity", 1100.0,
                                angles=(0, 90))        # a quarter model

        The circle is a regular polygon of segments sides in the plane
        z = centre.z, written as one ``AREA`` record and as many ``TYPE
        CONT`` continuation records as the corners need, six to a record
        and 63 at most; a record takes fewer where its coordinates are long,
        so that no line runs past the 255 characters CADINP reads.

        **The polygon has the area of the circle**: its corners lie on a radius a little larger than the one given, so the
        load the patch carries is ``value * pi * radius**2`` exactly, and not
        the 2.6 % less that a polygon of 16 sides inscribed in the circle
        would give. The load is independent of the mesh; SOFiLOAD integrates
        it over the elements it covers. The value is written once, at the
        first corner, and SOFiLOAD fits a uniform load from it; every corner
        written out would run past the 255 characters a CADINP line may hold.

        angles
            The start and end of the arc, in degrees about the global Z
            axis from global X. Less than a full turn makes a sector, whose
            first corner is the centre: ``(0, 90)`` is the quarter on the
            positive side of both axes, which is what a model symmetric about
            x = 0 and y = 0 wants. segments then counts the sides of the arc.
        segments
            The number of straight sides on the arc. Default: 16.
        target, group
            As :meth:`quad_patch_load`.

        Manual: ``sofiload_1.pdf`` 3.19.
        """
        if value is None:
            _no_magnitude()
        encoded_kind = load_kind(kind)
        low, high = angles
        span = high - low
        if not 0 < span <= 360:
            raise ValueError(f"an arc runs between 0 and 360 degrees, not {angles}")
        if radius <= 0 or segments < 3:
            raise ValueError("a circle has a positive radius and at least three sides")
        full = abs(span - 360) < 1e-9
        corners = segments + (0 if full else 2)
        if corners > 63:
            raise ValueError(f"AREA holds 63 corners at most, and this needs {corners}")
        here = _position(centre, "the centre")
        numbers = [float(v) for v in (here.x, here.y, here.z) if isinstance(v, (int, float))]
        if len(numbers) != 3:
            raise TypeError(f"the centre of a circle must be numbers, not {centre}")
        x0, y0, z0 = numbers
        step = math.radians(span) / segments
        # The polygon's area, segments triangles of the centre, equals the
        # circle's, (span / 2) r**2, at this radius.
        polygon = radius * math.sqrt(step / math.sin(step))
        arc = [
            math.radians(low) + step * i for i in range(segments if full else segments + 1)
        ]
        points = [] if full else [(x0, y0)]
        points += [(x0 + polygon * math.cos(a), y0 + polygon * math.sin(a)) for a in arc]
        leading: list[Any] = []
        if target is not None or group is not None:
            reference, number = ("QGRP", group) if target is None else ("SAR", target)
            leading = [Kw(reference), number]
        def record(start: int, count: int) -> Any:
            params: dict[str, Any] = {"type": encoded_kind if start == 0 else Kw("CONT")}
            for index, (x, y) in enumerate(points[start:start + count], start=1):
                # One value is a uniform load: SOFiLOAD fits the values it is
                # not given. Z is written once a record and only when it is not
                # 0: Z1 defaults to 0, each later Z to the one before.
                if start == 0 and index == 1:
                    params["p1"] = value
                params[f"x{index}"] = round(x, 6) + 0.0
                params[f"y{index}"] = round(y, 6) + 0.0
                if z0 != 0 and index == 1:
                    params["z1"] = z0
            if start == 0:
                params.update(extra)
            return sofiload.area(
                *(leading if start == 0 else []), **params, _indent=self.indent,
            )

        # As many corners to a record as fit on a CADINP line of 255
        # characters, and six at most. Long coordinates fit fewer.
        start = 0
        while start < len(points):
            count = min(6, len(points) - start)
            while count > 1 and len(record(start, count).render(None)[0]) > _LINE:
                count -= 1
            self.loads.append(record(start, count))
            start += count
        return self

    # -- volume loads ----------------------------------------------------

    def brick_load(
        self,
        elements: "int | Sequence[int] | Raw | None" = None,
        kind: LoadKind | Keyword = "gravity",
        value: Number | None = None,
        *,
        group: Any = None,
        reference: "Point | None" = None,
        gradient: "Iterable[Number | None] | None" = None,
        **extra: Any,
    ) -> "LoadCase":
        """Load solid elements directly, per unit volume: ``BRIC``.

        The volume counterpart of :meth:`quad_load`, and the same shape: give
        elements to load them by number, or group to load whole groups, which
        writes the literal ``GRP`` in the element slot. A tetrahedron that
        SOFiMSHC meshed into a :meth:`Model.volume` is a ``BRIC`` element too,
        so the group of a volume is loaded here.

        reference (``X``, ``Y``, ``Z``) and gradient (``DPX``, ``DPY``, ``DPZ``)
        make the load vary linearly in space, as for :meth:`quad_load`.

        **elements are numbers in the database, not the handles
        :meth:`Model.brick` returned.** Inside an :meth:`Model.element_group`
        SOFiSTiK offsets every element number by the group's base, so the
        first brick of group 2 under ``group_divisor=1000`` is element 2001,
        and ``BRIC 1`` loads some other element or none. With a negative
        divisor the base is chosen once the mesh exists, so no handle could
        carry the right number, and a handle is refused rather than written
        as a number that is right only without groups. This is
        :meth:`ConstructionStages.output_beam`'s bargain. Prefer group.

        Manual: ``sofiload_1.pdf`` 3.13.
        """
        if value is None:
            _no_magnitude()
        if (elements is None) == (group is None):
            raise TypeError("give elements, or a group, but not both")
        listed = elements if isinstance(elements, (list, tuple)) else [elements]
        if any(isinstance(element, BrickRef) for element in listed):
            raise TypeError(
                "brick_load takes the element number in the database, not the "
                "handle Model.brick returned: a group offsets the number by its "
                "base. Load the group, or give the offset number."
            )
        variation = _spatial_variation(reference, gradient, extra)
        leading = (Kw("GRP"), group) if elements is None else (elements,)
        self.loads.append(
            sofiload.bric(
                *leading,
                type=load_kind(kind, temperature="DT"),
                p=value,
                **variation,
                **extra,
                _indent=self.indent,
            )
        )
        return self

    def nodes(self) -> list[Node]:
        header = sofiload.lc(
            self.ref,
            # Said, not left off: a case without TYPE takes the last action
            # the block declares.
            type=Kw("NONE") if self.action is None else _bare(self.action),
            facd=self.dead_load_factor,
            titl=self.title or None,
        )
        return [header, *self.loads]


class Loads(ModelCore):
    """SOFiLOAD: actions and load cases."""

    def action(
        self,
        kind: str,
        *,
        partial_uls: float | None = None,
        partial_fav: float | None = None,
        psi0: float | None = None,
        psi1: float | None = None,
        psi2: float | None = None,
        psi1_infrequent: float | None = None,
        partial_accidental: float | None = None,
        part: str | None = None,
        superposition: "SuperpositionRule | Any" = None,
        title: str | None = None,
        **extra: Any,
    ) -> ActionRef:
        """Declare an action and its combination factors: ``ACT``.

        An action is a cause of loading -- self weight, traffic, wind -- and it
        carries the partial safety factors and combination coefficients that
        every load case of that cause inherits. The design code sets them all,
        through the INI file :meth:`code` selects, so a plain
        ``model.action("G")`` is the usual call and everything below is an
        override.

        kind (``TYPE``)
            The action, as at most four characters: ``"G"`` permanent, ``"Q"``
            variable, ``"W"`` wind, and so on. A trailing underscore and a
            character makes a category of it, as ``"G_1"``, with its own
            factors and its own load cases.
        partial_uls (``GAMU``)
            Partial safety factor where the action is unfavourable: 1.35 for
            self weight under EN 1990.
        partial_fav (``GAMF``)
            Partial safety factor where it is favourable: 1.00.
        psi0, psi1, psi2 (``PSI0``, ``PSI1``, ``PSI2``)
            Combination coefficients: rare, frequent and quasi-permanent.
        psi1_infrequent (``PS1S``)
            Combination coefficient of the infrequent combination, which the
            bridge codes use.
        partial_accidental (``GAMA``)
            Partial safety factor in an accidental combination.
        part (``PART``)
            Which part of the combination equation the action belongs to:
            ``"G"`` permanent, ``"P"`` prestress and creep, ``"Q"`` variable,
            ``"A"`` accidental, ``"E"`` seismic. ``"Q_1"`` to ``"Q_99"`` are
            variable load groups, which combine independently of one another.
        superposition (``SUP``)
            How several load cases of one action combine. See
            :func:`~bearskin.settings.superposition_rule`.
        title (``TITL``)
            What the action is, for the reports.

        A value left at ``None`` is not written, and the code default stands.
        Anything else ``ACT`` accepts goes through extra unchanged.

        The handle it returns is what :meth:`load_case` and
        :meth:`superposition` take, so the keyword is typed once::

            dead = model.action("G")
            weight = model.load_case(dead, "Self weight", dead_load_factor=1.0)

        A plain string still works everywhere the handle does.

        Manual: ``sofiload_1.pdf`` 3.4.
        """
        ref = ActionRef(kind)
        self.add(
            "SOFILOAD",
            sofiload.act(
                ref,
                gamu=partial_uls,
                gamf=partial_fav,
                psi0=psi0,
                psi1=psi1,
                psi2=psi2,
                ps1s=psi1_infrequent,
                gama=partial_accidental,
                part=_bare(part),
                sup=superposition_rule(superposition),
                titl=Str(title) if title else None,
                **extra,
            ),
            group="action",
        )
        return ref

    def load_case(
        self,
        action: "ActionRef | Keyword | None" = None,
        title: str = "",
        *,
        dead_load_factor: float | None = None,
        no: int | None = None,
    ) -> LoadCase:
        """Define a load case. Each case is its own section in the deck.

        action (``TYPE``) is the action the case belongs to, as the handle
        :meth:`action` returned. A plain keyword still works. Left out, it
        is ``None``, and the case belongs to no action: a case only ever
        read by one analysis -- the component loadings of a buckling base
        state, say -- has none, and giving it one would put it
        into superpositions that nothing asked for. Such a case is named by
        keyword::

            unit = model.load_case(title="Unit axial", no=1)

        The deck then says ``TYPE NONE``, the literal the manual asks for
        (``sofiload_1.pdf`` 3.5). A case with no ``TYPE`` at all is another
        thing: SOFiLOAD gives it the last action the block declared.
        """
        ref = LoadCaseRef(self.ids.take("load_case", no), name=title)
        case = LoadCase(ref, action, title, dead_load_factor)
        self.add("SOFILOAD", case, group=case)
        return case
