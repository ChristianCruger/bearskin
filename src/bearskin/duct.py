"""The curve of a post-tensioning duct, worked out in Python.

A duct is given by a few points beside a reference axis, and TENDON fits
the curve when the deck runs. Anything that draws the model before the run
-- the viewer -- has to do the same, and this module does, from plain
numbers; :mod:`bearskin.view` feeds it the records.

What it implements. The TENDON manual says only that "a spline" is fitted,
so all of it was measured on SOFiSTiK 2027, on the curves it stores in the
database, and ``tests/test_duct.py`` compares the two again:

* **The spline** (``PTUV``) is two curves over the station, one for y and one
  for z, each through the points that give that coordinate. It is cubic
  between two points, and **not** the usual spline of continuous curvature:
  the slope at a point that gives none is the mean of the slopes of the two
  chords beside it, the shorter chord counting more. At a free end the
  curvature is zero. A straight length keeps the slope of its point.
* **A radius** (``RV``, ``RH``) is an arc on its point, level with the mean
  of the two chords. It reaches as far as makes its ends parallel to the
  chords, or as far as ``RL`` says. A slope given there has no effect on it.
* **The frame.** x is along the axis, y level, z down; on a vertical axis z
  is global -X, or +X where gravity acts along -Z.

A station before the start or after the end of the axis counts as that end.

Manual: ``tendon_1.pdf`` 2.1.2 and 3.7.5.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from typing import Sequence

Vector = tuple[float, float, float]

#: Arc pieces a radius is drawn in.
ARC_PIECES = 4

#: The cosine of the sharpest turn between two pieces of a reference axis
#: that is still a curve, and not a corner.
_CURVE = math.cos(math.radians(5.0))


class Unplaced(ValueError):
    """A duct whose curve this module does not work out."""


@dataclass(frozen=True)
class Fix:
    """One value a curve passes through, at a station, all in metres."""

    station: float
    value: float
    slope: float | None = None
    straight_before: float = 0.0
    straight_after: float = 0.0
    radius: float | None = None
    radius_length: float | None = None


class Curve:
    """One coordinate of a duct over the station: cubic pieces."""

    def __init__(self, fixes: Sequence[Fix]) -> None:
        self._s: list[float] = []
        self._v: list[float] = []
        self._m: list[float] = []
        if len(fixes) < 2:
            # TENDON takes no notice of a coordinate given at one point alone.
            fixes = [Fix(0.0, 0.0)]
        if any(b.station - a.station <= 0 for a, b in zip(fixes, fixes[1:])):
            raise Unplaced("its points are not in order along the axis")
        slopes = _slopes(fixes)
        last = len(fixes) - 1
        for index, (fix, slope) in enumerate(zip(fixes, slopes)):
            if fix.radius and 0 < index < last:
                self._arc(fixes[index - 1], fix, fixes[index + 1])
                continue
            for offset in (-fix.straight_before, 0.0, fix.straight_after):
                # An end has no duct beyond it to keep straight.
                beyond = (index == 0 and offset < 0) or (index == last and offset > 0)
                if not beyond:
                    self._add(fix.station + offset, fix.value + slope * offset, slope)
        if any(b <= a for a, b in zip(self._s, self._s[1:])):
            raise Unplaced("the straights or the radii of two points overlap")

    def _add(self, station: float, value: float, slope: float) -> None:
        if self._s and abs(station - self._s[-1]) <= 1e-9:
            if abs(value - self._v[-1]) > 1e-9 or abs(slope - self._m[-1]) > 1e-9:
                raise Unplaced("the straights or the radii of two points overlap")
            return
        self._s.append(station)
        self._v.append(value)
        self._m.append(slope)

    def _arc(self, before: Fix, fix: Fix, after: Fix) -> None:
        assert fix.radius is not None
        radius = abs(fix.radius)
        first = math.atan(_chord(before, fix))
        second = math.atan(_chord(fix, after))
        middle, half = (first + second) / 2, (second - first) / 2
        if abs(half) < 1e-9:  # nothing to round
            self._add(fix.station, fix.value, math.tan(middle))
            return
        bend = math.copysign(radius, half)
        if fix.radius_length:
            half = math.copysign(fix.radius_length / (2 * radius), half)
        if abs(middle) + abs(half) >= math.pi / 2:
            raise Unplaced("an arc turns back on itself")
        for piece in range(ARC_PIECES + 1):
            angle = middle + half * (2 * piece / ARC_PIECES - 1)
            self._add(
                fix.station + bend * (math.sin(angle) - math.sin(middle)),
                fix.value - bend * (math.cos(angle) - math.cos(middle)),
                math.tan(angle),
            )

    @property
    def stations(self) -> Sequence[float]:
        """Where one piece of the curve ends and the next starts."""
        return self._s

    def at(self, station: float) -> float:
        s, v, m = self._s, self._v, self._m
        # Past either end TENDON keeps the value, whatever the slope.
        if station <= s[0]:
            return v[0]
        if station >= s[-1]:
            return v[-1]
        i = bisect.bisect_right(s, station) - 1
        h = s[i + 1] - s[i]
        t = (station - s[i]) / h
        return (
            (2 * t**3 - 3 * t**2 + 1) * v[i] + (t**3 - 2 * t**2 + t) * h * m[i]
            + (3 * t**2 - 2 * t**3) * v[i + 1] + (t**3 - t**2) * h * m[i + 1]
        )


def _chord(a: Fix, b: Fix) -> float:
    return (b.value - a.value) / (b.station - a.station)


def _slopes(fixes: Sequence[Fix]) -> list[float]:
    """The slope at each point: the one given, or TENDON's."""
    known = [fix.slope for fix in fixes]
    if len(fixes) == 1:
        return [0.0]
    chords = [_chord(a, b) for a, b in zip(fixes, fixes[1:])]
    for i in range(1, len(fixes) - 1):
        if known[i] is None:
            left = fixes[i].station - fixes[i - 1].station
            right = fixes[i + 1].station - fixes[i].station
            known[i] = (chords[i - 1] * right + chords[i] * left) / (left + right)
    if len(fixes) == 2:  # a free end takes the slope of the chord
        return [chords[0] if slope is None else slope for slope in known]
    # No curvature at a free end.
    second, last_but_one = known[1], known[-2]
    if known[0] is None:
        assert second is not None
        known[0] = (3 * chords[0] - second) / 2
    if known[-1] is None:
        assert last_but_one is not None
        known[-1] = (3 * chords[-1] - last_but_one) / 2
    return [slope for slope in known if slope is not None]


@dataclass
class Reference:
    """The reference axis of a duct: the points it runs through.

    down is +1 when gravity acts along +Z, as SOFiSTiK has it by default,
    and -1 when it acts along -Z.
    """

    points: Sequence[Vector]
    down: int = 1
    stations: list[float] = field(init=False)

    def __post_init__(self) -> None:
        kept: list[Vector] = []
        for point in self.points:
            if not kept or math.dist(point, kept[-1]) > 1e-9:
                kept.append(point)
        if len(kept) < 2:
            raise Unplaced("its reference axis has no length")
        self.points = kept
        self.stations = [0.0]
        for a, b in zip(kept, kept[1:]):
            self.stations.append(self.stations[-1] + math.dist(a, b))
        along = [_unit(_minus(b, a)) for a, b in zip(kept, kept[1:])]
        # The tangent at both ends of each piece: turning steadily along a
        # curve drawn in short pieces, and turning at once at a corner.
        self._tangents = [(
            _unit(_plus(along[i - 1], t)) if i and _dot(along[i - 1], t) > _CURVE else t,
            _unit(_plus(t, along[i + 1]))
            if i + 1 < len(along) and _dot(t, along[i + 1]) > _CURVE else t,
        ) for i, t in enumerate(along)]

    @property
    def length(self) -> float:
        return self.stations[-1]

    def clamp(self, station: float) -> float:
        return min(max(station, 0.0), self.length)

    def place(self, station: float, y: float, z: float) -> Vector:
        """The point beside a station of the axis, in global coordinates."""
        station = self.clamp(station)
        i = min(bisect.bisect_right(self.stations, station) - 1, len(self.points) - 2)
        t = (station - self.stations[i]) / (self.stations[i + 1] - self.stations[i])
        a, b = self.points[i], self.points[i + 1]
        first, second = self._tangents[i]
        origin = _plus(_times(a, 1 - t), _times(b, t))
        x = _unit(_plus(_times(first, 1 - t), _times(second, t)))
        # Level, and then down: y is level on a vertical axis too.
        level = _cross((0.0, 0.0, float(self.down)), x)
        side = _unit(level) if math.hypot(*level) > 1e-3 else _unit(
            _cross((-float(self.down), 0.0, 0.0), x))
        return _plus(origin, _plus(_times(side, y), _times(_cross(x, side), z)))


@dataclass
class Spline:
    """A draped duct (``PTUV``)."""

    axis: Reference
    y: Curve
    z: Curve

    def path(self, start: float, end: float) -> list[Vector]:
        """Points along the duct from one station to another."""
        count = max(1, math.ceil((end - start) / max(0.25, (end - start) / 200)))
        at = {start + (end - start) * i / count for i in range(count + 1)}
        # The points of the duct too, and the corners of an axis that has some.
        corners = self.axis.stations if len(self.axis.stations) < 50 else []
        at.update(s for s in (*self.y.stations, *self.z.stations, *corners) if start < s < end)
        return [self.axis.place(s, self.y.at(s), self.z.at(s)) for s in sorted(at)]


@dataclass
class Polygon:
    """A duct with corners (``PTSV``), straight between them whatever the axis
    does. The blocks that round the corners are left out: they move the duct
    by millimetres."""

    axis: Reference
    corners: Sequence[tuple[float, float, float]]  # station, y, z

    def path(self, start: float, end: float) -> list[Vector]:
        at = [self.axis.place(*corner) for corner in self.corners]
        stations = [corner[0] for corner in self.corners]

        def point(station: float) -> Vector:
            i = min(max(bisect.bisect_right(stations, station) - 1, 0), len(at) - 2)
            t = (station - stations[i]) / (stations[i + 1] - stations[i])
            return _plus(_times(at[i], 1 - t), _times(at[i + 1], t))

        between = [p for s, p in zip(stations, at) if start < s < end]
        return [point(start), *between, point(end)]


def spline(
    axis: Reference, y: Sequence[Fix], z: Sequence[Fix]
) -> Spline:
    """The duct through the given y and z beside an axis."""
    return Spline(axis, Curve(y), Curve(z))


def polygon(axis: Reference, corners: Sequence[tuple[float, float, float]]) -> Polygon:
    """The duct with the given corners, each a station, y and z."""
    if any(b[0] - a[0] <= 0 for a, b in zip(corners, corners[1:])):
        raise Unplaced("its points are not in order along the axis")
    return Polygon(axis, corners)


def _plus(a: Vector, b: Vector) -> Vector:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _minus(a: Vector, b: Vector) -> Vector:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _times(a: Vector, by: float) -> Vector:
    return (a[0] * by, a[1] * by, a[2] * by)


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vector, b: Vector) -> Vector:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: Vector) -> Vector:
    return _times(a, 1 / math.hypot(*a))
