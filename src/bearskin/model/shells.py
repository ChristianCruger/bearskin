"""BEMESS: shell and solid design."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Sequence

from ..settings import crack_width, punching_type
from ..values import Kw
from ._bindings import _bare, _keywords, bemess
from .core import ModelCore
from .design import _radians
from .handles import BoundingBox, Point

if TYPE_CHECKING:
    from ..emit import Node
    from ..settings import CrackWidth, PunchingType
    from ..values import Keyword, Number
    from .handles import GroupLike


@dataclass(frozen=True)
class ShellCover:
    """Where the reinforcement layers of one face of a slab sit, in millimetres.

    BEMESS lays a mesh in each face of a shell, in up to three layers: the
    main layer outermost, then the transverse layer, then an inner layer. Each
    distance below is measured from the layer outside it, except the first,
    which is measured from the face of the slab. All three are centre
    distances, so each is a nominal cover plus half a bar diameter.

    Every field is optional, as :class:`RebarLayer` is: a slab with an
    orthogonal two-course mesh sets ``main`` and ``transverse`` and leaves
    ``inner`` to mean there is no third layer.

    One face, used for both faces with different parameter names, so the
    mapping onto ``GEOM HA`` or ``GEOM HB`` belongs to the caller.

    Manual: ``bemess_1.pdf`` 3.11.
    """

    main: Number | None = None
    transverse: Number | None = None
    inner: Number | None = None


@dataclass(frozen=True)
class ShellLayer:
    """The design parameters of one layer of a shell reinforcement mesh.

    This is what the design is allowed to do with that layer, not where the
    layer is: :class:`ShellCover` says where. Every field is optional, and one
    left at ``None`` keeps whatever the code or an earlier zone set.

    diameter (``PARA DU``)
        Bar diameter, in millimetres. It fixes the crack spacing and the bond
        length, so the design needs it even where it leaves the area free.
        Zero switches the layer off. Default: 10.
    crack_width (``PARA WKU``)
        The crack width the SLS check must stay under, in millimetres.
    steel_stress (``PARA SSU``)
        The steel stress the SLS check must stay under, in N/mm².
    minimum_area (``PARA ASU``), maximum_area (``PARA BSU``)
        Reinforcement area per metre, in cm²/m. The minimum is placed
        whatever the design asks for; the maximum is read by a nonlinear ASE
        analysis and not by BEMESS itself.

    Manual: ``bemess_1.pdf`` 3.16.
    """

    diameter: Number | None = None
    crack_width: Number | None = None
    steel_stress: Number | None = None
    minimum_area: Number | None = None
    maximum_area: Number | None = None


class ShellDesign(ModelCore):
    """BEMESS: the design of shells and solids."""

    def shell_reinforcement(
        self,
        *,
        top: ShellCover | None = None,
        bottom: ShellCover | None = None,
        directions: "tuple[Number, Number] | None" = None,
        centre: Point | None = None,
        thickness: Number | None = None,
        caption: str | None = "Reinforcement geometry",
        **extra: Any,
    ) -> None:
        """Say where the reinforcement of a shell lies: ``GEOM`` and ``DIRE``.

        Two records, because they answer two halves of one question. ``GEOM``
        says how deep each layer sits below its face, and ``DIRE`` says which
        way the main layer runs. A design run needs both, so one call writes
        both::

            model.shell_reinforcement(
                top=ShellCover(main=50, transverse=0.01),
                bottom=ShellCover(main=50, transverse=0.01),
                directions=(0, 0),
            )

        top (``GEOM HA DHA DDHA``), bottom (``GEOM HB DHB DDHB``)
            Where the three layers of each face sit. See :class:`ShellCover`.
            Leave bottom out and BEMESS takes the top values for it.
        directions (``DIRE UPP LOW``)
            The angle of the main layer in each face, in degrees, measured
            clockwise from the local x axis of the element. The transverse
            layer is perpendicular to it. ``(0, 0)`` is a mesh running along
            the local x axis in both faces.
        centre (``DIRE X Y Z``)
            The centre of a circular mesh. With it, the two angles are
            measured from the radius through the design point, so ``0``
            becomes radial and ``90`` tangential.
        thickness (``GEOM H``)
            Plate thickness, in millimetres. Leave it out and BEMESS reads the
            thickness of each element, which is what a meshed slab wants. It
            cannot be given in the same run as :meth:`reinforcement_zone`.

        A skew or three-course mesh is ``THRE`` rather than ``DIRE``, and is
        not curated here because nothing has needed it yet:
        ``model.add("BEMESS", bemess.thre(...))`` reaches it.

        Both records land in a BEMESS block of their own, ahead of any design
        block. SOFiSTiK requires it and a model script never has to say so.
        See :data:`PARAMETER_RUN`.

        Manual: ``bemess_1.pdf`` 3.11 and 3.12.
        """
        top = top or ShellCover()
        bottom = bottom or ShellCover()
        nodes: list[Node] = [
            bemess.geom(
                Kw("-") if thickness is None else thickness,
                ha=top.main,
                dha=top.transverse,
                hb=bottom.main,
                dhb=bottom.transverse,
                ddha=top.inner,
                ddhb=bottom.inner,
                **extra,
            )
        ]
        if directions is not None or centre is not None:
            upper, lower = directions if directions is not None else (None, None)
            here = centre or Point()
            nodes.append(
                bemess.dire(
                    upper,
                    lower,
                    x=None if centre is None else here.x,
                    y=None if centre is None else here.y,
                    z=None if centre is None else here.z,
                )
            )
        self._add_parameters(*nodes, group="shell_reinforcement", caption=caption)

    def reinforcement_zone(
        self,
        *,
        groups: "GroupLike | Sequence[GroupLike] | None" = None,
        elements: Any = None,
        bounds: BoundingBox | None = None,
        rotation: float | None = None,
        top: Sequence[ShellLayer] = (),
        bottom: Sequence[ShellLayer] = (),
        caption: str | None = "Design parameters",
        **extra: Any,
    ) -> None:
        """Set the design parameters over part of the model: ``PARA``.

        One record says what the design may place, and where that applies::

            model.reinforcement_zone(top=[ShellLayer(diameter=10)])

            model.reinforcement_zone(
                groups=deck,
                bounds=BoundingBox(xmin=0.0, xmax=4.0),
                top=[ShellLayer(diameter=10)],
                bottom=[ShellLayer(diameter=10)],
            )

        groups (``NOG``), elements (``NOEL``)
            Which elements the parameters apply to. Leave both out for every
            element, which writes ``NOG -``. **The first zone of a run is
            always also the default for every later one**, whatever it
            selects, so write the general case first and narrow it afterwards.
        bounds (``XMIN`` ... ``ZMAX``), rotation (``ROT``)
            A box the centre of a quad must lie in, in metres, and how far
            that box is turned about its own centre in the XY plane, in
            degrees. It narrows a group selection rather than replacing it.
        top, bottom
            Up to three layers per face, outermost first. See
            :class:`ShellLayer`. A fourth raises.

        The record lands in a BEMESS block of its own, ahead of any design
        block. SOFiSTiK requires it and a model script never has to say so.
        See :data:`PARAMETER_RUN`.

        Manual: ``bemess_1.pdf`` 3.16.
        """
        params: dict[str, Any] = {}
        if groups is None and elements is None:
            params["nog"] = Kw("-")
        elif groups is not None:
            params["nog"] = _bare(groups)
        if elements is not None:
            params["noel"] = elements
        for stem, field_name in (
            ("d", "diameter"),
            ("wk", "crack_width"),
            ("ss", "steel_stress"),
            ("as", "minimum_area"),
            ("bs", "maximum_area"),
        ):
            for side, layers in (("u", top), ("l", bottom)):
                if len(layers) > 3:
                    raise ValueError(
                        "BEMESS designs at most three layers per face; "
                        f"{len(layers)} were given"
                    )
                for index, layer in enumerate(layers):
                    value = getattr(layer, field_name)
                    if value is None:
                        continue
                    suffix = "" if index == 0 else str(index + 1)
                    params[f"{stem}{side}{suffix}"] = value
        box = bounds or BoundingBox()
        for name, value in (
            ("xmin", box.xmin), ("xmax", box.xmax),
            ("ymin", box.ymin), ("ymax", box.ymax),
            ("zmin", box.zmin), ("zmax", box.zmax),
        ):
            if value is not None:
                params[name] = value
        if rotation is not None:
            params["rot"] = rotation
        self._add_parameters(
            bemess.para(**params, **extra),
            group="reinforcement_zone",
            caption=caption,
        )

    def volume_reinforcement(
        self,
        *,
        directions: "tuple[float, float] | None" = None,
        centre: Point | None = None,
        axis: Literal["x", "y", "z"] = "z",
        caption: str | None = "Reinforcement directions of solid elements",
    ) -> None:
        """Say which way the reinforcement of solid elements runs: ``DI3D``.

        The solid counterpart of :meth:`shell_reinforcement`. BEMESS designs a
        solid element for three layers of bars, and with no rotation they run
        along global X, Y and Z.

        directions (``OAL``, ``OAF``)
            Two rotations, in degrees: first about global Z, then about the
            first reinforcement direction that turn produced. ``(0, 0)`` is
            the three global axes. BEMESS reads the angles in radians, so they
            are converted here, and a non-zero angle is written as the radian
            value rather than with a ``[°]`` suffix, which the ASCII deck
            cannot carry.
        centre, axis (``X``, ``Y``, ``Z``)
            A circular reinforcement, about the axis through centre parallel
            to global axis: the first direction is radial, the second
            tangential and the third along the axis. ``Point(0, 0)`` about
            ``"z"`` is a tank or a wind turbine foundation.

            BEMESS takes **two** coordinates, never three: the two across
            the axis. A third is error 2465 whatever the angles are, so the
            coordinate along the axis is not written, and any point on the
            axis names the same one. An axis other than ``"z"`` needs both
            angles zero.

        The design parameters of the bars themselves are
        :meth:`reinforcement_zone`, as for a shell, and the record lands in
        the same block of its own ahead of any design block.

        Manual: ``bemess_1.pdf`` 3.14.
        """
        meridian, descent = directions if directions is not None else (0, 0)
        if axis != "z" and (meridian or descent):
            raise ValueError(
                f"a circular reinforcement about global {axis} needs both "
                f"angles zero, not {(meridian, descent)}"
            )
        coordinates: dict[str, Any] = {}
        if centre is not None:
            here = {"x": centre.x, "y": centre.y, "z": centre.z}
            coordinates = {name: v for name, v in here.items() if name != axis}
        self._add_parameters(
            bemess.di3d(_radians(meridian), _radians(descent), **coordinates),
            group="volume_reinforcement",
            caption=caption,
        )

    def shell_design_load_cases(
        self,
        cases: Any = None,
        *,
        factor: Number | None = None,
        caption: str | None = None,
        **extra: Any,
    ) -> None:
        """Select the load cases BEMESS designs for: ``LC``.

        This is BEMESS's own selection, not DECREATOR's
        :meth:`design_load_cases`, and the two are separate records in
        separate modules.

        cases (``NO``) is a load case, a list of them, or the keyword naming
        a MAXIMA combination to design: ``"DESI"`` for the design
        combination, ``"PERM"``, ``"RARE"``, ``"FREQ"`` and the rest for the
        serviceability ones, or ``"ULTI"`` and ``"SERV"`` for a superposition
        already made on that level.

        factor (``FACT``) scales the forces of the selected single load cases.

        Manual: ``bemess_1.pdf`` 3.18.
        """
        if factor is not None and "fact" in extra:
            raise TypeError("give factor or fact, not both")
        params: dict[str, Any] = _keywords(extra)
        if factor is not None:
            params["fact"] = factor
        self.add(
            "BEMESS",
            bemess.lc(_bare(cases), **params),
            group="shell_design_load_cases",
            caption=caption,
        )

    def shell_design_groups(
        self, groups: "Sequence[GroupLike]", *, caption: str | None = None
    ) -> None:
        """Limit a BEMESS design to some element groups: ``GRP``.

        One record per group. With none, BEMESS designs every group, so a
        model only needs this where part of the mesh is not designed -- a
        wall standing on a slab, a zone a sensitivity study leaves out::

            model.shell_design_groups([1, 2, 3])

        The selection holds for the BEMESS block it is written in, as
        :meth:`shell_design_load_cases` does, so a design of several steps
        writes it in each step. The elements of a secondary group are
        selected, its nodes are not.

        To keep a group out of every step instead, give it no reinforcement:
        :meth:`reinforcement_zone` with ``groups=`` and a diameter of 0.

        Manual: ``bemess_1.pdf`` 3.19.
        """
        for group in groups:
            self.add(
                "BEMESS",
                bemess.grp(_bare(group)),
                group="shell_design_groups",
                caption=caption,
            )

    def punching_check(
        self,
        node: Any = None,
        *,
        at: Point | None = None,
        kind: "PunchingType | Any" = None,
        diameter: Number | None = None,
        width: Number | None = None,
        head: Keyword | None = None,
        head_thickness: Number | None = None,
        shear_ratio: float | None = None,
        longitudinal_ratio: float | None = None,
        caption: str | None = "Punching check",
        **extra: Any,
    ) -> None:
        """Check a point support for punching shear: ``PUNC``.

        This is BEMESS's check on a slab, and it is not the shear design of
        :meth:`design_line`, which is BEAM's on a beam. It runs at the
        support reactions the analysis found, so a support carrying too
        little shear is simply not checked.

        Give no node and no position and the values apply to every punching
        point of the model, which is the usual call::

            model.punching_check(diameter=450, width=450, longitudinal_ratio=1.66)

        node (``NO``), at (``X Y Z``)
            Which support to check: the node number, or the position of it
            where the number is not known because the mesh assigned it.
        kind (``TYPE``)
            What is being checked: ``"column"``, ``"wall"`` (a wall end or
            corner), ``"foundation"`` (a foundation slab), ``"check_only"``
            (no increase of the reinforcement beyond the minimum), or
            ``"off"`` for no punching design at all::

                model.punching_check(kind="off")

            Default: a column node. See
            :func:`~bearskin.settings.punching_type`.
        diameter (``D``), width (``B``)
            Column or wall dimensions, in millimetres. A width of zero makes
            it a circular column of that diameter.
        head (``HEAD``), head_thickness (``DHEA``)
            A column head, and the total slab thickness within it, in
            millimetres.
        shear_ratio (``RO_V``)
            The bending reinforcement ratio, in percent, above which BEMESS
            stops raising the longitudinal reinforcement and places punching
            shear reinforcement instead. Default 1.5.
        longitudinal_ratio (``RO_L``)
            The minimum longitudinal reinforcement ratio, in percent, used
            wherever the check does call for shear reinforcement.

        Manual: ``bemess_1.pdf`` 3.17.
        """
        here = at or Point()
        leading = [] if node is None else [node]
        self.add(
            "BEMESS",
            bemess.punc(
                *leading,
                type=punching_type(kind),
                x=None if at is None else here.x,
                y=None if at is None else here.y,
                z=None if at is None else here.z,
                d=diameter,
                b=width,
                head=_bare(head),
                dhea=head_thickness,
                ro_v=shear_ratio,
                ro_l=longitudinal_ratio,
                **extra,
            ),
            group="punching_check",
            caption=caption,
        )

    def shell_stress_check(
        self,
        *,
        stress_range: Number | None = None,
        shear_stress_range: Number | None = None,
        concrete_ratio: Number | None = None,
        steel_ratio: Number | None = None,
        caption: str | None = "Serviceability checks",
        **extra: Any,
    ) -> None:
        """Check the stresses of a shell in the serviceability state: ``NSTR``.

        BEMESS's check on quad elements. The crack width has its own record;
        see :meth:`shell_crack_check`.

        stress_range (``SIGS``), shear_stress_range (``SIGT``)
            The stress range the longitudinal and the shear reinforcement
            must stay within, in N/mm². The reinforcement is raised until
            they do; ``999`` checks without raising anything. The shear
            default is 0.454 of the longitudinal value.
        concrete_ratio (``CHKC``)
            The concrete compressive stress limit. A value under 1.5 is a
            fraction of fck, so ``0.45`` is the 0.45·fck of EN 1992-1-1
            7.2(3); a larger one is read as N/mm² directly, and a negative
            one checks without raising the reinforcement. ``0`` is no check.
        steel_ratio (``CHKR``)
            The steel stress limit, read the same way: ``0.8`` is 0.8·fyk.

        Manual: ``bemess_1.pdf`` 3.9.
        """
        self.add(
            "BEMESS",
            bemess.nstr(
                sigs=stress_range,
                sigt=shear_stress_range,
                chkc=concrete_ratio,
                chkr=steel_ratio,
                **extra,
            ),
            group="serviceability",
            caption=caption,
        )

    def shell_crack_check(
        self,
        *,
        width: "Number | CrackWidth | Keyword | None" = None,
        bottom_width: "Number | CrackWidth | Keyword | None" = None,
        minimum_compression_zone: Number | None = None,
        bond: Keyword | None = None,
        duration: Keyword | None = None,
        caption: str | None = "Serviceability checks",
        **extra: Any,
    ) -> None:
        """Set what the crack width check of a shell is measured against: ``CRAC``.

        BEMESS's check on quad elements, and not :meth:`crack_check`, which is
        BEAM's ``CRCK`` on a beam. The two modules spell the record
        differently and take different parameters, so they are two methods.

        width (``WK``)
            The crack width the design must stay under, in millimetres, or a
            mode name: ``"from_zone"`` (``PARA``) reads the limit from
            :meth:`reinforcement_zone`, ``"table"`` (``TAB``) checks bar
            diameters against the code tables, and ``999`` computes the crack
            width without checking. See :func:`~bearskin.settings.crack_width`.
        bottom_width (``WKB``)
            A different limit or mode for the lower face. Default: the same as
            width.
        minimum_compression_zone (``XMIN``)
            The least depth of compression zone the check accepts, in
            millimetres. Slabs only.
        bond (``BOND``)
            Bar surface: ``"RIB"`` ribbed, ``"PROF"`` shaped, ``"PLAI"``
            smooth. Default: ribbed.
        duration (``BET2``)
            How long the load acts: ``"SHOR"`` short term, ``"STAT"`` long
            term. It picks the kt of EN 1992-1-1 7.3.4(2). Default: long term.

        Manual: ``bemess_1.pdf`` 3.6.
        """
        self.add(
            "BEMESS",
            bemess.crac(
                xmin=minimum_compression_zone,
                wk=crack_width(width),
                bond=_bare(bond),
                bet2=_bare(duration),
                wkb=crack_width(bottom_width),
                **extra,
            ),
            group="serviceability",
            caption=caption,
        )
