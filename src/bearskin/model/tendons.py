"""TENDON: prestressing systems, ducts, tendons and how they are stressed."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Sequence, TypeAlias, Union

from ..settings import _choice
from ..values import Kw, Q, Str
from ._bindings import _bare, tendon as _tendon
from .core import (
    _TO_KN,
    _TO_MM,
    _TO_N_PER_MM2,
    ModelCore,
    _millimetres,
    _plain,
    _quantity,
)
from .handles import (
    DuctRef,
    LineRef,
    LoadCaseRef,
    NodeRef,
    Point,
    PrestressingSystemRef,
    Ref,
    TendonAxisRef,
    TendonRef,
)
from .stages import Stage, _groups
from .structure import Axis

if TYPE_CHECKING:
    from ..emit import Node
    from ..values import Number
    from .handles import GroupLike, MaterialRef, StageLike
    from .loads import LoadCase

#: Which end of the reference axis the jack stands at. TENDON calls the start
#: of the axis left and its end right.
JackingSide = Literal["start", "end", "start_then_end", "end_then_start"]

_SIDES = {
    "start": "LE",
    "end": "RI",
    "start_then_end": "LERI",
    "end_then_start": "RILE",
}

#: One step of the stressing sequence.
JackingStep = Literal["stress", "release", "restress", "slip"]

_STEPS = {"stress": "T", "release": "R", "restress": "W", "slip": "S"}

#: What kind of element the tendons of an axis prestress.
PrestressedElements = Literal["beams", "shells", "both"]

_ELEMENTS = {"beams": "BEAM", "shells": "QUAD", "both": "AUTO"}

#: What the stations of a duct count.
DuctStations = Literal["axis", "spans"]

_STATIONS = {"axis": "REFX", "spans": "SPAN"}

#: The anchor at one end of a duct.
DuctAnchor = Literal["jacking", "dead"]

_ANCHORS = {"jacking": "PRES", "dead": "FIX"}

#: A tendon that no stage grouts: ``CS ICS2``.
_GROUTED = {"pretensioned": "INST", "unbonded": "NONE"}

#: A stress limit: two factors, on the tensile strength and on the 0.1 %
#: proof stress, of which the lower stress governs; or one stress in N/mm2.
StressLimit: TypeAlias = Union["tuple[float, float]", float, Q]

#: A wobble above this is not in rad/m: EN 1992-1-1 5.10.5.2 gives 0.005 to
#: 0.01, and the same duct in degrees per metre is about 0.3.
_MAX_WOBBLE = 0.05


def _choose(value: str, table: "dict[str, str]", what: str) -> Kw:
    return Kw(_choice(value, table, what))


def _sequence(steps: "Sequence[JackingStep]") -> Kw:
    """``ANWS`` from the steps: ``("stress", "slip")`` is ``TS``."""
    if isinstance(steps, str):
        raise TypeError(
            f"a sequence of steps, such as ('stress', 'slip'), not {steps!r}"
        )
    letters = [_choice(step, _STEPS, "jacking step") for step in steps]
    if not letters or letters != [at for at in "TRWS" if at in letters]:
        raise ValueError(
            f"the jacking steps are some of {', '.join(_STEPS)}, in that "
            f"order, not {list(steps)!r}"
        )
    return Kw("".join(letters))


def _two_sided(side: str, second: Any) -> None:
    if second is not None and side not in ("start_then_end", "end_then_start"):
        raise ValueError(
            f"second_sequence is for a tendon stressed from both ends, "
            f"and this one is stressed from the {side}"
        )


def _limit(value: Any, name: str) -> "tuple[Any, Any]":
    """One pair of K-values: two factors, or one stress in N/mm2."""
    # K1 to K8 have no unit: 1200[MPa] there would be read as 1200000.
    value = _plain(value, _TO_N_PER_MM2, name)
    if value is None or hasattr(value, "render"):
        return value, None
    if isinstance(value, (tuple, list)):
        if len(value) != 2 or not all(
            isinstance(factor, (int, float)) and 0 < factor < 10
            for factor in value
        ):
            raise ValueError(
                f"{name} as factors is a pair, (on fpk, on fp0.1k), not {value!r}"
            )
        return value[0], value[1]
    if value < 10:
        # TENDON would read it as the factor on fpk and take the other from
        # the code, which is not what one number here says.
        raise ValueError(
            f"{name}={value!r} is too low for a stress in N/mm2; give the "
            f"factors as a pair, (on fpk, on fp0.1k)"
        )
    return value, None


@dataclass(frozen=True)
class StressLimits:
    """Stress a tendon up to the limits of EN 1992-1-1: ``PSIG``.

    TENDON finds the jacking force from the limits below. Leave them out and
    it takes them from the national annex of the design code.

    side (``KIND``)
        The end of the reference axis the jack stands at: ``"start"``,
        ``"end"``, or both, one after the other.
    sequence (``ANWS``), second_sequence
        The jacking steps, some of ``"stress"``, ``"release"``,
        ``"restress"`` and ``"slip"``. A tendon stressed from both ends may
        follow another sequence at the second end.
    jacking (``K1 K2``)
        The stress limit during stressing.
    transfer (``K3 K4``)
        The stress limit along the tendon after the wedges have set.
    jacking_anchor (``K5 K6``), dead_anchor (``K7 K8``)
        The same at the two anchors, if it is another.
    overstress_reserve (``KAPA``)
        The friction safety factor that keeps a reserve against overstress.
        The German annex asks for it. 0.0 turns it off.
    optimise_reserve (``KAPL OPT``)
        Where both ends are stressed, reduce the second jacking force only
        for the part of the tendon it stresses.

    A limit is either a pair of factors, on the tensile strength and on the
    0.1 % proof stress, or one stress in N/mm2::

        StressLimits("start", jacking=(0.8, 0.9), transfer=(0.75, 0.85))
        StressLimits("end", transfer=1220)

    Manual: ``tendon_1.pdf`` 3.8.4.
    """

    side: JackingSide
    sequence: "Sequence[JackingStep]" = ("stress", "slip")
    second_sequence: "Sequence[JackingStep] | None" = None
    jacking: "StressLimit | None" = None
    transfer: "StressLimit | None" = None
    jacking_anchor: "StressLimit | None" = None
    dead_anchor: "StressLimit | None" = None
    overstress_reserve: "Number | None" = None
    optimise_reserve: bool = False

    def nodes(self) -> list[Node]:
        kind = _choose(self.side, _SIDES, "jacking side")
        _two_sided(self.side, self.second_sequence)
        k1, k2 = _limit(self.jacking, "jacking")
        k3, k4 = _limit(self.transfer, "transfer")
        k5, k6 = _limit(self.jacking_anchor, "jacking_anchor")
        k7, k8 = _limit(self.dead_anchor, "dead_anchor")
        out: list[Node] = [
            _tendon.psig(
                kind=kind,
                anws=_sequence(self.sequence),
                kapa=self.overstress_reserve,
                kapl=Kw("OPT") if self.optimise_reserve else None,
                k1=k1, k2=k2, k3=k3, k4=k4, k5=k5, k6=k6, k7=k7, k8=k8,
            )
        ]
        if self.second_sequence is not None:
            out.append(_tendon.psig(kind=kind, anws=_sequence(self.second_sequence)))
        return out


@dataclass(frozen=True)
class ForceFactors:
    """Stress a tendon up to factors on the reference force: ``PFAC``.

    The reference force is the one of the prestressing system. side,
    sequence and second_sequence are as in :class:`StressLimits`.

    transfer (``FAC``)
        The greatest force after the wedges have set. Default: 1.05.
    jacking (``FACA``)
        The greatest force during stressing. Default: 1.18.
    jacking_anchor (``FACE``), dead_anchor (``FACF``)
        The greatest force at the two anchors. Default: transfer.

    Manual: ``tendon_1.pdf`` 3.8.6.
    """

    side: JackingSide
    sequence: "Sequence[JackingStep]" = ("stress", "slip")
    second_sequence: "Sequence[JackingStep] | None" = None
    transfer: "Number | None" = None
    jacking: "Number | None" = None
    jacking_anchor: "Number | None" = None
    dead_anchor: "Number | None" = None

    def nodes(self) -> list[Node]:
        kind = _choose(self.side, _SIDES, "jacking side")
        _two_sided(self.side, self.second_sequence)
        factors: dict[str, Any] = {
            "fac": self.transfer,
            "faca": self.jacking,
            "face": self.jacking_anchor,
            "facf": self.dead_anchor,
        }
        sequences = [self.sequence]
        if self.second_sequence is not None:
            sequences.append(self.second_sequence)
        return [
            _tendon.pfac(kind=kind, anws=_sequence(steps), **factors)
            for steps in sequences
        ]


@dataclass(frozen=True)
class JackSteps:
    """What one jack does, step by step, for :class:`ManualStressing`.

    stress
        What it stresses the tendon to: the force on one tendon in kN, or
        the elongation, as ``Q(80, "mm")``. This step is always made.
    release, restress
        The force on one tendon in kN, or the elongation, as
        ``Q(80, "mm")``.
    slip
        How far the wedges draw in, in mm.

    A step left out is not made.
    """

    stress: Any
    release: Any = None
    restress: Any = None
    slip: "float | Q | None" = None

    def values(self) -> "tuple[Any, Any, Any, Any]":
        if self.stress is None:
            raise ValueError("a jack that stresses nothing: stress is None")
        slip = _plain(self.slip, _TO_MM, "slip")
        return (
            _jack_value(self.stress, "stress"),
            _jack_value(self.release, "release"),
            _jack_value(self.restress, "restress"),
            None if slip is None else -abs(slip),
        )


def _jack_value(value: Any, name: str) -> Any:
    """``PDEF`` tells a length from a force by its sign: lengths are negative."""
    if value is None:
        return None
    if isinstance(value, Q):
        if value.unit.strip() in _TO_KN:
            return _jack_value(_plain(value, _TO_KN, name), name)
        length = _plain(value, {**_TO_MM, **_TO_KN}, name)
        if length == 0:
            # TENDON leaves out a step of 0.
            raise ValueError(f"{name} is an elongation of 0, which is no step")
        return -abs(length)
    if hasattr(value, "render"):
        return value
    if value <= 2:
        # TENDON reads 0 to 2 as a factor on the reference force.
        raise ValueError(
            f"{name}={value!r} is too low for a force in kN; give a length "
            f"as Q(80, 'mm'), and a factor with ForceFactors"
        )
    return value


@dataclass(frozen=True)
class ManualStressing:
    """Stress a tendon to given forces or elongations: ``PDEF``.

    start and end are what the jacks at the two ends of the reference axis
    do. Give one or both; where both are given, the start is stressed first
    unless ``end_first=True``::

        ManualStressing(start=JackSteps(1000, slip=4))
        ManualStressing(start=JackSteps(2000, slip=4), end=JackSteps(1900))

    Manual: ``tendon_1.pdf`` 3.8.7.
    """

    start: "JackSteps | None" = None
    end: "JackSteps | None" = None
    end_first: bool = False

    def nodes(self) -> list[Node]:
        if self.start is None and self.end is None:
            raise ValueError("a tendon is stressed from its start, its end, or both")
        if self.end_first and None in (self.start, self.end):
            raise ValueError("end_first is for a tendon stressed from both ends")
        idle = (None, None, None, None)
        left = self.start.values() if self.start else idle
        right = self.end.values() if self.end else idle
        if self.start is None:
            side = "end"
        elif self.end is None:
            side = "start"
        else:
            side = "end_then_start" if self.end_first else "start_then_end"
        return [
            _tendon.pdef(
                kind=Kw(_SIDES[side]),
                **dict(zip(("str", "rer", "rsr", "slr"), right)),
                **dict(zip(("stl", "rel", "rsl", "sll"), left)),
            )
        ]


#: How a tendon is stressed.
Stressing: TypeAlias = Union[StressLimits, ForceFactors, ManualStressing]


@dataclass(frozen=True)
class DuctPoint:
    """A point a draped duct passes through: ``PTUV``.

    TENDON fits a spline through the points, in plan and in elevation, and
    the duct follows the curvature of the reference axis.

    station (``S``)
        Where along the reference axis, in metres; or in spans, where the
        duct counts in spans. ``1.4`` is then 40 % along the first span.
    y, z (``U``, ``V``)
        The offset from the reference axis in the local axes of the section,
        in metres. A coordinate left out is not fixed at this point: the
        spline finds it. With z down, a positive z is below the axis.
    slope_y, slope_z (``DUS``, ``DVS``)
        The inclination there. ``slope_z=0`` is a high or a low point.
    straight_before, straight_after (``DL``, ``DR``)
        The length of duct kept straight either side, in metres.
    radius_y, radius_z (``RH``, ``RV``)
        The radius of the duct in plan and in elevation, in metres: over a
        support it is what keeps the spline from a tight bend.
    radius_length (``RL``)
        The length of that arc. In metres. TENDON finds one if
        it is left out.
    anchor (``KIND``)
        ``"jacking"`` or ``"dead"`` makes the end there an anchor, with the
        straight length the prestressing system gives it.
    section_point (``CSP``)
        A named point of the section to measure y and z from, instead of the
        reference axis.

    Manual: ``tendon_1.pdf`` 3.7.5.
    """

    station: "Number"
    y: "Number | None" = None
    z: "Number | None" = None
    slope_y: "Number | None" = None
    slope_z: "Number | None" = None
    straight_before: "Number | None" = None
    straight_after: "Number | None" = None
    radius_y: "Number | None" = None
    radius_z: "Number | None" = None
    radius_length: "Number | None" = None
    anchor: "DuctAnchor | None" = None
    section_point: "str | None" = None

    def node(self, kind: Kw) -> Node:
        return _tendon.ptuv(
            type=kind,
            s=self.station,
            csp=Str(self.section_point) if self.section_point else None,
            u=self.y,
            v=self.z,
            dus=self.slope_y,
            dvs=self.slope_z,
            dl=self.straight_before,
            dr=self.straight_after,
            rh=self.radius_y,
            rv=self.radius_z,
            rl=self.radius_length,
            kind=None if self.anchor is None
            else _choose(self.anchor, _ANCHORS, "anchor"),
            _indent=5,
        )


@dataclass(frozen=True)
class DuctCorner:
    """A corner of a polygonal duct: ``PTSV``. An external tendon has these.

    The duct is straight from one corner to the next, also where the
    reference axis is curved, and a deviation block rounds the corner.

    station, y, z and anchor are as in :class:`DuctPoint`.

    radius (``R``)
        The radius of the block, in metres. Default: the least radius of the
        prestressing system.
    block_length (``BLCK``)
        The length of the block, in metres.

    Manual: ``tendon_1.pdf`` 3.7.6.
    """

    station: "Number"
    y: "Number" = 0
    z: "Number" = 0
    radius: "Number | None" = None
    block_length: "Number | None" = None
    anchor: "DuctAnchor | None" = None

    def node(self, kind: Kw) -> Node:
        return _tendon.ptsv(
            type=kind,
            s=self.station,
            u=self.y,
            v=self.z,
            r=self.radius,
            blck=self.block_length,
            kind=None if self.anchor is None
            else _choose(self.anchor, _ANCHORS, "anchor"),
            _indent=5,
        )


@dataclass
class TendonAxis:
    """The line the ducts are laid out along: ``AXES``, and its ``TOPP`` spans.

    :meth:`Model.tendon_axis` makes one.
    """

    ref: TendonAxisRef
    records: list[Node] = field(default_factory=list)
    _spans: "Node | None" = None

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return self.ref.render()

    def __int__(self) -> int:
        return self.ref.no

    def spans(
        self,
        supports: "Sequence[Number] | Sequence[NodeRef]",
        *,
        start_cantilever: bool = False,
        end_cantilever: bool = False,
    ) -> "TendonAxis":
        """Divide the axis into spans at its supports: ``TOPP``.

        A duct can then be given in spans, where 1.4 is 40 % along the first
        span and 2.0 is the support after it, so one shape fits spans of any
        length.

        supports are stations along the axis in metres, or nodes -- not
        structural points, whose numbers ``TOPP`` would read as stations.
        Without a
        cantilever the first and the last of them are the ends of the axis.

        start_cantilever, end_cantilever
            The first, or the last, entry is the free end of a cantilever
            rather than a support. The first span still starts at 1.0, and
            the free end before it is 0.0.

        Manual: ``tendon_1.pdf`` 3.7.2.
        """
        if self._spans is not None:
            raise ValueError("an axis is divided into spans once")
        at = list(supports)
        least = 2 + start_cantilever + end_cantilever
        if len(at) < least:
            raise ValueError(
                f"these spans need at least {least} points, got {len(at)}"
            )
        for support in at:
            if isinstance(support, (Ref, Point)) and not isinstance(support, NodeRef):
                raise TypeError(
                    f"a support is a station along the axis in metres, or a "
                    f"node, not {support!r}"
                )
        nodes = [isinstance(support, NodeRef) for support in at]
        if any(nodes) and not all(nodes):
            raise TypeError("the supports are all nodes or all stations")
        first = 0 if start_cantilever else 1
        numbers = list(range(first, first + len(at)))
        if not end_cantilever:
            # A positive last number is a cantilever's free end.
            numbers[-1] = -numbers[-1]
        self._spans = _tendon.topp(
            noh=self.ref,
            kind=Kw("NODE" if nodes[0] else "REFX"),
            s=at,
            sp=numbers,
        )
        return self

    def nodes(self) -> list[Node]:
        return self.records if self._spans is None else [*self.records, self._spans]


@dataclass
class Duct:
    """A duct along a reference axis: ``TGEO``. :meth:`Model.duct` makes one."""

    ref: DuctRef
    axis: TendonAxis
    stations: str
    records: list[Node] = field(default_factory=list)

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return self.ref.render()

    def __int__(self) -> int:
        return self.ref.no

    def nodes(self) -> list[Node]:
        if self.stations == "spans" and self.axis._spans is None:
            raise ValueError(
                f"duct {self.no} counts in spans, and its axis has none; "
                f"divide it with axis.spans(...)"
            )
        return self.records


class Tendons(ModelCore):
    """TENDON: prestressing."""

    def prestressing_system(
        self,
        material: "MaterialRef",
        *,
        area: "Number",
        reference_force: "Number",
        minimum_radius: "Number",
        friction: "Number",
        wobble: "Number",
        slip: "Number",
        duct_diameter: "Number",
        strands: int | None = None,
        eccentricity: "Number | None" = None,
        jacking_straight: "Number | None" = None,
        dead_straight: "Number | None" = None,
        duct_spacing: "Number | None" = None,
        edge_distance: "Number | None" = None,
        title: str = "",
        no: int | None = None,
        caption: str | None = "Prestressing System",
        **extra: Any,
    ) -> PrestressingSystemRef:
        """Define a prestressing system, from its approval: ``SYSP``.

        All values are for **one tendon**; :meth:`tendon` says how many run
        side by side.

        material (``MAT``)
            The prestressing steel: ``model.steel(grade="Y1860A")``.
        area (``AZ``)
            The steel area of the tendon, all its strands, in mm2.
        reference_force (``ZV``)
            In kN. The forces in the report and the factors of
            :class:`ForceFactors` refer to it; the force after the wedges
            have set is a sensible value.
        minimum_radius (``MINR``)
            The least radius of the duct, in metres.
        friction (``MUE``)
            The friction coefficient between the tendon and the duct.
        wobble (``BETA``)
            The unintentional angular change, the k of EN 1992-1-1 5.10.5.2,
            in **radians per metre**, 0.005 to 0.01. An approval that gives
            0.3 degrees per metre is ``math.radians(0.3)``. A plain number
            above 0.05 raises, because it is most likely in degrees.
        slip (``SP``)
            How far the wedges draw in at the jacking anchor, in mm.
        duct_diameter (``DO``)
            Outer diameter of the duct, in mm.
        strands (``LITZ``)
            How many strands the tendon has.
        eccentricity (``ECC``)
            How far the tendon lies from the centre of the duct where it is
            curved, in mm. Default: 0.
        jacking_straight (``LPRE``), dead_straight (``LFIX``)
            The straight length of duct behind each anchor, in metres.
            Default: 0.5.
        duct_spacing (``CDIS``), edge_distance (``CEDG``)
            The least concrete between two ducts, and between a duct and
            the edge, in mm. TENDON checks them. Default: no check.

        Manual: ``tendon_1.pdf`` 3.6.1.
        """
        if isinstance(wobble, (int, float)) and wobble > _MAX_WOBBLE:
            raise ValueError(
                f"wobble={wobble!r} is too high for radians per metre; "
                f"convert degrees per metre with math.radians()"
            )
        ref = PrestressingSystemRef(
            self.ids.take("prestressing_system", no), name=title
        )
        self.add(
            "TENDON",
            _tendon.sysp(
                nops=ref,
                mat=material,
                zv=_quantity(reference_force, "kN"),
                az=_quantity(area, "mm2"),
                litz=strands,
                minr=minimum_radius,
                beta=_quantity(wobble, "1/m"),
                mue=friction,
                ecc=_millimetres(eccentricity),
                cdis=_millimetres(duct_spacing),
                cedg=_millimetres(edge_distance),
                sp=_millimetres(slip),
                lpre=_quantity(jacking_straight, "m"),
                lfix=_quantity(dead_straight, "m"),
                do=_millimetres(duct_diameter),
                titl=Str(title) if title else None,
                **extra,
            ),
            group="prestressing_system",
            caption=caption,
        )
        return ref

    def tendon_axis(
        self,
        along: "Axis | LineRef | Sequence[LineRef] | Sequence[NodeRef] | Sequence[Point]",
        *,
        elements: PrestressedElements = "beams",
        station: "Number | None" = None,
        title: str = "",
        no: int | None = None,
        caption: str | None = "Reference Axis",
        **extra: Any,
    ) -> TendonAxis:
        """Define the reference axis that ducts are laid out along: ``AXES``.

        along says where the axis runs:

        * structural lines, one or several in a row, as :meth:`line` or
          :meth:`lines` returned them;
        * the first and the last of a row of beam nodes, as :meth:`node`
          returned them;
        * a geometric axis, as :meth:`axis` returned it;
        * the corners of a polygon, as :class:`Point`.

        elements (``KIND``)
            What its tendons prestress: ``"beams"``, ``"shells"`` or
            ``"both"``. Structural lines and nodes serve beams only.
        station (``S``)
            The station of the start, in metres. Default: 0.

        extra goes to every ``AXES`` record.

        Manual: ``tendon_1.pdf`` 3.7.1.
        """
        kind = _choose(elements, _ELEMENTS, "kind of element")
        items: list[Any] = (
            [along] if isinstance(along, (Axis, LineRef)) else list(along)
        )
        rows: list[list[Any]]
        if len(items) == 1 and isinstance(items[0], Axis):
            spelling, rows = "REFX", [items]
        elif items and all(isinstance(item, LineRef) for item in items):
            spelling, rows = "SLN", [[item] for item in items]
        elif len(items) == 2 and all(isinstance(item, NodeRef) for item in items):
            spelling, rows = "AUTO", [items]
        elif len(items) >= 2 and all(isinstance(item, Point) for item in items):
            spelling, rows = "POLY", [[p.x, p.y, p.z] for p in items]
        else:
            raise TypeError(
                f"a tendon axis runs along an Axis, structural lines, two "
                f"beam nodes, or two or more Points, not {along!r}"
            )
        if spelling in ("SLN", "AUTO") and elements != "beams":
            raise ValueError(
                "an axis along structural lines or beam nodes prestresses "
                "beams; for shells, give an Axis or Points"
            )
        ref = TendonAxisRef(self.ids.take("tendon_axis", no), name=title)
        axis = TendonAxis(ref)
        for index, values in enumerate(rows):
            params: dict[str, Any] = {
                f"val{at}": value for at, value in enumerate(values, 1)
            }
            params["kind"] = kind
            if index == 0:
                params["s"] = station
                params["titl"] = Str(title) if title else None
            axis.records.append(_tendon.axes(noh=ref, type=Kw(spelling), **{**params, **extra}))
        self.add("TENDON", axis, group="tendon_axis", caption=caption)
        return axis

    def duct(
        self,
        axis: TendonAxis,
        system: PrestressingSystemRef,
        shape: "Sequence[DuctPoint] | Sequence[DuctCorner] | Axis",
        *,
        stations: DuctStations = "axis",
        elements: "PrestressedElements | None" = None,
        groups: "GroupLike | Sequence[GroupLike] | None" = None,
        title: str = "",
        no: int | None = None,
        caption: str | None = "Duct",
        **extra: Any,
    ) -> Duct:
        """Lay out a duct along a reference axis: ``TGEO``.

        ::

            duct = model.duct(axis, system, [
                DuctPoint(1.0, z=0.40, y=0),
                DuctPoint(1.4, z=1.22, slope_z=0),
                DuctPoint(2.0, z=0.16, y=0, slope_z=0, radius_z=9.5),
                DuctPoint(2.6, z=1.22, slope_z=0),
                DuctPoint(3.0, z=0.40, y=0),
            ], stations="spans")

        shape
            The points a draped duct passes through, as :class:`DuctPoint`;
            or the corners of a polygonal one, as :class:`DuctCorner`; or a
            geometric axis that is the duct (``XREF``).
        stations
            What the stations of the points count: ``"axis"``, metres along
            the reference axis; or ``"spans"``, as
            :meth:`TendonAxis.spans` divides it.
        elements (``ELEM``)
            What the tendons prestress, if not what the axis says.
        groups (``GRP``)
            The only element groups the duct runs through. Default: all.
            A bridge whose piers meet the deck wants the deck alone.

        Manual: ``tendon_1.pdf`` 3.7.3 to 3.7.6.
        """
        kind = _choose(stations, _STATIONS, "kind of station")
        curve = shape if isinstance(shape, Axis) else None
        points: list[Any] = [] if isinstance(shape, Axis) else list(shape)
        if curve is None and {type(point) for point in points} not in (
            {DuctPoint}, {DuctCorner}
        ):
            raise TypeError(
                f"a duct is all DuctPoint, all DuctCorner, or an Axis, "
                f"not {shape!r}"
            )
        ref = DuctRef(self.ids.take("duct", no), name=title)
        records: list[Node] = []
        if groups is not None:
            records.extend(
                _tendon.grp(no=group, cmd=Kw("ON")) for group in _groups(groups)
            )
        records.append(
            _tendon.tgeo(
                nog=ref,
                noh=axis,
                nops=system,
                xref=curve,
                elem=_choose(elements, _ELEMENTS, "kind of element")
                if elements is not None else None,
                titl=Str(title) if title else None,
                **extra,
            )
        )
        records.extend(point.node(kind) for point in points)
        if groups is not None:
            # GRP holds until the next one, so put it back for the next duct.
            records.append(_tendon.grp(no=Kw("ALL"), cmd=Kw("ON")))
        duct = Duct(ref, axis, stations, records)
        self.add("TENDON", duct, group=duct, caption=caption)
        return duct

    def tendon(
        self,
        duct: Duct,
        stressing: Stressing,
        *,
        load_case: "LoadCase | LoadCaseRef | int | None" = None,
        count: int = 1,
        installed: "StageLike" = 1,
        grouted: "StageLike | Literal['pretensioned', 'unbonded'] | None" = None,
        removed: "StageLike | None" = None,
        start: "Number | None" = None,
        end: "Number | None" = None,
        title: str = "",
        no: int | None = None,
        caption: str | None = "Tendon",
        **extra: Any,
    ) -> TendonRef:
        """Put tendons in a duct and stress them: ``TEND``.

        TENDON then finds the force along the tendon, with the losses from
        friction, wobble and wedge slip. It does not take the elastic
        shortening of the concrete into account.

        ::

            prestress = model.load_case(None, "Prestress")
            model.tendon(duct, StressLimits("start"), count=4,
                         load_case=prestress, installed=stressed)

        duct, stressing
            What :meth:`duct` returned, and how the tendon is stressed:
            :class:`StressLimits`, :class:`ForceFactors` or
            :class:`ManualStressing`.
        load_case (``LC``)
            The load case that takes the prestressing forces. Both
            :meth:`analyse` and the construction stages read them from it.
            Left out, TENDON finds the forces and prestresses nothing, and
            CSM stops with error 57. Where there are stages, give a case of
            no action: they give the prestress their own, and a
            superposition would count it twice.
        count (``NTEN``)
            How many tendons it stands for.
        installed (``CS ICS1``)
            The construction stage it is stressed in, as the handle
            :meth:`ConstructionStages.stage` returned, or its number. CSM
            wants a stage of type ``P`` there.
        grouted (``CS ICS2``)
            The stage from which it is bonded. Default: the number after
            installed, so every later stage finds it grouted.
            ``"unbonded"`` never is, as an external tendon;
            ``"pretensioned"`` is from the start.
        removed (``CS ICS3``)
            The stage it is taken out in. Default: never.
        start, end (``FROM``, ``TO``)
            Where along the duct the tendon starts and ends, in the stations
            of the duct. Default: the whole duct.

        Manual: ``tendon_1.pdf`` 3.8.1 and 3.8.8.
        """
        if not isinstance(count, int) or count < 1:
            raise ValueError(f"count is a whole number of tendons, not {count!r}")
        first: Any = installed.no if isinstance(installed, Stage) else installed
        bonded: Any
        if isinstance(grouted, str):
            bonded = _choose(grouted, _GROUTED, "way to grout")
        elif grouted is not None:
            bonded = grouted.no if isinstance(grouted, Stage) else grouted
        elif isinstance(first, int):
            bonded = first + 1
        else:
            raise ValueError(
                f"give grouted too: the stage after {installed!r} has no number"
            )
        part = start is not None or end is not None
        ref = TendonRef(self.ids.take("tendon", no), name=title)
        # TENDON keeps CS and the stressing for every tendon after it, so
        # each tendon writes its own.
        self.add(
            "TENDON",
            _tendon.cs(ics1=_bare(first), ics2=bonded, ics3=_bare(removed)),
            *stressing.nodes(),
            _tendon.tend(
                not_=ref,
                nog=duct,
                nten=count,
                type=Kw(_STATIONS[duct.stations]) if part else None,
                from_=start,
                to=end,
                lc=load_case,
                titl=Str(title) if title else None,
                **extra,
            ),
            group=ref,
            caption=caption,
        )
        return ref
