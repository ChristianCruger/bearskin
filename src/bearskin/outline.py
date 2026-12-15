"""The outline of a cross section at a station, worked out in Python.

A section that varies along an axis is a master section whose coordinates
are formulas of section variables, measured from named points, and an axis
that gives each variable its value by station. AQUA builds the sections
after the mesh. Anything that draws the model before the run -- the viewer
-- has to do the same, and this module does, from plain values;
:mod:`bearskin.view` feeds it the records.

Three rules it implements, and where each comes from:

* **A reference** (``REFP`` and ``REFD``, ``aqua_1.pdf`` 3.36.1). A point
  alone moves the origin. A second point with no prefix measures z from it
  instead (Cartesian). ``~PT`` measures polar: y along the line to ``PT``,
  z across it, positive to the left of that line; ``+PT`` does so and scales
  y with the length of that line against the master section's, ``*PT``
  scales both. An angle in radians is a polar direction too. ``-PT`` is not
  worked out: what it does in a polar slot is not settled.
* **A variable along an axis** (``GAXV``, ``sofimshc_1.pdf`` 4.10). Each
  piece between two rows is the curve through both values that has the
  slope fixed at its start, if that row is ``D+`` or ``D*``, and at its end,
  if that row is ``D-`` or ``D*``: a straight line with neither, a parabola
  with one, a cubic with both. The manual does not say so. It is what the
  slopes SOFiMSHC prints at the plain rows agree with, and what the section
  areas AQUA prints agree with; ``tests/test_outline.py`` holds both checks.
* **Units.** A section coordinate is in millimetres. A variable given in
  metres is a thousand of them, in millimetres as it is, and a bare number
  is taken as written -- a factor, an angle in radians, or millimetres.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

#: What a coordinate may be: a number, or a CADINP expression of variables.
Term = "float | Expression"

#: Millimetres in one of each length unit a section value may carry.
MILLIMETRES = {"mm": 1.0, "cm": 10.0, "dm": 100.0, "m": 1000.0}


class Unresolved(ValueError):
    """A section this module cannot work out: a reference or a rule it does
    not implement. The caller draws nothing rather than something wrong."""


@dataclass(frozen=True)
class Expression:
    """A CADINP formula, ``#WIDTHU*#INC``, evaluated against variable values."""

    text: str

    def __call__(self, values: Mapping[str, float]) -> float:
        def name(match: re.Match[str]) -> str:
            key = match.group(1).upper()
            if key not in values:
                raise Unresolved(f"the variable #{key} has no value")
            # In brackets, or -2 substituted into #A^2 reads as -(2**2).
            return f"({float(values[key])!r})"

        source = re.sub(r"#([A-Za-z_][A-Za-z0-9_]*)", name, self.text).replace("^", "**")
        return _arithmetic(ast.parse(source, mode="eval").body)


def evaluate(term: Any, values: Mapping[str, float]) -> float:
    if isinstance(term, Expression):
        return term(values)
    return float(term)


_OPERATORS: dict[type, Any] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}

_FUNCTIONS: dict[str, Any] = {"MIN": min, "MAX": max, "ABS": abs, "SQR": math.sqrt}


def _arithmetic(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_arithmetic(node.left), _arithmetic(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_arithmetic(node.operand))
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id.upper() in _FUNCTIONS):
        return float(_FUNCTIONS[node.func.id.upper()](*map(_arithmetic, node.args)))
    raise Unresolved(f"not plain arithmetic: {ast.dump(node)}")


# --------------------------------------------------------------------------
# A variable along an axis
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    """One ``GAXV`` row: a station, a value, and its slope and type."""

    station: float
    value: float
    slope: float = 0.0
    kind: str = "POLY"


@dataclass
class Variation:
    """A variable's value along an axis. See the module docstring."""

    rows: list[Row] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.rows.sort(key=lambda row: row.station)
        unknown = {row.kind for row in self.rows} - {"POLY", "D+", "D-", "D*"}
        if unknown:
            raise Unresolved(f"GAXV TYPE {', '.join(sorted(unknown))} is not worked out")

    def at(self, station: float) -> float:
        rows = self.rows
        if station <= rows[0].station:
            return rows[0].value
        if station >= rows[-1].station:
            return rows[-1].value
        i = max(k for k in range(len(rows) - 1) if rows[k].station <= station)
        a, b = rows[i], rows[i + 1]
        length = b.station - a.station
        t = station - a.station
        start = a.slope if a.kind in ("D+", "D*") else None
        end = b.slope if b.kind in ("D-", "D*") else None
        if start is None and end is None:
            return a.value + (b.value - a.value) * t / length
        if end is None:
            assert start is not None
            c = (b.value - a.value - start * length) / length**2
            return a.value + start * t + c * t * t
        if start is None:
            u = t - length
            c = (a.value - b.value + end * length) / length**2
            return b.value + end * u + c * u * u
        # Cubic Hermite through both values with both slopes.
        x = t / length
        h00, h10 = 2 * x**3 - 3 * x**2 + 1, x**3 - 2 * x**2 + x
        h01, h11 = -2 * x**3 + 3 * x**2, x**3 - x**2
        return (h00 * a.value + h10 * length * start
                + h01 * b.value + h11 * length * end)


# --------------------------------------------------------------------------
# A section
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Spot:
    """A position in a section: y and z, measured from a reference.

    reference is a point's name. direction is a point's name with its
    prefix -- ``"~OR"``, ``"+OR"``, ``"*OR"``, a bare ``"OR"`` -- or an
    angle in radians, as a number or an :class:`Expression`.
    """

    y: Any = 0.0
    z: Any = 0.0
    name: str | None = None
    reference: str | None = None
    direction: Any = None
    #: The fillet of a vertex (``VERT TYPE TP``); negative, a chamfer.
    radius: Any = None


@dataclass(frozen=True)
class Circle:
    centre: Spot
    radius: Any
    radius_point: str | None = None


@dataclass(frozen=True)
class Outline:
    """A section worked out: its outer polygon, its holes, its circles."""

    outer: list[tuple[float, float]]
    holes: list[list[tuple[float, float]]]
    circles: list[tuple[float, float, float]]

    @property
    def area(self) -> float:
        """The area of concrete, in mm2: the outer polygon less its holes."""
        return (abs(_shoelace(self.outer)) - sum(abs(_shoelace(h)) for h in self.holes)
                - sum(math.pi * r * r for _, _, r in self.circles))

    @property
    def centroid(self) -> tuple[float, float]:
        """The centroid of the concrete, in mm."""
        pieces = [(abs(_shoelace(self.outer)), _middle(self.outer)),
                  *((-abs(_shoelace(h)), _middle(h)) for h in self.holes),
                  *((-math.pi * r * r, (y, z)) for y, z, r in self.circles)]
        total = sum(area for area, _ in pieces)
        if total <= 0:
            raise Unresolved("no area")
        return (sum(a * m[0] for a, m in pieces) / total, sum(a * m[1] for a, m in pieces) / total)


@dataclass
class Shape:
    """A master section, as its records give it.

    defaults are the variables' values in the master section, already in the
    units of the coordinates that use them (see the module docstring).
    """

    defaults: dict[str, float] = field(default_factory=dict)
    points: list[Spot] = field(default_factory=list)
    outer: list[Spot] = field(default_factory=list)
    holes: list[list[Spot]] = field(default_factory=list)
    circles: list[Circle] = field(default_factory=list)

    @property
    def varies(self) -> bool:
        return bool(self.defaults)

    def at(self, values: Mapping[str, float] | None = None) -> Outline:
        """The outline with some variables changed; the rest keep their
        master values."""
        master = self._place(self.defaults, None)
        current = {**self.defaults, **{k.upper(): v for k, v in (values or {}).items()}}
        placed = self._place(current, master)
        return Outline(
            self._ring(self.outer, current, placed),
            [self._ring(hole, current, placed) for hole in self.holes],
            [(*placed[id(c.centre)], self._radius(c, current, placed))
             for c in self.circles],
        )

    @staticmethod
    def _ring(spots: list[Spot], values: Mapping[str, float],
              placed: dict[Any, tuple[float, float]]) -> list[tuple[float, float]]:
        """A polygon's corners, its rounded ones as short pieces."""
        corners = [placed[id(spot)] for spot in spots]
        out: list[tuple[float, float]] = []
        for i, spot in enumerate(spots):
            radius = 0.0 if spot.radius is None else evaluate(spot.radius, values)
            before, after = corners[i - 1], corners[(i + 1) % len(corners)]
            out += _fillet(before, corners[i], after, radius) if radius else [corners[i]]
        return out

    def _radius(self, circle: Circle, values: Mapping[str, float],
                placed: dict[Any, tuple[float, float]]) -> float:
        if circle.radius_point is not None:
            other = placed.get(circle.radius_point)
            if other is None:
                raise Unresolved(f"no point {circle.radius_point} for a radius")
            return math.dist(placed[id(circle.centre)], other)
        return evaluate(circle.radius, values)

    def _place(self, values: Mapping[str, float],
               master: dict[Any, tuple[float, float]] | None) -> dict[Any, tuple[float, float]]:
        """Every spot's (y, z), keyed by id and, for a named one, by name."""
        placed: dict[Any, tuple[float, float]] = {}
        spots = [*self.points, *self.outer, *(s for h in self.holes for s in h),
                 *(c.centre for c in self.circles)]
        for spot in spots:
            where = self._spot(spot, values, placed, master)
            placed[id(spot)] = where
            if spot.name is not None:
                # The first of two points of one name counts (aqua_1.pdf 3.36.1).
                placed.setdefault(spot.name, where)
        return placed

    def _spot(self, spot: Spot, values: Mapping[str, float],
              placed: dict[Any, tuple[float, float]],
              master: dict[Any, tuple[float, float]] | None) -> tuple[float, float]:
        y, z = evaluate(spot.y, values), evaluate(spot.z, values)
        if spot.reference is None:
            return (y, z)
        origin = self._named(spot.reference, placed)
        direction = spot.direction
        if direction is None:
            return (origin[0] + y, origin[1] + z)
        if not isinstance(direction, str):
            angle = evaluate(direction, values)
            u = (math.cos(angle), math.sin(angle))
            return _polar(origin, u, y, z)
        prefix, name = (direction[0], direction[1:]) if direction[0] in "~+*-" else ("", direction)
        target = self._named(name, placed)
        if prefix == "":
            return (origin[0] + y, target[1] + z)
        if prefix == "-":
            raise Unresolved(f"a mirrored reference -{name} is not worked out")
        length = math.dist(origin, target)
        if length == 0:
            raise Unresolved(f"{spot.reference} and {name} coincide: no direction")
        u = ((target[0] - origin[0]) / length, (target[1] - origin[1]) / length)
        if prefix in "+*":
            if master is None:
                scale = 1.0
            else:
                before = math.dist(self._named(spot.reference, master), self._named(name, master))
                scale = length / before if before else 1.0
            y *= scale
            if prefix == "*":
                z *= scale
        return _polar(origin, u, y, z)

    @staticmethod
    def _named(name: str, placed: dict[Any, tuple[float, float]]) -> tuple[float, float]:
        if name not in placed:
            raise Unresolved(f"no point named {name} before it is used")
        return placed[name]


def _polar(origin: tuple[float, float], u: tuple[float, float], y: float, z: float) -> tuple[float, float]:
    """y along u, z across it: v is u turned by a quarter, (-u_z, u_y)."""
    v = (-u[1], u[0])
    return (origin[0] + y * u[0] + z * v[0], origin[1] + y * u[1] + z * v[1])


#: Pieces a fillet is drawn in: always as many, so the rings of a section at
#: two stations have their corners in common.
FILLET_PIECES = 8


def _fillet(before: tuple[float, float], corner: tuple[float, float],
            after: tuple[float, float], radius: float) -> list[tuple[float, float]]:
    """The corner rounded by a radius, or cut off at a distance if negative."""
    a, b = math.dist(corner, before), math.dist(corner, after)
    if not a or not b:
        return [corner]
    u = ((before[0] - corner[0]) / a, (before[1] - corner[1]) / a)
    v = ((after[0] - corner[0]) / b, (after[1] - corner[1]) / b)
    angle = math.acos(max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1])))
    if angle < 1e-6 or math.pi - angle < 1e-6:
        return [corner]  # no corner to round
    reach = -radius if radius < 0 else radius / math.tan(angle / 2)
    start = (corner[0] + reach * u[0], corner[1] + reach * u[1])
    end = (corner[0] + reach * v[0], corner[1] + reach * v[1])
    if radius < 0:
        return [start, end]
    # The centre is on the bisector, and the arc goes the short way round.
    half = math.hypot(u[0] + v[0], u[1] + v[1])
    far = radius / math.sin(angle / 2)
    centre = (corner[0] + far * (u[0] + v[0]) / half, corner[1] + far * (u[1] + v[1]) / half)
    first = math.atan2(start[1] - centre[1], start[0] - centre[0])
    turn = math.atan2(end[1] - centre[1], end[0] - centre[0]) - first
    turn = (turn + math.pi) % (2 * math.pi) - math.pi
    return [(centre[0] + radius * math.cos(first + turn * k / FILLET_PIECES),
             centre[1] + radius * math.sin(first + turn * k / FILLET_PIECES))
            for k in range(FILLET_PIECES + 1)]


def _shoelace(polygon: list[tuple[float, float]]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1]
               for a, b in zip(polygon, polygon[1:] + polygon[:1])) / 2


def _middle(polygon: list[tuple[float, float]]) -> tuple[float, float]:
    """The centroid of a polygon."""
    doubled = 2 * _shoelace(polygon)
    if not doubled:
        raise Unresolved("no area")
    edges = [(a, b, a[0] * b[1] - b[0] * a[1])
             for a, b in zip(polygon, polygon[1:] + polygon[:1])]
    return (sum((a[0] + b[0]) * c for a, b, c in edges) / (3 * doubled),
            sum((a[1] + b[1]) * c for a, b, c in edges) / (3 * doubled))
