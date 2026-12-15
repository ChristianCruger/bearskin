"""DECREATOR, MAXIMA, BEAM and AQB: design elements, superposition and design."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Mapping, Sequence

from ..emit import Comment
from ..settings import (
    combination_rule,
    design_combination,
    design_situation,
    element_type,
    extreme_value,
    loading_duration,
    support_face,
)
from ..values import Kw, Raw, Str, render_value
from ._bindings import _bare, _keywords, aqb, beam, decreator, maxima
from .core import ModelCore, _quantity
from .handles import DesignLineRef, SuperpositionRef, _position
from .loads import LoadCase
from .stages import Stage

if TYPE_CHECKING:
    from ..emit import Node
    from ..settings import (
        CombinationRule,
        DesignCombination,
        DesignSituation,
        ElementType,
        ExtremeValue,
        LoadingDuration,
        ResultComponent,
        SupportFace,
    )
    from ..values import Keyword, Number
    from .handles import ActionRef, IntegrationBox, LineRef, LoadCaseRef, MaterialRef, Point


def _by_action(
    numbered: "Mapping[Any, Any]", cases: "Sequence[LoadCase | Stage]"
) -> "list[tuple[Any, Any]]":
    """Group load cases and construction stages under their actions, for ``MAXIMA COMB``.

    ``numbered`` maps an action to load cases given by number, and comes
    first. ``cases`` are :class:`LoadCase` or :class:`Stage` handles, each
    grouped under the action it was declared with (a stage expands to its
    :attr:`~Stage.difference_cases`). An action is written once, keyed by how
    it renders, so ``"G"`` and ``model.action("G")`` are one action.
    """
    groups: dict[str, tuple[Any, list[Any]]] = {}

    def slot(action: Any) -> list[Any]:
        key = render_value(_bare(action))
        return groups.setdefault(key, (action, []))[1]

    for action, members in numbered.items():
        many = isinstance(members, (list, tuple))
        slot(action).extend(members if many else [members])
    for case in cases:
        if isinstance(case, LoadCase):
            if case.action is None:
                raise ValueError(
                    f"load case {case.ref.no} {case.title!r} belongs to no "
                    "action, so no superposition can take it"
                )
            slot(case.action).append(case)
        elif isinstance(case, Stage):
            if case.action is None:
                raise ValueError(
                    f"stage {case.no} {case.title!r} belongs to no "
                    "action, so no superposition can take it"
                )
            diff_cases = case.difference_cases
            if diff_cases:
                slot(case.action).extend(diff_cases)
        else:
            raise TypeError(
                f"cases= takes LoadCase or Stage handles, got {case!r}; give "
                "a load case by number through actions= instead"
            )
    return [
        (action, members[0] if len(members) == 1 else members)
        for action, members in groups.values()
    ]


# --------------------------------------------------------------------------
# BEAM: design combinations
# --------------------------------------------------------------------------


@dataclass
class Combination:
    """A design combination: one COMB record plus its COPY sub-records."""

    no: int | str
    kind: Any = None
    parts: Sequence[tuple[LoadCase | LoadCaseRef | int, float]] = ()
    title: str | None = None
    forces: Any = None
    indent: int = 1

    def nodes(self) -> list[Node]:
        title = None if not self.title else Str(self.title)
        kind = design_combination(self.kind)
        forces = _forces(self.forces)
        # A combination with no number of its own -- every load case MAXIMA
        # enveloped, or the ones BEAM generates -- wants the keyword spelled
        # out: COMB LC ALL, COMB LC AUTO.
        head = (
            beam.comb(self.no, type=kind, titl=title, forc=forces)
            if isinstance(self.no, int)
            else beam.comb(lc=Kw(str(self.no).upper()), type=kind,
                           titl=title, forc=forces)
        )
        out: list[Node] = [head]
        for case, factor in self.parts:
            out.append(
                beam.copy(no=case, fact=_factor(factor), _indent=self.indent)
            )
        return out


def _forces(forces: Any) -> Any:
    """``BEAM COMB FORC``: the forces a generated combination maximises.

    A list is written run together, as the manual spells it: ``["My", "Vz"]``
    is ``FORC MYVZ``. ``"all"`` is ``ALL``. A ``Kw`` passes through, which is
    the way to the stress-point count, ``Kw("MYVZ:2")``.
    """
    if forces is None or hasattr(forces, "render"):
        return forces
    if isinstance(forces, str):
        forces = [forces]
    return Kw("".join(force.upper() for force in forces))


def _factor(factor: Any) -> Any:
    """A COPY factor, written to three decimals where it is a plain number.

    Three decimals is the spelling of every reference deck here, and a factor
    is read next to its neighbours, so a fixed width reads better than 1.35
    over 1.5. Anything that renders itself -- a :class:`~bearskin.values.Var`,
    an expression -- is passed through untouched.
    """
    if hasattr(factor, "render"):
        return factor
    return Raw(f"{factor:.3f}")


def combination_title(parts: Sequence[tuple[Any, float]]) -> str:
    """Readable summary of a combination, e.g. ``1.35G(1)+1.5Q(2+3)``.

    One part may name several load cases, which CADINP writes as a comma
    list and which reads better in a title as ``Q(2+3)``.

    Pass the result to :meth:`Model.combination` as title. It is a helper,
    not a default: a combination gets the title the script asks for.
    """
    bits = []
    for case, factor in parts:
        cases = list(case) if isinstance(case, (list, tuple)) else [case]
        action = getattr(cases[0], "action", "")
        numbers = "+".join(str(int(one)) for one in cases)
        bits.append(f"{factor:g}{action}({numbers})")
    return "+".join(bits)


# --------------------------------------------------------------------------
# MAXIMA: superposition handles
# --------------------------------------------------------------------------


@dataclass
class Superposition:
    """A combination rule, and the envelopes taken from it.

    It renders as the combination number, so it can be passed anywhere the
    number is wanted. :meth:`include` is the one way to say what the
    combination writes out.
    """

    ref: SuperpositionRef
    model: "ModelCore"

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return str(self.ref.no)

    def __int__(self) -> int:
        return self.ref.no

    def include(
        self,
        *,
        extreme: "ExtremeValue | Any" = "both",
        element: "ElementType | Any" = None,
        forces: "Sequence[ResultComponent] | Sequence[str] | Keyword | None" = None,
        **params: Any,
    ) -> "Superposition":
        """Select what this combination writes out: ``SUPP``.

        One record per kind of result. A design envelope of a beam needs its
        forces enveloped, and a shell needs its plate and membrane forces, so
        a model with both includes twice::

            uls.include(element="design_line", forces=["Vz", "My"])
            uls.include(element="quad", forces=["mxx", "myy", "mxy"])

        extreme (``EXTR``)
            Which extreme is kept. Defaults to ``"both"``, because an
            envelope that keeps one side of a result is the unusual case. See
            :func:`~bearskin.settings.extreme_value`.
        element (``ETYP``)
            Which kind of element. See
            :func:`~bearskin.settings.element_type`.
        forces (``TYPE``)
            The result components, as a list. A list is one CADINP value, so
            ``["Vz", "My"]`` writes ``TYPE Vz,My``. Leave it out to take
            every component the element type offers. The names depend on the
            element type, and are not only forces: ``["UZ"]`` on a node is
            its settlement, ``["P"]`` on a bedding its contact pressure. See
            :data:`~bearskin.settings.ResultComponent`, which the editor
            offers; a name it does not list is written as given.

        It returns the handle, so two includes can be chained.

        Manual: ``maxima_1.pdf`` 3.10.
        """
        self.model.add(
            "MAXIMA",
            maxima.supp(
                self.ref,
                extr=extreme_value(extreme),
                etyp=element_type(element),
                type=forces,
                **_keywords(params),
            ),
            group="envelopes",
        )
        return self


# --------------------------------------------------------------------------
# DECREATOR: design positions along a beam
# --------------------------------------------------------------------------


def design_positions(
    supports: Sequence[float],
    depth: float,
    step: float,
    indent: int = 3,
) -> list[Node]:
    """Generate the DSLC design positions for a continuous beam.

    Each support gets a SUPP position. Inside each span, four further
    positions are placed and grouped under the support that starts the span:
    an HFAC position half a design step from each end of the span, and a SHEA
    position one ``depth`` from each support axis.

    ``supports`` are stations in metres, ``depth`` is that offset in metres,
    and ``step`` is the design position spacing (``DSLN HDIV``).

    **CADINP has no default here, and neither does SOFiSTiK.** Every ``DSLC``
    station is an explicit number, and the decks disagree about which one.
    ``VIKTOR_Continuous_Beam_App.dat`` uses the overall height measured from
    the support axis, which a script writes as ``section.height / 1000``.
    SOFiSTiK's own hand-written ``decreator_03_hybrid_tbeam.dat`` uses the
    effective depth measured from the support *face*, ``(#d + #b*0.5)``,
    which is the stricter reading of EN 1992-1-1 6.2.1(8). Pass ``depth``
    outright for that one, as ``examples/wommelsdorf_tbeam.py`` does.

    A section reports its height, never its depth. Working the effective
    depth out of the cover and the bar sizes is the engineer's job, and
    the overall height is only a stand-in for it.
    """
    out: list[Node] = []
    for index, support in enumerate(supports):
        out.append(
            decreator.dslc(ref=Kw("STRT"), s=support, typm=Kw("SUPP"), _indent=indent)
        )
        if index + 1 >= len(supports):
            continue
        for station, kind in _span_positions(support, supports[index + 1], depth, step):
            out.append(
                decreator.dslc(
                    ref=Kw("STRT"), s=station, typm=Kw(kind), _indent=indent * 2
                )
            )
    return out


def design_section(
    station: "Number | None" = None,
    kind: str = "SECT",
    *,
    ref: str = "STRT",
    note: str = "",
    indent: int = 3,
) -> Node:
    """One design section on a design line: ``DSLC``.

    station is measured from ref, which is ``"STRT"``, ``"END"``, ``"MID"`` or
    ``"XI"`` for a fraction of the length. It may be a number or an expression
    on a stored constant, in which case it stays symbolic in the ``.dat``.

    Leave station out for a section at ref itself, which is how a single
    result position at the middle of a design element is written:
    ``design_section(ref="MID")`` gives ``DSLC REF MID TYPM SECT``.

    kind (``TYPM``) is ``"SECT"`` for a plain result position, ``"SUPP"`` for
    a support, ``"CFAC"``, ``"HFAC"`` and ``"IFAC"`` for the face of a
    clamped, hinged or indirect support, and ``"SHEA"`` for a shear section.

    Manual: ``decreator.pdf`` 2.6.
    """
    return decreator.dslc(
        ref=Kw(ref), s=station, typm=Kw(kind), _indent=indent, _comment=note or None
    )


def face_positions(
    supports: Sequence[float],
    widths: "Sequence[Number]",
    depth: "Number",
    *,
    face: "SupportFace | Any" = "clamped",
    midspan: bool = True,
    indent: int = 3,
) -> list[Node]:
    """Design sections at the support faces of a continuous beam: ``DSLC``.

    The support-face pattern, as the hand-written Wommelsdorff decks write
    it. Each support of width b at station x has a face section at
    ``x - b/2`` and ``x + b/2``, and a shear section one ``depth`` beyond
    each face, into the span. The end supports have one face each, on the
    span side. ``midspan`` adds a plain result section halfway between two
    supports.

    ``supports`` are stations in metres along the design line, the first at
    its start and the last at its end. ``widths`` holds one full support
    width per support, in metres. ``depth`` is the effective depth d, the
    distance EN 1992-1-1 6.2.1(8) sets the shear section at.

    A width and the depth may be stored constants, ``model.store(...)``, and
    the stations then stay symbolic in the ``.dat``: ``6.5-(#av/2)``.

    face (``TYPM``)
        How the beam meets its supports, which BEAM designs the face for.
        See :func:`~bearskin.settings.support_face`.

    This is the second pattern beside :func:`design_positions`, which puts
    the sections at the support *axis* as the VIKTOR deck does. Neither is a
    SOFiSTiK default; the script chooses.

    Manual: ``decreator.pdf`` 2.6.
    """
    if len(widths) != len(supports):
        raise ValueError(
            f"one width per support: {len(supports)} supports, "
            f"{len(widths)} widths"
        )
    if len(supports) < 2:
        raise ValueError("a design line needs at least two supports")
    kind = support_face(face)
    last = len(supports) - 1

    def at(station: Any, typm: Any, note: str) -> Node:
        return decreator.dslc(
            ref=Kw("STRT"), s=station, typm=typm, _indent=indent, _comment=note
        )

    def left(x: float, width: Any) -> Any:
        return x - width / 2

    def right(x: float, width: Any) -> Any:
        return width / 2 if x == 0 else x + width / 2

    out: list[Node] = []
    for index, (x, width) in enumerate(zip(supports, widths)):
        name = f"support {index + 1}"
        if index > 0:
            out.append(at(left(x, width) - depth, Kw("SHEA"), f"{name}, face minus d"))
            out.append(at(left(x, width), kind, f"{name}, left face"))
        if index < last:
            out.append(at(right(x, width), kind, f"{name}, right face"))
            out.append(at(right(x, width) + depth, Kw("SHEA"), f"{name}, face plus d"))
            if midspan:
                middle = (x + supports[index + 1]) / 2
                out.append(at(middle, Kw("SECT"), f"midspan {index + 1}"))
    return out


def _span_positions(
    start: float, end: float, depth: float, step: float
) -> list[tuple[float, str]]:
    """Design positions strictly inside one span, in station order."""
    candidates = [
        (start + step / 2, "HFAC"),
        (end - step / 2, "HFAC"),
    ]
    if start + depth < end - depth:
        # A span shorter than two section depths has no room for them.
        candidates += [(start + depth, "SHEA"), (end - depth, "SHEA")]
    out: list[tuple[float, str]] = []
    for station, kind in sorted(candidates, key=lambda pair: pair[0]):
        station = _station(station)
        if start < station < end and station not in [s for s, _ in out]:
            out.append((station, kind))
    return out


def _radians(degrees: float) -> float:
    """An angle for a record that reads radians, given in degrees."""
    return 0 if degrees == 0 else math.radians(degrees)


def _station(value: float) -> float:
    """Round a computed station, so that 1 - 0.8 is 0.2 and not 0.19999999996."""
    return round(value, 6)


@dataclass(frozen=True)
class StraightLine:
    """A design element along a straight line between two points: ``DGEO LINE``.

    The other way to say where a design element runs, beside a structural
    line. It is what a model of solid elements needs, because a solid has no
    structural line along its axis to name. start and end are global
    coordinates, and local_z is the direction of the design element's local
    z axis, as a vector; DECREATOR corrects it to be square to the line.

    Manual: ``decreator.pdf`` 2.4.
    """

    start: Point
    end: Point
    local_z: "tuple[Number, Number, Number] | None" = None

    def node(self, indent: int = 0) -> Node:
        start = _position(self.start, "start")
        end = _position(self.end, "end")
        drx, dry, drz = self.local_z if self.local_z is not None else (None,) * 3
        return decreator.dgeo(
            Kw("LINE"),
            x1=start.x, y1=start.y, z1=start.z,
            x2=end.x, y2=end.y, z2=end.z,
            drx=drx, dry=dry, drz=drz,
            _indent=indent,
        )


class Design(ModelCore):
    """DECREATOR, MAXIMA, BEAM and AQB: design elements, superposition and the design of beams and sections."""

    def design_line(
        self,
        line: "LineRef | Sequence[LineRef] | StraightLine | Any",
        *,
        step: float,
        positions: Sequence[Node] = (),
        section: Any = None,
        kind: str | None = None,
        no: int | None = None,
        indent: int = 3,
        integration: IntegrationBox | None = None,
        caption: str | None = "Defining properties of design positions",
        **params: Any,
    ) -> DesignLineRef:
        """Define a design line, its design positions and what it integrates.

        line (``DGEO SLN``, ``DGEO LINE``)
            The structural line the design element follows, or a list of
            them. A :class:`StraightLine` between two points is the other
            spelling of the same record, for a model with no structural line
            along the axis -- one built of solid elements.
        step (``HDIV``)
            Spacing of the automatic design positions along it, in metres.
        positions (``DSLC``)
            The explicit design sections, built with :func:`design_section`
            one at a time, or with :func:`design_positions` for the whole
            continuous-beam pattern at once::

                positions=design_positions(SUPPORTS, section.height / 1000, STEP)
                positions=[design_section(0.9, "SECT"), design_section(...)]

            Leaving it out is a real answer too: DECREATOR then works from
            step alone, and adds its own sections at the structural points and
            at the ends of the line.
        kind (``TYPE``)
            What the design element is: ``"BEAM"``, ``"COLU"`` for a
            column, ``"SHRW"`` for a shear wall, ``"CORE"``, ``"GENE"``,
            ``"COMP"`` or ``"CONC"``. Left out unless it is given, as
            SOFiSTiK's own decks leave it out.
        section (``NCS``)
            The cross section of the design element. Leave it out where the
            beam elements carry their own, which ``DSEL BEAM`` then hands
            over. It does nothing else; the depth that spaces the shear
            positions is an argument of :func:`design_positions`, where it is
            visible.
        integration (``DSEL``)
            Which finite elements the design element integrates its forces
            over. See :class:`IntegrationBox`. Without it DECREATOR falls back
            to ``DSEL BEAM``: the beam elements along the structural line.

        Manual: ``decreator.pdf`` 2.3, 2.5 and 2.6.
        """
        ref = DesignLineRef(self.ids.take("design_line", no))
        nodes: list[Node] = [
            decreator.dsln(ref, ncs=section, hdiv=step,
                           type=None if kind is None else Kw(kind), **params),
            line.node(indent)
            if isinstance(line, StraightLine)
            else decreator.dgeo(Kw("SLN"), line, _indent=indent),
        ]
        if positions:
            if caption:
                nodes.append(Comment(caption, indent=indent))
            nodes.extend(positions)
        if integration is not None:
            nodes.extend(integration.nodes(indent))
        self.add("DECREATOR", *nodes, group="design_line")
        return ref

    def design_load_cases(self, cases: Any = None) -> None:
        """Select the load cases the design elements are built for."""
        self.add(
            "DECREATOR",
            decreator.lc(Kw("ALL") if cases is None else cases),
            group="design_load_cases",
        )

    # -- MAXIMA ----------------------------------------------------------
    def superposition(
        self,
        no: int,
        *,
        rule: "CombinationRule | Any" = None,
        cases: "Sequence[LoadCase | Stage]" = (),
        actions: "Mapping[ActionRef | Keyword, Any] | None" = None,
        base_case: int | None = None,
        result_type: "CombinationRule | ActionRef | Any" = None,
        title: str | None = None,
        indent: int = 1,
        **extra: Any,
    ) -> "Superposition":
        """Superpose load cases by an EN 1990 rule: ``COMB``.

        ::

            uls = model.superposition(101, rule="fundamental", base_case=2100,
                                      cases=[dead, left, right])
            uls.include(element="design_line", forces=["Vz", "My"])

        rule (``EXTR``)
            Which combination equation applies. See
            :func:`~bearskin.settings.combination_rule`.
        cases
            The load cases or construction :class:`Stage` handles to superpose.
            Each one is written under the action it was declared with, so the
            action is never typed twice (a :class:`Stage` expands to its
            :attr:`~Stage.difference_cases`); the actions come out in the order
            their first case or stage is given.
        actions
            Load cases given by number, under the action they belong to. This
            is for cases with no handle -- for example custom numbered cases --
            and may be given beside ``cases``. An action that appears in both
            is written once, the numbered cases first.
        base_case (``BASE``)
            Where the result load cases are numbered from: each one is
            ``base_case`` plus a two-digit number MAXIMA picks. A multiple of
            100.
        result_type (``TYPE``)
            How a later design uses the result load cases. It defaults to
            the rule, so leave it out unless it differs; an action handle
            assigns the results to that action.
        title (``TITL``)
            What the combination is, for the reports. It is quoted, so a
            comma in it is safe.

        The handle it returns names the combination, so
        :meth:`Superposition.include` never has to be given the number.

        Manual: ``maxima_1.pdf`` 3.5.
        """
        grouped = _by_action(actions or {}, cases)
        ref = SuperpositionRef(self.ids.take("superposition", no))
        nodes: list[Node] = [
            maxima.comb(
                ref,
                extr=combination_rule(rule),
                base=base_case,
                type=combination_rule(result_type),
                titl=None if title is None else Str(title),
                **_keywords(extra),
            )
        ]
        for action, members in grouped:
            nodes.append(maxima.act(_bare(action), _indent=indent))
            nodes.append(maxima.lc(members, _indent=indent * 3))
        self.add("MAXIMA", *nodes, group=("superposition", int(ref)))
        return Superposition(ref, self)

    def nonlinear_envelope(
        self,
        no: int,
        *,
        cases: "Sequence[LoadCase | LoadCaseRef | int]",
        result_type: "CombinationRule | ActionRef | Any",
        base_case: int | None = None,
        title: str | None = None,
        indent: int = 1,
        **extra: Any,
    ) -> "Superposition":
        """Envelope load cases analysed one by one, non-linearly: ``COMB EXTR NONL``.

        A non-linear result is not a sum of parts, so it cannot be
        superposed. What MAXIMA can do is pick, result by result, the
        governing case among them::

            uls = model.nonlinear_envelope(1, cases=uls_cases,
                                           result_type="fundamental",
                                           base_case=11000, title="ULS")
            uls.include(element="quad", forces=["M", "VX", "VY", "N"])
            uls.include(element="bedding", forces=["P", "PTX", "PTY"])

        cases (``LC``)
            The load cases, each analysed in full -- combination included --
            by its own non-linear run. They are listed without ``ACT``,
            because MAXIMA takes them as alternatives, one at a time.
        result_type (``TYPE``)
            How a later design uses the result cases. **Required**, because
            for ``NONL`` the manual says it has no default. The names are
            those of :func:`~bearskin.settings.combination_rule`.
        base_case (``BASE``) and title (``TITL``)
            As for :meth:`superposition`.

        This is a method of its own, and not ``rule="nonlinear"`` on
        :meth:`superposition`: the cases are written differently, one
        parameter becomes required, and the actions mean nothing here.

        Manual: ``maxima_1.pdf`` 2.6 and 3.5.
        """
        if not cases:
            raise ValueError(
                "a nonlinear envelope needs the load cases it picks from"
            )
        ref = SuperpositionRef(self.ids.take("superposition", no))
        nodes: list[Node] = [
            maxima.comb(
                ref,
                extr=Kw("NONL"),
                base=base_case,
                type=combination_rule(result_type),
                titl=None if title is None else Str(title),
                **_keywords(extra),
            ),
            maxima.lc(list(cases), _indent=indent),
        ]
        self.add("MAXIMA", *nodes, group=("superposition", int(ref)))
        return Superposition(ref, self)

    # -- BEAM ------------------------------------------------------------
    def design_positions_report(
        self,
        *stations: "tuple[float, str]",
        position: str = "",
        place: str = "",
        description: str = "",
        elevation: float | None = None,
        indent: int = 3,
        **extra: Any,
    ) -> None:
        """Label the beam and its stations in the report: ``POS`` and ``LPOS``.

        Each station is a ``(x, name)`` pair, in metres along the beam. The
        name reaches the printout, and the system plot too where the station
        sits on a support::

            model.design_positions_report(
                (0.0, "A1"), (6.5, "B1"),
                position="Beam OG 1", place="A/1-D/1",
            )

        position (``POS TITL``), place (``POS PLAC``),
        description (``POS TEXT``), elevation (``POS KOTE``)
            The heading of the printout's first page: the position number of
            the beam, the axis or storey it sits on, a free description, and
            its level in metres.

        The ``POS`` record is written only where one of those four is given,
        or where extra carries something. Stations alone write ``LPOS`` alone.

        This changes the printout only, never the design.

        Manual: ``beam.pdf`` 3.6 and 3.7.
        """
        heading = {
            "titl": Str(position) if position else None,
            "plac": Str(place) if place else None,
            "text": Str(description) if description else None,
            "kote": elevation,
            **extra,
        }
        nodes: list[Node] = []
        if any(value is not None for value in heading.values()):
            nodes.append(beam.pos(**heading))
        nodes += [beam.lpos(x=station, titl=name, _indent=indent)
                  for station, name in stations]
        self.add("BEAM", *nodes, group="positions")

    def deflection(
        self,
        *,
        creep: float | None = None,
        shrinkage: float | None = None,
        loading: LoadingDuration | float | None = None,
        humidity: float | None = None,
        temperature: float | None = None,
        duration: float | None = None,
        age_at_loading: float | None = None,
        age_at_drying: float | None = None,
        **extra: Any,
    ) -> None:
        """Set what the deflection check assumes about time: ``DEFL``.

        The deflection of a reinforced concrete beam depends on how long the
        load sits on it and how the concrete dries, so every parameter here is
        a creep and shrinkage input rather than a design choice::

            model.deflection(loading="long_term", age_at_loading=28,
                             age_at_drying=7, duration=3650, temperature=20)

        creep (``PHI``)
            Final creep coefficient. Leave it out, or give 0.0, and SOFiSTiK
            works it out from the concrete strength, the humidity and the age
            at loading. Default 0.0, meaning calculated.
        shrinkage (``EPCS``)
            Free shrinkage strain, in parts per thousand. Default 0.20.
        loading (``BETA``)
            How long the load acts: ``"long_term"`` or ``"short_term"``, or a
            number between them. See
            :func:`~bearskin.settings.loading_duration`. Default long term.
        humidity (``RH``)
            Relative air humidity in percent. Default 80, an outdoor value;
            an indoor member is drier and creeps more.
        temperature (``TEMP``)
            Temperature in degrees Celsius. Default 20.
        duration (``T``)
            How long the period being checked lasts, in days. Default 3650,
            ten years, which is the usual stand-in for the end of the design
            life.
        age_at_loading (``T0``)
            Age of the concrete when the load is first applied, in days.
            Younger concrete creeps more. Default 28.
        age_at_drying (``TS``)
            Age of the concrete when drying starts, in days: when the formwork
            or the curing came off. Default 7.

        Manual: ``beam.pdf`` 3.14.
        """
        self.add(
            "BEAM",
            beam.defl(
                phi=creep,
                epcs=shrinkage,
                beta=loading_duration(loading),
                rh=humidity,
                temp=temperature,
                t=duration,
                t0=age_at_loading,
                ts=age_at_drying,
                **extra,
            ),
            group="serviceability",
        )

    def crack_check(
        self,
        *,
        width: float | None = None,
        tensile_strength: float | None = None,
        **extra: Any,
    ) -> None:
        """Set what the crack width check is measured against: ``CRCK``.

        width (``WK``)
            The crack width the design must stay under, in millimetres. It
            follows from the exposure class, so it comes out of the code, not
            out of preference. Default 0.3.
        tensile_strength (``FCTE``)
            Mean tensile strength of the concrete, in N/mm². It decides when
            the section is taken to crack, so it sets both the crack width of
            EN 1992-1-1 7.3.3(2) and the minimum reinforcement of 7.3.2(2).
            Default 3.0.

        Manual: ``beam.pdf`` 3.15, and 2.6.3 for what the two feed.
        """
        self.add(
            "BEAM",
            beam.crck(wk=width, fcte=tensile_strength, **extra),
            group="serviceability",
        )

    def design(
        self,
        design_line: DesignLineRef,
        *,
        title: str = "",
        elevation: float | None = None,
        level: str = "",
        **extra: Any,
    ) -> None:
        """Design one design line: ``DSLN``.

        Pass the handle :meth:`design_line` returned. That handle carries the
        object number, so the number is never typed twice::

            beam_line = model.design_line(spans, step=0.25, positions=...)
            ...
            model.design(beam_line)

        The record selects a design line and nothing more: the design sections
        along it, and what is designed at each, were settled by
        :meth:`design_line` in DECREATOR. BEAM needs one, and refuses to design
        a beam without it.

        title (``TITL``), elevation (``Z0``), level (``LEV``)
            How the beam is named in the report: a designation, its elevation
            in metres, and a level mark such as a storey.

        Manual: ``beam.pdf`` 3.5.
        """
        self.add(
            "BEAM",
            beam.dsln(
                no=design_line,
                titl=Str(title) if title else None,
                z0=elevation,
                lev=Str(level) if level else None,
                **extra,
            ),
            group="design",
        )

    def combination(
        self,
        no: "int | Literal['all', 'auto']",
        kind: "DesignCombination | Any" = None,
        parts: Sequence[tuple[LoadCase | LoadCaseRef | int, float]] = (),
        *,
        forces: "Sequence[str] | str | Any" = None,
        title: str | None = None,
        caption: str | None = "Combinations",
    ) -> Combination:
        """Define a design combination: ``COMB`` and its ``COPY`` records.

        Three shapes, by what ``no`` is::

            model.combination(1001, "fundamental", [(dead, 1.35), (left, 1.5)])
            model.combination("all", "fundamental")
            model.combination("auto", forces=["My", "Vz"])

        A number defines the combination here, and parts pairs each load case
        with its factor. ``"all"`` takes every load case MAXIMA enveloped,
        which writes ``COMB LC ALL``. ``"auto"`` lets BEAM generate the
        combinations itself from the factors of the actions, which writes
        ``COMB LC AUTO``; the deck then lists none of them.

        kind (``TYPE``)
            Which limit state the combination is designed for. See
            :func:`~bearskin.settings.design_combination`. Left out, BEAM
            takes ``"fundamental"``.
        forces (``FORC``)
            The forces a generated combination maximises, as a list:
            ``["My", "Vz"]``, which is BEAM's own choice, or ``"all"``. Only
            ``"auto"`` takes it.
        title (``TITL``)
            Written only when it is given. For a title that reads back as the
            equation, pass :func:`combination_title`::

                model.combination(1001, "fundamental", parts,
                                  title=combination_title(parts))

        Manual: ``beam.pdf`` 3.8.
        """
        if forces is not None and no != "auto":
            raise ValueError(
                f"forces= is for a generated combination, no='auto'; got no={no!r}"
            )
        if parts and not isinstance(no, int):
            raise ValueError(
                f"parts= defines a numbered combination; no={no!r} takes none"
            )
        combination = Combination(no, kind, parts, title, forces)
        self.add("BEAM", combination, group="combination", caption=caption)
        return combination

    def reinforcement(
        self,
        *,
        layer: int,
        start: Number,
        end: Number,
        area: Number,
        diameter: Number,
        rebar: MaterialRef,
        caption: str | None = "Distribution of longitudinal reinforcement",
    ) -> None:
        """Distribute longitudinal reinforcement over a length: ``LRF``.

        start (``X1``) and end (``X2``) are stations in metres, area
        (``AS``) is in cm2, and diameter (``D``) is in millimetres; a value
        with its own unit (such as :class:`~bearskin.values.Q`) passes through
        unchanged.
        """
        self.add(
            "BEAM",
            beam.lrf(
                lay=layer,
                x1=_quantity(start, "m"),
                x2=_quantity(end, "m"),
                as_=_quantity(area, "cm2"),
                d=diameter,
                mrf=rebar,
            ),
            group="reinforcement",
            caption=caption,
        )

    # -- AQB -------------------------------------------------------------
    def section_design(
        self,
        design_lines: "DesignLineRef | Sequence[DesignLineRef]",
        *,
        cases: Any,
        situation: "DesignSituation | Any" = "ultimate",
        caption: str | None = None,
    ) -> None:
        """Design the sections of design elements in AQB.

        AQB reads the forces DECREATOR integrated at every design section of
        the given design elements, and designs the reinforcement of each
        section for them. It is the design a model of shell or solid elements
        gets, where :meth:`design`, BEAM's, works on beam elements and their
        combinations.

        design_lines (``BEAM ... TYPE DSLN``)
            The design elements, as :meth:`design_line` returned them.
        cases (``LC``)
            The load cases to design for.
        situation (``DESI``)
            What the sections are designed for: ``"ultimate"`` loads. See
            :func:`~bearskin.settings.design_situation`.

        Manual: ``aqb_1.pdf`` 3.8, 3.10 and 3.16.
        """
        lines = (
            list(design_lines) if isinstance(design_lines, Sequence) else design_lines
        )
        self.add(
            "AQB",
            aqb.beam(lines, type=Kw("DSLN")),
            aqb.lc(_bare(cases)),
            aqb.desi(design_situation(situation)),
            group="section_design",
            caption=caption,
        )
