"""The geometry of an axis, worked out in Python: plan, elevation and frames.

SOFiMSHC places a point on an axis by its station, and a point in a
placement's coordinate system by local coordinates. Neither record holds a
global position, so anything that draws a model before it runs -- the viewer
-- has to do what SOFiMSHC does. This module does it, from plain numbers;
:mod:`bearskin.view` feeds it the records.

What it implements, and how each was checked:

* **The plan** (``GAXA``): a start, a heading, and segments of a length with
  a curvature that changes linearly along each -- zero for a straight,
  constant for an arc, from one to the other for a clothoid. A positive
  radius turns towards +Y when Z points down and towards -Y when Z points up:
  "right", seen against gravity. Both signs were run.
* **The elevation** (``GAXH``): heights at stations, joined by straight
  grades, each corner rounded by a parabola of the given radius over a
  tangent length ``R * |g1 - g2| / 2``. A height is positive against
  gravity.
* **Frames.** A placement's frame (``COOR GAXP``) is level: x along the
  plan tangent, z along gravity, y = z cross x. An offset from the axis
  itself (``SPT REF AX SX SY SZ``) uses a frame turned with the gradient.

``tests/test_alignment.py`` compares every node SOFiSTiK stores for
``examples/alignment.py`` -- along the clothoids, the arc and the vertical
curve, and the bearings in their placement frames -- with this module.

Manual: ``sofimshc_1.pdf`` 4.3 (``GAXA``), 4.4 (``GAXH``), 3.10 (``COOR``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

Vector = tuple[float, float, float]


@dataclass(frozen=True)
class Segment:
    """A piece of the plan: a length, and the radius at each end.

    ``None`` is a straight end, as CADINP's radius 0 is. A segment with the
    same radius at both ends is an arc; with different ones, a clothoid.
    """

    length: float
    start_radius: float | None = None
    end_radius: float | None = None


@dataclass(frozen=True)
class Height:
    """One tangent point of the elevation: a station, a height, a radius."""

    station: float
    height: float
    radius: float | None = None


@dataclass
class Alignment:
    """An axis: where each station is, in plan and in height.

    start and heading place the axis at its first station, in metres and
    radians from global X. down is +1 when gravity points along +Z (the
    SOFiSTiK default), -1 when it points along -Z.
    """

    start: tuple[float, float] = (0.0, 0.0)
    heading: float = 0.0
    station: float = 0.0
    down: int = 1
    segments: list[Segment] = field(default_factory=list)
    heights: list[Height] = field(default_factory=list)

    # -- the plan ----------------------------------------------------------

    @property
    def end(self) -> float:
        """The last station of the plan."""
        return self.station + sum(segment.length for segment in self.segments)

    def plan(self, station: float) -> tuple[float, float, float]:
        """x, y and the heading at a station."""
        if not self.station - 1e-9 <= station <= self.end + 1e-9:
            raise ValueError(
                f"station {station} is off the axis, which runs from "
                f"{self.station} to {self.end}"
            )
        x, y = self.start
        heading = self.heading
        left = station - self.station
        for segment in self.segments:
            run = min(left, segment.length)
            x, y, heading = self._along(segment, x, y, heading, run)
            left -= run
            if left <= 1e-12:
                break
        return x, y, heading

    def _along(
        self, segment: Segment, x: float, y: float, heading: float, run: float
    ) -> tuple[float, float, float]:
        """Walk run metres into segment, by Simpson's rule on the heading."""
        k0 = self._curvature(segment.start_radius)
        k1 = self._curvature(segment.end_radius)
        rate = (k1 - k0) / segment.length

        def angle(s: float) -> float:
            return heading + k0 * s + rate * s * s / 2

        if run <= 0:
            return x, y, heading
        steps = max(8, 2 * math.ceil(run / 0.05))
        h = run / steps
        cx = sy = 0.0
        for i in range(steps + 1):
            weight = 1 if i in (0, steps) else (4 if i % 2 else 2)
            a = angle(i * h)
            cx += weight * math.cos(a)
            sy += weight * math.sin(a)
        return x + cx * h / 3, y + sy * h / 3, angle(run)

    def _curvature(self, radius: float | None) -> float:
        """Signed curvature: a positive radius turns right, seen against
        gravity, which is towards +Y when Z points down."""
        return 0.0 if not radius else self.down / radius

    # -- the elevation -------------------------------------------------------

    def height(self, station: float) -> float:
        """The height of the axis at a station, positive against gravity."""
        points = self.heights
        if not points:
            return 0.0
        if len(points) == 1:
            return points[0].height
        grades = [
            (b.height - a.height) / (b.station - a.station)
            for a, b in zip(points, points[1:])
        ]
        # Inside a vertical curve: the parabola tangent to both grades.
        for i in range(1, len(points) - 1):
            ip = points[i]
            if not ip.radius:
                continue
            g1, g2 = grades[i - 1], grades[i]
            tangent = ip.radius * abs(g1 - g2) / 2
            if tangent <= 0:
                continue  # no change of grade: the curve is the straight grade
            if abs(station - ip.station) <= tangent:
                start = ip.station - tangent
                t = station - start
                return ip.height - g1 * tangent + g1 * t + (g2 - g1) * t * t / (4 * tangent)
        # On a grade, extended past either end.
        index = 0
        while index < len(grades) - 1 and station > points[index + 1].station:
            index += 1
        a = points[index]
        return a.height + grades[index] * (station - a.station)

    def grade(self, station: float, step: float = 1e-4) -> float:
        """dh/ds at a station, by a central difference."""
        return (self.height(station + step) - self.height(station - step)) / (2 * step)

    # -- points and frames ---------------------------------------------------

    def point(self, station: float) -> Vector:
        """The global position of a station."""
        x, y, _ = self.plan(station)
        return (x, y, -self.down * self.height(station))

    def level_frame(self, station: float) -> tuple[Vector, Vector, Vector, Vector]:
        """Origin, x, y, z of a placement's frame (``COOR GAXP``): level,
        x along the plan tangent, z along gravity, y = z cross x."""
        origin = self.point(station)
        _, _, heading = self.plan(station)
        x = (math.cos(heading), math.sin(heading), 0.0)
        z = (0.0, 0.0, float(self.down))
        return origin, x, _cross(z, x), z

    def axis_frame(self, station: float) -> tuple[Vector, Vector, Vector, Vector]:
        """Origin, x, y, z of the axis's own frame (``SPT REF AX``): x along
        the tangent in space, so climbing with the grade; y level, as in the
        placement's frame; z = x cross y."""
        origin, level_x, y, _ = self.level_frame(station)
        rise = -self.down * self.grade(station)
        length = math.hypot(1.0, rise)
        x = (level_x[0] / length, level_x[1] / length, rise / length)
        return origin, x, y, _cross(x, y)

    def local(self, frame: tuple[Vector, Vector, Vector, Vector], at: Vector) -> Vector:
        """A point given in a frame's local coordinates, in global ones."""
        origin, x, y, z = frame
        return tuple(  # type: ignore[return-value]
            origin[k] + at[0] * x[k] + at[1] * y[k] + at[2] * z[k] for k in range(3)
        )

    def polyline(self, start: float | None = None, end: float | None = None,
                 step: float = 0.5) -> list[Vector]:
        """Points along the axis, at most step apart, both ends included."""
        a = self.station if start is None else start
        b = self.end if end is None else end
        count = max(1, math.ceil(abs(b - a) / step))
        return [self.point(a + (b - a) * i / count) for i in range(count + 1)]


def _cross(a: Vector, b: Vector) -> Vector:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
