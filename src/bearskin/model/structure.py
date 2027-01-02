"""SOFiMSHC: structural points, lines, areas and volumes."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from math import floor
from typing import TYPE_CHECKING, Any, Literal, Mapping, Sequence

from ..settings import (
    area_meshing,
    coupling,
    element_position,
    release,
    support,
)
from ..values import Kw, Str
from ._bindings import _bare, _reference, sofimshc
from .core import ModelCore, _millimetres
from .handles import AreaRef, GroupRef, LineRef, Point, PointRef, VolumeRef, _section

if TYPE_CHECKING:
    from ..emit import Node
    from ..settings import (
        AreaMeshing,
        Coupling,
        ElementPosition,
        GravityDirection,
        Release,
        Support,
        SystemType,
    )
    from ..values import Keyword, Number
    from .handles import MaterialRef, SectionRef
    from .materials import PlateGirder, PolygonSection, ProfileSection, Section


# --------------------------------------------------------------------------
# SOFIMSHC: structural areas
# --------------------------------------------------------------------------


@dataclass
class Area:
    """A two-dimensional structural area: one ``SAR`` plus its ``SARB`` edges.

    The boundary is a closed loop, given either as the structural lines that
    bound the area or as the structural points at its corners. Both spellings
    are in SOFiSTiK's own examples, and which one a model uses depends on
    whether it already has lines there:

    * lines -- ``SARB OUT 1,2,3,4``
    * points -- ``SARB OUT NA 1,2,5,4 NE 2,5,4,1``, each edge running from one
      point to the next, and the last back to the first.

    The two cannot be mixed in one boundary, because they are two ways of
    writing the same one record.

    Manual: ``sofimshc_1.pdf`` 5.13 (``SAR``) and 5.14 (``SARB``).
    """

    ref: AreaRef
    thickness: "Number | None"  # mm
    material: "MaterialRef | None"
    boundary: "Sequence[LineRef | PointRef]"
    group: Any = None
    quad_reference: Any = None  # the QREF keyword, encoded by Model.area
    title: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    meshing: Any = None  # the MCTL keyword, encoded by Model.area
    reinforcement: "MaterialRef | None" = None  # MRF

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return str(self.ref.no)

    def __int__(self) -> int:
        return self.ref.no

    def nodes(self) -> list[Node]:
        params: dict[str, Any] = {}
        if self.thickness is not None:
            params["t"] = _millimetres(self.thickness)
        if self.group is not None:
            params["grp"] = self.group
        if self.material is not None:
            params["mno"] = self.material
        if self.reinforcement is not None:
            if "mrf" in self.extra:
                raise TypeError("give reinforcement or mrf, not both")
            params["mrf"] = self.reinforcement
        if self.quad_reference is not None:
            params["qref"] = self.quad_reference
        if self.meshing is not None:
            params["mctl"] = self.meshing
        if self.title:
            params["titl"] = self.title
        params.update(self.extra)
        return [sofimshc.sar(self.ref, **params), self._boundary()]

    def _boundary(self) -> Node:
        kinds = {getattr(ref, "kind", "") for ref in self.boundary}
        if kinds == {"line"}:
            return sofimshc.sarb(Kw("OUT"), list(self.boundary))
        if kinds == {"point"}:
            corners = list(self.boundary)
            return sofimshc.sarb(
                Kw("OUT"), na=corners, ne=corners[1:] + corners[:1]
            )
        raise ValueError(
            "a boundary names structural lines or structural points, not both; "
            f"this one names {', '.join(sorted(kinds) or ['nothing'])}"
        )


# --------------------------------------------------------------------------
# SOFIMSHC: geometric axes
# --------------------------------------------------------------------------


#: GAXV TYPE for each side a slope applies on. sofimshc_1.pdf 4.10: D-
#: is the inclination before the point, D+ behind it, D* on both sides.
_SLOPE_SIDES = {"before": "D-", "after": "D+", "both": "D*"}

SlopeSide = Literal["before", "after", "both"]


@dataclass(frozen=True)
class Sloped:
    """One value of a variable along an axis, with its slope fixed there.

    A plain value in :meth:`Axis.vary` is a point the curve passes through.
    This one also fixes the slope of the curve at that point, on one side of
    it or on both, and SOFiMSHC fits the curve to that: a slope of zero on
    both sides is a horizontal tangent, which is how a haunch over a pier is
    drawn with three points::

        axis.vary(height, {0: 3.5, 40: Sloped(6.0), 80: 3.5})

    slope (``DV``) is the change of the variable per unit station, in the
    variable's unit per metre. side is ``"before"`` (``TYPE D-``),
    ``"after"`` (``D+``) or ``"both"`` (``D*``). Use ``"after"`` on the first
    point of a table and ``"before"`` on the last, where there is no other
    side.

    It is not an interpolation mode for the whole table: the manual
    (``sofimshc_1.pdf`` 4.10) gives each point its own ``TYPE``, and a point
    without one takes a slope SOFiMSHC works out itself.
    """

    value: "Number"
    slope: "Number" = 0.0
    side: SlopeSide = "both"

    def __post_init__(self) -> None:
        if self.side not in _SLOPE_SIDES:
            raise ValueError(
                f"side is one of {', '.join(_SLOPE_SIDES)}, not {self.side!r}"
            )


@dataclass(frozen=True)
class Station:
    """A position on an axis, by its station: where :meth:`Axis.at` puts it.

    :meth:`Model.point` takes one in place of coordinates, and writes
    ``SPT ... REF AX 'AXIS' SX 40``: the point follows the axis if the axis
    moves. It is a third spelling of a position beside a :class:`Point` and
    an :class:`AtPoint`, and like them a type of its own.
    """

    axis: "Axis"
    station: "Number"


@dataclass(frozen=True)
class Placement:
    """A named station on an axis: ``GAXP``. Where a pier or a bearing goes.

    :meth:`Axis.placement` returns one. Its use here is as the origin of a
    coordinate system, :meth:`Model.coordinates`: x along the axis in plan,
    y across it, z along gravity, and **level**, whatever the gradient.

    SOFiMSHC can also generate structural points and lines from placements
    (``CTRL TOPO GAXP``); layer 3 does not ask it to, and declares them
    itself with :meth:`Axis.at` and ``line(axis=)``. Run against
    ``Varying_Section.dat``, the two give the same beam forces to the digit.

    Manual: ``sofimshc_1.pdf`` 4.8.
    """

    axis: "Axis"
    name: str
    station: "Number"


class _Coordinates:
    """What :meth:`Model.coordinates` returns: leaving it restores the world.

    The ``COOR`` record is written when the mode is turned on; ``__exit__``
    writes ``COOR WRLD``. It is its own section group, so the records of the
    block stay between the two.
    """

    def __init__(self, model: ModelCore) -> None:
        self._model = model

    def __enter__(self) -> "_Coordinates":
        return self

    def __exit__(self, *exc: object) -> None:
        self._model.add("SOFIMSHC", sofimshc.coor(Kw("WRLD")), group=object())


#: Which way a point spring acts, ``SPTS TYPE`` (``sofimshc_1.pdf`` 5.4).
SpringDirection = Literal[
    "local_x", "local_y", "local_z", "global_x", "global_y", "global_z",
]

_SPRING_DIRECTIONS = {
    "local_x": "CX", "local_y": "CY", "local_z": "CZ",
    "global_x": "CXX", "global_y": "CYY", "global_z": "CZZ",
}


def _radius(value: float, name: str) -> None:
    """A radius of 0 is CADINP's straight; here a straight is None."""
    if value == 0:
        raise ValueError(f"{name} of 0 is no curve; leave it out for a straight")


def _choice(value: str, table: Mapping[str, str], what: str) -> str:
    if value not in table:
        raise ValueError(
            f"unknown {what} {value!r}; use one of {', '.join(table)}"
        )
    return table[value]


@dataclass(eq=False)
class Axis:
    """A geometric axis: ``GAX`` and its records, the line a bridge follows.

    It is a handle, named rather than numbered, and renders as its quoted
    name. Its geometry and the variables along it are added to it after
    :meth:`Model.axis` returns it, and written with it wherever the script
    adds them::

        axis = model.axis("AXIS")
        axis.straight(40).straight(80).straight(40)
        axis.vary(height, {0: 3.5, 40: 6.0, 160: 4.0})
        pier = model.point(axis.at(40), fix="pinned")
        model.line(abutment, pier, axis=axis, section=box)

    **The plan** is length-based (``sofimshc_1.pdf`` 4.3): a start and a
    direction, given to :meth:`Model.axis`, and then segment after segment,
    each tangent to the one before::

        axis.straight(5)
        axis.transition(15, end_radius=60)     # clothoid into the curve
        axis.arc(10, radius=60)
        axis.transition(15, start_radius=60)   # and out of it
        axis.straight(5)

    A positive radius turns right, a negative one left.

    **The elevation** is a separate table of heights by station, each corner
    rounded by a vertical curve of the radius given (``GAXH``)::

        axis.elevation(0, 1.0)
        axis.elevation(20, 2.0, radius=200)
        axis.elevation(50, 0.0)

    A height is positive **against** gravity, as road design counts it, so
    with ``gravity="+z"`` a height of 1 m is at z = -1.

    Manual: ``sofimshc_1.pdf`` 4.2 to 4.4, 4.8 and 4.10.
    """

    name: str
    start: "tuple[Number, Number]" = (0, 0)
    direction: "tuple[Number, Number]" = (1, 0)
    station: "Number" = 0
    title: str = ""
    _segments: list[Node] = field(default_factory=list)
    _heights: list[Node] = field(default_factory=list)
    _placements: list[Node] = field(default_factory=list)
    _variables: list[Node] = field(default_factory=list)
    _varied: set[str] = field(default_factory=set)
    _length: float = 0.0

    def __post_init__(self) -> None:
        if not self.name or len(self.name) > 4:
            raise ValueError(
                f"an axis is named by 1 to 4 characters, not {self.name!r}"
            )

    def render(self) -> str:
        return Str(self.name).render()

    def __str__(self) -> str:
        return self.name

    def _segment(self, length: float, **radii: Any) -> "Axis":
        if length <= 0:
            raise ValueError(f"a segment has a positive length, not {length!r}")
        self._segments.append(sofimshc.gaxa(l=length, **radii, _indent=5))
        self._length += length
        return self

    def straight(self, length: float) -> "Axis":
        """Add a straight segment of that length, in metres: ``GAXA L``."""
        return self._segment(length)

    def arc(self, length: float, radius: float) -> "Axis":
        """Add a circular arc: ``GAXA L R``.

        length is measured along the arc, in metres. A positive radius turns
        right, a negative one left. Manual: ``sofimshc_1.pdf`` 4.3.
        """
        _radius(radius, "radius")
        return self._segment(length, r=radius)

    def transition(
        self,
        length: float,
        *,
        start_radius: float | None = None,
        end_radius: float | None = None,
    ) -> "Axis":
        """Add a transition curve between two radii: ``GAXA L RA RE``.

        The curvature changes linearly along it, which is a clothoid, the
        road designer's default. None is a straight end, which CADINP writes
        as a radius of 0: ``transition(15, end_radius=60)`` leads from a
        straight into a curve of 60 m. Manual: ``sofimshc_1.pdf`` 4.3.
        """
        if start_radius is None and end_radius is None:
            raise ValueError("a transition between two straights is a straight")
        for name, radius in (("start_radius", start_radius), ("end_radius", end_radius)):
            if radius is not None:
                _radius(radius, name)
        return self._segment(
            length,
            ra=0.0 if start_radius is None else start_radius,
            re=0.0 if end_radius is None else end_radius,
        )

    def elevation(
        self, station: "Number", height: "Number", *, radius: "Number | None" = None,
    ) -> "Axis":
        """Give the height of the axis at a station: ``GAXH S H R``.

        Between two stations the axis climbs on a straight grade; radius
        rounds the corner at this station with a vertical curve, in metres.
        A height is positive against gravity. Manual: ``sofimshc_1.pdf`` 4.4.
        """
        self._heights.append(
            sofimshc.gaxh(s=station, h=height, r=radius, _indent=5)
        )
        return self

    def placement(self, name: str, station: "Number") -> Placement:
        """Name a station of the axis: ``GAXP``. See :class:`Placement`.

        name has at most four characters.
        """
        if not name or len(name) > 4:
            raise ValueError(
                f"a placement is named by 1 to 4 characters, not {name!r}"
            )
        self._placements.append(
            sofimshc.gaxp(self, s=station, idp=Kw(name))
        )
        return Placement(self, name, station)

    def at(self, station: "Number") -> Station:
        """The position at a station of the axis, for :meth:`Model.point`."""
        return Station(self, station)

    def vary(
        self,
        variable: Any,
        values: "Mapping[float, Number | Sloped]",
    ) -> None:
        """Give a section variable its value along the axis: ``GAXV``.

        values maps a station to the value there. Between two stations
        SOFiMSHC interpolates; a :class:`Sloped` value fixes the slope of
        the curve at its station as well.

        **A function is evaluated in Python** and passed as a table, at as
        many stations as the model needs::

            stations = [5.0 * i for i in range(33)]   # every node
            axis.vary(width, {s: min(3500, 2500 + (80 - s)**2 / 1.6)
                              for s in stations})

        SOFiSTiK's own spelling, ``TYPE FUNC`` with a formula in ``#S_ACT``,
        is not written. AQUA builds one section per node, so a table with a
        row at every node gives the same sections as the formula: rebuilt
        both ways, ``aqua33_bridge.dat`` prints the same 33 sections to the
        last digit. Between two rows the variable is linear, so a table
        coarser than the mesh is not the same thing. ``Raw("'=...'")`` is
        still the way to a formula that must stay editable in the ``.dat``.

        variable is the :class:`~bearskin.model.SectionVariable` the sections
        use. A variable is given once per axis.

        Manual: ``sofimshc_1.pdf`` 4.10.
        """
        name = getattr(variable, "name", None)
        if not isinstance(name, str):
            raise TypeError(
                f"vary takes a SectionVariable, not {type(variable).__name__}"
            )
        if name in self._varied:
            raise ValueError(f"{name} is already varied along axis {self.name}")
        if not values:
            raise ValueError(f"{name} needs at least one value along the axis")
        self._varied.add(name)
        for station in sorted(values):
            value = values[station]
            if isinstance(value, Sloped):
                record = sofimshc.gaxv(
                    self, Kw(name), station, value.value,
                    dv=value.slope, type=Kw(_SLOPE_SIDES[value.side]),
                )
            else:
                record = sofimshc.gaxv(self, Kw(name), station, value)
            self._variables.append(record)

    def nodes(self) -> list[Node]:
        x, y = self.start
        dx, dy = self.direction
        return [
            sofimshc.gax(self, titl=Str(self.title) if self.title else None),
            sofimshc.gaxa(s=self.station, x=x, y=y, sx=dx, sy=dy, _indent=5),
            *self._segments,
            *self._heights,
            *self._placements,
            *self._variables,
        ]


#: Two coordinates this close, in metres, are one position of a sketch. It is
#: far above the rounding of Python's arithmetic and far below any dimension.
_SKETCH_TOLERANCE = 1e-6

#: The deck writes the coordinates of a sketch to the same micrometre.
_SKETCH_DECIMALS = 6


class Sketch:
    """A memory of points and lines, so that areas that touch are joined.

    SOFiSTiK joins two areas only if both name the same structural line at
    their common edge. Two lines at the same place are not enough: the areas
    look joined, but there is a cut between them, and no error says so.

    Take two slab panels, side by side::

        d ------ c ------ f
        |        |        |
        |  left  | right  |
        |        |        |
        a ------ b ------ e

    Both have the edge from b to c, and it must be one line. Give the sketch
    the corners of each panel, and it is::

        a, b, c, d = Point(0, 0), Point(5, 0), Point(5, 5), Point(0, 5)
        e, f = Point(9, 0), Point(9, 5)

        sketch = model.sketch()
        model.area(boundary=sketch.loop([a, b, c, d]), thickness=300, material=c30)
        model.area(boundary=sketch.loop([b, e, f, c]), thickness=300, material=c30)

    The sketch remembers every point and line it makes. When the second panel
    asks for the edge from b to c, it gets the line the first one made.

    Use it when two or more areas touch. One area, or a model of beams, does
    not need it.

    A corner is a :class:`Point` with plain numbers, or the :class:`PointRef`
    of a point that exists. Two positions within a micrometre along each axis
    are the same one.

    What it does not do:

    * It does not find a point or a line made with :meth:`Model.point` or
      :meth:`Model.line`. To use such a point, pass its ``PointRef``.
    * It does not cut a line at a point that lies on it. Where one area has a
      corner in the middle of another area's edge, name that corner in both.
    * It does not know about :meth:`Model.coordinates`, where the same numbers
      are another place. Take a new sketch there.
    """

    def __init__(self, model: "Structure") -> None:
        self._model = model
        #: By cell of the tolerance's size: the order of declaration, the
        #: position as it was given, and the point.
        self._points: "dict[tuple[int, ...], tuple[int, list[float], PointRef]]" = {}
        self._lines: "dict[frozenset[int], LineRef]" = {}

    def point(self, at: "Point | PointRef", **options: Any) -> PointRef:
        """The structural point at a position, declared the first time only.

        options are those of :meth:`Model.point`, ``fix=`` among them. They
        can only be given the first time: a point that exists is not changed,
        so giving them again raises.
        """
        if isinstance(at, PointRef):
            _unchanged(f"point {at.no}", options)
            return at
        if not isinstance(at, Point):
            raise TypeError(
                f"a position of a sketch is a Point or a PointRef, "
                f"not {type(at).__name__}"
            )
        here: list[float] = []
        for value in (at.x, at.y, at.z):
            if not isinstance(value, (int, float)):
                raise TypeError(
                    f"a sketch compares coordinates, so they are plain "
                    f"numbers in metres, not {value!r}"
                )
            here.append(value)
        # One point at most in each cell of the tolerance's size, so a match is
        # in this cell or one beside it. The first declared wins, not the
        # nearest: a point added later must not change what a position means.
        cell = [floor(v / _SKETCH_TOLERANCE) for v in here]
        near = [
            self._points[key]
            for key in product(*((c - 1, c, c + 1) for c in cell))
            if key in self._points
        ]
        matches = [
            (order, ref) for order, there, ref in near
            if all(abs(v - w) <= _SKETCH_TOLERANCE for v, w in zip(here, there))
        ]
        if matches:
            _, found = min(matches, key=lambda match: match[0])
            _unchanged(f"point {found.no}", options)
            return found
        x, y, z = (round(v, _SKETCH_DECIMALS) for v in here)
        ref = self._model.point(x, y, z, **options)
        self._points[tuple(cell)] = (len(self._points), here, ref)
        return ref

    def line(
        self, start: "Point | PointRef", end: "Point | PointRef", **options: Any
    ) -> LineRef:
        """The structural line between two positions, declared the first time only.

        The line from b to a is the line from a to b, in the direction it was
        declared with. options are those of :meth:`Model.line`. They can only
        be given the first time, so declare an edge that carries a support or
        a section before the areas that share it::

            sketch.line(a, b, fix="pinned")
            model.area(boundary=sketch.loop([a, b, c, d]), thickness=300, material=c30)
        """
        a, b = self.point(start), self.point(end)
        if a.no == b.no:
            raise ValueError(f"the line starts and ends at the same point, {a.no}")
        key = frozenset((a.no, b.no))
        if key in self._lines:
            _unchanged(f"line {self._lines[key].no}", options)
        else:
            self._lines[key] = self._model.line(a, b, **options)
        return self._lines[key]

    def loop(self, corners: "Sequence[Point | PointRef]") -> list[LineRef]:
        """The lines round a closed polygon, the last corner back to the first.

        Ready to pass to :meth:`Model.area` as ``boundary=``. Do not repeat
        the first corner at the end.
        """
        points = list(corners)
        if len(points) < 3:
            raise ValueError(
                f"a closed loop of lines needs at least 3 points, got {len(points)}"
            )
        return [self.line(a, b) for a, b in zip(points, points[1:] + points[:1])]


def _unchanged(what: str, options: "Mapping[str, Any]") -> None:
    """Refuse options for an object of a sketch that is declared already.

    A caption is no property of the object, so it is passed over.
    """
    given = [name for name, value in options.items()
             if value is not None and name != "caption"]
    if given:
        raise ValueError(
            f"{what} exists already, so {', '.join(given)} cannot be set: "
            f"give it where the sketch first asks for the {what.split()[0]}"
        )


def _subdivision(divisions: int | None, element_size: float | None) -> Any:
    """The ``SDIV`` of a structural line: a count is negative, a size positive."""
    if divisions is not None and element_size is not None:
        raise TypeError(
            "give divisions or element_size, not both: they are one SDIV"
        )
    if divisions is not None:
        if isinstance(divisions, bool) or not isinstance(divisions, int) or divisions < 1:
            raise ValueError(
                f"divisions is a number of elements, at least 1, not {divisions!r}"
            )
        return -divisions
    if element_size is not None and not hasattr(element_size, "render"):
        if element_size <= 0:
            raise ValueError(f"element_size must be positive, not {element_size!r}")
    return element_size


class Structure(ModelCore):
    """SOFiMSHC: the structural system, as points, lines, areas and volumes."""

    def system(
        self,
        kind: SystemType | Any = "spatial",
        *,
        group_divisor: float | None = None,
        gravity: GravityDirection | Any = None,
        **extra: Any,
    ) -> None:
        """Define the global system: ``SYST``.

        Every model calls it once, whether it is given as structural geometry
        (:meth:`point`, :meth:`line`, :meth:`area`, :meth:`volume`) or as
        elements (:meth:`node`, :meth:`beam_element`, :meth:`quad`,
        :meth:`brick`). ``Model`` writes the record in the block of the module
        that builds the system: SOFiMSHA for a model that declares no
        structural geometry, and SOFiMSHC otherwise, with ``SYST REST`` in
        SOFiMSHA if the model adds elements or groups to the mesh.

        With structural geometry it also writes ``CTRL MESH`` for the highest
        kind the model declares; see ``meshing`` in
        :meth:`~bearskin.settings.MeshSettings.control` to say otherwise.

        kind (``TYPE``)
            How many degrees of freedom the system has. Default ``"spatial"``,
            the full 3D system. See :func:`~bearskin.settings.system_type` for
            the plane and sectional alternatives, and for the two values that
            keep or reset an existing system rather than replacing it.
        group_divisor (``GDIV``)
            How element numbers map onto groups, which is what makes a group
            selectable later, in :meth:`analysis_group` among others. Three
            modes, and the sign picks between them:

            * **positive** -- the group number is the element number divided by
              this, so with 1000, element 3569 is in group 3. Every group needs
              a number range wide enough for its elements.
            * **negative** -- SOFiMSHC assigns the ranges itself once the mesh
              exists, rounding each group up to a multiple of this. ``-1000``
              is the usual choice and needs no bookkeeping.
            * **zero** -- the default. No groups, so nothing downstream can
              select one.

            The group number never exceeds 999, and a group holds at most a
            million elements.
        gravity (``GDIR``)
            The global axis gravity points along, as a sign and an axis:
            ``"-z"`` for Z upwards, ``"+z"`` for the DIN 1080 convention of Z
            downwards. It also sets the default orientation of supports, loads
            and local axes. See
            :func:`~bearskin.settings.gravity_direction`.

            Left out, nothing is written and SOFiSTiK takes ``"+z"``: **Z
            points down**, so a point at ``z=3`` is three metres *below* the
            origin. State it. :func:`~bearskin.check.check` reports a model
            that loads along a global axis and does not.

        Anything else ``SYST`` accepts goes through extra unchanged, most
        usefully ``fix``, the global default support condition.

        Manual: ``sofimshc_1.pdf`` 3.4, ``sofimsha_1.pdf`` 3.7.
        """
        self._declare_system(kind, group_divisor, gravity, extra)

    def point(
        self,
        x: "float | Point | Station",
        y: float = 0,
        z: float = 0,
        *,
        fix: Support | None = None,
        name: str = "",
        no: int | None = None,
        caption: str | None = "Nodes",
    ) -> PointRef:
        """Define a structural point, in metres.

        The position is three coordinates, or one :class:`Point` carrying
        them: ``model.point(5)`` and ``model.point(Point(5))`` are the same
        point.

        fix (``FIX``) is the support condition: ``"fixed"``, ``"pinned"``, or
        the global degrees of freedom held, as ``["uy", "uz"]``. See
        :func:`~bearskin.settings.support`.

        A :class:`Station` from :meth:`Axis.at` places the point on an axis
        instead: ``model.point(axis.at(40))`` writes ``REF AX 'AXIS' SX 40``,
        and the point follows the axis.

        It returns a :class:`PointRef`, not a ``Point``. A ``PointRef``
        renders as the object number SOFiSTiK gave the point, and a ``Point``
        renders nothing at all, so the two are not interchangeable and
        neither is a kind of the other.
        """
        if isinstance(x, (Point, Station)):
            if y or z:
                raise TypeError(
                    f"give a {type(x).__name__}, or x, y and z, but not both"
                )
        ref = PointRef(self.ids.take("point", no), name=name)
        if isinstance(x, Station):
            where: dict[str, Any] = {
                "ref": Kw("AX"), "nref": x.axis, "sx": x.station,
            }
        else:
            here = x if isinstance(x, Point) else Point(x, y, z)
            where = {"x": here.x, "y": here.y, "z": here.z}
        self._add_parent(
            "SOFIMSHC",
            ref,
            sofimshc.spt(ref, **where, fix=support(fix)),
            group="point",
            caption=caption,
        )
        return ref

    def point_coupling(
        self,
        point: PointRef,
        kind: Coupling,
        *,
        to: PointRef,
        group: int | GroupRef | None = None,
    ) -> None:
        """Couple a structural point to another: ``SPTP``.

        SPTP is a sub-record, like :meth:`line_support`: CADINP applies it to
        the ``SPT`` above it, and the deck writes it there::

            mid = model.point(12.5, 0, 7.5)
            model.point_coupling(mid, ["ux", "uy", "rz"], to=head, group=links)

        point
            The point that follows, as :meth:`point` returned it.

        kind (``TYPE``)
            Which degrees of freedom of this point follow the reference point:
            ``"rigid"`` (``KF``), ``"pinned"`` (``KP``), a list of degrees of
            freedom such as ``["ux", "uy", "rz"]`` (``PXPYMZ``), or a CADINP
            literal. The coupling carries the lever arm between the points, so
            it acts as a rigid bar and keeps equilibrium. See
            :func:`~bearskin.settings.coupling`.
        to (``REF``)
            The reference point. Its displacements drive this one's, not the
            other way round, and the manual warns that the two are not
            interchangeable.
        group (``GRP``)
            The element group the coupling belongs to, so that a construction
            stage can switch it on with the members it joins.

        Manual: ``sofimshc_1.pdf`` 2.6.2 and 5.3.
        """
        self._attach(
            point,
            sofimshc.sptp(coupling(kind), ref=to, grp=group),
            "a point coupling",
            "structural point",
        )

    def point_spring(
        self,
        point: PointRef,
        *,
        axial: Number | None = None,
        lateral: Number | None = None,
        rotational: Number | None = None,
        direction: "SpringDirection | tuple[Number, Number, Number] | None" = None,
        to: PointRef | None = None,
        group: int | GroupRef | None = None,
    ) -> None:
        """Put a spring on a structural point: ``SPTS``. A bearing, say.

        SPTS is a sub-record, like :meth:`point_coupling`, and the deck
        writes it after its point::

            bearing = model.point(0, -2, 2.5)
            model.point_spring(bearing, axial=1e6, lateral=1e3)

        axial (``CP``), lateral (``CQ``), rotational (``CM``)
            Stiffness along the spring's direction, in the whole plane across
            it, and about it: kN/m, kN/m and kNm/rad.
        direction (``TYPE``, ``DX DY DZ``)
            ``"local_x"``, ``"local_y"`` or ``"local_z"`` (``CX`` ... ``CZ``)
            follow the point's own axes; ``"global_x"`` ... ``"global_z"``
            (``CXX`` ... ``CZZ``) the global ones; a tuple is a direction
            vector. Left out, the spring lies along the point's local z,
            which is along gravity for a point in a level coordinate system.
        to (``REF``)
            A second point. The spring then joins the two instead of tying
            the point to the ground.
        group (``GRP``)
            The element group the spring lands in.

        Manual: ``sofimshc_1.pdf`` 5.4.
        """
        params: dict[str, Any] = {}
        if isinstance(direction, tuple):
            params = dict(zip(("dx", "dy", "dz"), direction), type=Kw("C"))
        elif direction is not None:
            params = {"type": Kw(_choice(direction, _SPRING_DIRECTIONS,
                                         "spring direction"))}
        self._attach(
            point,
            sofimshc.spts(
                ref=to, **params, cp=axial, cq=lateral, cm=rotational, grp=group,
            ),
            "a point spring",
            "structural point",
        )

    def coordinates(self, origin: Placement) -> "_Coordinates":
        """Measure the positions that follow from a placement: ``COOR``.

        A bearing sits 2 m either side of the axis and 2.5 m below it at a
        pier, however the axis turns and climbs. Inside the block, every
        position a structural record takes is in the placement's system --
        x along the axis in plan, y across it, z along gravity, and level::

            pier = axis.placement("BB", 25.0)
            with model.coordinates(pier):
                left = model.point(0, -2.0, 2.5)
                right = model.point(0, 2.0, 2.5)

        It is a mode, as :meth:`element_group` is: ``COOR GAXP`` turns it on
        and leaving the block writes ``COOR WRLD``, the global system. Used
        without ``with``, it stays on.

        **Not the same as a point on the axis with an offset.** The axis
        frame tilts with the gradient, and a placement's does not: in
        ``Varying_Section.dat``, on a 5 % grade, a bearing 2.5 m below the
        axis moves 0.125 m along it between the two.

        Manual: ``sofimshc_1.pdf`` 3.10.
        """
        coordinates = _Coordinates(self)
        self.add("SOFIMSHC", sofimshc.coor(
            Kw("GAXP"), id=origin.axis, idp=Kw(origin.name),
        ), group=coordinates, caption=None)
        return coordinates

    def group(
        self,
        no: int | None = None,
        *,
        title: str | None = None,
        name: str = "",
        caption: str | None = "Groups",
        **extra: Any,
    ) -> GroupRef:
        """Declare a primary element group: ``GRP``.

        A primary group is a number from 1 to 999 that a structural line or a
        structural area hands to the elements it meshes. Declaring it is
        optional -- a group exists as soon as something names it -- but a
        declared group can carry a title, which every report then prints
        beside the number.

        :meth:`line` and :meth:`area` take either the handle this returns or a
        plain integer.

        Manual: ``sofimshc_1.pdf`` 3.6.
        """
        ref = GroupRef(self.ids.take("group", no), name=name)
        self.add(
            "SOFIMSHC",
            sofimshc.grp(ref, titl=Str(title) if title else None, **extra),
            group="group",
            caption=caption,
        )
        return ref

    def sketch(self) -> Sketch:
        """Start a sketch, which joins areas that touch.

        Two areas are joined only if they share the line at their common
        edge. Give the corners of each area to ``sketch.loop([a, b, c, d])``,
        and pass what it returns as ``boundary=``: an edge that an earlier
        area made is used again, not made twice. See :class:`Sketch`.
        """
        return Sketch(self)

    def area(
        self,
        *,
        thickness: Number | None = None,
        material: MaterialRef | None = None,
        reinforcement: MaterialRef | None = None,
        boundary: "Sequence[LineRef] | Sequence[PointRef]",
        group: int | GroupRef | None = None,
        quad_reference: "ElementPosition | Any" = None,
        meshing: "AreaMeshing | Any" = None,
        title: str = "",
        no: int | None = None,
        caption: str | None = "Structural Area",
        **extra: Any,
    ) -> Area:
        """Define a two-dimensional structural area: ``SAR`` plus ``SARB``.

        thickness (``T``)
            Constant thickness of the area, in millimetres. A plain number
            gets a ``[mm]`` suffix; a value that renders itself is written as
            it is, which is how a deck asks for the bare spelling.
        material (``MNO``)
            The material of the QUAD elements meshed into the area.
        reinforcement (``MRF``)
            The reinforcing steel material of the QUAD elements, for concrete
            design or non-linear cracked analysis.

        thickness and material are optional, because an area that only bounds
        a :meth:`volume` is a surface and not a slab: it has no thickness and
        no material of its own.
        boundary (``SARB``)
            The closed loop that bounds it, as structural lines or as
            structural points. See :class:`Area` for the two spellings.
        group (``GRP``)
            The element group the mesh lands in, as a number or the handle
            :meth:`group` returned.
        quad_reference (``QREF``)
            Where the area's own surface sits within the thickness of the
            elements. ``"centre"`` centres them on it, which is the default;
            ``"above"`` puts them in the negative local z direction and
            ``"below"`` in the positive one. Use it where the modelled surface
            is the top or the soffit of a slab rather than its middle. See
            :func:`~bearskin.settings.element_position`.
        meshing (``MCTL``)
            How SOFiMSHC meshes the area. ``"regular"`` asks for a structured
            mesh, which an area with four edges and near-right angles gets.
            See :func:`~bearskin.settings.area_meshing`.

        Anything else ``SAR`` accepts goes through extra unchanged.

        Manual: ``sofimshc_1.pdf`` 5.13.
        """
        if reinforcement is not None and "mrf" in extra:
            raise TypeError("give reinforcement or mrf, not both")
        ref = AreaRef(self.ids.take("area", no))
        area = Area(
            ref,
            thickness,
            material,
            list(boundary),
            group=group,
            quad_reference=element_position(quad_reference),
            title=title,
            extra=extra,
            meshing=area_meshing(meshing),
            reinforcement=reinforcement,
        )
        self._add_parent("SOFIMSHC", ref, area, group="area", caption=caption)
        return area

    def volume(
        self,
        *,
        boundary: "Sequence[Area | AreaRef]",
        material: MaterialRef | None = None,
        group: int | GroupRef | None = None,
        title: str = "",
        no: int | None = None,
        caption: str | None = "Structural Volume",
        **extra: Any,
    ) -> VolumeRef:
        """Define a three-dimensional structural volume: ``SVO`` plus ``SVOB``.

        boundary (``SVOB OUT``)
            The structural areas that enclose it. They must close round it,
            as a shell with no gap. An area that only bounds a volume needs
            no thickness and no material; see :meth:`area`.
        material (``MNO``), group (``GRP``)
            The material of the solid elements and the element group they
            land in.

        SOFiMSHC meshes a volume with tetrahedra. The manual
        sends a structured mesh of hexahedra to SOFiMSHA instead; see
        :meth:`brick`.

        Manual: ``sofimshc_1.pdf`` 5.19 (``SVO``) and 5.20 (``SVOB``).
        """
        ref = VolumeRef(self.ids.take("volume", no))
        self.add(
            "SOFIMSHC",
            sofimshc.svo(
                ref,
                grp=group,
                mno=material,
                titl=Str(title) if title else None,
                **extra,
            ),
            sofimshc.svob(Kw("OUT"), [getattr(a, "ref", a) for a in boundary]),
            group="volume",
            caption=caption,
        )
        return ref

    def area_support(
        self,
        area: "Area | AreaRef",
        *,
        fix: Support | None = None,
        axial: Number | None = None,
        lateral: Number | None = None,
        group: int | GroupRef | None = None,
        material: MaterialRef | None = None,
        reference: "Area | AreaRef | PointRef | LineRef | None" = None,
        **extra: Any,
    ) -> None:
        """Support or bed a structural area: ``SARS``.

        SARS is a sub-record, like :meth:`line_support`: CADINP applies it to
        the ``SAR`` above it, and the deck writes it there::

            footing = model.area(thickness=1000, material=c45, boundary=edges)
            model.area_support(footing, axial=9e4, lateral=0.13 * 9e4,
                               group=springs)

        writes a bed of soil springs under a foundation slab. SOFiMSHC makes
        one spring element per node, scaled by the area each node carries,
        so the bedding is uniform whatever the mesh.

        area
            The area supported, as :meth:`area` returned it.
        fix (``FIX``)
            A fixed support instead. See :func:`~bearskin.settings.support`.
            Rotations are ignored: an area is supported in its displacements
            only.
        axial (``CA``) and lateral (``CL``)
            Bedding moduli, in kN/m3: perpendicular to the area, and in its
            plane. A foundation slab on soil takes a lateral modulus as a
            fraction of the axial one.
        group (``GRP``)
            The element group the springs land in, whatever the group of the
            area. Give the springs a group of their own, so that a
            construction stage can switch them on with the slab.
        material (``MNO``)
            A material or work law the spring constants are taken from,
            instead of the two numbers.
        reference (``REFT``, ``REF``)
            Another area, line or point the bedding acts against instead of
            the ground. Two areas bedded against each other is an elastic
            joint between them.

        Manual: ``sofimshc_1.pdf`` 5.18.
        """
        reft, ref = _reference(
            reference, {"area": ">SAR", "line": ">SLN", "point": ">SPT"}
        )
        self._attach(
            area,
            sofimshc.sars(
                reft=reft,
                ref=ref,
                fix=support(fix),
                ca=axial,
                cl=lateral,
                grp=group,
                mno=material,
                **extra,
            ),
            "an area support",
            "structural area",
        )

    def line(
        self,
        start: PointRef,
        end: PointRef,
        *,
        section: "Section | PolygonSection | ProfileSection | PlateGirder | SectionRef | int | None" = None,
        group: int | GroupRef | None = None,
        fix: Support | None = None,
        release_start: Release | None = None,
        release_end: Release | None = None,
        divisions: int | None = None,
        element_size: float | None = None,
        axis: "Axis | None" = None,
        title: str = "",
        name: str = "",
        no: int | None = None,
        caption: str | None = "Structural Line",
        **extra: Any,
    ) -> LineRef:
        """Define a structural line between two points.

        section (``SNO``) and group (``GRP``) are both left out unless they
        are given. A line that carries beam elements wants both: the section
        they are meshed with, and the element group they belong to. A line
        that only bounds a structural area or only holds a support wants
        neither. A section layer 3 does not write is given by its number::

            pile = SectionRef(model.ids.take("section"))
            model.add("AQUA", aqua.scit(pile, d=900, mno=c30, mrf=b500))
            model.line(a, b, section=pile)

        fix (``FIX``)
            The support condition along the whole line: ``"pinned"``, or the
            global degrees of freedom held. See
            :func:`~bearskin.settings.support`.
        release_start (``FIXA``), release_end (``FIXE``)
            The degrees of freedom free at one end, in the local axes of the
            line: ``release_end=["ry"]`` is a bending hinge, which is how a
            column pinned at its top is written. See
            :func:`~bearskin.settings.release`.
        divisions, element_size (``SDIV``)
            How SOFiMSHC divides the line into elements. ``divisions=4`` puts
            exactly four elements on it, which is how two meshes are made to
            share their nodes along a common line. ``element_size=0.5`` is the
            longest an element may be, in metres, for this line alone; like
            the global ``model.sofimshc.control(element_size=...)`` it is an
            upper bound, and local geometry may make the elements shorter.
            Give one or neither. CADINP writes both into ``SDIV`` and tells
            them apart by sign: ``divisions=4`` is ``SDIV -4``.
        axis (``REF``)
            The :class:`Axis` the line follows between its two points, which
            should lie on it. A line on an axis with a section makes ``Model``
            interpolate that section at every node after the mesh: AQUA
            ``INTE ALL``, in a block of its own. The script never asks for it.
        title (``TITL``)
            A designation, printed beside the line; at most 32 characters.

        extra covers the rest of SLN.

        Manual: ``sofimshc_1.pdf`` 5.7 and 5.7.3.
        """
        ref = LineRef(self.ids.take("line", no), name=name)
        self._add_parent(
            "SOFIMSHC",
            ref,
            sofimshc.sln(
                ref,
                npa=start,
                npe=end,
                ref=axis,
                sdiv=_subdivision(divisions, element_size),
                sno=_section(section),
                grp=group,
                fix=support(fix),
                fixa=release(release_start),
                fixe=release(release_end),
                titl=Str(title) if title else None,
                **extra,
            ),
            group="line",
            caption=caption,
        )
        if axis is not None and section is not None:
            self._interpolate_sections()
        return ref

    def axis(
        self,
        name: str,
        *,
        start: "tuple[Number, Number]" = (0, 0),
        direction: "tuple[Number, Number]" = (1, 0),
        station: Number = 0,
        title: str = "",
        caption: str | None = "Axis",
    ) -> Axis:
        """Define a geometric axis: ``GAX`` and the start of its plan, ``GAXA``.

        name (``ID``)
            At most four characters. The axis is named, not numbered.
        start, direction (``X Y``, ``SX SY``)
            Where the axis begins in plan, in metres, and the direction of
            its tangent there. Default: at the origin, along global X.
        station (``S``)
            The station of the start. Every station along the axis counts
            from it.

        The segments and the variables follow on the handle; see
        :class:`Axis`. The axis is written where it is declared, so declare
        it before any point or line placed on it.

        Manual: ``sofimshc_1.pdf`` 4.2 and 4.3.
        """
        axis = Axis(name, start, direction, station, title)
        self.add("SOFIMSHC", axis, group="axis", caption=caption)
        return axis

    def lines(
        self,
        points: Sequence[PointRef],
        *,
        closed: bool = False,
        section: "Section | PolygonSection | ProfileSection | PlateGirder | SectionRef | int | None" = None,
        group: int | GroupRef | None = None,
        fix: Support | None = None,
        divisions: int | None = None,
        element_size: float | None = None,
        axis: "Axis | None" = None,
        title: str = "",
        first: int | None = None,
        caption: str | None = "Structural Line",
        **extra: Any,
    ) -> list[LineRef]:
        """One structural line between each point and the next.

        A chain of n points gives n - 1 lines: the spans of a continuous
        beam. ``closed=True`` adds the line from the last point back to the
        first, so n points give n lines: the boundary of a structural area,
        ready to pass to :meth:`area` as ``boundary=``.

        first
            The number of the first line; the rest follow it in order. Left
            out, each line takes the next free number.

        section, group, fix, divisions, element_size, axis, title and extra
        are given to every line, as :meth:`line` takes them. The caption is written once,
        above the first line.
        """
        points = list(points)
        least = 3 if closed else 2
        if len(points) < least:
            shape = "a closed loop" if closed else "a chain"
            raise ValueError(
                f"{shape} of lines needs at least {least} points, "
                f"got {len(points)}"
            )
        ends = points[1:] + points[:1] if closed else points[1:]
        return [
            self.line(
                start,
                end,
                section=section,
                group=group,
                fix=fix,
                divisions=divisions,
                element_size=element_size,
                axis=axis,
                title=title,
                no=None if first is None else first + index,
                caption=caption if index == 0 else None,
                **extra,
            )
            for index, (start, end) in enumerate(zip(points, ends))
        ]

    def line_support(
        self,
        line: LineRef,
        *,
        fix: Support | None = None,
        axial: Number | None = None,
        lateral: Number | None = None,
        rotational: Number | None = None,
        direction: "tuple[Number, Number, Number] | None" = None,
        towards: Keyword | None = None,
        group: int | GroupRef | Keyword | None = None,
        material: MaterialRef | Keyword | None = None,
        reference: "PointRef | LineRef | None" = None,
        **extra: Any,
    ) -> None:
        """Support or bed a structural line: ``SLNS``.

        SLNS is a sub-record: CADINP applies it to the ``SLN`` above it. The
        deck writes it there, wherever in the script this is called, the way
        :meth:`stress_strain` follows its material::

            edge = model.line(bottom_left, top_left)
            model.line_support(edge, direction=(0, 1, 0), axial=1e20)

        writes ``SLNS DRY 1 CA 1E20``: a rigid bedding out of the plane of a
        plate that is otherwise free to buckle. One line may carry several of
        these -- a fixed support and an elastic one, say -- so this may be
        called more than once for the same line.

        line
            The line supported, as :meth:`line` returned it.
        fix (``FIX``)
            A support or coupling condition, as ``SLN``'s own ``fix`` takes
            it. See :func:`~bearskin.settings.support`. An ``L`` in front of
            a literal reads it in the local system of the line.
        axial (``CA``), lateral (``CL``), rotational (``CD``)
            Bedding stiffnesses, in kN/m3, kN/m3 and kNm/m/rad. All three are
            measured against the *bedding direction*, not against the global
            axes: axial acts along it, lateral in the plane perpendicular to
            it, and rotational about it.
        direction (``DRX``, ``DRY``, ``DRZ``)
            That bedding direction, as an explicit vector. Without it the
            bedding follows the line itself, which is rarely what an edge
            support means.
        towards (``KR``)
            The direction by name instead: ``"POSX"`` to ``"NEGZ"`` for a
            global axis, or ``"LOCX"``, ``"LOCY"``, ``"LOCZ"`` for one of the
            line's own. Give this or direction, not both.
        group (``GRP``)
            The element group the generated boundary or spring elements land
            in. ``"AUTO"``, the default, lets SOFiMSHC choose.
        material (``MNO``)
            A material or work law the spring constants are taken from,
            instead of the numbers above. ``"AUTO"`` reads it off the adjacent
            structural area.
        reference (``REFT``, ``REF``)
            A structural point or line the support acts *against*, instead of
            against the ground. The springs or the coupling then join the
            nodes of this line to that object, which is how a slab is hung
            off the top of a column without a singular point load: a ring of
            stiff springs round the column outline, all reaching the one
            point at the column head::

                ring = model.line(a, b)
                model.line_support(ring, reference=head, axial=1e9,
                                   direction=(0, 0, 1))

            The handle says what it is, so ``REFT >SPT`` or ``REFT >SLN`` is
            derived from it rather than typed.

        Manual: ``sofimshc_1.pdf`` 5.11.
        """
        if direction is not None and towards is not None:
            raise ValueError("give direction or towards, not both")
        drx, dry, drz = direction if direction is not None else (None, None, None)
        reft, ref = _reference(reference, {"point": ">SPT", "line": ">SLN"})
        self._attach(
            line,
            sofimshc.slns(
                grp=_bare(group) if isinstance(group, str) else group,
                fix=support(fix),
                reft=reft,
                ref=ref,
                ca=axial,
                cl=lateral,
                cd=rotational,
                kr=_bare(towards),
                drx=drx,
                dry=dry,
                drz=drz,
                mno=_bare(material) if isinstance(material, str) else material,
                **extra,
            ),
            "a line support",
            "structural line",
        )
