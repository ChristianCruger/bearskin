"""The outlines of rolled steel shapes, for the viewer and for a height.

A deck names a profile and AQUA looks its dimensions up in its own tables.
bearskin must not copy those, so this module has the published nominal
dimensions of the common European shapes (EN 10365), and works the tubes,
angles and bars out from their designation.
``tests/test_profile_section.py`` compares every size with the area, the
inertias and the centroid AQUA computes.

Dimensions are in mm. y and z are those of the section: z points down, and a
channel or an angle has its back at y = 0 and opens towards negative y.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Profile:
    """An outline: corners as y, z and the radius they are rounded by."""

    height: float
    width: float
    outer: list[tuple[float, float, float]]
    hole: list[tuple[float, float, float]] = field(default_factory=list)
    #: Where AQUA puts the origin unless REF says otherwise.
    origin: tuple[float, float] = (0.0, 0.0)
    #: Symmetric both ways, so its centroid and shear centre are one point.
    symmetric: bool = True


def _table(text: str) -> dict[float, tuple[float, ...]]:
    rows = [[float(word) for word in row.split()] for row in text.split(",")]
    return {row[0]: tuple(row[1:]) for row in rows}


#: size: height, width, web, flange, root radius.
_I_SHAPES = {
    "HEA": _table(
        "100 96 100 5 8 12, 120 114 120 5 8 12, 140 133 140 5.5 8.5 12,"
        "160 152 160 6 9 15, 180 171 180 6 9.5 15, 200 190 200 6.5 10 18,"
        "220 210 220 7 11 18, 240 230 240 7.5 12 21, 260 250 260 7.5 12.5 24,"
        "280 270 280 8 13 24, 300 290 300 8.5 14 27, 320 310 300 9 15.5 27,"
        "340 330 300 9.5 16.5 27, 360 350 300 10 17.5 27, 400 390 300 11 19 27,"
        "450 440 300 11.5 21 27, 500 490 300 12 23 27, 550 540 300 12.5 24 27,"
        "600 590 300 13 25 27, 650 640 300 13.5 26 27, 700 690 300 14.5 27 27,"
        "800 790 300 15 28 30, 900 890 300 16 30 30, 1000 990 300 16.5 31 30"
    ),
    "HEB": _table(
        "100 100 100 6 10 12, 120 120 120 6.5 11 12, 140 140 140 7 12 12,"
        "160 160 160 8 13 15, 180 180 180 8.5 14 15, 200 200 200 9 15 18,"
        "220 220 220 9.5 16 18, 240 240 240 10 17 21, 260 260 260 10 17.5 24,"
        "280 280 280 10.5 18 24, 300 300 300 11 19 27, 320 320 300 11.5 20.5 27,"
        "340 340 300 12 21.5 27, 360 360 300 12.5 22.5 27, 400 400 300 13.5 24 27,"
        "450 450 300 14 26 27, 500 500 300 14.5 28 27, 550 550 300 15 29 27,"
        "600 600 300 15.5 30 27, 650 650 300 16 31 27, 700 700 300 17 32 27,"
        "800 800 300 17.5 33 30, 900 900 300 18.5 35 30, 1000 1000 300 19 36 30"
    ),
    "HEM": _table(
        "100 120 106 12 20 12, 120 140 126 12.5 21 12, 140 160 146 13 22 12,"
        "160 180 166 14 23 15, 180 200 186 14.5 24 15, 200 220 206 15 25 18,"
        "220 240 226 15.5 26 18, 240 270 248 18 32 21, 260 290 268 18 32.5 24,"
        "280 310 288 18.5 33 24, 300 340 310 21 39 27, 320 359 309 21 40 27,"
        "340 377 309 21 40 27, 360 395 308 21 40 27, 400 432 307 21 40 27,"
        "450 478 307 21 40 27, 500 524 306 21 40 27, 550 572 306 21 40 27,"
        "600 620 305 21 40 27, 650 668 305 21 40 27, 700 716 304 21 40 27,"
        "800 814 303 21 40 30, 900 910 302 21 40 30, 1000 1008 302 21 40 30"
    ),
    "IPE": _table(
        "80 80 46 3.8 5.2 5, 100 100 55 4.1 5.7 7, 120 120 64 4.4 6.3 7,"
        "140 140 73 4.7 6.9 7, 160 160 82 5 7.4 9, 180 180 91 5.3 8 9,"
        "200 200 100 5.6 8.5 12, 220 220 110 5.9 9.2 12, 240 240 120 6.2 9.8 15,"
        "270 270 135 6.6 10.2 15, 300 300 150 7.1 10.7 15, 330 330 160 7.5 11.5 18,"
        "360 360 170 8 12.7 18, 400 400 180 8.6 13.5 21, 450 450 190 9.4 14.6 21,"
        "500 500 200 10.2 16 21, 550 550 210 11.1 17.2 24, 600 600 220 12 19 24"
    ),
}

#: size: height, width, web, flange, root radius.
_CHANNELS = {
    "UPE": _table(
        "80 80 50 4 7 10, 100 100 55 4.5 7.5 10, 120 120 60 5 8 12,"
        "140 140 65 5 9 12, 160 160 70 5.5 9.5 12, 180 180 75 5.5 10.5 12,"
        "200 200 80 6 11 13, 220 220 85 6.5 12 13, 240 240 90 7 12.5 15,"
        "270 270 95 7.5 13.5 15, 300 300 100 9.5 15 15, 330 330 105 11 16 18,"
        "360 360 110 12 17 18, 400 400 115 13.5 18 18"
    ),
}

#: Sides a round outline is drawn with.
ROUND_SIDES = 48


def profile(kind: str, *sizes: float | str) -> Profile | None:
    """The outline of a profile, or ``None`` for one this module does not know.

    kind and sizes are ``PROF``'s ``TYPE`` and ``Z1`` to ``Z3``.
    """
    kind = kind.upper()
    if kind == "HE" and len(sizes) == 2 and str(sizes[1]).upper() in ("A", "B", "M"):
        kind, sizes = f"HE{sizes[1]}".upper(), sizes[:1]
    numbers = [float(size) for size in sizes if not isinstance(size, str)]
    if len(numbers) != len(sizes) or not numbers or min(numbers) <= 0:
        return None
    if kind in _I_SHAPES or kind in _CHANNELS:
        row = {**_I_SHAPES, **_CHANNELS}[kind].get(numbers[0])
        if row is None or len(numbers) != 1:
            return None
        return (_i_shape if kind in _I_SHAPES else _channel)(*row)
    if kind in ("RHS", "RHSC", "SH"):
        if len(numbers) == 2:
            numbers.insert(0, numbers[0])
        return _rectangular_tube(*numbers, cold=kind == "RHSC") if len(numbers) == 3 else None
    if kind in ("CHS", "CHSC") and len(numbers) == 2:
        d, t = numbers
        return Profile(d, d, _round(d), _round(d - 2 * t)) if 2 * t < d else None
    if kind == "L":
        if len(numbers) == 2:
            numbers.insert(0, numbers[0])
        return _angle(*numbers) if len(numbers) == 3 and numbers[2] < min(numbers[:2]) else None
    if kind == "BAR" and len(numbers) == 1:
        return Profile(numbers[0], numbers[0], _round(numbers[0]))
    if kind == "BARQ" and len(numbers) == 1:
        return Profile(numbers[0], numbers[0], _box(numbers[0], numbers[0], 0))
    if kind == "BARF" and len(numbers) == 2:
        return Profile(numbers[1], numbers[0], _box(numbers[1], numbers[0], 0))
    return None


def _i_shape(h: float, b: float, web: float, flange: float, r: float) -> Profile:
    top, inner = -h / 2, -h / 2 + flange
    right = [(b / 2, top, 0.0), (b / 2, inner, 0.0), (web / 2, inner, r),
             (web / 2, -inner, r), (b / 2, -inner, 0.0), (b / 2, -top, 0.0)]
    return Profile(h, b, right + [(-y, -z, radius) for y, z, radius in right])


def _channel(h: float, b: float, web: float, flange: float, r: float) -> Profile:
    inner = h / 2 - flange
    return Profile(h, b, [
        (0.0, -h / 2, 0.0), (-b, -h / 2, 0.0), (-b, -inner, 0.0), (-web, -inner, r),
        (-web, inner, r), (-b, inner, 0.0), (-b, h / 2, 0.0), (0.0, h / 2, 0.0),
    ], symmetric=False)


def _angle(h: float, b: float, t: float) -> Profile:
    """An angle with sharp corners: its radii are not in the designation."""
    return Profile(h, b, [
        (0.0, 0.0, 0.0), (0.0, -h, 0.0), (-t, -h, 0.0),
        (-t, -t, 0.0), (-b, -t, 0.0), (-b, 0.0, 0.0),
    ], symmetric=False)


def _rectangular_tube(h: float, b: float, t: float, *, cold: bool) -> Profile | None:
    """EN 10210-2, or EN 10219-2 if cold formed: the nominal corner radii."""
    if 2 * t >= min(h, b):
        return None
    outer = 1.5 if not cold else 2.0 if t <= 6 else 2.5 if t <= 10 else 3.0
    inner = outer - (0.5 if not cold else 1.0)
    limit = min(h, b) / 2 - t
    return Profile(h, b, _box(h, b, min(outer * t, limit + t) * 0.999),
                   _box(h - 2 * t, b - 2 * t, min(inner * t, limit) * 0.999))


def _box(h: float, b: float, r: float) -> list[tuple[float, float, float]]:
    return [(b / 2, -h / 2, r), (b / 2, h / 2, r), (-b / 2, h / 2, r), (-b / 2, -h / 2, r)]


def _round(d: float) -> list[tuple[float, float, float]]:
    """A polygon of the area of the circle, so a thin tube keeps its area."""
    step = 2 * math.pi / ROUND_SIDES
    r = d / 2 * math.sqrt(step / math.sin(step))
    return [(r * math.cos(k * step), r * math.sin(k * step), 0.0) for k in range(ROUND_SIDES)]
