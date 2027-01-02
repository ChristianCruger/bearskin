"""AQUA: materials and cross-sections."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Mapping, Sequence, TypeAlias, Union

from ..profiles import profile as rolled_shape
from ..settings import limit_state, profile_origin, reinforcement_layout
from ..values import Formula, Kw, Q, Raw, Str, _Arithmetic
from ._bindings import _bare, aqua
from .core import ModelCore, _millimetres, _quantity
from .handles import MaterialRef, SectionRef

if TYPE_CHECKING:
    from ..emit import Node
    from ..settings import LimitState, ProfileOrigin, ReinforcementLayout
    from ..values import Keyword, Number
    from .stages import Stage


# --------------------------------------------------------------------------
# AQUA: materials and sections
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RebarLayer:
    """One layer of longitudinal reinforcement in a rectangular section.

    Every value is optional. A layer may fix the bar diameter and the cover
    and leave the area to the design, or fix the area and leave the diameter.
    Plain numbers are ``cover`` and ``diameter`` in millimetres and ``area``
    in cm2; a value with its own unit (such as :class:`~bearskin.values.Q`)
    passes through unchanged.
    """

    cover: "Number | None" = None  # mm, concrete face to bar centre
    area: "Number | None" = None  # cm2
    diameter: "Number | None" = None  # mm


@dataclass
class Section:
    """A rectangular or flanged (T-beam) reinforced concrete section."""

    ref: SectionRef
    height: float  # mm
    width: "Number"  # mm
    material: MaterialRef
    rebar: MaterialRef | None = None
    top: RebarLayer | None = None
    bottom: RebarLayer | None = None
    flange_width: "Number | None" = None  # mm, upper flange width (BO)
    flange_height: "Number | None" = None  # mm, upper flange thickness (HO)
    layout: Any = None  # RTYP, already encoded
    shear_deformation: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return str(self.ref.no)

    def __int__(self) -> int:
        return self.ref.no

    def nodes(self) -> list[Node]:
        params: dict[str, Any] = {
            "h": self.height,
            "b": self.width,
        }
        if self.flange_height is not None:
            params["ho"] = self.flange_height
        if self.flange_width is not None:
            params["bo"] = self.flange_width
        params["mno"] = self.material
        if self.rebar is not None:
            params["mrf"] = self.rebar
        if self.layout is not None:
            params["rtyp"] = self.layout
        layers = ((self.bottom, ("su", "asu", "dasu")),
                  (self.top, ("so", "aso", "daso")))
        for layer, (cover, area, diameter) in layers:
            if layer is None:
                continue
            if layer.cover is not None:
                params[cover] = _quantity(layer.cover, "mm")
            if layer.area is not None:
                params[area] = _quantity(layer.area, "cm2")
            if layer.diameter is not None:
                params[diameter] = _quantity(layer.diameter, "mm")
        if self.shear_deformation is False:
            params["ay"] = Q(0, "o/o")
            params["az"] = Q(0, "o/o")
        params.update(self.extra)
        return [aqua.srec(no=self.ref, **params)]


#: ``HEA 200``, ``L 100x50x8``, ``HE 300 M``: a shape type and its identifiers.
_PROFILE = re.compile(r"([A-Za-z][A-Za-z_]*)\s*(\d.*)")
#: The separator between two sizes, as in ``100x50``.
_TIMES = re.compile(r"(?<=\d)\s*[xX×]\s*(?=\d)")
#: A size or a word such as ``M``, but not a separator left over, as in ``100x``.
_IDENTIFIER = re.compile(r"\d+(?:\.\d+)?|(?![xX]$)[A-Za-z]+")


def _profile_designation(profile: str) -> dict[str, Any]:
    """``TYPE`` and ``Z1`` to ``Z3`` from a designation.

    Only its form is checked. Which shapes exist is in AQUA's tables, and
    AQUA lists the ones it has when it does not know a size.
    """
    match = _PROFILE.fullmatch(profile.strip())
    if match is not None:
        kind, sizes = match.groups()
        words = _TIMES.sub(" ", sizes).split()
        if len(words) <= 3 and all(_IDENTIFIER.fullmatch(word) for word in words):
            sizes_written = (
                _number_text(word) if word[0].isdigit() else Kw(word) for word in words
            )
            return {"type": Kw(kind), **dict(zip(("z1", "z2", "z3"), sizes_written))}
    raise ValueError(
        f"profile is a shape and up to three sizes, as 'HEA 200', "
        f"'L 100x50x8' or 'CHS 323.9x10', not {profile!r}; write any other "
        f"with model.add('AQUA', aqua.prof(...))"
    )


@dataclass
class ProfileSection:
    """A rolled steel shape from AQUA's tables: ``PROF``, in a ``SECT``.

    The same kind of handle as :class:`Section`.
    """

    ref: SectionRef
    profile: str
    material: MaterialRef
    origin: Any = None  # REF, already encoded
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return str(self.ref.no)

    def __int__(self) -> int:
        return self.ref.no

    @property
    def height(self) -> float:
        """Overall height in millimetres, by :mod:`bearskin.profiles`.

        It raises for a shape that module does not know, whose dimensions are
        in SOFiSTiK's tables alone, and for one that extra turns, mirrors,
        halves or gives other dimensions.
        """
        sizes = [size.text if isinstance(size, Kw) else size
                 for size in _profile_designation(self.profile).values()]
        shape = rolled_shape(*sizes)
        # Layer 2 takes a parameter name in either case, so this does too.
        extra = {key.lower(): value for key, value in self.extra.items()
                 if value is not None}
        kind = extra.get("dtyp", "S")
        changed = (
            any(key.startswith("v") or key in ("sym", "refd", "refs", "refr")
                for key in extra)
            or extra.get("alph", 0) != 0
            or str(getattr(kind, "text", kind)).upper() not in ("S", "T")
        )
        if shape is None or changed:
            raise ValueError(
                f"section {self.ref.no}: bearskin does not know the height of "
                f"{self.profile!r}"
            )
        return shape.height

    def nodes(self) -> list[Node]:
        # A PROF after a SECT is one of its shapes, whatever its number, so a
        # profile without a SECT of its own joins the polygon section above.
        return [aqua.sect(no=self.ref, mno=self.material), aqua.prof(
            no=self.ref, **_profile_designation(self.profile), _indent=1,
            mno=self.material, ref=self.origin, **self.extra,
        )]


GirderOrigin = Literal["centroid", "top", "bottom"]


@dataclass
class PlateGirder:
    """A welded I-girder: ``PLAT`` and ``WELD`` in a ``SECT``.

    The same kind of handle as :class:`Section`. All sizes are millimetres.
    See :meth:`Model.plate_girder`.
    """

    ref: SectionRef
    height: float
    web: float
    top_flange: tuple[float, float]  # width, thickness
    bottom_flange: tuple[float, float]
    material: MaterialRef
    weld: float | None = None  # throat of one fillet; None is full penetration
    origin: GirderOrigin = "centroid"
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        flanges = (self.top_flange, self.bottom_flange)
        if any(len(flange) != 2 for flange in flanges):
            raise ValueError("a flange is (width, thickness), in millimetres")
        sizes = [self.height, self.web, *self.top_flange, *self.bottom_flange]
        if self.weld is not None:
            sizes.append(self.weld)
        if not all(0 < size < math.inf for size in sizes):
            raise ValueError("every size of a plate girder is more than 0 mm; "
                             "weld=None is a full penetration weld")
        clear = self.height - self.top_flange[1] - self.bottom_flange[1]
        if clear <= 0:
            raise ValueError(
                f"the flanges, {self.top_flange[1]} and {self.bottom_flange[1]} mm thick, "
                f"leave no web in a height of {self.height} mm; a flange is (width, thickness)"
            )
        for width, _ in flanges:
            if width < self.web:
                raise ValueError(
                    f"a flange {width} mm wide is narrower than the web of {self.web} mm")
            if 2 * self.leg > width - self.web:
                raise ValueError(
                    f"a weld of {self.weld} mm is {self.leg:.1f} mm wide, and does not fit "
                    f"on a flange {width} mm wide beside the web")
        if 2 * self.leg >= clear:
            raise ValueError(
                f"welds of {self.weld} mm meet on a web {clear} mm high")
        if self.origin not in ("centroid", "top", "bottom"):
            raise ValueError(
                f"origin is 'centroid', 'top' or 'bottom', not {self.origin!r}")

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return str(self.ref.no)

    def __int__(self) -> int:
        return self.ref.no

    @property
    def leg(self) -> float:
        """How far a fillet reaches along the web and the flange, in millimetres."""
        return 0.0 if self.weld is None else self.weld * math.sqrt(2)

    @property
    def centroid(self) -> float:
        """The centroid's distance below the top of the girder, in millimetres."""
        (top, t_top), (bottom, t_bottom) = self.top_flange, self.bottom_flange
        web = self.height - t_top - t_bottom
        plates = [(top * t_top, t_top / 2), (self.web * web, t_top + web / 2),
                  (bottom * t_bottom, self.height - t_bottom / 2)]
        return sum(area * z for area, z in plates) / sum(area for area, _ in plates)

    def nodes(self) -> list[Node]:
        # AQUA joins plates only where their ends meet. So a flange is two
        # plates that end over the web, and a weld spans from its middle to
        # the end of the web. A web drawn to the middle of the flanges would
        # count its last stretch twice.
        zero = {"centroid": self.centroid, "top": 0, "bottom": self.height}[self.origin]
        (top, t_top), (bottom, t_bottom) = self.top_flange, self.bottom_flange

        def z(depth: float) -> float:
            return round(depth - zero, 3)

        upper, lower = z(t_top / 2), z(self.height - t_bottom / 2)
        web_top, web_end = z(t_top), z(self.height - t_bottom)
        throat = self.web if self.weld is None else 2 * self.weld
        # Where the clear web begins. Left to itself AQUA gives up the c/t
        # check of a web much thicker than its welds, with a warning alone.
        toe = 0 if self.weld is None else round(self.leg, 2)

        def plate(no: str, ya: float, za: float, ye: float, ze: float, t: float,
                  **more: Any) -> Node:
            return aqua.plat(no=Kw(no), yb=ya, zb=za, ye=ye, ze=ze, t=t, **more, _indent=1)

        def seam(no: str, za: float, ze: float) -> Node:
            return aqua.weld(no=Kw(no), yb=0, zb=za, ye=0, ze=ze, t=throat, _indent=1)

        return [
            aqua.sect(no=self.ref, mno=self.material, **self.extra),
            plate("T1", -top / 2, upper, 0, upper, t_top),
            plate("T2", 0, upper, top / 2, upper, t_top),
            plate("W", 0, web_top, 0, web_end, self.web, fixb=toe, fixe=toe),
            plate("B1", -bottom / 2, lower, 0, lower, t_bottom),
            plate("B2", 0, lower, bottom / 2, lower, t_bottom),
            seam("V1", upper, web_top),
            seam("V2", web_end, lower),
        ]


@dataclass(frozen=True)
class Lade:
    """The elasto-plastic law of Lade, for concrete and rock in solids: ``NMAT LADE``.

    A yield surface with a non-associated flow rule, for ASE's solid
    elements. Pass it to :meth:`Model.material_law`.

    eta1 (``P1``) and exponent (``P2``)
        The parameter η1 and the exponent m of the yield surface. m sets
        how strongly the surface curves towards the hydrostatic axis, and
        1.0 to 2.0 suits most concretes. η1 is then whatever makes the
        uniaxial compressive strength lie on the surface: the manual gives
        the equation and a table, from 24669 for C20/25 with m = 1 to
        1778218 for C50/60 with m = 1.5, both for the design strength.
        **Change the tensile strength and η1 changes with it.**
    tensile_strength (``P3``)
        The uniaxial tensile strength, in N/mm2.
    eta2 (``P4``)
        The parameter η2 of the flow rule. Default: η1 / 10.
    cap (``P5``)
        A compressive strength, in N/mm2, that limits the volumetric
        compression with a spherical cap. Default: no cap.
    failure_strain (``P6``)
        The strain, in per mille, over which the tensile strength falls
        linearly to zero once it is exceeded. Default: none, and the
        tensile strength stays at its peak, a tension cut-off. Given here,
        ASE refuses a ``CTRL CONC`` softening length as well.

    **Stresses are in N/mm2**, as everywhere else in layer 3, and are
    written in the kN/m2 AQUA reads a law in: ``tensile_strength=2.028``
    writes ``P3 2028``. A :class:`~bearskin.values.Q` in another stress
    unit is converted from it.

    Manual: ``aqua_1.pdf`` 3.11.12, ``ase_1.pdf`` 3.3.11.
    """

    eta1: Number
    exponent: Number
    tensile_strength: Number
    eta2: Number | None = None
    cap: Number | None = None
    failure_strain: Number | None = None

    keyword: ClassVar[str] = "LADE"

    def parameters(self) -> dict[str, Any]:
        return _numbered(self.eta1, self.exponent,
                         _kn_per_m2(self.tensile_strength, "tensile_strength"),
                         self.eta2, _kn_per_m2(self.cap, "cap"),
                         self.failure_strain)


@dataclass(frozen=True)
class Mohr:
    """The elasto-plastic law of Mohr-Coulomb, for soil and rock: ``NMAT MOHR``.

    A prismatic yield surface with a non-associated flow rule and a
    tension cut-off, for ASE's and TALPA's continuum elements and for the
    bedding a :meth:`Model.bedding` gives the same material. Pass it to
    :meth:`Model.material_law`.

    friction_angle (``P1``)
        The angle of internal friction φ, in degrees.
    cohesion (``P2``)
        The cohesion c, in N/mm2.
    tensile_strength (``P3``)
        The tension cut-off, in N/mm2. Default: 0.
    dilatancy_angle (``P4``)
        The dilatancy angle ψ of the flow rule, in degrees. Default: 0,
        plastic flow at constant volume. ψ = φ makes the flow rule
        associated.

    In uniaxial compression the material yields at ``2 c cos φ / (1 - sin
    φ)``; ``tests/test_mohr_cube.py`` finds that limit with
    :meth:`Model.limit_load_iteration`. The law also takes a softening to
    residual values (``P6`` to ``P8``) and a viscoplastic creep law
    (``P10`` to ``P12``); no model here has used them, and they go through
    ``**extra`` on :meth:`Model.material_law`, unconverted, in kN/m2.

    **Stresses are in N/mm2**, as for :class:`Lade`, and are written in
    kN/m2. A soil is often given in kPa; write ``cohesion=Q(10, "kPa")``.

    Manual: ``aqua_1.pdf`` 3.11.6.
    """

    friction_angle: Number
    cohesion: Number
    tensile_strength: Number | None = None
    dilatancy_angle: Number | None = None

    keyword: ClassVar[str] = "MOHR"

    def parameters(self) -> dict[str, Any]:
        return _numbered(self.friction_angle, _kn_per_m2(self.cohesion, "cohesion"),
                         _kn_per_m2(self.tensile_strength, "tensile_strength"),
                         self.dilatancy_angle)


#: A non-linear law :meth:`Model.material_law` takes.
MaterialLaw = Union[Lade, Mohr]

#: How a hand-built stress-strain curve passes through a vertex: with a kink
#: (``POL``) or smoothly (``SPL``). ``aqua_1.pdf`` 3.18.
CurveKind = Literal["polygon", "spline"]

_CURVE_KINDS = {"polygon": "POL", "spline": "SPL"}

#: One vertex of :meth:`Materials.stress_strain`: strain in per mille, stress
#: in N/mm2, and optionally how the curve passes through it.
CurvePoint = Union[
    "tuple[Number, Number]", "tuple[Number, Number, CurveKind | Kw]"
]


def _curve(points: Sequence[Any]) -> list[tuple[Any, Any, Any]]:
    """The vertices of an SSLA curve, checked as ``aqua_1.pdf`` 3.18 asks.

    The zero point must be a vertex of its own, and the strains must run in
    one direction. Both are checked only where every strain is a plain
    number; an expression is passed through as written.
    """
    vertices: list[tuple[Any, Any, Any]] = []
    for point in points:
        if len(point) not in (2, 3):
            raise ValueError(
                f"a curve vertex is (strain, stress) or (strain, stress, kind), "
                f"not {point!r}"
            )
        strain, stress, *rest = point
        kind = rest[0] if rest else None
        if isinstance(kind, str):
            if kind not in _CURVE_KINDS:
                raise ValueError(
                    f"a curve vertex is 'polygon' or 'spline', not {kind!r}"
                )
            kind = Kw(_CURVE_KINDS[kind])
        vertices.append((strain, stress, kind))
    if not vertices:
        return vertices
    numbers = [
        (strain, stress) for strain, stress, _ in vertices
        if isinstance(strain, (int, float)) and isinstance(stress, (int, float))
    ]
    if len(numbers) == len(vertices):
        if (0, 0) not in numbers:
            raise ValueError(
                "a stress-strain curve needs the zero point (0, 0) as a vertex "
                "of its own"
            )
        steps = [b[0] - a[0] for a, b in zip(numbers, numbers[1:])]
        if not (all(step > 0 for step in steps) or all(step < 0 for step in steps)):
            raise ValueError(
                "the strains of a stress-strain curve run in one direction, "
                f"rising or falling: {[strain for strain, _ in numbers]}"
            )
    return vertices


def _numbered(*values: Any) -> dict[str, Any]:
    """``P1``, ``P2``, ... for each value given, the gaps left out."""
    return {f"p{index}": value
            for index, value in enumerate(values, start=1)
            if value is not None}


#: Stress units a :class:`~bearskin.values.Q` may carry into a material law,
#: by lower-case name, as CADINP reads a unit without regard to case, and the
#: factor that turns each into kN/m2.
_STRESS_TO_KN_PER_M2 = {
    "pa": "0.001", "n/m2": "0.001", "mbar": "0.1",
    "kpa": "1", "kn/m2": "1", "bar": "100",
    "mpa": "1000", "n/mm2": "1000", "mn/m2": "1000", "kn/cm2": "10000",
}


def _scaled(value: float, factor: str) -> float:
    """value times factor, worked out in decimal.

    ``2.028 * 1000`` is ``2028.0000000000002`` in binary. The product is
    formed from the shortest decimal text of value instead, so it is exact,
    and a whole result is written as an integer.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"a stress is a number, not {value!r}")
    if not math.isfinite(value):
        raise ValueError(f"a stress is finite, not {value!r}")
    product = Decimal(repr(value)) * Decimal(factor)
    if product == product.to_integral_value():
        return int(product)
    return float(product)


def _kn_per_m2(value: Any, name: str) -> Any:
    """A stress given in N/mm2, as the kN/m2 a material law's ``P`` takes.

    The parameters of ``NMAT`` carry no unit, so SOFiSTiK cannot convert a
    unit suffix there, and AQUA reads a law's stresses in kN/m2
    (``aqua_1.pdf`` 3.11). The stresses of :meth:`Model.concrete`,
    :meth:`Model.steel` and :meth:`Model.material` are in N/mm2, so a law
    takes N/mm2 too, and this converts. (:meth:`Model.bedding` is in kN/m2,
    as the reaction its limits act on.) A ``Q`` in another stress
    unit is converted from that unit; an expression is multiplied by 1000
    in the deck. A :class:`~bearskin.values.Raw` is the escape hatch and is
    written as it is, in kN/m2.
    """
    if value is None or isinstance(value, Raw):
        return value
    if isinstance(value, bool):
        raise TypeError(f"{name} is a stress in N/mm2, not {value!r}")
    if isinstance(value, (int, float)):
        return _scaled(value, "1000")
    if isinstance(value, Q):
        factor = _STRESS_TO_KN_PER_M2.get(value.unit.lower())
        if factor is None:
            raise ValueError(
                f"{name} is a stress; {value.unit!r} is not one of "
                f"{', '.join(_STRESS_TO_KN_PER_M2)}"
            )
        return _scaled(value.value, factor)
    if isinstance(value, _Arithmetic):
        return value * 1000
    raise TypeError(
        f"{name} is a stress in N/mm2: give a number, a Q or an expression, "
        f"not {type(value).__name__}"
    )


#: ``C30/37``, ``LC 25/28``, ``C30``: a concrete strength class.
_CONCRETE_CLASS = re.compile(
    r"(LC|C)\s*(\d+(?:\.\d+)?)(?:\s*/\s*(\d+(?:\.\d+)?))?", re.IGNORECASE
)

#: A cylinder strength alone, as text.
_STRENGTH = re.compile(r"\d+(?:\.\d+)?")

#: The cube strength of each cylinder strength of EN 1992-1-1 table 3.1, which
#: ``aqua_1.pdf`` 3.14.1 repeats for ``FCN``.
_CUBE_STRENGTH = {
    12: 15, 16: 20, 20: 25, 25: 30, 30: 37, 35: 45, 40: 50, 45: 55,
    50: 60, 55: 67, 60: 75, 70: 85, 80: 95, 90: 105, 100: 115,
}

#: ``B500B``, ``S 355``, ``S355N``, ``Y1860``: a steel kind and its class.
_STEEL_CLASS = re.compile(r"(YC|AW|S|B|Y)\s*(\d\S*)", re.IGNORECASE)


def _number_text(text: str) -> float | int:
    number = float(text)
    return int(number) if number.is_integer() else number


def _kind(kind: str | None, default: str) -> str:
    """kind in upper case, as the keys here are; ``None`` is the default."""
    if kind is None:
        return default
    if not kind.strip():
        raise ValueError("kind is a material type, as 'C' or 'B', not empty")
    return kind.strip().upper()


def _concrete_grade(
    grade: "Keyword | float", kind: str | None
) -> "tuple[Keyword | float, str]":
    """``FCN`` and ``TYPE`` from what :meth:`Materials.concrete` was given.

    A strength class names both, ``"C30/37"`` and ``"LC25/28"``, and a
    normal concrete's cube strength is checked against EN 1992-1-1 table
    3.1, because a class that is not in the table is a typing error. A
    number and a string holding one are the cylinder strength; any other
    string raises, because ``FCN`` is a number and CADINP would evaluate
    ``30/37`` as 0.81. A ``Kw``/``Str`` is the escape hatch and passes.
    """
    if not isinstance(grade, str):
        return grade, _kind(kind, "C")
    text = grade.strip()
    match = _CONCRETE_CLASS.fullmatch(text)
    if match is not None:
        family = match.group(1).upper()
        cylinder, cube = match.group(2), match.group(3)
        if kind is not None and _kind(kind, family) != family:
            raise ValueError(
                f"grade {grade!r} is {family} concrete, but kind is {kind!r}"
            )
        fcn = _number_text(cylinder)
        if family == "C" and cube is not None:
            expected = _CUBE_STRENGTH.get(int(fcn)) if fcn == int(fcn) else None
            if expected is None or _number_text(cube) != expected:
                known = ", ".join(f"C{a}/{b}" for a, b in _CUBE_STRENGTH.items())
                raise ValueError(
                    f"{grade!r} is not a strength class of EN 1992-1-1 "
                    f"table 3.1: {known}"
                )
        return fcn, family
    if _STRENGTH.fullmatch(text):
        return _number_text(text), _kind(kind, "C")
    raise ValueError(
        f"grade is the cylinder strength, as 30, or a strength class, "
        f"as 'C30/37', not {grade!r}"
    )


def _steel_grade(
    grade: "Keyword | float", kind: str | None
) -> "tuple[Keyword | float, str]":
    """``CLAS`` and ``TYPE`` from what :meth:`Materials.steel` was given.

    A designation that starts with the kind names both: ``"B500B"`` is
    ``TYPE B CLAS 500B``, ``"S355"`` is ``TYPE S CLAS 355``, in either
    case. A class alone, ``"500B"`` or ``355``, takes its kind from kind.
    A class is one keyword, so a string that is empty or holds a space
    raises. A ``Kw``/``Str`` is the escape hatch and passes.
    """
    if not isinstance(grade, str):
        return grade, _kind(kind, "B")
    text = grade.strip()
    match = _STEEL_CLASS.fullmatch(text)
    if match is not None:
        family, clas = match.group(1).upper(), match.group(2)
        if kind is not None and _kind(kind, family) != family:
            raise ValueError(
                f"grade {grade!r} is of kind {family}, but kind is {kind!r}"
            )
        return clas, family
    if not text or any(char.isspace() for char in text):
        raise ValueError(
            f"grade is a steel class, as 'B500B', 'S355' or '500B', "
            f"not {grade!r}"
        )
    return text, _kind(kind, "B")


@dataclass(frozen=True)
class SectionVariable(_Arithmetic):
    """A named dimension of a cross section that may vary along an axis.

    It is written as ``TVAR`` in every section that uses it, and wherever a
    coordinate uses it, as a formula that AQUA evaluates again at each
    station: ``SPT UM 0 '=#HEIGHT'``. ``value`` is what the variable is in
    the section as declared, the master section; an axis that does not
    :meth:`~Axis.vary` it keeps that value all along.

    Arithmetic on it gives a :class:`~bearskin.values.Formula`, so a
    coordinate can be any expression of variables and numbers::

        height = SectionVariable("HEIGHT", Q(4.0, "m"))
        width = SectionVariable("WIDTHU", Q(3.6, "m"))
        incline = SectionVariable("INC", 0.0)
        SectionPoint("OR", width, width * incline)

    This is the one proper use of a variable that stays symbolic: AQUA, not
    Python, changes its value from one station to the next. Everywhere
    else a plain Python number is better.

    **The unit is the variable's own.** ``Q(4.0, "m")`` is four metres in a
    coordinate that AQUA reads in millimetres. A bare number takes the unit
    of the coordinate it lands in, which for every section coordinate is
    millimetres.

    name is a CADINP name, at most 16 characters. comment (``CMNT``) is
    printed beside it, at most 32.

    It is not declared with the model, because ``TVAR`` belongs to a
    section, not to the deck: a :class:`PolygonSection` writes one for each
    variable its points and vertices use, after its ``SECT``. A variable two
    sections use is declared in both.

    Manual: ``aqua_1.pdf`` 3.36.1 and 3.56.
    """

    name: str
    value: "Number"
    comment: str = ""

    def __post_init__(self) -> None:
        if not self.name or len(self.name) > 16:
            raise ValueError(
                f"a section variable name has 1 to 16 characters, not {self.name!r}"
            )

    @property
    def leaves(self) -> "tuple[SectionVariable, ...]":
        return (self,)

    def term(self) -> str:
        return f"#{self.name}"

    def render(self) -> str:
        return Formula(self.term(), self.leaves).render()

    def node(self, indent: int = 0) -> Node:
        return aqua.tvar(
            Kw(self.name),
            self.value,
            cmnt=Str(self.comment) if self.comment else None,
            _indent=indent,
        )


@dataclass(frozen=True)
class _Direction:
    """A second point of a reference, with the prefix that says what it does."""

    prefix: str
    point: "SectionPoint | Vertex"

    def render(self) -> str:
        return f"{self.prefix}{_point_name(self.point)}"


def towards(point: "SectionPoint | Vertex") -> _Direction:
    """Measure polar, along the line towards point: ``~PT``.

    y is then the distance from the reference along that line, and z the
    distance across it, positive to the left. Both stay what they are as
    the section changes; :func:`along` and :func:`scaled` scale them.

    The manual's table (``aqua_1.pdf`` 3.36.1, case 2) does not list the
    ``~``. What it does was measured: in ``aqua33_bridge.dat``, ``REFE OR
    ~OM`` puts the end of a bar line 100 mm from ``OR`` towards ``OM``, at
    (3500, 120), where ``REFE OR OM`` -- :func:`z_from` -- puts it at
    (3700, -120).
    """
    return _Direction("~", point)


def along(point: "SectionPoint | Vertex") -> _Direction:
    """Measure polar towards point, scaled along that line: ``+PT``.

    The distance along the line keeps its ratio to the distance between the
    reference and point, as the section changes; the distance across it
    stays what it is. Manual: ``aqua_1.pdf`` 3.36.1, case 2.
    """
    return _Direction("+", point)


def scaled(point: "SectionPoint | Vertex") -> _Direction:
    """Measure polar towards point, scaled in both directions: ``*PT``.

    Manual: ``aqua_1.pdf`` 3.36.1, case 2.
    """
    return _Direction("*", point)


def mirrored(point: "SectionPoint | Vertex") -> _Direction:
    """The manual's negative reference: ``-PT``.

    The manual (``aqua_1.pdf`` 3.36.1, case 1) gives it as mirroring: the
    coordinates are used with the opposite sign. It is **not** the mirror
    image of :func:`along`. In ``aqua33_bridge.dat`` the left zone written
    with ``-OL`` and the same zone written as ``along(OL)`` with mirrored
    coordinates give the same master section and 137 different printed rows
    once the section is interpolated.
    """
    return _Direction("-", point)


def z_from(point: "SectionPoint | Vertex") -> _Direction:
    """Measure z from a second point, and y from the reference: ``REFD PT``.

    This is the manual's Cartesian reference to two points (``aqua_1.pdf``
    3.36.1, case 1, ``REF PTY PTZ``). A second point with no prefix is
    **not** polar; :func:`towards` is.
    """
    return _Direction("", point)


#: What a section coordinate may be: a number, in millimetres unless it
#: carries a unit, or a section variable or a formula of one.
Coordinate: TypeAlias = "Number | SectionVariable"

#: Where a section coordinate is measured from: a point or a vertex of the
#: same section, or a CADINP reference written as it is (``Kw(...)``).
SectionReference: TypeAlias = "SectionPoint | Vertex | Kw"

#: The second half of a reference: a point with the prefix that says how it
#: is used -- :func:`towards`, :func:`along`, :func:`scaled`,
#: :func:`mirrored` or :func:`z_from` -- or the angle of a polar reference,
#: in radians, as a section variable or a formula of one.
SectionDirection: TypeAlias = "_Direction | SectionVariable | Formula | Kw"


def _point_name(point: Any) -> str:
    name = getattr(point, "name", None)
    if name is None:
        raise ValueError(
            f"{point!r} has no name, so nothing can be measured from it; "
            "give it name="
        )
    return str(name)


def _reference_value(value: Any) -> Any:
    """``REFP``: a point by its name, bare, or a value as it is."""
    if value is None or hasattr(value, "render"):
        return value
    return Kw(_point_name(value))


def _direction_value(value: Any) -> Any:
    """``REFD``: a prefixed point or an angle. A bare point is refused."""
    if isinstance(value, (SectionPoint, Vertex)):
        raise TypeError(
            f"say how {_point_name(value)!r} is used: towards(), along(), "
            "scaled(), mirrored() or z_from()"
        )
    return value


@dataclass(frozen=True)
class SectionPosition:
    """One end of a section record that runs between two points.

    A bar line, a shear cut segment and a non-effective zone each have a
    start and an end, and each end may be measured from a point of its own.
    This carries one end: y and z in millimetres, and the reference and
    direction they are measured from, as :class:`Vertex` takes them::

        SectionPosition(100, -120, or_, towards(om))

    y and z may be left out where the reference alone places the end.
    """

    y: "Coordinate | None" = None
    z: "Coordinate | None" = None
    reference: "SectionReference | None" = None
    direction: "SectionDirection | None" = None

    def params(self, y: str, z: str, reference: str, direction: str) -> dict[str, Any]:
        """The record's parameters for this end, under the names it uses."""
        out = {
            y: _millimetres(self.y),
            z: _millimetres(self.z),
            reference: _reference_value(self.reference),
            direction: _direction_value(self.direction),
        }
        return {name: value for name, value in out.items() if value is not None}


def _short_name(name: Any, what: str) -> None:
    if name is not None and len(str(name)) > 4:
        raise ValueError(
            f"a {what} is named by at most 4 characters, not {name!r}"
        )
    if name is not None and (not str(name) or any(c.isspace() for c in str(name))):
        raise ValueError(f"a {what} needs a name without spaces, not {name!r}")


@dataclass(frozen=True)
class SectionPoint:
    """A named construction point of a cross section: ``SPT ... MNO 0``.

    It is part of no polygon. It exists to be measured from: a vertex, or
    another point, gives its coordinates relative to it, so moving the point
    moves everything placed from it. With a :class:`SectionVariable` in a
    coordinate, that is how one section is made to change along an axis::

        top = SectionPoint("OM", 0, 0)
        bottom = SectionPoint("UM", 0, height)
        Vertex(900, 0, name=11, reference=bottom, direction=along(top))

    y and z are millimetres, as a :class:`Vertex`'s are, or a variable or a
    formula. reference (``REFP``) and direction (``REFD``) place it relative
    to another point; see :class:`Vertex`.

    It is always written with ``MNO 0``. A section point with a material is
    a stress point, which prints stresses and is a different thing; the
    manual asks for ``MNO 0`` on a point that only serves as a reference.

    Manual: ``aqua_1.pdf`` 3.36.1 and 3.47.
    """

    name: str
    y: "Coordinate" = 0
    z: "Coordinate" = 0
    reference: "SectionReference | None" = None
    direction: "SectionDirection | None" = None

    def __post_init__(self) -> None:
        _short_name(self.name, "section point")

    def node(self, indent: int = 0) -> Node:
        return aqua.spt(
            Kw(self.name),
            _millimetres(self.y),
            _millimetres(self.z),
            mno=0,
            refp=_reference_value(self.reference),
            refd=_direction_value(self.direction),
            _indent=indent,
        )


@dataclass(frozen=True)
class StressPoint:
    """A named point of a section that prints its stresses: ``SPT``.

    A :class:`SectionPoint` is only measured from; this one is a result. The
    reports of the construction stages print a column for each.

    y and z are millimetres. It prints the stress in the material of the part
    of the section it is given to, which matters at a joint: the top of a
    girder and the bottom of the slab cast on it are one position, two
    points and two stresses.

    Manual: ``aqua_1.pdf`` 3.47.
    """

    name: str
    y: "Coordinate" = 0
    z: "Coordinate" = 0

    def __post_init__(self) -> None:
        _short_name(self.name, "stress point")

    def node(self, indent: int = 0, material: "MaterialRef | None" = None) -> Node:
        return aqua.spt(
            Kw(self.name), _millimetres(self.y), _millimetres(self.z),
            mno=material, _indent=indent,
        )


@dataclass(frozen=True)
class Vertex:
    """One corner of a polygonal cross section, in millimetres.

    The polygon is defined by the *order* of its vertices, not by their
    numbers, and AQUA closes it for you. Either direction round works.

    radius rounds the corner. With kind ``"TP"`` the vertex is read as the
    intersection of the two tangents and the fillet is inscribed in it; a
    negative radius chamfers instead of rounding. second_radius makes the
    fillet elliptical.

    y and z may be a :class:`SectionVariable` or a formula of one, so the
    vertex moves as the section changes along an axis.

    reference (``REFP``) measures y and z from a :class:`SectionPoint` or
    another vertex instead of from the origin. direction (``REFD``) says how
    a second point is used: :func:`towards` measures polar, y along the line
    to it and z across, positive to the left; :func:`along` and
    :func:`scaled` do the same and keep proportions as the section changes;
    :func:`z_from` measures z from it instead. An angle in radians, as a
    variable, is a polar direction too. A vertex that others are measured
    from needs a name.

    air_contact (``EXP``) is how much of the edge from this vertex to the
    next dries to the air, 0 to 1, which sets the creep and shrinkage. The
    manual says an edge takes the mean of its two ends; measured on
    ``csm3_composite_beam.dat``, it takes the value at its start alone.
    AQUA's own value is 1 on an outer edge and 0 in a hole; a joint that
    concrete is cast on wants less.

    Manual: ``aqua_1.pdf`` 3.36.1 and 3.40.
    """

    y: "Coordinate"
    z: "Coordinate"
    radius: "Number | None" = None
    second_radius: "Number | None" = None
    kind: str | None = None
    name: str | int | None = None
    reference: "SectionReference | None" = None
    direction: "SectionDirection | None" = None
    air_contact: float | None = None

    def __post_init__(self) -> None:
        _short_name(self.name, "vertex")
        if self.air_contact is not None and not 0 <= self.air_contact <= 1:
            raise ValueError(f"air_contact is 0 to 1, not {self.air_contact!r}")

    def node(self, indent: int = 0, air_contact: float | None = None) -> Node:
        return aqua.vert(
            no=self.name,
            y=_millimetres(self.y),
            z=_millimetres(self.z),
            r=_millimetres(self.radius),
            r2=_millimetres(self.second_radius),
            type=None if self.kind is None else Kw(self.kind),
            exp=air_contact if self.air_contact is None else self.air_contact,
            refp=_reference_value(self.reference),
            refd=_direction_value(self.direction),
            _indent=indent,
        )


def _fields(item: Any) -> "list[Any]":
    """The field values of item, and of any SectionPosition among them."""
    out: list[Any] = []
    for value in vars(item).values():
        out.extend(_fields(value) if isinstance(value, SectionPosition) else [value])
    return out


def _variables(*items: Any) -> "list[SectionVariable]":
    """Every section variable the fields of items use, in order of first use."""
    found: dict[str, SectionVariable] = {}
    for item in items:
        for value in _fields(item):
            for leaf in getattr(value, "leaves", ()):
                if not isinstance(leaf, SectionVariable):
                    continue
                known = found.setdefault(leaf.name, leaf)
                if known != leaf:
                    raise ValueError(
                        f"two section variables are named {leaf.name!r}, "
                        f"with {known.value!r} and {leaf.value!r}"
                    )
    return list(found.values())


@dataclass(frozen=True)
class Bar:
    """One longitudinal reinforcing bar of a polygonal section.

    Every field is optional but the position, for the same reason
    :class:`RebarLayer` has none: a real section fixes what it knows and
    leaves the rest to the design.

    area (``AS``) is a quantity with a unit, and the unit decides what it
    means: ``Q(12.56, "cm2")`` is a total area, ``Q(1, "-")`` is a count of
    bars of diameter ``D`` (in millimetres). A plain number takes AQUA's own
    default unit.

    layer (``LAY``) groups bars that the design activates together.
    torsion (``TORS``) says whether the bar carries torsion: ``True`` writes
    ``ACTI``, ``False`` writes ``PASS``, and ``"ADDI"`` is the partial case.

    reference (``REFP``) and direction (``REFD``) measure y and z from a
    named vertex or section point, as a :class:`Vertex` does, so the bar
    keeps its cover as the section changes along an axis.

    Manual: ``aqua_1.pdf`` 3.51.1 and 3.52.
    """

    y: "Coordinate"
    z: "Coordinate"
    area: "Number | None" = None
    diameter: "Number | None" = None
    layer: int | str | None = None
    name: str | int | None = None
    torsion: bool | str | None = None
    reference: "SectionReference | None" = None
    direction: "SectionDirection | None" = None

    def node(self, indent: int = 0, rebar: "MaterialRef | None" = None) -> Node:
        return aqua.rf(
            no=self.name,
            y=_millimetres(self.y),
            z=_millimetres(self.z),
            as_=self.area,
            lay=self.layer,
            mrf=rebar,
            tors=_torsion(self.torsion),
            d=self.diameter,
            refp=_reference_value(self.reference),
            refd=_direction_value(self.direction),
            _indent=indent,
        )


@dataclass(frozen=True)
class PerimeterBars:
    """Reinforcement spread round the perimeter of a polygonal section.

    This is the alternative to naming every :class:`Bar`: AQUA places the bars
    along the edges of the polygon it follows, at a constant inset from them.

    cover (``H``) is that inset in millimetres, measured to the bar centre.
    diameter (``D``) is in millimetres. spacing (``A``) is the largest gap
    between bars in millimetres (AQUA does not take a bar count on ``CURF``).
    distribution (``DIST``) says where the bars fall on each edge --
    ``"EVEN"``, ``"FULL"``, ``"INS"``, ``"INSC"``.

    Manual: ``aqua_1.pdf`` 3.55.
    """

    cover: "Number | None" = None
    diameter: "Number | None" = None
    area: "Number | None" = None
    layer: int | str | None = None
    spacing: "Number | None" = None
    distribution: str | None = None
    torsion: bool | str | None = None

    def node(self, indent: int = 0, rebar: "MaterialRef | None" = None) -> Node:
        return aqua.curf(
            h=_millimetres(self.cover),
            as_=self.area,
            lay=self.layer,
            mrf=rebar,
            tors=_torsion(self.torsion),
            d=self.diameter,
            a=self.spacing,
            dist=None if self.distribution is None else Kw(self.distribution),
            _indent=indent,
        )


#: The type of a reinforcement layer, as ``LAY TYPE`` names it.
#: ``aqua_1.pdf`` 3.51: a minimum layer is the basic reinforcement the
#: design starts from; the design adds to an optional layer, and to the
#: sequential ones in turn.
LayerType = Literal["minimum", "optional", "sequential"]

_LAYER_TYPES = {"minimum": "MIN", "optional": "OPT", "sequential": "SEQ"}


def _layer(
    no: int, kind: str, indent: int = 0, rebar: "MaterialRef | None" = None
) -> Node:
    if kind not in _LAYER_TYPES:
        raise ValueError(
            f"layer {no} is one of {', '.join(_LAYER_TYPES)}, not {kind!r}"
        )
    if not 0 <= no <= 9:
        raise ValueError(f"a reinforcement layer is numbered 0 to 9, not {no}")
    return aqua.lay(no=no, type=Kw(_LAYER_TYPES[kind]), mrf=rebar, _indent=indent)


@dataclass(frozen=True)
class Circle:
    """A circular hole in a polygonal section: ``CIRC ... MNO 0``.

    y and z are its centre, in millimetres, and radius its radius. The
    centre may be measured from a point, as a :class:`Vertex` is.
    radius_point (``REFR``) takes the radius from the distance between the
    centre and that point instead, so the hole follows the section along an
    axis; radius is then what the master section is drawn with.

    A circle of material is the same record with a material number, and is
    not written yet.

    Manual: ``aqua_1.pdf`` 3.41.
    """

    y: "Coordinate"
    z: "Coordinate"
    radius: "Coordinate"
    name: str | int | None = None
    reference: "SectionReference | None" = None
    direction: "SectionDirection | None" = None
    radius_point: "SectionPoint | Vertex | None" = None

    def __post_init__(self) -> None:
        _short_name(self.name, "circle")

    def node(self, indent: int = 0) -> Node:
        return aqua.circ(
            *_given(self.name),
            y=_millimetres(self.y),
            z=_millimetres(self.z),
            r=_millimetres(self.radius),
            mno=0,
            refp=_reference_value(self.reference),
            refd=_direction_value(self.direction),
            refr=_reference_value(self.radius_point),
            _indent=indent,
        )


#: A section opening: the vertices of a polygon of no material, or a circle.
Opening: TypeAlias = "Sequence[Vertex] | Circle"

#: What a non-effective zone is not effective for, in ``NEFF TYPE``. A
#: moment is named by its lever: My by the z ordinate, Mz by the y ordinate
#: (``aqua_1.pdf`` 3.48).
Ineffective = Literal["normal_force", "moment_y", "moment_z"]

_INEFFECTIVE = {"moment_z": "Y", "moment_y": "Z", "normal_force": "N"}


@dataclass(frozen=True)
class NonEffective:
    """A part of the section that does not carry some stresses: ``NEFF``.

    A zone is a window from start to end, or with width a band of that
    width along the line from start to end -- a flange beyond its effective
    width, say. Every polygon inside it stops counting for what
    ineffective_for names, and the rest of the section carries it.

    ineffective_for
        Any of ``"normal_force"``, ``"moment_y"`` and ``"moment_z"``.
        Left out, the zone carries none of them, which is the manual's
        default and right for a part that is not effective at all. A
        flange beyond its effective width keeps the normal force:
        ``("moment_y", "moment_z")``.
    width (``WIDT``)
        Millimetres.
    name (``NO``)
        At most four characters, printed with the zone.

    Shear always uses the whole section.

    Manual: ``aqua_1.pdf`` 3.48.
    """

    start: "SectionPosition"
    end: "SectionPosition"
    width: "Coordinate | None" = None
    ineffective_for: "Sequence[Ineffective] | None" = None
    name: str | None = None

    def __post_init__(self) -> None:
        _short_name(self.name, "non-effective zone")
        unknown = set(self.ineffective_for or ()) - set(_INEFFECTIVE)
        if unknown:
            raise ValueError(
                f"a zone is ineffective for {', '.join(_INEFFECTIVE)}, "
                f"not {', '.join(sorted(unknown))}"
            )

    def node(self, indent: int = 0) -> Node:
        kind = None
        if self.ineffective_for is not None:
            kind = Kw("".join(
                letter for force, letter in _INEFFECTIVE.items()
                if force in self.ineffective_for
            ))
        return aqua.neff(
            *_given(kind),
            **self.start.params("ymin", "zmin", "refi", "rfdi"),
            **self.end.params("ymax", "zmax", "refa", "rfda"),
            widt=_millimetres(self.width),
            no=None if self.name is None else Str(self.name),
            _indent=indent,
        )


def _given(*values: Any) -> tuple[Any, ...]:
    """The leading positional values, up to the first that is not set."""
    out: list[Any] = []
    for value in values:
        if value is None:
            break
        out.append(value)
    return tuple(out)


def _spacing(spacing: "Number | None", count: int | None) -> Any:
    """``A``: a distance in millimetres, or a count of bars as ``[-]``."""
    if spacing is not None and count is not None:
        raise TypeError("give spacing or count, not both: they are one A")
    if count is not None:
        return Q(count, "-")
    return _millimetres(spacing)


@dataclass(frozen=True)
class LineBars:
    """Bars spread along a straight line: ``LRF``.

    start and end are the two ends of the line, each a
    :class:`SectionPosition`, so each end may follow its own point. spacing
    (``A``) is the distance between bars in millimetres, or count the
    number of bars. distribution (``DIST``) says which bars there are --
    ``"EVEN"`` one in the middle of each segment, ``"FULL"`` at both ends
    and between, ``"INS"`` neither end, ``"ADJA"`` without the end,
    ``"ADJE"`` without the start (``aqua_1.pdf`` 3.51.1). area (``AS``)
    takes AQUA's own unit, cm2/m. The rest is as :class:`Bar` takes it.

    Manual: ``aqua_1.pdf`` 3.51.1 and 3.53.
    """

    start: "SectionPosition"
    end: "SectionPosition"
    diameter: "Number | None" = None
    spacing: "Number | None" = None
    count: int | None = None
    distribution: str | None = None
    area: "Number | None" = None
    layer: int | str | None = None
    torsion: bool | str | None = None
    name: str | None = None

    def __post_init__(self) -> None:
        _short_name(self.name, "bar line")

    def node(self, indent: int = 0, rebar: "MaterialRef | None" = None) -> Node:
        return aqua.lrf(
            *_given(None if self.name is None else Kw(self.name)),
            **self.start.params("yb", "zb", "refa", "rfda"),
            **self.end.params("ye", "ze", "refe", "rfde"),
            d=self.diameter,
            a=_spacing(self.spacing, self.count),
            dist=None if self.distribution is None else Kw(self.distribution),
            as_=self.area,
            lay=self.layer,
            mrf=rebar,
            tors=_torsion(self.torsion),
            _indent=indent,
        )


@dataclass(frozen=True)
class CircleBars:
    """Bars round a circle: ``CRF``. The ring round a duct, say.

    y and z are the centre in millimetres, measured from reference as a
    :class:`Vertex` is, and radius the radius of the ring of bar centres.
    spacing, count, distribution, area, layer and torsion are as
    :class:`LineBars` takes them.

    Manual: ``aqua_1.pdf`` 3.54.
    """

    y: "Coordinate"
    z: "Coordinate"
    radius: "Coordinate"
    diameter: "Number | None" = None
    spacing: "Number | None" = None
    count: int | None = None
    distribution: str | None = None
    area: "Number | None" = None
    layer: int | str | None = None
    torsion: bool | str | None = None
    name: str | None = None
    reference: "SectionReference | None" = None
    direction: "SectionDirection | None" = None

    def __post_init__(self) -> None:
        _short_name(self.name, "bar circle")

    def node(self, indent: int = 0, rebar: "MaterialRef | None" = None) -> Node:
        return aqua.crf(
            *_given(None if self.name is None else Kw(self.name)),
            y=_millimetres(self.y),
            z=_millimetres(self.z),
            r=_millimetres(self.radius),
            refp=_reference_value(self.reference),
            refd=_direction_value(self.direction),
            d=self.diameter,
            a=_spacing(self.spacing, self.count),
            dist=None if self.distribution is None else Kw(self.distribution),
            as_=self.area,
            lay=self.layer,
            mrf=rebar,
            tors=_torsion(self.torsion),
            _indent=indent,
        )


@dataclass(frozen=True)
class ShearCut:
    """One shear cut through a section, or one segment of it: ``CUT``.

    A shear cut is the line the shear design checks across. Without any,
    AQUA cuts through the elastic centre, which for a shaped section is not
    where the web is thinnest, so a polygonal section needs its cuts named.

    Two ways to place it:

    * y or z alone: a straight cut across the whole section, perpendicular
      to the one given. Either may be ``"S"``, the centre of gravity.
    * start and end, each a :class:`SectionPosition`: one segment, from one
      point to the other, which may be two vertices named by reference
      alone. A cut that bends is several segments with the **same name**,
      and AQUA joins them (``aqua_1.pdf`` 3.42).

    kind (``TYPE``) tells the design what the cut is through. ``"WEB"`` is a
    web of a compact section and ``"WRED"`` a web with reduced allowable
    strength; ``"FLAN"`` is a flange and ``"FFUL"`` a flange at full strength.
    Which pair is used decides how the design superposes shear. The manual
    also has the construction-interface types, ``"INTE"`` and its four
    roughness grades.

    vy_factor (``VYFK``) and vz_factor (``VZFK``) are partial factors on the
    two shear forces. ``vy_factor=0`` makes the cut carry the shear of Vz
    alone, which suits a web of a beam bent about y and keeps an almost-zero
    moment of inertia out of the design.

    Anything else ``CUT`` accepts goes through extra.

    Manual: ``aqua_1.pdf`` 3.42.
    """

    name: int | str
    y: "Number | str | None" = None
    z: "Number | str | None" = None
    layer: int | None = None
    kind: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    start: "SectionPosition | None" = None
    end: "SectionPosition | None" = None
    vy_factor: float | None = None
    vz_factor: float | None = None

    def __post_init__(self) -> None:
        if (self.start is None) != (self.end is None):
            raise TypeError("a cut segment needs a start and an end")
        if self.start is not None and (self.y is not None or self.z is not None):
            raise TypeError("give y or z for a straight cut, or start and end")

    def node(
        self,
        indent: int = 0,
        material: "MaterialRef | None" = None,
        rebar: "MaterialRef | None" = None,
    ) -> Node:
        if self.start is not None and self.end is not None:
            place = {
                **self.start.params("yb", "zb", "refa", "rfda"),
                **self.end.params("ye", "ze", "refe", "rfde"),
            }
        else:
            place = {"yb": _ordinate(self.y), "zb": _ordinate(self.z)}
        # Only the factors given, so extra={"vyfk": ...} still goes through.
        factors: dict[str, Any] = {
            key: value for key, value in (("vyfk", self.vy_factor), ("vzfk", self.vz_factor))
            if value is not None
        }
        materials = {
            key: value for key, value in (("mno", material), ("mrf", rebar))
            if value is not None
        }
        return aqua.cut(
            self.name,
            **place,
            lay=self.layer,
            type=None if self.kind is None else Kw(self.kind),
            **factors,
            **{**materials, **self.extra},
            _indent=indent,
        )


def _torsion(value: bool | str | None) -> Any:
    """``TORS``: True is ACTI, False is PASS, a string passes through bare."""
    if value is None or hasattr(value, "render"):
        return value
    if isinstance(value, bool):
        return Kw("ACTI" if value else "PASS")
    return Kw(value)


def _ordinate(value: Any) -> Any:
    """A cut ordinate: a length in millimetres, or the keyword ``S``."""
    if value is None or isinstance(value, str) or hasattr(value, "render"):
        return None if value is None else (Kw(value) if isinstance(value, str) else value)
    return Q(value, "mm")


@dataclass
class SectionPart:
    """A part a section gains at a later construction stage: ``CS``.

    The flange cast on a web, the slab on a precast girder. It goes to
    ``polygon_section(later_parts=[...])``, and the element that carries the
    section stays one beam element: its section grows under it, and every
    load acts on the parts there were when it was applied. See
    :meth:`Model.polygon_section`.

    stage (``NO``)
        The construction stage the part carries load from, as the handle
        :meth:`ConstructionStages.stage` returned, or its number. At least 2.
        Its weight comes in with it, unless ``stages.groups(in_situ=...)``
        puts the wet concrete on the earlier parts first. Two parts may
        share a stage, as two wings do; the first gives the title. It creeps and
        shrinks from then on; ``stages.concrete_age()`` sets its ages.
    outline, openings, max_edge
        The shape, in the coordinates of the whole section. A part with no
        outline only adds bars.
    material (``POLY MNO``), rebar (``RF MRF``)
        Left out, they are the material and the steel of the section; given,
        they are those of its bars, layers and cuts too. Give
        a part of another concrete a steel of its own, even of the same
        grade: AQUA warns where one steel lies in two concretes.
    title (``TITL``)
        What the part is, for the report.

    The rest is as :meth:`Model.polygon_section` takes it.

    Manual: ``aqua_1.pdf`` 3.37.
    """

    stage: "Stage | int"
    outline: "Sequence[Vertex]" = ()
    material: MaterialRef | None = None
    rebar: MaterialRef | None = None
    title: str = ""
    bars: "Sequence[Bar]" = ()
    perimeter_bars: PerimeterBars | None = None
    cuts: "Sequence[ShearCut]" = ()
    max_edge: "Number | None" = None
    points: "Sequence[SectionPoint]" = ()
    stress_points: "Sequence[StressPoint]" = ()
    layers: "Mapping[int, LayerType]" = field(default_factory=dict)
    openings: "Sequence[Opening]" = ()
    non_effective: "Sequence[NonEffective]" = ()
    line_bars: "Sequence[LineBars]" = ()
    circle_bars: "Sequence[CircleBars]" = ()

    @property
    def no(self) -> int:
        return self.stage if isinstance(self.stage, int) else self.stage.no


@dataclass
class PolygonSection:
    """A freely shaped cross section: ``SECT``, ``POLY`` and its ``VERT`` list.

    It is the same kind of handle as :class:`Section`: it renders as its
    number, it can be passed wherever the number is wanted, and it reports
    its :attr:`height`.

    Manual: ``aqua_1.pdf`` 3.36 (``SECT``) and 3.39 (``POLY``).
    """

    ref: SectionRef
    outline: "Sequence[Vertex]"
    material: MaterialRef | None = None
    rebar: MaterialRef | None = None
    title: str = ""
    bars: "Sequence[Bar]" = ()
    perimeter_bars: PerimeterBars | None = None
    cuts: "Sequence[ShearCut]" = ()
    max_edge: "Number | None" = None
    extra: dict[str, Any] = field(default_factory=dict)
    points: "Sequence[SectionPoint]" = ()
    layers: "Mapping[int, LayerType]" = field(default_factory=dict)
    openings: "Sequence[Opening]" = ()
    non_effective: "Sequence[NonEffective]" = ()
    line_bars: "Sequence[LineBars]" = ()
    circle_bars: "Sequence[CircleBars]" = ()
    stress_points: "Sequence[StressPoint]" = ()
    later_parts: "Sequence[SectionPart]" = ()

    def __post_init__(self) -> None:
        numbers = [1, *(part.no for part in self.later_parts)]
        ordered = all(a <= b for a, b in zip(numbers, numbers[1:]))
        if not ordered or any(no < 2 for no in numbers[1:]):
            raise ValueError(
                f"section {self.ref.no}: its own outline is there from stage 1, "
                f"and later_parts follow in ascending order, not {numbers[1:]}"
            )
        for before, part in zip(self.later_parts, self.later_parts[1:]):
            if part.no == before.no and part.title:
                raise ValueError(
                    f"section {self.ref.no}: the first part of stage {part.no} "
                    f"names the stage, so {part.title!r} has no place"
                )

    @property
    def no(self) -> int:
        return self.ref.no

    @property
    def height(self) -> float:
        """Overall height in millimetres: the z extent of the outline,
        with every later part on it.

        The same quantity the :attr:`Section.height` field holds, worked out
        from the vertices instead of given outright, so the two section kinds
        report their size the same way and in the same unit.

        It assumes the beam bends about the local y axis. For a section
        rotated by ``ALPH`` the z extent is not the height, and the script
        must work the height out itself.
        """
        if not self.outline:
            raise ValueError(
                f"section {self.ref.no} has no outline, so it has no height"
            )
        outline = [vertex for shape in self._shapes() for vertex in shape.outline]
        ordinates = [vertex.z for vertex in outline]
        if not all(isinstance(z, (int, float)) for z in ordinates) or any(
            vertex.reference is not None for vertex in outline
        ):
            raise ValueError(
                f"section {self.ref.no} has vertices AQUA places, by a variable "
                "or a reference, so Python cannot know its height"
            )
        return max(ordinates) - min(ordinates)  # type: ignore[type-var, operator]

    @property
    def variables(self) -> "list[SectionVariable]":
        """The section variables its parts use: its ``TVAR``."""
        return _variables(
            *(part
            for shape in self._shapes()
            for part in (
                *shape.points, *shape.outline, *_opening_parts(shape),
                *shape.stress_points, *shape.non_effective, *shape.bars,
                *shape.line_bars, *shape.circle_bars, *shape.cuts,
            ))
        )

    def _shapes(self) -> "list[PolygonSection | SectionPart]":
        return [self, *self.later_parts]

    def render(self) -> str:
        return str(self.ref.no)

    def __int__(self) -> int:
        return self.ref.no

    def nodes(self) -> list[Node]:
        out: list[Node] = [
            aqua.sect(
                self.ref,
                mno=self.material,
                mrf=self.rebar,
                titl=Str(self.title) if self.title else None,
                **self.extra,
            ),
            *(variable.node() for variable in self.variables),
        ]
        if self.later_parts:
            # Not 0, which AQUA reads as the complete section at every stage.
            out.append(aqua.cs(1))
        # AQUA keeps EXP for the vertices after it, so once one is given every
        # vertex writes its own.
        airy = any(
            vertex.air_contact is not None
            for shape in self._shapes()
            for vertices in (shape.outline, *(
                o for o in shape.openings if not isinstance(o, Circle)))
            for vertex in vertices
        )
        out.extend(_shape_nodes(self, self.material, airy=airy))
        stage = 1
        for part in self.later_parts:
            if part.no != stage:
                stage = part.no
                out.append(aqua.cs(stage, titl=Str(part.title) if part.title else None))
            out.extend(_shape_nodes(
                part, part.material or self.material, mno=part.material,
                rebar=part.rebar, airy=airy,
            ))
        return out


def _opening_parts(shape: "PolygonSection | SectionPart") -> list[Any]:
    return [part for opening in shape.openings
            for part in ([opening] if isinstance(opening, Circle) else opening)]


def _shape_nodes(
    shape: "PolygonSection | SectionPart",
    stressed: "MaterialRef | None",
    *,
    mno: "MaterialRef | None" = None,
    rebar: "MaterialRef | None" = None,
    airy: bool = False,
) -> list[Node]:
    """The records between ``SECT`` or ``CS`` and the next one."""
    out: list[Node] = [
        *(point.node(1) for point in shape.points),
        # A layer's type is fixed by the first bar placed in it, so the
        # layers come before any bar: *Layer type may not be changed any
        # more*.
        *(_layer(no, kind, 1, rebar) for no, kind in sorted(shape.layers.items())),
    ]
    if shape.outline:
        out.append(aqua.poly(Kw("O"), mno=mno, smax=_millimetres(shape.max_edge)))
        out.extend(vertex.node(1, 1.0 if airy else None) for vertex in shape.outline)
    # Polygon openings, then circles, then zones, bars and cuts: the
    # order AQUA prints a section's parts in, which is input order.
    for opening in shape.openings:
        if not isinstance(opening, Circle):
            out.append(aqua.poly(Kw("O"), mno=0))
            out.extend(vertex.node(1, 0.0 if airy else None) for vertex in opening)
    out.extend(opening.node(1) for opening in shape.openings
               if isinstance(opening, Circle))
    out.extend(point.node(1, stressed) for point in shape.stress_points)
    out.extend(zone.node(1) for zone in shape.non_effective)
    out.extend(bar.node(1, rebar) for bar in shape.bars)
    out.extend(line.node(1, rebar) for line in shape.line_bars)
    out.extend(ring.node(1, rebar) for ring in shape.circle_bars)
    if shape.perimeter_bars is not None:
        out.append(shape.perimeter_bars.node(1, rebar))
    out.extend(cut.node(1, mno, rebar) for cut in shape.cuts)
    return out


class Materials(ModelCore):
    """AQUA: design codes, materials and cross-sections."""

    def code(
        self,
        family: Keyword = "EN",
        designation: Keyword | None = None,
        *,
        country: int | Keyword | None = None,
        category: Keyword | None = None,
        **extra: Any,
    ) -> None:
        """Set the design code: ``NORM``.

        family (``DC``)
            The code family: ``"EN"`` for the Eurocodes, or a national one --
            ``"DIN"``, ``"OEN"``, ``"SIA"``, ``"BS"``, ``"US"``, ``"GB"`` and
            so on. Default ``"EN"``.
        designation (``NDC``)
            Which code within that family, such as ``"EN199X-200X"``. Together
            with family it names the INI file SOFiSTiK reads its defaults from,
            as ``<family>_<designation>.INI``.
        country (``COUN``)
            Country code selecting the boxed values of a national annex to an
            EN code.
        category (``CAT``)
            Category or class, for the codes that require one.

        **Declare it first.** Material, action and design defaults are all
        taken from the INI file when this record is read, so SOFiSTiK does not
        support changing the code after a material or a load case exists.

        A string reaches the deck bare, as a hand-written model writes it. Wrap
        it in :class:`~bearskin.values.Str` to quote it.

        Manual: ``aqua_1.pdf`` 3.6.
        """
        self.add(
            "AQUA",
            aqua.norm(
                dc=_bare(family),
                ndc=_bare(designation),
                coun=_bare(country),
                cat=_bare(category),
                **extra,
            ),
            group="code",
        )

    def concrete(
        self,
        title: str = "",
        *,
        grade: Keyword | float,
        kind: str | None = None,
        compressive_strength: float | None = None,
        tensile_strength: float | None = None,
        tensile_fractile: float | None = None,
        modulus: float | None = None,
        poisson: float | None = None,
        unit_weight: float | None = None,
        thermal_expansion: float | None = None,
        design_tensile_strength: Number | None = None,
        post_cracking_strength_l1: Number | None = None,
        post_cracking_strength_l2: Number | None = None,
        fracture_energy: Number | None = None,
        safety_serviceability: float | None = None,
        safety_ultimate: float | None = None,
        safety_calculation: float | None = None,
        no: int | None = None,
        caption: str | None = "Material",
        **extra: Any,
    ) -> MaterialRef:
        """Define a concrete grade: ``CONC``.

        grade (``FCN``) is the strength class, and it may name the material
        family (``TYPE``) too::

            model.concrete(grade="C30/37")      # CONC ... TYPE C FCN 30
            model.concrete(grade="LC25/28")     # TYPE LC FCN 25
            model.concrete(grade=30)            # TYPE C FCN 30

        ``FCN`` is always the cylinder strength f_ck, in N/mm2
        (``aqua_1.pdf`` 3.14.1), so a class is split, and the cube strength
        of a normal concrete is checked against EN 1992-1-1 table 3.1:
        ``"C30/35"`` raises. kind (``TYPE``) is ``"C"``, normal concrete, or
        ``"LC"``, light-weight, and only needed with a number; it defaults
        to ``"C"``, and a kind that contradicts the class raises. A
        :class:`~bearskin.values.Kw` or :class:`~bearskin.values.Str` grade
        is written as it is.

        Everything below is derived from the grade and the design code, and is
        only worth setting where a project overrides the code.

        compressive_strength (``FC``), tensile_strength (``FCT``),
        tensile_fractile (``FCTK``)
            Strengths in N/mm2. tensile_fractile is the lower 5% fractile
            f_ctk,0.05.
        modulus (``EC``)
            Elastic modulus in N/mm2.
        poisson (``MUE``), unit_weight (``GAM``), thermal_expansion (``ALFA``)
            Poisson's ratio (0.2), the unit weight in kN/m3 (25), and the
            coefficient of thermal expansion per kelvin (1e-5).
        design_tensile_strength (``FCTD``)
            The design tensile strength, in N/mm2.
        post_cracking_strength_l1 (``FEQR``), post_cracking_strength_l2
        (``FEQT``)
            The tensile strength a fibre concrete keeps after it cracks, in
            N/mm2: the equivalent strength at small deformation and the
            ultimate one, f_eq,ctd,L1 and f_eq,ctd,L2 of the DAfStb guideline
            for steel fibre concrete. Both default to 0. **The tensile
            strength of the concrete is used in a design or a non-linear
            analysis only if one of the two is given**; AQUA then builds the
            guideline's tensile stress-strain law from them.
        fracture_energy (``GF``)
            The fracture energy, in **N/mm**, after Model Code 2010 5.1.5.2.
            A non-linear ASE analysis of quads uses it for the length of the
            descending tensile branch.

        These four are written after the thermal expansion and before the
        safety factors, in the manual's order.

        safety_serviceability (``SCM0``), safety_ultimate (``SCM1``),
        safety_calculation (``SCM2``)
            Partial material factors of the three stress-strain curves: the
            serviceability curve, the ultimate one, and the one a non-linear
            analysis calculates with.

        Manual: ``aqua_1.pdf`` 3.14.
        """
        fcn, family = _concrete_grade(grade, kind)
        ref = MaterialRef(self.ids.take("material", no), name=title)
        self._add_parent(
            "AQUA",
            ref,
            aqua.conc(
                no=ref,
                type=Kw(family),
                fcn=_bare(fcn),
                fc=compressive_strength,
                fct=tensile_strength,
                fctk=tensile_fractile,
                ec=modulus,
                mue=poisson,
                gam=unit_weight,
                alfa=thermal_expansion,
                fctd=design_tensile_strength,
                feqr=post_cracking_strength_l1,
                feqt=post_cracking_strength_l2,
                gf=fracture_energy,
                scm0=safety_serviceability,
                scm1=safety_ultimate,
                scm2=safety_calculation,
                titl=title or None,
                **extra,
            ),
            group="material",
            caption=caption,
        )
        return ref

    def steel(
        self,
        title: str = "",
        *,
        grade: Keyword | float,
        kind: str | None = None,
        yield_strength: float | None = None,
        tensile_strength: float | None = None,
        modulus: float | None = None,
        poisson: float | None = None,
        unit_weight: float | None = None,
        thermal_expansion: float | None = None,
        compressive_yield: float | None = None,
        compressive_strength: float | None = None,
        safety_sectional: float | None = None,
        safety_stability: float | None = None,
        safety_rupture: float | None = None,
        no: int | None = None,
        caption: str | None = "Material",
        **extra: Any,
    ) -> MaterialRef:
        """Define a steel grade, of any kind: ``STEE``.

        grade (``CLAS``) is the steel class, and a designation that starts
        with the kind (``TYPE``) names both::

            model.steel(grade="B500B")          # STEE ... TYPE B CLAS 500B
            model.steel(grade="S355")           # TYPE S CLAS 355
            model.steel(grade="500B")           # TYPE B CLAS 500B
            model.steel(grade=355, kind="S")    # TYPE S CLAS 355

        ``"S"`` is structural steel, ``"B"`` reinforcing steel, ``"Y"``
        prestressing steel, ``"YC"`` prestressing steel for cables and
        ``"AW"`` an aluminium alloy (``aqua_1.pdf`` 3.15). A class is a
        keyword, so it reaches the deck bare rather than quoted. kind is only
        needed with a class alone, and a kind that contradicts the
        designation raises.

        **One record covers all three**, because AQUA has one. The default
        kind is ``"B"``, since reinforcement is what most of these models
        declare, but a rolled section's S355 is this method with
        ``kind="S"``, and it is then passed to :meth:`section` as its
        ``material`` rather than as its ``rebar``.

        Everything below is derived from the class and the design code.

        yield_strength (``FY``), tensile_strength (``FT``)
            Strengths in N/mm2.
        modulus (``ES``)
            Elastic modulus in N/mm2.
        poisson (``MUE``), unit_weight (``GAM``), thermal_expansion (``ALFA``)
            Poisson's ratio (0.3), the unit weight in kN/m3, and the
            coefficient of thermal expansion per kelvin.
        compressive_yield (``FYC``), compressive_strength (``FTC``)
            The same two strengths in compression, which default to the
            tension values. A section that buckles locally needs them lower.
        safety_sectional (``SCM0``), safety_stability (``SCM1``),
        safety_rupture (``SCM2``)
            Partial material factors of the three checks. **These are not the
            three of** :meth:`concrete`: for a metal the manual splits them by
            what is being checked, not by which stress-strain curve is used.

        Manual: ``aqua_1.pdf`` 3.15.
        """
        clas, family = _steel_grade(grade, kind)
        ref = MaterialRef(self.ids.take("material", no), name=title)
        self._add_parent(
            "AQUA",
            ref,
            aqua.stee(
                no=ref,
                type=Kw(family),
                clas=_bare(clas),
                fy=yield_strength,
                ft=tensile_strength,
                es=modulus,
                mue=poisson,
                gam=unit_weight,
                alfa=thermal_expansion,
                fyc=compressive_yield,
                ftc=compressive_strength,
                scm0=safety_sectional,
                scm1=safety_stability,
                scm2=safety_rupture,
                titl=title or None,
                **extra,
            ),
            group="material",
            caption=caption,
        )
        return ref

    def material(
        self,
        title: str = "",
        *,
        modulus: Number,
        poisson: Number | None = None,
        shear_modulus: Number | None = None,
        bulk_modulus: Number | None = None,
        unit_weight: Number | None = None,
        buoyant_unit_weight: Number | None = None,
        thermal_expansion: Number | None = None,
        kind: Keyword | None = None,
        no: int | None = None,
        caption: str | None = "Material",
        **extra: Any,
    ) -> MaterialRef:
        """Define a material by its elastic constants alone: ``MATE``.

        For a material :meth:`concrete` and :meth:`steel` cannot describe,
        and for one whose behaviour a :meth:`material_law` gives instead of
        a design code. A concrete solid analysed with a LADE law is the
        second case: ``CONC`` would bring stress-strain curves the solid
        never reads, so the reference deck gives the modulus itself::

            concrete = model.material("C30 SLS", modulus=33000, poisson=0.2)
            model.material_law(concrete, Lade(...))

        modulus (``E``), shear_modulus (``G``), bulk_modulus (``K``)
            Elastic moduli in N/mm2. The last two follow from the first and
            poisson, and are only given for an anisotropic or a soil
            material.
        poisson (``MUE``)
            Poisson's ratio, between 0.0 and 0.49. Default: 0.
        unit_weight (``GAM``), buoyant_unit_weight (``GAMA``)
            In kN/m3. The unit weight defaults to 25, so a self weight is
            written into the model whether it was meant or not.
        thermal_expansion (``ALFA``)
            Per kelvin. Default: 1e-5.
        kind (``TYPE``)
            A literal that presets the constants of a common material, from
            ``"GLAS"`` to the soil classes ``"GW"`` and ``"CL"``. The manual
            lists them.

        Manual: ``aqua_1.pdf`` 3.7.
        """
        ref = MaterialRef(self.ids.take("material", no), name=title)
        self._add_parent(
            "AQUA",
            ref,
            aqua.mate(
                no=ref,
                e=modulus,
                mue=poisson,
                g=shear_modulus,
                k=bulk_modulus,
                gam=unit_weight,
                gama=buoyant_unit_weight,
                alfa=thermal_expansion,
                type=_bare(kind),
                titl=Str(title) if title else None,
                **extra,
            ),
            group="material",
            caption=caption,
        )
        return ref

    def material_law(
        self, material: MaterialRef, law: MaterialLaw, **extra: Any
    ) -> None:
        """Give a material a non-linear law: ``NMAT``.

        A sub-record, written after its material, as :meth:`bedding` is::

            concrete = model.material("C30", modulus=33000, poisson=0.2)
            model.material_law(concrete, Lade(eta1=89855e3, exponent=2.0,
                                              tensile_strength=2.028))

        law is one dataclass per law, and it carries the parameters under
        the names the manual gives them. :class:`Lade` and :class:`Mohr`
        are here, because models have used them; the other laws -- ``VMIS``,
        ``DRUC`` and the soil laws -- reach the deck through
        ``model.add("AQUA", aqua.nmat(...))``.

        **A linear analysis ignores the law**, and only evaluates the yield
        function for the printout. ASE uses it in an analysis that
        :meth:`analysis_system` makes ``"nonlinear"`` with
        ``nonlinear_material=True``.

        Manual: ``aqua_1.pdf`` 3.11.
        """
        self._attach(
            material,
            aqua.nmat(material, Kw(law.keyword), **law.parameters(), **extra),
            "a non-linear material law",
            "material",
        )

    def stress_strain(
        self,
        material: MaterialRef,
        state: LimitState | Any,
        *,
        safety_factor: float | None = None,
        extend: bool | None = None,
        points: "Sequence[CurvePoint] | None" = None,
        **extra: Any,
    ) -> None:
        """Attach a stress-strain law to a material: ``SSLA``.

        SSLA is a sub-record: CADINP applies it to the material above it. The
        deck writes it there, wherever in the script this is called::

            concrete = model.concrete(grade=25)
            model.stress_strain(concrete, "ultimate", safety_factor=1.5,
                                extend=False)

        writes ``SSLA EPS ULTI SIG 1.5 TYPE LIM`` after ``CONC``.

        material
            The concrete or steel, as :meth:`concrete` or :meth:`steel`
            returned it.

        state (``EPS``)
            Which limit state this curve is for. See
            :func:`~bearskin.settings.limit_state`.
        safety_factor (``SIG``)
            The partial safety factor the design values are divided by: 1.5 for
            concrete, 1.15 for reinforcing steel under the Eurocodes.
        extend (``TYPE``)
            Whether the curve continues past its last vertex. ``False`` writes
            ``LIM`` and stops there, so a strain beyond it is an error;
            ``True`` writes ``EXT`` and extends to infinite strain.

        points
            The vertices of a hand-built curve, each ``(strain, stress)`` or
            ``(strain, stress, kind)``: the strain in per mille, the stress in
            N/mm2, **tension positive**. kind is ``"polygon"`` (``POL``, a
            kink at the vertex, AQUA's default) or ``"spline"`` (``SPL``,
            the curve runs smoothly through it). Each vertex is one more
            ``SSLA EPS .. SIG ..`` record after the header::

                model.stress_strain(frc, "calculation", points=[
                    (-3.5, -25.5), (-2.0, -25.5, "spline"), (0, 0),
                    (0.1, 2.5), (0.3, 1.0), (25, 0.8),
                ])

            The manual asks for the zero point as a vertex of its own and for
            the strains in order, rising or falling; both are checked, and a
            curve that breaks either raises. A tensile branch is a curve
            that goes on into positive strains, and a non-linear ASE analysis
            of quads uses it (``ase_1.pdf`` 2.12).

        Without points this is a header alone, which changes the safety
        factor or the extension of the code's own curve.

        Manual: ``aqua_1.pdf`` 3.18.
        """
        records: list[Node] = [
            aqua.ssla(
                eps=limit_state(state),
                sig=safety_factor,
                type=None if extend is None else Kw("EXT" if extend else "LIM"),
                **extra,
            )
        ]
        records.extend(
            aqua.ssla(eps=strain, sig=stress, type=kind)
            for strain, stress, kind in _curve(points or ())
        )
        for record in records:
            self._attach(material, record, "a stress-strain law", "material")

    def bedding(
        self,
        material: MaterialRef,
        *,
        normal: Number | None = None,
        tangential: Number | None = None,
        tension_limit: Number | None = None,
        yield_stress: Number | None = None,
        friction: Number | None = None,
        cohesion: Number | None = None,
        dilatancy: Number | None = None,
        **extra: Any,
    ) -> None:
        """Bed every element of a material on the soil under it: ``BMAT``.

        A slab on the ground is a concrete whose quads carry a Winkler
        bedding as well, so one material number gives both::

            slab = model.concrete("slab", grade=30)
            model.bedding(slab, normal=50_000, tangential=20_000,
                          tension_limit=0, friction=0.8)

        writes ``BMAT 1 C 50000 CT 20000 CRAC 0 MUE 0.8`` after the
        ``CONC``, and every :meth:`quad` of that material is bedded.

        normal (``C``) and tangential (``CT``)
            The bedding moduli in kN/m3: along the element's local z, and in
            its plane.
        tension_limit (``CRAC``)
            The tensile stress at which the bedding fails, in kN/m2. After it
            fails it carries no shear either, unless friction and cohesion are
            both 0. **A quad bedding carries no tension in a non-linear
            analysis whether this is given or not**, for two reasons. ASE
            presets ``CRAC 0`` on a quad bedding that AQUA gave no value
            (``ase_1.pdf`` 3.42, note 5). And AQUA presets all five
            non-linear values below to 0 as soon as one of them is given, so
            ``friction=0.8`` alone writes a bedding with ``CRAC 0``.

            So the cut-off is not switched off by leaving this out. A large
            value switches it off: in ``tests/test_bed_uplift.py``'s model,
            ``CRAC 1E9`` lifts the far corner by 3.7 mm where the cut-off
            lifts it by 29.4 mm, and with ``CRAC`` left out, with ``MUE``
            left out as well, or with ``CRAC 0`` alone the 99 rows are those
            of the original. A value between is the tension the bedding may
            carry; ``CRAC 5`` there gives 29.1 mm.
        yield_stress (``YIEL``)
            The stress beyond which the bedding deforms at constant stress,
            in kN/m2.
        friction (``MUE``) and cohesion (``COH``)
            The shear the bedding may carry: friction times the normal
            stress, plus cohesion in kN/m2. Below that the tangential
            modulus alone sets the shear.
        dilatancy (``DIL``)
            The normal stress a shear deformation brings with it.

        The last five are non-linear, AQUA presets them together (see
        tension_limit), and they act only in an analysis that
        :meth:`analysis_system` makes ``"nonlinear"``. A linear analysis lets
        the same bedding pull the slab down, which in that model gives a
        largest uplift of 4.0 mm rather than 29.4 mm.

        The values are in SOFiSTiK's units, kN and m, unlike the N/mm2 of the
        other materials: modulus times displacement is a stress in kN/m2, and
        the limits act on that stress. A modulus given in MN/m3 is a factor
        1000 at the call site.

        Manual: ``aqua_1.pdf`` 3.12, ``ase_1.pdf`` 3.42.
        """
        self._attach(
            material,
            aqua.bmat(
                material,
                c=normal,
                ct=tangential,
                crac=tension_limit,
                yiel=yield_stress,
                mue=friction,
                coh=cohesion,
                dil=dilatancy,
                **extra,
            ),
            "a bedding",
            "material",
        )

    def section(
        self,
        *,
        height: float,
        width: "Number",
        material: MaterialRef,
        rebar: MaterialRef | None = None,
        top: RebarLayer | None = None,
        bottom: RebarLayer | None = None,
        flange_width: "Number | None" = None,
        flange_height: "Number | None" = None,
        layout: "ReinforcementLayout | Any" = None,
        design_side_bars: bool | None = None,
        shear_deformation: bool | None = None,
        no: int | None = None,
        caption: str | None = "Cross Section",
        **extra: Any,
    ) -> Section:
        """Define a rectangular or flanged (T-beam) section: ``SREC``.

        Dimensions (``height``, ``width``, ``flange_width`` and
        ``flange_height``) are in millimetres.

        material (``MNO``) is what the section is made of. It is usually a
        concrete, and it is whatever :meth:`concrete`, :meth:`steel` or
        :meth:`material` handed back: a steel section is this record too.

        rebar (``MRF``) is left out where the section is never designed, as a
        section that only carries stiffness into an analysis. Everything
        SREC accepts but this method does not name goes through extra
        unchanged.

        layout (``RTYP``) is where the bars go, and design_side_bars lets the
        design increase the side bars of a beam; see
        :func:`~bearskin.settings.reinforcement_layout`.

        shear_deformation=False writes ``AY 0[o/o] AZ 0[o/o]``: the beam
        analysis then ignores shear deformation, as a Bernoulli beam does.
        AQUA computes the shear areas by default, so ``True`` writes nothing.

        Manual: ``aqua_1.pdf`` 3.31.
        """
        ref = SectionRef(self.ids.take("section", no))
        section = Section(
            ref, height, width, material, rebar, top, bottom,
            flange_width=flange_width, flange_height=flange_height,
            layout=reinforcement_layout(layout, design_side_bars=design_side_bars),
            shear_deformation=shear_deformation, extra=extra,
        )
        self.add("AQUA", section, group="section", caption=caption)
        return section

    def profile_section(
        self,
        profile: str,
        *,
        material: MaterialRef,
        origin: "ProfileOrigin | Keyword | None" = "centroid",
        no: int | None = None,
        caption: str | None = "Cross Section",
        **extra: Any,
    ) -> ProfileSection:
        """Define a rolled steel section by its designation: ``PROF``.

        profile (``TYPE``, ``Z1`` to ``Z3``)
            The shape and its sizes, as the tables print them::

                s355 = model.steel(grade="S355")
                model.profile_section("HEA 200", material=s355)
                model.profile_section("UPE 200", material=s355)
                model.profile_section("L 100x50x8", material=s355)
                model.profile_section("RHS 200x100x10", material=s355)
                model.profile_section("CHS 1500x30", material=s355)

            An I-shape, a channel or a tee must be in AQUA's table, and AQUA
            lists the sizes it has when it is not. A tube (``CHS``, ``RHS``)
            may have any size. The types are listed in the manual.
        origin (``REF``)
            The point of the shape at the section's origin, which a structural
            line carries on its axis: ``"centroid"``, ``"shear_center"``,
            ``"top"`` or ``"bottom"``. See
            :func:`~bearskin.settings.profile_origin`. ``None`` leaves it to
            AQUA, which takes the back of a channel, the corner of an angle
            and the top of a tee: a ``UPE 200`` is then 26 mm off its axis.

        To turn the shape, turn the beam -- ``model.line(..., drot=90)`` --
        and not the section with ``ALPH``, which the manual warns can make the
        interaction checks of the design codes invalid.

        extra covers the rest of PROF, such as ``dtyp="T"`` for a thin-walled
        section, or the dimensions of a shape outside the tables (``vd=``,
        ``vb=``, ``vs=``, ``vt=``).

        The handle has a ``height`` and the viewer draws the outline for the
        shapes :mod:`bearskin.profiles` knows: ``HEA``, ``HEB``, ``HEM``,
        ``IPE``, ``UPE``, angles, tubes and bars. Any other still runs, as a
        plain line in the viewer.

        Manual: ``aqua_1.pdf`` 3.46.
        """
        _profile_designation(profile)  # before a number is taken
        ref = profile_origin(origin)
        section = ProfileSection(
            SectionRef(self.ids.take("section", no)), profile, material,
            origin=ref, extra=extra,
        )
        self.add("AQUA", section, group="section", caption=caption)
        return section

    def plate_girder(
        self,
        *,
        height: float,
        web: float,
        top_flange: tuple[float, float],
        bottom_flange: tuple[float, float] | None = None,
        material: MaterialRef,
        weld: float | None = None,
        origin: GirderOrigin = "centroid",
        no: int | None = None,
        caption: str | None = "Cross Section",
        **extra: Any,
    ) -> PlateGirder:
        """Define a welded I-girder from its plates: ``SECT``, ``PLAT``, ``WELD``.

        height, web
            The overall height and the thickness of the web, in millimetres::

                model.plate_girder(height=1200, web=12, top_flange=(300, 20),
                                   bottom_flange=(400, 30), weld=5, material=s355)

        top_flange, bottom_flange
            Width and thickness, in millimetres. The bottom flange is as the
            top one by default.
        weld (``WELD T``)
            The throat (a) of one fillet, in millimetres. There is one on each
            side of the web, at both flanges, and AQB prints the shear stress
            of each pair over 2 a. ``None`` is a full penetration weld, as
            thick as the web.
        origin
            What lies on the section's origin, which a structural line carries
            on its axis: the ``"centroid"``, or the middle of the ``"top"`` or
            the ``"bottom"`` edge.

        The section is thin-walled: each plate has its stresses along its
        middle line. AQUA finds the class (c/t) of the plates, with the web
        clear between the welds. Stiffeners and shear buckling are not in it.

        extra goes to ``SECT``, such as the buckling curves ``bcy=`` and
        ``bcz=``, which AQUA otherwise picks for a welded section. ``ym=``,
        ``zm=`` and ``alph=`` move and turn the girder from its origin, and the
        viewer then does not draw it.

        For another shape, write the plates with
        ``model.add("AQUA", aqua.sect(...), aqua.plat(...), ...)``, and **end
        each plate where another begins**. AQUA does not join a web to the
        middle of a plate, and then has a far too large shear area, with no
        more than warning 221.

        Manual: ``aqua_1.pdf`` 3.36, 3.44 and 3.45.
        """
        girder = PlateGirder(
            SectionRef(0), height, web, top_flange,
            top_flange if bottom_flange is None else bottom_flange,
            material, weld=weld, origin=origin, extra=extra,
        )
        # Once the sizes are known to be good, so that an error takes no number.
        girder.ref = SectionRef(self.ids.take("section", no))
        self.add("AQUA", girder, group="section", caption=caption)
        return girder

    def polygon_section(
        self,
        *,
        outline: "Sequence[Vertex]",
        points: "Sequence[SectionPoint]" = (),
        openings: "Sequence[Opening]" = (),
        material: MaterialRef | None = None,
        rebar: MaterialRef | None = None,
        layers: "Mapping[int, LayerType] | None" = None,
        bars: "Sequence[Bar]" = (),
        line_bars: "Sequence[LineBars]" = (),
        circle_bars: "Sequence[CircleBars]" = (),
        perimeter_bars: PerimeterBars | None = None,
        non_effective: "Sequence[NonEffective]" = (),
        cuts: "Sequence[ShearCut]" = (),
        max_edge: "Number | None" = None,
        stress_points: "Sequence[StressPoint]" = (),
        later_parts: "Sequence[SectionPart]" = (),
        title: str = "",
        no: int | None = None,
        caption: str | None = "Cross Section",
        **extra: Any,
    ) -> PolygonSection:
        """Define a freely shaped cross section from its outline.

        outline (``VERT``)
            The corners, in order, as :class:`Vertex`. AQUA closes the
            polygon, so the first corner is not repeated at the end.
        points (``SPT ... MNO 0``)
            Construction points the vertices are measured from, each a
            :class:`SectionPoint`. They are written before the polygon,
            because a reference must be declared before it is used.
        openings (``POLY O MNO 0``, ``CIRC ... MNO 0``)
            Holes: each the vertices of a polygon of no material, or a
            :class:`Circle`. A box girder's cell is one.
        material (``MNO``), rebar (``MRF``)
            What the section is made of, and what its reinforcement is made
            of.
        layers (``LAY``)
            The type of each reinforcement layer the bars name, by number:
            ``{1: "minimum"}``. See :data:`LayerType`. The manual presets
            layer 0 to ``"minimum"``.
        bars (``RF``)
            Single longitudinal bars, each a :class:`Bar`.
        line_bars (``LRF``), circle_bars (``CRF``)
            Bars along a line and round a circle: :class:`LineBars` and
            :class:`CircleBars`.
        non_effective (``NEFF``)
            Parts of the section that carry no stress of some kind, each a
            :class:`NonEffective`.
        perimeter_bars (``CURF``)
            Reinforcement spread round the outline instead. See
            :class:`PerimeterBars`.
        cuts (``CUT``)
            Shear cuts, each a :class:`ShearCut`. A shaped section wants them:
            without any, AQUA cuts through the elastic centre, which is not
            where the web is thinnest.
        max_edge (``POLY SMAX``)
            Longest edge segment in millimetres. AQUA prints stresses at the
            polygon vertices, so a long edge is worth subdividing.
        stress_points (``SPT``)
            Named points that print their stresses, each a
            :class:`StressPoint`.
        later_parts (``CS``)
            Parts that join at a later construction stage, each a
            :class:`SectionPart`: a T-beam whose web is cast first and whose
            flange after it. Everything above is then what is there from the
            start::

                hardened = stages.stage(40, "B", title="Slab hardens")
                girder = model.polygon_section(
                    outline=web, material=c40, rebar=steel,
                    later_parts=[SectionPart(hardened, flange, c30)],
                )

            The beam elements stay active throughout, and the stages give
            each load the section of its time. The parts keep plane together,
            with no slip between them. The centroid moves as the section
            grows, so place the beam by its section origin, as a line does
            by default; a moment that jumps at a stage is the normal force
            about the new centroid, and the stresses do not jump. Design it
            with :meth:`Model.stage_design`.

        The handle it returns works out its own ``height``; see
        :class:`PolygonSection`.

        **A section that varies along an axis** is one of these with a
        :class:`SectionVariable` in a coordinate. The section writes a
        ``TVAR`` for each variable it uses; an :class:`Axis` gives the
        values along the bridge with :meth:`Axis.vary`; and a structural line
        on that axis with this section makes ``Model`` interpolate it at
        every station after the mesh. Nothing else is asked for.

        Manual: ``aqua_1.pdf`` 3.36 and 3.39.
        """
        ref = SectionRef(self.ids.take("section", no))
        section = PolygonSection(
            ref,
            list(outline),
            material=material,
            rebar=rebar,
            title=title,
            bars=list(bars),
            perimeter_bars=perimeter_bars,
            cuts=list(cuts),
            max_edge=max_edge,
            extra=extra,
            points=list(points),
            layers=dict(layers or {}),
            openings=list(openings),
            non_effective=list(non_effective),
            line_bars=list(line_bars),
            circle_bars=list(circle_bars),
            stress_points=list(stress_points),
            later_parts=list(later_parts),
        )
        self.add("AQUA", section, group="section", caption=caption)
        return section
