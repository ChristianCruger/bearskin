"""See the structural geometry a model script describes, before SOFiSTiK runs.

Every ``SPT`` record holds its ``X Y Z``, every ``SLN`` its two points and
every ``SAR`` its boundary, as :class:`~bearskin.emit.Record` objects in the
deck. Reading them is walking our own data structure, as :mod:`bearskin.check`
does, not parsing CADINP. So the geometry can be drawn the moment ``build``
returns::

    python -m bearskin.view examples/quad_tbeam.py --once scene.html
    python -m bearskin.view examples/integral_bridge --once bridge.html

:func:`scene` maps a deck to a small JSON document, and :func:`page` puts that
in one HTML file that draws it with three.js: orbit, a toggle per group, the
loads of one load case at a time as arrows, and a tap on an object that names
the Python line which declared it.

What it cannot show, and says so on the page:

- **The mesh.** SOFiMSHC makes the elements, after this has drawn. The page
  answers "is the model I described the one I meant", not "did it mesh well".
  Elements a model gives itself in SOFiMSHA -- ``NODE``, ``BEAM``, ``QUAD``,
  ``BRIC`` and ``SPRI`` -- are drawn, and a spring is coloured by its
  stiffness.
- **Results.** Those are in the CDB, which bearskin does not read.
- **Symbolic values.** A coordinate that is a ``Var`` or an ``Expr`` has no
  value in Python. The object is left out, and counted.
- **Records it does not know.** ``raw()`` text and the like are left out of
  the drawing and counted by name, so a missing object is never silent.

An axis is worked out in Python, with :mod:`bearskin.alignment`: a point on
it by station, a point in a placement's frame, and a line that follows it
are drawn where SOFiMSHC puts them. The section of a line or a beam is
outlined at its ends, or at stations along its axis, with
:mod:`bearskin.outline`, variables and references resolved as AQUA resolves
them. A post-tensioning duct is worked out with
:mod:`bearskin.duct`, as TENDON does. An axis, a section or a duct in a form
those modules do not work out is counted, never guessed.

Without ``--once`` it serves the page instead, and redraws it on every save::

    python -m bearskin.view examples/integral_bridge

:class:`Live` polls the ``.py`` files of the script's folder and of bearskin,
rebuilds the scene in a fresh process after each save, and pushes it to the
page as a Server-Sent Event; the page swaps it in and keeps the camera. The
process is a :class:`Worker` started after the save before, with bearskin
imported already, so a save shows in a fraction of a second. A
build that fails sends the traceback instead, and the page shows it over the
last scene that built. ``--run out.dat`` also runs each deck that builds
through SOFiSTiK, cancels a run the next save overtakes, and shows the
verdict on the page. Without it, the page says whether the results of an
earlier run are still those of the script; ``--results`` names them when they
are in neither the script's folder nor the current one. ``ROADMAP.md`` item 13
is the plan.
"""

from __future__ import annotations

import argparse
import ast
import importlib
import json
import math
import operator
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Sequence

from . import stamp
from .alignment import Alignment, Height, Segment
from .check import _params, _spec, advisories, check
from .duct import Fix, Polygon, Reference, Spline, Unplaced, polygon, spline
from .outline import MILLIMETRES, Expression, Outline, Row, Shape, Spot, Unresolved, Variation
from .outline import Circle as OutlineCircle
from .profiles import profile as rolled_shape
from .cli import resolve
from .emit import Deck, Record
from .run import SofistikNotFound, start
from .values import Expr, Kw, List, Q, Raw, Str

if TYPE_CHECKING:
    # Imported where the page is served: a build process never serves, and
    # http.server alone is a sixth of what it would import.
    from http.server import ThreadingHTTPServer

#: The modules whose records hold structural geometry.
MESHERS = ("SOFIMSHC", "SOFIMSHA")

#: The modules read, in deck order: the beddings, the geometry, the loads on
#: it, the tendons in it, then the stages it is built in. Of AQUA only
#: ``BMAT`` is read, and nothing else in it is counted.
READ = ("AQUA", *MESHERS, "SOFILOAD", "TENDON", "CSM")

#: CSM records that print or tune a stage, and do not change what is in it.
STAGE_SETTINGS = frozenset({"CREP", "SELE", "GRPD"})

#: TENDON records that set a force or a loss, and do not move a tendon.
TENDON_SETTINGS = frozenset({"SYSP", "SYSS", "PDAT", "FRIC", "PLOT"})

#: ``KIND`` of a stressing record, as the ends of the reference axis that are
#: stressed, in order.
JACKS = {
    "LE": ["start"], "RI": ["end"], "LERI": ["start", "end"], "RILE": ["end", "start"],
}

#: Records of a mesher block that hold settings, not geometry, and so are
#: neither drawn nor reported as left out.
SETTINGS = frozenset({"HEAD", "CTRL", "ECHO", "END", "PAGE", "UNIT", "NORM", "ACT"})

#: The AQUA records that shape a section's outline. The rest of a section --
#: materials, bars, cuts, non-effective zones -- has no outline to draw.
SECTION_RECORDS = frozenset({"SREC", "SECT", "CS", "TVAR", "SPT", "POLY", "VERT", "CIRC",
                             "PROF", "PLAT", "PANE"})

#: AQUA records that start a different kind of section (not outlined here),
#: ending any ``SECT`` currently being read.
OTHER_SECTIONS = frozenset({"SCIT", "TUBE", "SPRO", "SVAR", "QNR", "SCAB", "CABL", "SBOX",
                            "SVAL", "EDGB", "SCIR"})

#: AQUA records that end any ``SECT`` currently being read without starting a
#: new section.
SECTION_ENDS = frozenset({"INTE", "MAT", "CONC", "STEE", "BMAT", "TIMB", "BORE", "NMAT",
                          "MATE", "MASO"})

#: Where ``SREC REF`` puts the origin: how far to the right in half widths,
#: and at which height: the top, the middle of the plate, of the section, or
#: the bottom. The short names are old ones, with Y- on their right.
#: Measured; ``aqua_1.pdf`` 3.31 names them.
SECTION_ORIGINS = {
    "Y-Z-": (-1, "top"), "Z-": (0, "top"), "Y+Z-": (1, "top"),
    "Y-P": (-1, "plate"), "PM": (0, "plate"), "Y+P": (1, "plate"),
    "Y-": (-1, "middle"), "M": (0, "middle"), "Y+": (1, "middle"),
    "Y-Z+": (-1, "bottom"), "Z+": (0, "bottom"), "Y+Z+": (1, "bottom"),
    "UR": (-1, "top"), "UM": (0, "top"), "UL": (1, "top"),
    "PR": (-1, "plate"), "PL": (1, "plate"), "R": (-1, "middle"), "L": (1, "middle"),
    "LR": (-1, "bottom"), "LM": (0, "bottom"), "LL": (1, "bottom"),
}

#: SYST GDIR, as the direction gravity acts in. With no GDIR, SOFiSTiK takes
#: +Z as down. Manual: ``sofimshc_1.pdf``, SYST.
GRAVITY = {
    "POSX": [1, 0, 0], "NEGX": [-1, 0, 0],
    "POSY": [0, 1, 0], "NEGY": [0, -1, 0],
    "POSZ": [0, 0, 1], "NEGZ": [0, 0, -1],
    "NONE": None,
}

#: Load types along one global axis. ``PG`` follows gravity, wherever the
#: deck says that points. A moment, a load in local axes and a temperature
#: have no one direction to draw, and get a marker instead of an arrow.
#: Manual: ``sofiload_1.pdf`` table 3.34.
GLOBAL_DIRECTIONS = {
    "PXX": [1, 0, 0], "PYY": [0, 1, 0], "PZZ": [0, 0, 1],
    "PXP": [1, 0, 0], "PYP": [0, 1, 0], "PZP": [0, 0, 1],
}

#: Moment load types about one global axis (right-hand rule).
MOMENT_DIRECTIONS = {
    "MXX": [1, 0, 0], "MYY": [0, 1, 0], "MZZ": [0, 0, 1],
}

#: Local moment load types (no single global axis, but carry moment units).
LOCAL_MOMENTS = frozenset({"MX", "MY", "MZ", "M"})

#: The most arrows one load on a group of elements is drawn with. A group of
#: two thousand solids would otherwise carry two thousand arrows.
MOST_ARROWS = 200

#: The most unmerged load patches one load sends to the page. Coplanar adjacent
#: elements merge into one outer loop first; a curved shell past this limit is
#: truncated and counted in ``skipped``.
MOST_POLYGONS = 1000

#: A length unit a coordinate may carry, in metres.
METRES = {"m": 1.0, "cm": 0.01, "mm": 0.001}


class Symbolic(ValueError):
    """A value Python cannot know: SOFiSTiK works it out at run time."""


def scene(deck: Deck, *, title: str = "") -> dict[str, Any]:
    """The structural geometry of a deck, as a JSON-ready document.

    Points and nodes keep their own numbers, and lines, areas, beams and
    links name them by number, the way the records do. ``skipped`` counts the
    records left out by name, and ``symbolic`` the objects left out because a
    coordinate had no value in Python.
    """
    walk = _walk(deck)
    for quad in walk.quads:
        quad["bedding"] = walk.beddings.get(quad["material"])
    for axis in walk.axes.values():
        if axis.failed:
            walk.skipped[f"axis {axis.name}: {axis.failed}"] += 1
    _draw_sections(walk)
    # A line along an axis follows it, between the stations of its ends.
    for line in walk.lines:
        on = walk.on_axis(line)
        line.pop("axis", None)
        if on is not None:
            along, a, b = on
            assert along.alignment is not None
            line["path"] = [list(map(_round, p)) for p in along.alignment.polyline(a, b, _step(along))]
    for point in walk.points:
        point.pop("on", None)
    # A line between points the walk could not place cannot be drawn either.
    drawn = {point["no"] for point in walk.points}
    lines = [line for line in walk.lines if {line["a"], line["b"]} <= drawn]
    if len(lines) < len(walk.lines):
        walk.skipped["SLN to a point not drawn"] += len(walk.lines) - len(lines)
        walk.lines = lines
    axes = [axis.scene() for axis in walk.axes.values() if axis.alignment is not None]
    _build_load_displays(walk, axes)
    ducts, tendons = _tendons(walk)
    stages, never_active = _stages(walk, ducts, tendons)
    return {
        "title": title,
        "gravity": walk.gravity,
        "groups": walk.groups,
        "points": walk.points,
        "lines": walk.lines,
        "areas": [area for area in walk.areas if area["loops"]],
        "nodes": walk.nodes,
        "beams": walk.beams,
        "springs": walk.springs,
        "quads": walk.quads,
        "bricks": walk.bricks,
        "links": walk.links,
        "axes": axes,
        "ducts": ducts,
        "tendons": tendons,
        "cases": walk.cases,
        "stages": stages,
        "never_active": never_active,
        "skipped": dict(sorted(walk.skipped.items())),
        "symbolic": walk.symbolic,
        "problems": [str(problem) for problem in check(deck)],
    }


def _stages(
    walk: "_Walk", ducts: list[dict[str, Any]], tendons: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[int]]:
    """The construction stages, each with the groups, the loads and the
    tendons active at it.

    ``ducts`` are the ducts whose concrete is all there, ``tendons`` the
    tendons that are stressed, and ``grouted`` those of them that are bonded.
    ``stresses``, ``grouts`` and ``removes`` are what the stage changes.

    The second list is the groups with elements, bedding or couplings that no
    stage activates. CSM analyses every stage without them.
    """
    if not walk.stages:
        return [], []
    elements: set[int] = set()
    known: set[int] = set(walk.group_lives)
    for things in (walk.areas, walk.beams, walk.springs, walk.quads, walk.bricks):
        elements.update(thing["group"] for thing in things if thing["group"] is not None)
    for line in walk.lines:
        if line["group"] is not None:
            # With no section a line only bounds areas, and makes no elements.
            (known if line["section"] is None else elements).add(line["group"])
        if line["bedding_group"] is not None:
            elements.add(line["bedding_group"])
    elements.update(link["group"] for link in walk.links if link["group"] is not None)
    elements.update(
        area["bedding_group"] for area in walk.areas if area["bedding_group"] is not None
    )
    known |= elements
    out: list[dict[str, Any]] = []
    before: set[int] = set()
    carried: set[int] = set()  # the rows of load_lives acting a stage earlier
    ever: set[int] = set()
    stressed_before: set[int] = set()
    grouted_before: set[int] = set()
    numbers = {stage["no"] for stage in walk.stages}
    # CSM stops with error 44 on a tendon of a stage that does not exist.
    tendons = [tendon for tendon in tendons if tendon["installed"] in numbers]
    for stage in sorted(walk.stages, key=lambda stage: int(stage["no"])):
        no = stage["no"]
        active = {
            group for group in known
            if _active(walk.group_lives.get(group, walk.group_default), no)
        }
        acting = {
            row: (case, factor)
            for row, (case, life, factor) in enumerate(walk.load_lives) if _active(life, no)
        }
        stressed = {
            tendon["no"] for tendon in tendons
            if tendon["installed"] <= no
            and (tendon["removed"] is None or no < tendon["removed"])
        }
        grouted = {
            tendon["no"] for tendon in tendons
            if tendon["no"] in stressed
            and tendon["grouted"] is not None and tendon["grouted"] <= no
        }
        out.append({
            **stage,
            "groups": sorted(active),
            "enters": sorted(active - before),
            "leaves": sorted(before - active),
            "ducts": [
                duct["no"] for duct in ducts
                if all(group in active for group in duct["groups"])
            ],
            "tendons": sorted(stressed),
            "grouted": sorted(grouted),
            "stresses": sorted(stressed - stressed_before),
            "grouts": sorted(grouted - grouted_before),
            "removes": sorted(stressed_before - stressed),
            "loads": [
                {"case": case, "factor": factor, "new": row not in carried}
                for row, (case, factor) in acting.items()
            ],
        })
        before, carried = active, set(acting)
        stressed_before, grouted_before = stressed, grouted
        ever |= active
    return out, sorted(elements - ever)


# --------------------------------------------------------------------------
# Tendons: the curve of each duct, and the part of it each tendon takes
# --------------------------------------------------------------------------


def _tendons(walk: "_Walk") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The ducts and the tendons, as paths. What cannot be placed is counted."""
    ducts: list[dict[str, Any]] = []
    placed: dict[int, _DuctCurve] = {}
    lines: dict[int, _AxisLine] = {}
    for duct in walk.ducts.values():
        try:
            if duct.axis not in lines:
                lines[duct.axis] = _AxisLine(walk, walk.tendon_axes.get(duct.axis))
            curve = placed[duct.no] = _DuctCurve(walk, duct, lines[duct.axis])
            path = _rounded(curve.path())
        except Unplaced as why:
            placed.pop(duct.no, None)
            walk.skipped[f"duct {duct.no}: {why}"] += 1
            continue
        ducts.append({
            "no": duct.no,
            "title": duct.title,
            "groups": curve.groups,
            "path": path,
            "source": duct.source,
        })
    tendons: list[dict[str, Any]] = []
    for tendon in walk.tendons.values():
        found = placed.get(tendon["duct"])
        entry = {key: value for key, value in tendon.items() if key not in ("by", "ends", "shifts")}
        try:
            if found is None:
                raise Unplaced("its duct is not drawn")
            if tendon["installed"] is None:
                raise Unplaced("its construction stage is not a number")
            if tendon["ends"] != [None, None] or tendon["shifts"] != [0.0, 0.0]:
                # Without a path of its own, a tendon is as long as its duct.
                start, end = (
                    None if at is None else found.line.station(tendon["by"], at)
                    for at in tendon["ends"]
                )
                entry["path"] = _rounded(found.path(start, end, tendon["shifts"]))
        except Unplaced as why:
            walk.skipped[f"tendon {tendon['no']}: {why}"] += 1
            continue
        tendons.append(entry)
    return ducts, tendons


def _rounded(path: Iterable[Sequence[float]]) -> list[list[float]]:
    """A path to a tenth of a millimetre, with no point twice in a row."""
    out: list[list[float]] = []
    for point in path:
        rounded = [round(value, 4) for value in point]
        if not out or rounded != out[-1]:
            out.append(rounded)
    if len(out) < 2:
        raise Unplaced("it has no length")
    return out


class _AxisLine:
    """The reference axis of some ducts, as points with stations."""

    def __init__(self, walk: "_Walk", axis: "_TendonAxisWalk | None") -> None:
        if axis is None:
            raise Unplaced("its reference axis is never declared")
        if axis.failed:
            raise Unplaced(axis.failed)
        if walk.gravity not in (GRAVITY["POSZ"], GRAVITY["NEGZ"]):
            raise Unplaced("a reference axis under a gravity other than +Z or -Z")
        self._walk = walk
        self._spans = axis.spans
        #: Each piece of the axis with the group of its elements.
        self.pieces: list[tuple[list[tuple[float, float, float]], int | None]] = []
        getattr(self, f"_{axis.kind.lower()}", self._unknown)(axis)
        self.reference = Reference(
            [point for points, _ in self.pieces for point in points],
            1 if walk.gravity == GRAVITY["POSZ"] else -1,
        )

    def _unknown(self, axis: "_TendonAxisWalk") -> None:
        raise Unplaced(f"a reference axis along {axis.kind} is not worked out")

    def _sln(self, axis: "_TendonAxisWalk") -> None:
        lines = {line["no"]: line for line in self._walk.lines}
        points = {point["no"]: _xyz(point) for point in self._walk.points}
        end: int | None = None
        for (value, *_) in axis.rows:
            line = lines.get(_integer(value) or 0)
            if line is None or line["a"] not in points or line["b"] not in points:
                raise Unplaced(f"structural line {_text(value)} is not drawn")
            if end not in (None, line["a"]):
                raise Unplaced("the lines of its reference axis do not run head to tail")
            end = line["b"]
            ends = (points[line["a"]], points[line["b"]])
            path = [(x, y, z) for x, y, z in line.get("path") or ends]
            self.pieces.append((path, line["group"]))

    def _poly(self, axis: "_TendonAxisWalk") -> None:
        try:
            corners = [(_metres(x), _metres(y), _metres(z)) for x, y, z in axis.rows]
        except Symbolic:
            raise Unplaced("a corner of its reference axis is a variable") from None
        self.pieces.append((corners, None))

    def _refx(self, axis: "_TendonAxisWalk") -> None:
        (name, secondary, _), *_ = axis.rows
        found = self._walk.axes.get(_identifier(name))
        if found is None or found.alignment is None:
            raise Unplaced(f"axis {_identifier(name)} is not drawn")
        if secondary is not None or found.alignment.station != 0:
            raise Unplaced("a secondary axis, or one that does not start at station 0")
        self.pieces.append((found.alignment.polyline(step=_step(found)), None))

    def _auto(self, axis: "_TendonAxisWalk") -> None:
        """The beams from one node to another, the shortest way round."""
        start, end = (_integer(value) for value in axis.rows[0][:2])
        nodes = {node["no"]: _xyz(node) for node in self._walk.nodes}
        beams: dict[int, list[tuple[int, int | None]]] = {}
        for beam in self._walk.beams:
            beams.setdefault(beam["a"], []).append((beam["b"], beam["group"]))
            beams.setdefault(beam["b"], []).append((beam["a"], beam["group"]))
        came: dict[int | None, tuple[int, int | None] | None] = {start: None}
        queue = [start]
        for at in queue:
            for to, group in beams.get(at or 0, ()):
                if to not in came and to in nodes and at in nodes:
                    came[to] = (at, group)  # type: ignore[assignment]
                    queue.append(to)
        step = came.get(end)
        if step is None:
            raise Unplaced(f"no beams the viewer draws run from node {start} to node {end}")
        at = end
        while step is not None:
            before, group = step
            self.pieces.insert(0, ([nodes[before], nodes[at]], group))  # type: ignore[index]
            at, step = before, came[before]

    def station(self, kind: str, value: float) -> float:
        """A position given the way ``TYPE`` says, in metres along the axis."""
        if kind == "REFX":
            return self.reference.clamp(value)
        if kind != "SPAN":
            raise Unplaced(f"positions given by {kind} are not worked out")
        if len(self._spans) < 2:
            raise Unplaced("the spans of its reference axis are not worked out")
        if any(b <= a for (a, _), (b, _) in zip(self._spans, self._spans[1:])):
            raise Unplaced("the spans of its reference axis are not in order")
        for (a, at), (b, to) in zip(self._spans, self._spans[1:]):
            if a <= value <= b:
                return self.reference.clamp(at + (to - at) * (value - a) / (b - a))
        return 0.0 if value < self._spans[0][0] else self.reference.length

    def groups(self, start: float, end: float) -> list[int]:
        """The groups of the elements between two stations."""
        out: set[int] = set()
        at = 0.0
        for points, group in self.pieces:
            to = at + sum(math.dist(a, b) for a, b in zip(points, points[1:]))
            if group is not None and min(to, end) - max(at, start) > 1e-6:
                out.add(group)
            at = to
        return sorted(out)


class _DuctCurve:
    """Where one duct runs."""

    def __init__(self, walk: "_Walk", duct: "_DuctWalk", line: _AxisLine) -> None:
        if duct.failed:
            raise Unplaced(duct.failed)
        self.line = line
        self._curve: Spline | Polygon | None = None
        self._fixed: list[tuple[float, float, float]] = []
        if duct.curve is not None:
            found = walk.axes.get(duct.curve)
            if found is None or found.alignment is None:
                raise Unplaced(f"axis {duct.curve} is not drawn")
            self._fixed = found.alignment.polyline(step=_step(found))
            self._range = (0.0, line.reference.length)
        else:
            if len(duct.points) < 2:
                raise Unplaced("it has fewer than two points")
            at = [line.station(point.kind, point.station) for point in duct.points]
            self._range = (min(at), max(at))
            if duct.polygon:
                self._curve = polygon(line.reference, [
                    (s, point.y or 0.0, point.z or 0.0) for s, point in zip(at, duct.points)
                ])
            else:
                self._curve = spline(
                    line.reference,
                    [Fix(s, p.y, p.slope_y, p.before, p.after, p.radius_y, p.radius_length)
                     for s, p in zip(at, duct.points) if p.y is not None],
                    [Fix(s, p.z, p.slope_z, p.before, p.after, p.radius_z, p.radius_length)
                     for s, p in zip(at, duct.points) if p.z is not None],
                )
        self.groups = line.groups(*self._range) or sorted(duct.groups)

    def path(
        self,
        start: float | None = None,
        end: float | None = None,
        shifts: Sequence[float] = (0.0, 0.0),
    ) -> list[tuple[float, float, float]]:
        """The duct, or the part of it between two stations, each shifted."""
        first, last = self._range
        a = min(max((first if start is None else start) + shifts[0], first), last)
        b = min(max((last if end is None else end) + shifts[1], first), last)
        if self._curve is None:
            if (a, b) != (first, last):
                raise Unplaced("a part of a duct that is an axis itself")
            return self._fixed
        if b - a <= 1e-9:
            raise Unplaced("it has no length")
        return self._curve.path(a, b)


class _TendonAxisWalk:
    """One reference axis of TENDON, as its records arrive."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.rows: list[tuple[Any, Any, Any]] = []
        #: Each span position that starts a span, with its station.
        self.spans: list[tuple[int, float]] = []
        self.failed: str | None = None


@dataclass
class _DuctPoint:
    """One ``PTUV`` or ``PTSV``, in metres. None is a value left out."""

    kind: str
    station: float
    y: float | None
    z: float | None
    slope_y: float | None = None
    slope_z: float | None = None
    before: float = 0.0
    after: float = 0.0
    radius_y: float | None = None
    radius_z: float | None = None
    radius_length: float | None = None


@dataclass
class _DuctWalk:
    """One duct of TENDON, as its records arrive."""

    no: int
    axis: int
    title: str | None
    curve: str | None
    groups: list[int]
    source: str | None
    polygon: bool = False
    points: list[_DuctPoint] = field(default_factory=list)
    failed: str | None = None


def _active(life: "tuple[int, int | None] | None", stage: int) -> bool:
    """Whether a life of first and last stage includes a stage.

    The last stage counts: ``ATIL 20`` is still active in stage 20.
    """
    if life is None:
        return False
    first, last = life
    return first <= stage and (last is None or stage <= last)


def _gravity_label(vector: list[int] | None) -> str:
    if vector is None:
        return "none"
    for key, value in GRAVITY.items():
        if value == vector:
            return {
                "POSZ": "+z", "NEGZ": "-z",
                "POSY": "+y", "NEGY": "-y",
                "POSX": "+x", "NEGX": "-x",
            }.get(key, key)
    return str(vector)


def _gravity_stated(deck: Deck) -> bool:
    for block in deck.programs:
        module = block.module.upper()
        if module not in MESHERS:
            continue
        spec = _spec(module)
        for node in block.body:
            if isinstance(node, Record) and node.name.upper() == "SYST":
                if dict(_params(node, spec)).get("GDIR") is not None:
                    return True
    return False


def summary(deck: Deck, *, title: str = "") -> str:
    """A compact, headless text digest of a deck's geometry, loads, and checks.

    Useful for verifying a model from a terminal or an AI agent without
    launching the 3D browser viewer or running SOFiSTiK.
    """
    doc = scene(deck, title=title or (deck.header or ""))
    lines: list[str] = []
    heading = doc["title"] or "Model summary"
    lines.append(heading)

    blocks = [
        f"{b.module}" + (f" ({b.title})" if b.title else "")
        for b in deck.programs
    ]
    lines.append(f"Blocks ({len(blocks)}): {', '.join(blocks) if blocks else 'none'}")
    gravity = _gravity_label(doc["gravity"])
    if not _gravity_stated(deck):
        gravity += " (SOFiSTiK default, not stated)"
    lines.append(f"Gravity: {gravity}")
    lines.append(f"Geometry: {_counts(doc)}")

    coords = [
        (p["x"], p["y"], p["z"])
        for p in (*doc["points"], *doc["nodes"])
        if "x" in p and "y" in p and "z" in p
    ]
    if coords:
        xs, ys, zs = zip(*coords)
        lines.append(
            f"Bounds (m): x=[{min(xs):.3g}, {max(xs):.3g}], "
            f"y=[{min(ys):.3g}, {max(ys):.3g}], "
            f"z=[{min(zs):.3g}, {max(zs):.3g}]"
        )

    supported_pts = [p for p in doc["points"] if p.get("fix")]
    supported_nodes = [n for n in doc["nodes"] if n.get("fix")]
    beddings = len([a for a in doc["areas"] if a.get("bedding")]) + len(
        [q for q in doc["quads"] if q.get("bedding")]
    )
    support_bits = []
    if supported_pts:
        fixes = Counter(str(p["fix"]) for p in supported_pts)
        detail = ", ".join(f"{k} x{v}" for k, v in sorted(fixes.items()))
        support_bits.append(f"{len(supported_pts)} structural points ({detail})")
    if supported_nodes:
        fixes = Counter(str(n["fix"]) for n in supported_nodes)
        detail = ", ".join(f"{k} x{v}" for k, v in sorted(fixes.items()))
        support_bits.append(f"{len(supported_nodes)} nodes ({detail})")
    if beddings:
        support_bits.append(f"{beddings} bedded areas/quads")
    if doc["springs"]:
        support_bits.append(f"{len(doc['springs'])} springs")
    lines.append(
        f"Supports: {', '.join(support_bits) if support_bits else 'none detected'}"
    )

    if doc["cases"]:
        lines.append(f"Load cases ({len(doc['cases'])}):")
        for case in doc["cases"]:
            action = f" [{case['action']}]" if case.get("action") else ""
            case_title = f" {case['title']!r}" if case.get("title") else ""
            parts: list[str] = []
            dl = case.get("dead_load_factor")
            if dl:
                parts.append(f"self-weight={dl:g}")
            n_loads = len(case.get("loads", ()))
            if n_loads:
                parts.append(f"{n_loads} load(s)")
            detail = ", ".join(parts) if parts else "no drawn loads"
            lines.append(f"  LC {case['no']}{action}{case_title}: {detail}")
    else:
        lines.append("Load cases: none")

    if doc["tendons"]:
        lines.append(f"Tendons ({len(doc['tendons'])}):")
        for tendon in doc["tendons"]:
            lines.append(f"  {_tendon_label(tendon)}: {_tendon_detail(tendon)}")

    if doc["stages"]:
        lines.append(f"Construction stages ({len(doc['stages'])}):")
        for stage in doc["stages"]:
            kind = f" [{stage['type']}]" if stage["type"] else ""
            stage_title = f" {stage['title']!r}" if stage["title"] else ""
            parts = [f"{len(stage['groups'])} group(s) active"]
            for word in ("enters", "leaves"):
                if stage[word]:
                    parts.append(f"{word} {', '.join(map(str, stage[word]))}")
            fresh = [str(load["case"]) for load in stage["loads"] if load["new"]]
            if fresh:
                parts.append(f"new loads LC {', '.join(fresh)}")
            for word in ("stresses", "grouts", "removes"):
                if stage[word]:
                    parts.append(f"{word} tendon {', '.join(map(str, stage[word]))}")
            lines.append(f"  CS {stage['no']}{kind}{stage_title}: {'; '.join(parts)}")
        numbers = {stage["no"] for stage in doc["stages"]}
        for tendon in doc["tendons"]:
            if tendon["installed"] not in numbers:
                lines.append(
                    f"{_tendon_label(tendon)} is stressed in stage "
                    f"{tendon['installed']}, and there is no such stage"
                )
        if doc["never_active"]:
            lines.append(
                f"Groups no stage activates: {', '.join(map(str, doc['never_active']))}"
            )

    if doc["symbolic"]:
        lines.append(f"Symbolic coordinates skipped: {doc['symbolic']}")
    if doc["skipped"]:
        skipped = ", ".join(f"{k} ({v})" for k, v in doc["skipped"].items())
        lines.append(f"Viewer-skipped records: {skipped}")

    problems = doc["problems"]
    if problems:
        lines.append(f"Check problems ({len(problems)}):")
        for p in problems:
            lines.append(f"  - {p}")
    else:
        lines.append("Check: ok (0 problems)")

    notes = advisories(deck)
    if notes:
        lines.append(f"Advisories ({len(notes)}):")
        for note in notes:
            lines.append(f"  - {note}")
    return "\n".join(lines)


def _tendon_label(tendon: dict[str, Any]) -> str:
    title = f" {tendon['title']!r}" if tendon["title"] else ""
    count = f" x{tendon['count']}" if tendon["count"] not in (None, 1) else ""
    return f"Tendon {tendon['no']}{title}{count}"


def _tendon_detail(tendon: dict[str, Any]) -> str:
    parts = [f"duct {tendon['duct']}"]
    if tendon["jacks"]:
        parts.append(f"stressed from the {', then the '.join(tendon['jacks'])}")
    parts.append(f"at CS {tendon['installed']}")
    parts.append("not grouted" if tendon["grouted"] is None else f"grouted from CS {tendon['grouted']}")
    if tendon["removed"] is not None:
        parts.append(f"removed at CS {tendon['removed']}")
    return ", ".join(parts)


def _walk(deck: Deck) -> "_Walk":
    """One pass over the records of the blocks the viewer reads."""
    walk = _Walk()
    for block in deck.programs:
        module = block.module.upper()
        if module not in READ:
            continue
        spec = _spec(module)
        if module == "CSM" and walk.stages:
            # A run that superposes or designs the stages has none of its own.
            if any(isinstance(node, Record) and node.name.upper() == "CS" for node in block.body):
                walk.skipped["CSM block after the first"] += 1
            continue
        walk.group_mode = None
        walk.coordinates = None
        walk.frame = None
        walk._end_section()
        walk.begin_tendons()
        for node in block.body:
            if isinstance(node, Record):
                walk.record(module, node, dict(_params(node, spec)))
        walk._finalize_free_area()
        walk._end_section()
    return walk


class _Walk:
    """The state of one pass over the mesher blocks."""

    def __init__(self) -> None:
        self.gravity: list[int] | None = GRAVITY["POSZ"]
        self.groups: dict[str, str] = {}
        self.points: list[dict[str, Any]] = []
        self.lines: list[dict[str, Any]] = []
        self.areas: list[dict[str, Any]] = []
        self.nodes: list[dict[str, Any]] = []
        self.beams: list[dict[str, Any]] = []
        self.springs: list[dict[str, Any]] = []
        self.quads: list[dict[str, Any]] = []
        self.bricks: list[dict[str, Any]] = []
        #: AQUA BMAT, by the number of the material it beds.
        self.beddings: dict[int, dict[str, Any]] = {}
        #: SOFiMSHA SYST GDIV: an element number over it is the group.
        self.group_divisor: int | None = None
        self.links: list[dict[str, Any]] = []
        self.skipped: Counter[str] = Counter()
        self.symbolic = 0
        #: SOFiMSHA's GRP is a mode: elements join it until the next GRP.
        self.group_mode: int | None = None
        #: SOFiMSHC's COOR is a mode too: the type of the coordinate system
        #: positions are in, or None for the world, and the frame when it
        #: is one the walk can work out.
        self.coordinates: str | None = None
        self.frame: tuple[Alignment, Any] | None = None
        #: Geometric axes by name, and the one GAXA and GAXH records extend.
        self.axes: dict[str, _AxisWalk] = {}
        self.current_axis: _AxisWalk | None = None
        #: AQUA sections by number, as their parts and the construction stage
        #: each is there from; the one being read, its part and stage, and
        #: the polygon its VERT records extend.
        self.sections: dict[int, list[tuple[int, Shape]]] = {}
        self.section: int | None = None
        #: Whether a SECT is open, so that a PROF is one of its shapes.
        self.in_sect = False
        self.section_stage = 1
        self.shape: Shape | None = None
        self.polygon: list[Spot] | None = None
        #: The PLAT records of the open SECT, as rectangles: y from and to,
        #: z from and to. Drawn when the section ends.
        self.plates: list[tuple[float, float, float, float]] = []
        #: Why a section has no outline. Counted only when a line or a beam
        #: needs it.
        self.unread_sections: dict[int, str] = {}
        #: SYST TYPE and modules with CTRL LOCA, which turn the local axes of a beam.
        self.system = "3D"
        self.local_axes: set[str] = set()
        #: The record a sub-record (SARB, SARS, SLNS, SPTP) binds to.
        self.last: dict[str, dict[str, Any]] = {}
        self.cases: list[dict[str, Any]] = []
        #: CSM's stages, and the life of each group and of each load: the
        #: stage it enters at and the last one it is active in, if any.
        self.stages: list[dict[str, Any]] = []
        self.group_lives: dict[int, tuple[int, int | None]] = {}
        self.group_default: tuple[int, int | None] | None = None
        self.group_rows = 0
        self.load_lives: list[tuple[int, tuple[int, int | None], float | None]] = []
        #: TENDON's reference axes and ducts by number, and its tendons.
        self.tendon_axes: dict[int, _TendonAxisWalk] = {}
        self.ducts: dict[int, _DuctWalk] = {}
        self.tendons: dict[int, dict[str, Any]] = {}
        self.begin_tendons()
        #: Pending free AREA load awaiting any TYPE CONT continuation records:
        #: (case_loads, entry, corners, explicit_or_none_values).
        self._pending_area: tuple[
            list[dict[str, Any]],
            dict[str, Any],
            list[tuple[float, float, float]],
            list[float | None],
        ] | None = None

    def record(self, module: str, record: Record, params: dict[str | None, Any]) -> None:
        name = record.name.upper()
        is_area_cont = (
            module == "SOFILOAD"
            and name == "AREA"
            and bool(record.args)
            and _keyword(params.get("REF")) is None
            and _text(params.get("TYPE", "PG")).upper() == "CONT"
        )
        if not is_area_cont:
            self._finalize_free_area()
        if name in SETTINGS:
            if (
                module in ("SOFIMSHC", "SOFIMSHA")
                and name == "CTRL"
                and _text(params.get("OPT", "")).upper() == "LOCA"
            ):
                if _number(params.get("VAL")) != 0:
                    self.local_axes.add(module)
            return
        if module == "AQUA":
            if name == "BMAT":
                self._end_section()
                self._bmat(params)
            elif name in SECTION_RECORDS:
                try:
                    getattr(self, f"_section_{name.lower()}")(params)
                except Unresolved as why:
                    self._section_unread(str(why))
            elif name in OTHER_SECTIONS:
                self._end_section()
                number = _integer(params.get("NO"))
                if number is not None:
                    self.sections.pop(number, None)
                    self.unread_sections.pop(number, None)
            elif name in SECTION_ENDS:
                self._end_section()
            return
        if not record.args:
            # Model.raw() text: the whole of it sits in the record's name.
            self.skipped["raw text"] += 1
            return
        if module == "CSM" and name in STAGE_SETTINGS:
            return
        if module == "TENDON" and name in TENDON_SETTINGS:
            return
        prefix = {
            "SOFILOAD": "_load_", "CSM": "_stage_", "TENDON": "_tendon_",
        }.get(module, "_")
        handler = getattr(self, f"{prefix}{name.lower()}", None)
        if handler is None:
            self.skipped[name] += 1
            return
        try:
            handler(module, params, record.source)
        except Symbolic:
            self.symbolic += 1

    # -- the system and the groups ----------------------------------------

    def _syst(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        direction = params.get("GDIR")
        if direction is not None:
            self.gravity = GRAVITY.get(_text(direction).upper(), self.gravity)
        kind = _keyword(params.get("TYPE"))
        if kind is not None and kind != "REST":  # which keeps the system there is
            self.system = kind
        divisor = _integer(params.get("GDIV"))
        if module == "SOFIMSHA" and divisor is not None:
            self.group_divisor = divisor

    def _grp(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        number = _integer(params.get("NO"))
        if module == "SOFIMSHA" and (number is not None or _text(params.get("NO")) == "*"):
            # GRP * puts it back to the element number. A secondary group,
            # GRP 'PRQ1', is named and leaves the mode as it was.
            self.group_mode = number
        if number is not None and params.get("TITL") is not None:
            self.groups[str(number)] = _text(params["TITL"])

    # -- structural geometry -------------------------------------------------

    def _spt(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        # A point on an axis is placed by its station, and a point in a COOR
        # system is in that system's coordinates. Both are worked out with
        # bearskin.alignment; any other reference, or an axis this walk could
        # not read, is counted rather than guessed.
        self.last.pop("point", None)
        reference = params.get("REF")
        if reference is not None:
            kind = _text(reference).upper()
            axis = self.axes.get(_identifier(params.get("NREF"))) if kind == "AX" else None
            if axis is None or axis.alignment is None:
                self.skipped[f"SPT on {kind}"] += 1
                return
            station = _metres(params.get("SX"))
            point = self._position(params, source)
            frame = axis.alignment.axis_frame(station)
            point["x"], point["y"], point["z"] = axis.alignment.local(
                frame, (0.0, _metres(params.get("SY")), _metres(params.get("SZ")))
            )
            point["on"] = (axis.name, station)
        elif self.coordinates is not None:
            if self.frame is None:
                self.skipped[f"SPT in COOR {self.coordinates}"] += 1
                return
            point = self._position(params, source)
            point["x"], point["y"], point["z"] = self.frame[0].local(
                self.frame[1], (point["x"], point["y"], point["z"])
            )
        else:
            point = self._position(params, source)
        self.points.append(point)
        self.last["point"] = point

    def _coor(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """A coordinate system for the records after it, until ``COOR WRLD``.

        A placement's frame is worked out; any other kind leaves the points
        after it counted and not drawn.
        """
        kind = _text(params.get("TYPE", "WRLD")).upper()
        self.coordinates = None if kind == "WRLD" else kind
        self.frame = None
        if kind != "GAXP":
            return
        axis = self.axes.get(_identifier(params.get("ID")))
        if axis is None or axis.alignment is None:
            return
        name = params.get("IDP")
        station = axis.placements.get(_identifier(name)) if name is not None else None
        if station is None and params.get("S") is not None:
            station = _metres(params.get("S"))
        if station is not None:
            self.frame = (axis.alignment, axis.alignment.level_frame(station))

    # -- geometric axes ------------------------------------------------------

    def _gax(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        name = _identifier(params.get("ID"))
        title = params.get("TITL")
        axis = _AxisWalk(name, None if title is None else _text(title), source)
        if self.gravity not in (GRAVITY["POSZ"], GRAVITY["NEGZ"]):
            axis.unread("an axis under a gravity other than +Z or -Z")
        self.axes[name] = axis
        self.current_axis = axis

    def _gaxa(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        axis = self._axis(params)
        if axis is None:
            return
        length = params.get("L")
        if axis.alignment is None and not axis.failed and length is None:
            # The start: a station, a position and a tangent direction.
            dx, dy = _metres(params.get("SX", 1.0)), _metres(params.get("SY"))
            axis.alignment = Alignment(
                start=(_metres(params.get("X")), _metres(params.get("Y"))),
                heading=math.atan2(dy, dx),
                station=_metres(params.get("S")),
                down=1 if self.gravity == GRAVITY["POSZ"] else -1,
            )
            return
        if axis.alignment is None or length is None or any(
            params.get(key) is not None for key in ("X", "Y", "LA", "LE", "TYPS")
        ):
            # The tangent-polygon form, a clothoid by its parameter, or another
            # transition curve: not worked out here.
            axis.unread("GAXA in a form the viewer does not work out")
            return
        radius = _radius(params.get("R"))
        start = _radius(params.get("RA")) if params.get("RA") is not None else radius
        end = _radius(params.get("RE")) if params.get("RE") is not None else radius
        axis.alignment.segments.append(Segment(_metres(length), start, end))

    def _gaxh(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        axis = self._axis(params)
        if axis is None or axis.alignment is None:
            return
        if params.get("T") is not None or params.get("TYPH") is not None:
            axis.unread("GAXH in a form the viewer does not work out")
            return
        radius = params.get("R")
        axis.alignment.heights.append(Height(
            _metres(params.get("S")), _metres(params.get("H")),
            None if radius is None else _metres(radius),
        ))

    def _gaxp(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        axis = self._axis(params)
        name = params.get("IDP")
        if axis is not None and name is not None:
            axis.placements[_identifier(name)] = _metres(params.get("S"))

    def _gaxv(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """One row of a variable along an axis: kept for the sections on it."""
        axis = self._axis(params)
        if axis is None:
            return
        kind = params.get("TYPE")
        try:
            row = Row(
                _metres(params.get("S")),
                _section_number(params.get("V")),
                _slope(params.get("DV"), params.get("V")),
                "POLY" if kind is None else _text(kind).upper(),
            )
        except Unresolved:
            axis.variables[_identifier(params.get("NAME")).upper()] = None
            return
        rows = axis.variables.setdefault(_identifier(params.get("NAME")).upper(), [])
        if rows is not None:
            rows.append(row)

    def _axis(self, params: dict[str | None, Any]) -> "_AxisWalk | None":
        if params.get("ID") is not None:
            return self.axes.get(_identifier(params["ID"]))
        return self.current_axis

    def _sln(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        start, end = _integer(params.get("NPA")), _integer(params.get("NPE"))
        if start is None or end is None:
            raise Symbolic(params)
        self.lines.append({
            "no": _integer(params.get("NO")),
            "a": start,
            "b": end,
            "group": _integer(params.get("GRP")),
            "section": _integer(params.get("SNO")),
            "fix": _fix(params.get("FIX")),
            "bedding_group": None,
            "source": source,
            "axis": _identifier(params["REF"]) if params.get("REF") is not None else None,
            "written": params,
        })
        self.last["line"] = self.lines[-1]

    def _sar(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        thickness = params.get("T")
        self.areas.append({
            "no": _integer(params.get("NO")),
            "group": _integer(params.get("GRP")),
            "thickness": None if thickness is None else _text(thickness),
            "bedded": False,
            "bedding": None,
            "bedding_group": None,
            "loops": [],
            "edges": [],
            "source": source,
        })
        self.last["area"] = self.areas[-1]

    def _sarb(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """One boundary of the area above: a list of lines, or one edge."""
        area = self.last.get("area")
        if area is None:
            raise Symbolic(params)
        lines = _integers(params.get("NL"))
        if lines:
            area["loops"].append(self._loop(lines))
            return
        # Edges between points: one per record, or all of them as two lists.
        starts, ends = _integers(params.get("NA")), _integers(params.get("NE"))
        if not starts or len(starts) != len(ends):
            raise Symbolic(params)
        area["edges"] += list(zip(starts, ends))
        area["loops"] = [_chain(area["edges"])]

    def _sars(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        if "area" in self.last:
            self.last["area"]["bedded"] = True
            self.last["area"]["bedding_group"] = _integer(params.get("GRP"))
            self.last["area"]["bedding"] = {
                key: _text(params[key]) for key in ("CA", "CL", "CT", "CRAC")
                if params.get(key) is not None
            }

    def _slns(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        line = self.last.get("line")
        target = _integer(params.get("REF"))
        if line is None:
            return
        if target is None:
            line["bedded"] = True
            line["bedding_group"] = _integer(params.get("GRP"))
        else:
            self.links.append({
                "kind": "SLNS", "line": line["no"], "point": target,
                "group": _integer(params.get("GRP")),
            })

    def _sptp(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        point = self.last.get("point")
        target = _integer(params.get("REF"))
        if point is not None and target is not None:
            self.links.append({
                "kind": "SPTP", "from": point["no"], "point": target,
                "group": _integer(params.get("GRP")),
            })

    # -- elements ------------------------------------------------------------

    def _node(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        self.nodes.append(self._position(params, source))

    def _beam(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        if _selects(params):
            return
        start, end = _integer(params.get("NA")), _integer(params.get("NE"))
        if start is None or end is None:
            raise Symbolic(params)
        number = _integer(params.get("NO"))
        self.beams.append({
            "no": number,
            "a": start,
            "b": end,
            "group": self._group(number),
            "section": _integer(params.get("NCS")),
            "source": source,
            "written": params,
        })

    def _spri(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """A spring: its node, its far node if any, its axis and its constants.

        A constant that is a variable is drawn without its value, rather than
        the whole spring being left out.
        """
        start = _integer(params.get("NA"))
        if start is None:
            raise Symbolic(params)
        axis = [_number(params.get(f"D{axis}")) for axis in "XYZ"]
        number = _integer(params.get("NO"))
        self.springs.append({
            "no": number,
            "group": self._group(number),
            "a": start,
            "b": _integer(params.get("NE")),
            "direction": None if all(a is None for a in axis) else [a or 0.0 for a in axis],
            "axial": _number(params.get("CP")),
            "transverse": _number(params.get("CT")),
            "rotational": _number(params.get("CM")),
            "written": {
                key: _text(params[key]) for key in ("CP", "CT", "CM")
                if params.get(key) is not None
            },
            "source": source,
        })

    def _quad(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """A plane element of three or four nodes, given directly in SOFiMSHA."""
        if _selects(params):
            return
        corners = [_integer(params.get(f"N{index}")) for index in range(1, 5)]
        while corners and corners[-1] is None:
            corners.pop()  # a triangle leaves N4 out
        if len(corners) < 3 or None in corners:
            raise Symbolic(params)
        number = _integer(params.get("NO"))
        thickness = [_text(params[key]) for key in ("T", "T1", "T2", "T3", "T4")
                     if params.get(key) is not None]
        self.quads.append({
            "no": number,
            "nodes": corners,
            "group": self._group(number),
            "material": _integer(params.get("MNO")),
            "thickness": " ".join(thickness) or None,
            "source": source,
        })

    def _bric(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """A solid of eight nodes: the base face, then the face above it."""
        if _selects(params):
            return
        corners = [_integer(params.get(f"N{index}")) for index in range(1, 9)]
        if None in corners:
            raise Symbolic(params)
        number = _integer(params.get("NO"))
        self.bricks.append({
            "no": number,
            "nodes": corners,
            "group": self._group(number),
            "material": _integer(params.get("MNO")),
            "source": source,
        })

    # -- cross sections -----------------------------------------------------

    def _end_section(self) -> None:
        if self.plates and self.shape is not None:
            assert self.section is not None
            try:
                if len(self.sections[self.section]) > 1 or self.section_stage != 1 or (
                        self.shape.outer or self.shape.holes or self.shape.circles):
                    raise Unresolved("plates beside another shape, or in stages")
                self.shape.outer = [Spot(y, z) for y, z in stacked(self.plates)]
            except Unresolved as why:
                self._section_unread(str(why))
        self.plates = []
        self.section = None
        self.in_sect = False
        self.section_stage = 1
        self.polygon = None
        self.shape = None

    def _begin_section(self, params: dict[str | None, Any]) -> Shape | None:
        self._end_section()
        self.section = _integer(params.get("NO"))
        if self.section is not None:
            self.shape = Shape()
            self.sections[self.section] = [(1, self.shape)]
            self.unread_sections.pop(self.section, None)
        return self.shape

    def _section_srec(self, params: dict[str | None, Any]) -> None:
        """A rectangle, or a plate on a web, round the origin ``REF`` gives."""
        shape = self._begin_section(params)
        if shape is None:
            return

        def number(key: str) -> float:
            value = _section_number(params.get(key))
            if not isinstance(value, float):
                raise Unresolved(f"{key} is a formula")
            return value

        def size(key: str) -> float:
            return abs(number(key))

        height, plate = size("H"), size("HO")
        # B is 1 m by default, unless BO is there to be the width of a plate.
        web = size("B") or size("BO") or 1000.0
        top = size("BO") if plate else web
        if not height or not top or plate >= height:
            raise Unresolved("an SREC without a height or with a plate as deep")
        half = [(top / 2, 0.0)]
        if plate:
            half += [(top / 2, plate), (web / 2, plate)]
        half.append((web / 2, height))
        corners = half + [(-y, z) for y, z in reversed(half)]
        ref = _text(params.get("REF", "C")).upper()
        if params.get("YM") is not None or params.get("ZM") is not None:
            y, z = number("YM"), height / 2 + number("ZM")
        elif ref in ("C", "S"):
            y, z = Outline(corners, [], []).centroid
        elif ref in SECTION_ORIGINS and (plate or SECTION_ORIGINS[ref][1] != "plate"):
            side, level = SECTION_ORIGINS[ref]
            z = {"top": 0.0, "plate": plate / 2, "middle": height / 2, "bottom": height}[level]
            y = side * (top if level in ("top", "plate") else web) / 2
        else:
            raise Unresolved(f"an SREC with REF {ref}")
        shape.outer = [Spot(corner_y - y, corner_z - z) for corner_y, corner_z in corners]
        self.shape = None  # the record is the whole section

    def _section_sect(self, params: dict[str | None, Any]) -> None:
        begun = self._begin_section(params)
        self.in_sect = True  # also when its number is not known
        if begun is None:
            return
        if any(params.get(key) is not None for key in ("ALPH", "YM", "ZM")):
            raise Unresolved("a SECT turned or moved as a whole")
        kind = params.get("BTYP")
        if kind is not None and _text(kind).upper() != "BEAM":
            raise Unresolved(f"a SECT of BTYP {_text(kind)}")

    def _section_cs(self, params: dict[str | None, Any]) -> None:
        if self.shape is None:
            return
        stage = _integer(params.get("NO"))
        if stage is None or params.get("ATIL") is not None:
            raise Unresolved("a CS the viewer does not work out")
        self.section_stage = stage
        self.polygon = None

    def _section_tvar(self, params: dict[str | None, Any]) -> None:
        if self.shape is not None and params.get("SCOP") is None:
            self.shape.defaults[_identifier(params.get("NAME")).upper()] = _section_number(
                params.get("VAL"))

    def _section_spt(self, params: dict[str | None, Any]) -> None:
        if self.shape is not None:
            self.shape.points.append(_spot(params))

    def _section_poly(self, params: dict[str | None, Any]) -> None:
        if self.shape is None:
            return
        if _text(params.get("TYPE", "O")).upper() != "O":
            raise Unresolved("a POLY other than a list of vertices")
        if _integer(params.get("MNO")) == 0:
            self.polygon = []
            self.shape.holes.append(self.polygon)
        else:
            assert self.section is not None
            parts = self.sections[self.section]
            if self.shape.outer:
                # Another part. It may measure from the points before it.
                self.shape = Shape(defaults=self.shape.defaults,
                                   points=[*self.shape.points, *self.shape.outer])
            else:
                parts.pop()
            parts.append((self.section_stage, self.shape))
            self.polygon = self.shape.outer

    def _section_vert(self, params: dict[str | None, Any]) -> None:
        if self.shape is not None:
            if self.polygon is None:
                raise Unresolved("a VERT with no POLY above it")
            kind = _keyword(params.get("TYPE"))
            if params.get("R2") is not None or kind not in (None, "O", "TP") or (
                    params.get("R") is not None and kind != "TP"):
                raise Unresolved("a VERT with a radius that is not a fillet")
            spot = _spot(params)
            if params.get("R") is not None:
                spot = replace(spot, radius=_section_number(params["R"]))
            self.polygon.append(spot)

    def _section_circ(self, params: dict[str | None, Any]) -> None:
        if self.shape is None:
            return
        if _integer(params.get("MNO")) != 0:
            raise Unresolved("a CIRC of material")
        refr = params.get("REFR")
        self.shape.circles.append(OutlineCircle(
            _spot(params), _section_number(params.get("R")),
            None if refr is None else _identifier(refr),
        ))

    def _section_prof(self, params: dict[str | None, Any]) -> None:
        """A rolled shape: a section of its own, or the first of its SECT."""
        if self.in_sect:
            if self.shape is None:
                return  # the section is given up already
            if self.shape.outer or self.shape.holes or self.shape.circles:
                raise Unresolved("a PROF beside another shape")
            shape: Shape | None = self.shape
            assert self.section is not None
            self.sections[self.section] = [(self.section_stage, self.shape)]
        else:
            shape = self._begin_section(params)
        if shape is None:
            return
        sizes = [params[key] for key in ("Z1", "Z2", "Z3") if params.get(key) is not None]
        numbers = [_number(size) for size in sizes]
        named = [_text(size) if number is None else number
                 for size, number in zip(sizes, numbers)]
        kind = _text(params.get("TYPE", ""))
        known = rolled_shape(kind, *named)
        name = " ".join([kind, *(f"{x:g}" if isinstance(x, float) else x for x in named)])
        if known is None:
            raise Unresolved(f"the dimensions of {name} are not in bearskin")
        if any(params.get(key) is not None for key in PROFILE_CHANGES) or (
                _text(params.get("DTYP", "S")).upper() not in ("S", "T")) or any(
                params.get(key) is not None and _number(params[key]) != 0
                for key in ("ALPH", "YM", "ZM", "MATI")):
            raise Unresolved(f"{name} turned, moved, filled or changed")
        outer = [Spot(y, z, radius=r or None) for y, z, r in known.outer]
        hole = [Spot(y, z, radius=r or None) for y, z, r in known.hole]
        ref = _text(params.get("REF", "")).upper()
        if not ref:
            y0, z0 = known.origin
        elif ref == "C" or (known.symmetric and ref in ("SC", "M")):
            y0, z0 = Shape(outer=outer, holes=[hole] if hole else []).at().centroid
        elif ref in ("Z-", "Z+"):
            z0 = (min if ref == "Z-" else max)(z for _, z, _ in known.outer)
            edge = [y for y, z, _ in known.outer if abs(z - z0) < 1e-6]
            y0 = (min(edge) + max(edge)) / 2
        else:
            raise Unresolved(f"{name} with REF {ref}")
        shape.outer.extend(replace(spot, y=spot.y - y0, z=spot.z - z0) for spot in outer)
        if hole:
            shape.holes.append([replace(s, y=s.y - y0, z=s.z - z0) for s in hole])
        if not self.in_sect:
            self.shape = None  # the record is the whole section

    def _section_plat(self, params: dict[str | None, Any]) -> None:
        """A plate of a welded section, along y or along z."""
        if self.shape is None:
            return
        if any(params.get(key) is None for key in ("YB", "ZB", "YE", "ZE", "T")) or any(
                params.get(key) is not None for key in PLATE_PLACING):
            raise Unresolved("a PLAT curved, or placed from another point")
        ends = [_section_number(params[key]) for key in ("YB", "ZB", "YE", "ZE", "T")]
        if not all(isinstance(value, float) for value in ends):
            raise Unresolved("a PLAT with a formula")
        ya, za, ye, ze, t = ends
        half = abs(t) / 2
        if abs(za - ze) < 1e-6:
            self.plates.append((min(ya, ye), max(ya, ye), za - half, za + half))
        elif abs(ya - ye) < 1e-6:
            self.plates.append((ya - half, ya + half, min(za, ze), max(za, ze)))
        else:
            raise Unresolved("a PLAT at a slope")

    def _section_pane(self, params: dict[str | None, Any]) -> None:
        if self.shape is not None:
            raise Unresolved("a PANE")

    def _section_unread(self, why: str) -> None:
        """Give up on the outline of the current section."""
        if self.section is not None:
            self.sections.pop(self.section, None)
            self.unread_sections[self.section] = why
        self.shape = None

    def _bmat(self, params: dict[str | None, Any]) -> None:
        """AQUA BMAT: the bedding a material gives every element made of it.

        AQUA registers BMAT by name only, so its number arrives unnamed.
        """
        number = _integer(params.get("NO", params.get(None)))
        if number is not None:
            self.beddings[number] = {
                key: _text(params[key]) for key in ("C", "CT", "CRAC")
                if params.get(key) is not None
            }

    def _group(self, number: int | None) -> int | None:
        """The primary group of an element: the GRP mode, or its number over GDIV."""
        if self.group_mode is not None:
            return self.group_mode
        if number is not None and self.group_divisor and self.group_divisor > 0:
            return number // self.group_divisor
        return None

    # -- construction stages -------------------------------------------------

    def _stage_cs(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        number = _integer(params.get("NO"))
        if number is None:
            raise Symbolic(params)

        def text(key: str) -> str | None:
            return None if params.get(key) is None else _text(params[key])

        self.stages.append({
            "no": number,
            "type": text("TYPE"),
            "title": text("TITL"),
            "days": text("T"),
            "steps": text("NCRE"),
            "source": source,
        })

    def _stage_grp(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """One row of the group table. The last row of a group replaces the rest.

        A row that names no stage means the ``CS`` record above it, except
        that the first row of the table means from the start. The manual says
        neither outright: both were measured on SOFiSTiK 2027.
        """
        self.group_rows += 1
        first = _unless_dash(params.get("ICS1"))
        if first is None and self.group_rows == 1:
            start = 0
        else:
            start = self._stage_number("ACTU" if first is None else first)
        life = (start, self._last_stage(params))
        number = params.get("NO")
        if number is None or _text(number).upper() in ("ALL", "-"):
            self.group_lives.clear()
            self.group_default = life
            return
        for group in _listed(number):
            self.group_lives[group] = life

    def _stage_lc(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        first = _unless_dash(params.get("ICS1"))
        life = (self._stage_number("ACTU" if first is None else first), self._last_stage(params))
        factor = _unless_dash(params.get("FACT"))
        value = 1.0 if factor is None else _number(factor)
        for case in _listed(params.get("NO")):
            self.load_lives.append((case, life, value))

    def _stage_number(self, value: Any) -> int:
        """A stage as a row names it: a number, or ``ACTU`` plus up to nine."""
        number = _integer(value)
        if number is not None:
            return number
        text = _text(value).upper()
        if text.isdigit():
            return int(text)
        actual = re.fullmatch(r"ACT(U|[1-9])", text)
        if actual is None or not self.stages:
            raise Symbolic(value)
        return int(self.stages[-1]["no"]) + (0 if actual[1] == "U" else int(actual[1]))

    def _last_stage(self, params: dict[str | None, Any]) -> int | None:
        value = _unless_dash(params.get("ATIL"))
        return None if value is None else self._stage_number(value)

    # -- tendons -------------------------------------------------------------

    def begin_tendons(self) -> None:
        """What holds from one TENDON record to the next, at a block's start."""
        self.tendon_groups: list[int] = []
        #: The axes this block has begun; it replaces those of one before it.
        self.begun_axes: set[int] = set()
        self.tendon_life: tuple[int | None, int | None, int | None] = (1, 1, None)
        self.jacks: list[str] = []
        self.duct: _DuctWalk | None = None

    def _tendon_axes(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        number = _integer(params.get("NOH", 1))
        if number is None:
            raise Symbolic(params)
        kind = _text(params.get("TYPE", "NODE")).upper()
        axis = self.tendon_axes.get(number)
        if axis is None or number not in self.begun_axes:
            self.begun_axes.add(number)
            axis = self.tendon_axes[number] = _TendonAxisWalk(kind)
            if params.get("S") is not None and _number(params["S"]) != 0:
                # The manual has the stations start there. SOFiSTiK 2027 ran
                # them from 0 all the same.
                axis.failed = "a reference axis with a start station"
        axis.rows.append((params.get("VAL1"), params.get("VAL2"), params.get("VAL3")))

    def _tendon_topp(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        axis = self.tendon_axes.get(_integer(params.get("NOH")) or 0)
        if axis is None or _text(params.get("KIND", "NODE")).upper() != "REFX":
            return  # a duct in spans then says that it has none
        numbers = _integers(params.get("SP"))
        stations = [_metres(value) for value in _items(params.get("S"))]
        if len(numbers) != len(stations):
            raise Symbolic(params)
        # The last number is negative where no cantilever follows it.
        axis.spans += [(abs(no), at) for no, at in zip(numbers, stations)]

    def _tendon_grp(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        number = _integer(params.get("NO"))
        if number is None:
            self.tendon_groups = []  # ALL, or the name of a secondary group
        elif _text(params.get("CMD", "ON")).upper() == "ON":
            self.tendon_groups.append(number)
        else:
            self.tendon_groups = [no for no in self.tendon_groups if no != number]

    def _tendon_tgeo(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        self.duct = None
        number, axis = _integer(params.get("NOG")), _integer(params.get("NOH"))
        if number is None or axis is None:
            raise Symbolic(params)
        curve = params.get("XREF")
        self.duct = self.ducts[number] = _DuctWalk(
            number, axis,
            None if params.get("TITL") is None else _text(params["TITL"]),
            None if curve is None else _identifier(curve),
            list(self.tendon_groups), source,
        )

    def _tendon_ptuv(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        def slope(key: str) -> float | None:
            return None if params.get(key) is None else _value(params[key])

        def metres(key: str) -> float | None:
            return None if params.get(key) is None else _metres(params[key])

        def point() -> _DuctPoint:
            return _DuctPoint(
                _text(params.get("TYPE", "BEAM")).upper(), _metres(params.get("S")),
                metres("U"), metres("V"), slope("DUS"), slope("DVS"),
                metres("DL") or 0.0, metres("DR") or 0.0,
                metres("RH"), metres("RV"), metres("RL"),
            )

        if params.get("CSP") is not None and self.duct is not None:
            self.duct.failed = "a point measured from a section point"
        self._duct_point(point)

    def _tendon_ptsv(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        if self.duct is not None:
            self.duct.polygon = True
        self._duct_point(lambda: _DuctPoint(
            _text(params.get("TYPE", "BEAM")).upper(), _metres(params.get("S")),
            _metres(params.get("U")), _metres(params.get("V")),
        ))

    def _duct_point(self, point: Callable[[], _DuctPoint]) -> None:
        if self.duct is None:
            return
        try:
            self.duct.points.append(point())
        except Symbolic:
            self.duct.failed = "a point of it is a variable"

    def _tendon_cs(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        installed = _integer(params.get("ICS1", 1))
        word = _text(params.get("ICS2", "INST")).upper()
        grouted = installed if word == "INST" else _integer(params.get("ICS2"))
        removed = _unless_dash(params.get("ICS3")) or 0
        if (grouted is None and word != "NONE") or _integer(removed) is None:
            installed = None  # a variable: the tendon is then counted
        # 9999 is never grouted, and 0 is never removed.
        self.tendon_life = (
            installed,
            None if word in ("NONE", "9999") else grouted,
            _integer(removed) or None,
        )

    def _tendon_psig(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """The ends a tendon is stressed from: the same item in all four records."""
        kind = params.get("KIND")
        if kind is not None:
            self.jacks = JACKS.get(_text(kind).upper(), [])
        elif not self.jacks:
            # A second record only changes the steps at the second end.
            self.jacks = JACKS["RI"]

    _tendon_paas = _tendon_pfac = _tendon_pdef = _tendon_psig

    def _tendon_tend(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        number, duct = _integer(params.get("NOT")), _integer(params.get("NOG"))
        if number is None or duct is None:
            raise Symbolic(params)
        installed, grouted, removed = self.tendon_life
        # TENDON overwrites a tendon given twice.
        self.tendons[number] = {
            "no": number,
            "title": None if params.get("TITL") is None else _text(params["TITL"]),
            "duct": duct,
            "count": _integer(params.get("NTEN", 1)),
            "case": _integer(params.get("LC")),
            "jacks": self.jacks,
            "installed": installed,
            "grouted": grouted,
            "removed": removed,
            "by": _text(params.get("TYPE", "REFX")).upper(),
            "ends": [None if params.get(key) is None else _metres(params[key])
                     for key in ("FROM", "TO")],
            "shifts": [_metres(params.get(key)) for key in ("SFRO", "STO")],
            "source": source,
        }

    # -- loads ---------------------------------------------------------------

    def _finalize_free_area(self) -> None:
        """Finish a pending free AREA (+ any TYPE CONT records) and validate its P values."""
        pending = self._pending_area
        if pending is None:
            return
        self._pending_area = None
        case_loads, entry, corners, raw_vals = pending
        explicit = [i for i, v in enumerate(raw_vals) if v is not None]
        if explicit == [0] and raw_vals[0] is not None:
            vals = [raw_vals[0]] * len(corners)
        elif len(explicit) == len(corners):
            vals = [v for v in raw_vals if v is not None]
        else:
            # SOFiLOAD fits omitted values by least squares; never invent them.
            if entry in case_loads:
                case_loads.remove(entry)
            self.skipped["AREA with partial P"] += 1
            return
        centre = _centre(corners)
        arrows = [[round(v, 6) for v in (*corner, val)] for corner, val in zip(corners, vals)]
        arrows.append([round(v, 6) for v in (*centre, sum(vals) / len(vals))])
        entry["arrows"] = arrows
        entry["_polygons"] = [[[*corner, val] for corner, val in zip(corners, vals)]]

    def _load_lc(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        action = params.get("TYPE")
        entry: dict[str, Any] = {
            "no": _integer(params.get("NO")),
            "title": None if params.get("TITL") is None else _text(params["TITL"]),
            "action": None if action is None else _text(action),
            "loads": [],
        }
        dl: list[float] = []
        dl_symbolic = False
        for axis in "XYZ":
            raw = params.get(f"DL{axis}")
            if raw is None:
                dl.append(0.0)
                continue
            try:
                dl.append(_value(raw))
            except Symbolic:
                dl_symbolic = True
                dl.append(0.0)
        if dl_symbolic:
            self.symbolic += 1
        elif any(dl):
            entry["self_weight"] = [round(v, 6) for v in dl]
        facd_raw = params.get("FACD")
        if facd_raw is not None:
            try:
                facd = _value(facd_raw)
            except Symbolic:
                self.symbolic += 1
            else:
                if facd:
                    entry["dead_load_factor"] = round(facd, 6)
        self.cases.append(entry)

    def _load_line(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """A line load: along structural lines, or between two positions."""
        reference = _keyword(params.get("REF"))
        first = _value(params.get("P1"))
        last = first if params.get("P2") is None else _value(params["P2"])
        if reference == "SLN":
            numbers = _integers(params.get("NO"))
            if not numbers:
                raise Symbolic(params)
            stations = None
            if len(numbers) == 1 and params.get("X1") is not None:
                stations = (_metres(params.get("X1")), _metres(params.get("X2")))
            arrows = []
            polylines = []
            for number in numbers:
                pts = self._along(number, first, last, stations)
                arrows += pts
                poly = self._line_polyline(number, first, last, stations)
                if poly:
                    polylines.append(poly)
            self._load(
                params, "LINE", "line " + ", ".join(map(str, numbers)), arrows, source,
                polylines=polylines,
            )
        elif reference is None:
            start, end = self._corner(params, 1), self._corner(params, 2)
            arrows = [
                [*_between(start, end, t), first + (last - first) * t] for t in _steps(5)
            ]
            polylines = [[[*start, first], [*end, last]]]
            self._load(
                params, "LINE", "two positions", arrows, source,
                polylines=polylines,
            )
        else:
            self.skipped[f"LINE on {reference}"] += 1

    def _load_poin(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        reference = _keyword(params.get("REF"))
        value = _value(params.get("P"))
        x, y, z = (_metres(params.get(axis)) for axis in "XYZ")
        if reference == "SLN":
            number = _integer(params.get("NO"))
            if number is None:
                raise Symbolic(params)
            arrows = self._along(number, value, value, (x, x), count=1)
            self._load(params, "POIN", f"line {number}", arrows, source)
        elif reference is None:
            self._load(params, "POIN", "a position", [[x, y, z, value]], source)
        else:
            self.skipped[f"POIN on {reference}"] += 1

    def _load_area(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        reference = _keyword(params.get("REF"))
        kind = _text(params.get("TYPE", "PG")).upper()
        if kind == "CONT" and reference is None:
            if self._pending_area is None:
                self.skipped["AREA CONT without free AREA"] += 1
                return
            _, _, corners, raw_vals = self._pending_area
            # Manual sofiload_1.pdf 3.19: Z1 defaults to 0 on every record,
            # and Z2..Z6 each default to the Z before them in the same record.
            prev_z = 0.0
            new_corners: list[tuple[float, float, float]] = []
            new_vals: list[float | None] = []
            for index in range(1, 7):
                if params.get(f"X{index}") is None:
                    break
                corner, prev_z = self._area_corner(params, index, prev_z)
                p_raw = params.get(f"P{index}")
                new_corners.append(corner)
                new_vals.append(None if p_raw is None else _value(p_raw))
            corners.extend(new_corners)
            raw_vals.extend(new_vals)
            return
        if reference == "SAR":
            number = _integer(params.get("NO"))
            value = _value(params.get("P1"))
            arrows = [
                arrow for area in self.areas if area["no"] == number
                for arrow in self._over(area, lambda x, y, z: value)
            ]
            polygons = [
                poly for area in self.areas if area["no"] == number
                for poly in self._area_polygons(area, lambda x, y, z: value)
            ]
            self._load(params, "AREA", f"area {number}", arrows, source, polygons=polygons)
        elif reference is None:
            corners_new: list[tuple[float, float, float]] = []
            raw_vals_new: list[float | None] = []
            prev_z = 0.0
            for index in range(1, 7):
                if params.get(f"X{index}") is None:
                    break
                corner, prev_z = self._area_corner(params, index, prev_z)
                corners_new.append(corner)
                p_raw = params.get(f"P{index}")
                raw_vals_new.append(None if p_raw is None else _value(p_raw))
            if len(corners_new) < 3:
                raise Symbolic(params)
            if raw_vals_new[0] is None:
                # P1 defaults to 0 only if no value was given; check for symbolic/omitted.
                if params.get("P1") is not None:
                    raise Symbolic(params)
                raw_vals_new[0] = 0.0
            loaded = self._load(params, "AREA", "a polygon", [], source)
            if loaded is not None:
                self._pending_area = (
                    self.cases[-1]["loads"], loaded, corners_new, raw_vals_new,
                )
        else:
            self.skipped[f"AREA on {reference}"] += 1

    def _load_node(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """A load on SOFiMSHA nodes. ``PP``/``MM``/``VV`` carry global vectors."""
        if not self.cases:
            self.skipped["NODE before any LC"] += 1
            return
        numbers = _integers(params.get("NO"))
        if not numbers:
            raise Symbolic(params)
        for key in ("EXX", "EYY", "EZZ"):
            ecc = params.get(key)
            if ecc is not None:
                try:
                    if _metres(ecc) != 0.0:
                        self.skipped["NODE eccentricity moment"] += 1
                        break
                except Symbolic:
                    self.skipped["NODE eccentricity moment"] += 1
                    break
        kind = _text(params.get("TYPE", "PG")).upper()
        target = "node " + ", ".join(map(str, numbers))
        at = {node["no"]: node for node in self.nodes}
        if kind == "VV":
            force = [_value(params.get(f"P{index}", 0)) for index in (1, 2, 3)]
            moment_vec = [_value(params.get(f"P{index}", 0)) for index in (4, 5, 6)]
            f_mag = math.hypot(*force)
            m_mag = math.hypot(*moment_vec)
            if f_mag:
                f_dir = [v / f_mag for v in force]
                arrows = [[*_xyz(at[no]), f_mag] for no in numbers if no in at]
                self._load(params, "NODE", target, arrows, source, direction=f_dir)
            if m_mag:
                m_dir = [v / m_mag for v in moment_vec]
                arrows = [[*_xyz(at[no]), m_mag] for no in numbers if no in at]
                self._load(params, "NODE", target, arrows, source, direction=m_dir, moment=True)
            if not f_mag and not m_mag:
                arrows = [[*_xyz(at[no]), 0.0] for no in numbers if no in at]
                self._load(params, "NODE", target, arrows, source)
            return
        direction = None
        is_moment = False
        if kind in ("PP", "MM"):
            vector = [_value(params.get(f"P{index}", 0)) for index in (1, 2, 3)]
            value = math.hypot(*vector)
            direction = [v / value for v in vector] if value else None
            is_moment = kind == "MM"
        else:
            value = _value(params.get("P1"))
        arrows = [[*_xyz(at[no]), value] for no in numbers if no in at]
        self._load(params, "NODE", target, arrows, source, direction=direction, moment=is_moment)

    def _load_quad(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """A load on the elements of a group, drawn on the areas of that group
        and on the plane elements given in it.

        ``X Y Z`` and ``DPX DPY DPZ`` make the value vary linearly in space,
        which is how an earth pressure is given.
        """
        self._load_elements(params, "QUAD", self.quads, source)

    def _load_bric(self, module: str, params: dict[str | None, Any], source: str | None) -> None:
        """A load per unit volume on the solids of a group, at their centres."""
        self._load_elements(params, "BRIC", self.bricks, source)

    def _load_elements(
        self,
        params: dict[str | None, Any],
        record: str,
        elements: list[dict[str, Any]],
        source: str | None,
    ) -> None:
        if _keyword(params.get("FROM")) != "GRP":
            self.skipped[f"{record} by element number"] += 1
            return
        groups = _integers(params.get("TO"))
        if not groups:
            raise Symbolic(params)
        value = _value(params.get("P"))
        origin = [_metres(params.get(axis)) for axis in "XYZ"]
        slope = [_value(params.get(f"DP{axis}", 0)) for axis in "XYZ"]

        def at(x: float, y: float, z: float) -> float:
            return value + sum(d * (c - o) for d, c, o in zip(slope, (x, y, z), origin))

        arrows = [
            arrow for area in self.areas if area["group"] in groups and record == "QUAD"
            for arrow in self._over(area, at)
        ]
        polygons: list[list[list[float]]] = []
        if record == "QUAD":
            polygons = [
                poly for area in self.areas if area["group"] in groups
                for poly in self._area_polygons(area, at)
            ]
        nodes = {node["no"]: node for node in self.nodes}
        centres = []
        for element in elements:
            if element["group"] in groups and all(no in nodes for no in element["nodes"]):
                pts = [_xyz(nodes[no]) for no in element["nodes"]]
                centres.append(_centre(pts))
                if record == "QUAD":
                    polygons.append([[*pt, at(*pt)] for pt in pts])
        step = max(1, math.ceil(len(centres) / MOST_ARROWS))
        arrows += [[*centre, at(*centre)] for centre in centres[::step]]
        self._load(
            params, record, "group " + ", ".join(map(str, groups)), arrows, source,
            polygons=polygons or None,
        )

    def _load(
        self,
        params: dict[str | None, Any],
        record: str,
        target: str,
        arrows: list[list[float]],
        source: str | None,
        *,
        direction: Sequence[float] | None = None,
        moment: bool = False,
        polygons: list[list[list[float]]] | None = None,
        polylines: list[list[list[float]]] | None = None,
    ) -> dict[str, Any] | None:
        if not self.cases:
            self.skipped[f"{record} before any LC"] += 1
            return None
        kind = _text(params.get("TYPE", "PG")).upper()
        if direction is None:
            if kind == "PG":
                direction = self.gravity
            elif kind in GLOBAL_DIRECTIONS:
                direction = GLOBAL_DIRECTIONS[kind]
            elif kind in MOMENT_DIRECTIONS:
                direction = MOMENT_DIRECTIONS[kind]
                moment = True
            elif kind in LOCAL_MOMENTS:
                moment = True
        keys = ("P1", "P2", "P3") if kind in ("PP", "MM") else (
            ("P1", "P2", "P3", "P4", "P5", "P6") if kind == "VV" else ("P", "P1", "P2")
        )
        written = [_text(params[key]) for key in keys if params.get(key) is not None]
        entry: dict[str, Any] = {
            "record": record,
            "type": kind,
            "target": target,
            "value": (", ".join(written) if kind in ("PP", "MM", "VV")
                      else " to ".join(dict.fromkeys(written))),
            "direction": list(direction) if direction is not None else None,
            "arrows": [[round(v, 6) for v in arrow] for arrow in arrows],
            "source": source,
        }
        if moment:
            entry["moment"] = True
        if polygons:
            entry["_polygons"] = [poly for poly in polygons if len(poly) >= 3]
        if polylines:
            entry["_polylines"] = [line for line in polylines if len(line) >= 2]
        self.cases[-1]["loads"].append(entry)
        return entry

    def _along(
        self,
        number: int,
        first: float,
        last: float,
        stations: tuple[float, float] | None,
        count: int = 5,
    ) -> list[list[float]]:
        """Arrows along structural line ``number``, between two stations."""
        line = next((line for line in self.lines if line["no"] == number), None)
        points = {point["no"]: point for point in self.points}
        if line is None or line["a"] not in points or line["b"] not in points:
            return []
        steps = [0.0] if count == 1 else _steps(count)
        on = self.on_axis(line)
        if on is not None:
            # Along the curve, as the line is drawn: x is a length along it.
            axis, sa, sb = on
            assert axis.alignment is not None
            length = abs(sb - sa) or 1.0
            start, end = stations if stations is not None else (0.0, length)
            return [
                [*axis.alignment.point(sa + (sb - sa) * (start + (end - start) * t) / length),
                 first + (last - first) * t]
                for t in steps
            ]
        a, b = _xyz(points[line["a"]]), _xyz(points[line["b"]])
        length = math.dist(a, b) or 1.0
        start, end = stations if stations is not None else (0.0, length)
        return [
            [*_between(a, b, (start + (end - start) * t) / length), first + (last - first) * t]
            for t in steps
        ]

    def _line_polyline(
        self,
        number: int,
        first: float,
        last: float,
        stations: tuple[float, float] | None,
    ) -> list[list[float]]:
        """Ordered polyline for a line load: two endpoints if straight, finely sampled if curved."""
        line = next((line for line in self.lines if line["no"] == number), None)
        if line is None:
            return []
        count = 17 if self.on_axis(line) is not None else 2
        return self._along(number, first, last, stations, count=count)

    def on_axis(self, line: dict[str, Any]) -> "tuple[_AxisWalk, float, float] | None":
        """The axis a line runs along, and the stations of its ends, when
        the line names the axis and both its ends lie on it."""
        along = self.axes.get(line.get("axis") or "")
        if along is None or along.alignment is None:
            return None
        on = {point["no"]: point.get("on") for point in self.points}
        ends = on.get(line["a"]), on.get(line["b"])
        if None in ends or {end[0] for end in ends if end} != {along.name}:
            return None
        (_, a), (_, b) = ends  # type: ignore[misc]
        return along, a, b

    def _area_polygons(self, area: dict[str, Any], value: Any) -> list[list[list[float]]]:
        """Outer boundary loop of an area, each vertex carrying its evaluated load value.

        Interior loops (openings) are skipped, and a loop with a missing point
        is counted rather than drawn as a distorted polygon.
        """
        if not area["loops"]:
            return []
        points = {point["no"]: point for point in self.points}
        loop = area["loops"][0]
        if any(no not in points for no in loop):
            self.skipped["area load on incomplete boundary"] += 1
            return []
        corners = [_xyz(points[no]) for no in loop]
        if len(corners) < 3:
            return []
        return [[[*corner, value(*corner)] for corner in corners]]

    def _over(self, area: dict[str, Any], value: Any) -> list[list[float]]:
        """Arrows over an area: its corners, the middle of each edge, its centre."""
        points = {point["no"]: point for point in self.points}
        corners = [_xyz(points[no]) for no in area["loops"][0] if no in points]
        if not corners:
            return []
        centre = _centre(corners)
        spots = [centre, *corners]
        spots += [_between(centre, corner, 0.5) for corner in corners]
        spots += [
            _between(corner, corners[(i + 1) % len(corners)], 0.5)
            for i, corner in enumerate(corners)
        ]
        return [[*spot, value(*spot)] for spot in spots]

    def _corner(self, params: dict[str | None, Any], index: int) -> tuple[float, float, float]:
        """Corner ``index`` of a free load: three coordinates, or ``GPT n``."""
        x = params.get(f"X{index}")
        if _keyword(x) == "GPT":
            number = _integer(params.get(f"Y{index}"))
            point = next((p for p in self.points if p["no"] == number), None)
            if point is None:
                raise Symbolic(params)
            return _xyz(point)
        return (_metres(x), _metres(params.get(f"Y{index}")), _metres(params.get(f"Z{index}")))

    def _area_corner(
        self, params: dict[str | None, Any], index: int, prev_z: float
    ) -> tuple[tuple[float, float, float], float]:
        """Corner ``index`` of an ``AREA`` record, carrying ``Z`` forward within the record."""
        x = params.get(f"X{index}")
        if _keyword(x) == "GPT":
            corner = self._corner(params, index)
            return corner, corner[2]
        z_raw = params.get(f"Z{index}")
        z = prev_z if z_raw is None else _metres(z_raw)
        return (_metres(x), _metres(params.get(f"Y{index}")), z), z

    # -- helpers -------------------------------------------------------------

    def _position(self, params: dict[str | None, Any], source: str | None) -> dict[str, Any]:
        return {
            "no": _integer(params.get("NO")),
            "x": _metres(params.get("X")),
            "y": _metres(params.get("Y")),
            "z": _metres(params.get("Z")),
            "fix": _fix(params.get("FIX")),
            "source": source,
        }

    def _loop(self, lines: list[int]) -> list[int]:
        """The points around a closed chain of structural lines."""
        ends = {line["no"]: (line["a"], line["b"]) for line in self.lines}
        edges = [ends[no] for no in lines if no in ends]
        if len(edges) != len(lines):
            raise Symbolic(lines)
        return _chain(edges)


def _xyz(point: dict[str, Any]) -> tuple[float, float, float]:
    return (point["x"], point["y"], point["z"])


def _between(
    a: tuple[float, float, float], b: tuple[float, float, float], t: float
) -> tuple[float, float, float]:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def _centre(corners: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    n = len(corners)
    return (
        sum(c[0] for c in corners) / n,
        sum(c[1] for c in corners) / n,
        sum(c[2] for c in corners) / n,
    )


def _steps(count: int) -> list[float]:
    return [index / (count - 1) for index in range(count)]


def _chain(edges: list[tuple[int, int]]) -> list[int]:
    """Order edges, each given either way round, into one loop of points."""
    if not edges:
        return []
    loop = list(edges[0])
    rest = list(edges[1:])
    while rest:
        for index, (a, b) in enumerate(rest):
            if a == loop[-1]:
                loop.append(b)
            elif b == loop[-1]:
                loop.append(a)
            else:
                continue
            del rest[index]
            break
        else:
            break  # not one loop: draw what joins up
    if len(loop) > 1 and loop[0] == loop[-1]:
        loop.pop()
    return loop


# --------------------------------------------------------------------------
# Load layout: merged area patches, line ribbons, arrows and labels
# --------------------------------------------------------------------------

_COS_TURN = math.cos(math.radians(25.0))
_COS_STRAIGHT = math.cos(math.radians(5.0))


def _dot3(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _is_turn(a: Sequence[float], mid: Sequence[float], b: Sequence[float]) -> bool:
    u = (mid[0] - a[0], mid[1] - a[1], mid[2] - a[2])
    w = (b[0] - mid[0], b[1] - mid[1], b[2] - mid[2])
    lu, lw = math.hypot(*u), math.hypot(*w)
    return lu > 1e-9 and lw > 1e-9 and _dot3(u, w) / (lu * lw) < _COS_TURN


def _poly_normal(poly: Sequence[Sequence[float]]) -> tuple[float, float, float]:
    """Unit normal of a 3D polygon by Newell's method, or (0, 0, 0) if degenerate."""
    nx = ny = nz = 0.0
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    length = math.hypot(nx, ny, nz)
    return (nx / length, ny / length, nz / length) if length > 1e-12 else (0.0, 0.0, 0.0)


def _model_size(walk: "_Walk", axes: list[dict[str, Any]]) -> float:
    """Bounding-box diagonal of the structural model, at least 1.0 m."""
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for p in (*walk.points, *walk.nodes):
        xs.append(p["x"])
        ys.append(p["y"])
        zs.append(p["z"])
    for axis in axes:
        for pt in axis["path"]:
            xs.append(pt[0])
            ys.append(pt[1])
            zs.append(pt[2])
    if not xs:
        return 1.0
    return max(math.hypot(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)), 1.0)


def _simplify_loop(loop: list[list[float]], ref_mag: float) -> list[list[float]]:
    """Drop collinear intermediate vertices whose load value lies linearly along the edge."""
    pts = list(loop)
    tol_v = 0.005 * max(ref_mag, 1.0)
    changed = True
    while changed and len(pts) > 3:
        changed = False
        kept: list[list[float]] = []
        n = len(pts)
        for i in range(n):
            a = kept[-1] if kept else pts[i - 1]
            b = pts[i]
            c = pts[(i + 1) % n]
            u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            w = (c[0] - b[0], c[1] - b[1], c[2] - b[2])
            lu, lw = math.hypot(*u), math.hypot(*w)
            if lu <= 1e-9 or lw <= 1e-9:
                changed = True
                continue
            if _dot3(u, w) / (lu * lw) >= _COS_STRAIGHT:
                expected_v = a[3] + (c[3] - a[3]) * (lu / (lu + lw))
                if abs(b[3] - expected_v) <= tol_v:
                    changed = True
                    continue
            kept.append(b)
        if len(kept) >= 3:
            pts = kept
        else:
            break
    return pts


def _chain_border_loops(
    edges: list[tuple[tuple[int, int, int], tuple[int, int, int], list[float], list[float]]],
) -> list[list[list[float]]]:
    """Chain directed boundary edges into closed polygon loops."""
    outgoing: dict[tuple[int, int, int], list[int]] = {}
    for idx, (ka, _, _, _) in enumerate(edges):
        outgoing.setdefault(ka, []).append(idx)
    used = [False] * len(edges)
    loops: list[list[list[float]]] = []
    for start_idx in range(len(edges)):
        if used[start_idx]:
            continue
        used[start_idx] = True
        start_k, curr_k, pt_a, _ = edges[start_idx]
        loop = [pt_a]
        while curr_k != start_k:
            candidates = outgoing.get(curr_k, [])
            nxt_idx = next((idx for idx in candidates if not used[idx]), None)
            if nxt_idx is None:
                break
            used[nxt_idx] = True
            _, curr_k, pt_a, _ = edges[nxt_idx]
            loop.append(pt_a)
        if curr_k == start_k and len(loop) >= 3:
            loops.append(loop)
    return loops


def _build_area_patches(
    raw_polys: list[list[list[float]]],
    max_area: float,
    model_size: float,
    skipped: Counter[str],
    *,
    flat: bool,
) -> list[dict[str, Any]]:
    """Merge coplanar touching polygons into unified load patches with outer loops,
    corner/kink arrows, and value labels."""
    tol = max(1e-4, model_size * 1e-5)

    def pk(p: Sequence[float]) -> tuple[int, int, int]:
        return (round(p[0] / tol), round(p[1] / tol), round(p[2] / tol))

    normals = [_poly_normal(poly) for poly in raw_polys]
    signs: list[int] = []
    for poly in raw_polys:
        if flat:
            signs.append(1)
        else:
            peak = max((pt[3] for pt in poly), key=abs, default=0.0)
            signs.append(-1 if peak < 0 else 1)

    edge_map: dict[
        tuple[tuple[int, int, int], tuple[int, int, int]],
        list[tuple[int, int, int, tuple[int, int, int], tuple[int, int, int]]],
    ] = {}
    for pi, poly in enumerate(raw_polys):
        n = len(poly)
        for i in range(n):
            j = (i + 1) % n
            ka, kb = pk(poly[i]), pk(poly[j])
            if ka == kb:
                continue
            key = (ka, kb) if ka < kb else (kb, ka)
            edge_map.setdefault(key, []).append((pi, i, j, ka, kb))

    parent = list(range(len(raw_polys)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for entries in edge_map.values():
        if len(entries) < 2:
            continue
        for a_idx in range(len(entries)):
            pi, i0, j0, ka0, _ = entries[a_idx]
            na = normals[pi]
            if na == (0.0, 0.0, 0.0):
                continue
            for b_idx in range(a_idx + 1, len(entries)):
                pj, i1, j1, ka1, _ = entries[b_idx]
                if pi == pj or signs[pi] != signs[pj]:
                    continue
                nb = normals[pj]
                if nb == (0.0, 0.0, 0.0) or abs(_dot3(na, nb)) < 0.995:
                    continue
                same_order = ka0 == ka1
                va0, va1 = raw_polys[pi][i0][3], raw_polys[pi][j0][3]
                vb0 = raw_polys[pj][i1][3] if same_order else raw_polys[pj][j1][3]
                vb1 = raw_polys[pj][j1][3] if same_order else raw_polys[pj][i1][3]
                lim = (
                    1e-3 * max(1.0, abs(va0), abs(va1))
                    if flat
                    else 0.05 * max_area + 1e-6
                )
                if abs(va0 - vb0) <= lim and abs(va1 - vb1) <= lim:
                    r1, r2 = find(pi), find(pj)
                    if r1 != r2:
                        parent[r1] = r2

    groups: dict[int, list[int]] = {}
    for pi in range(len(raw_polys)):
        groups.setdefault(find(pi), []).append(pi)

    patches: list[dict[str, Any]] = []
    long_edge = max(model_size * 0.28, model_size * 0.13 * 2.8)
    for idxs in groups.values():
        ref_n = normals[idxs[0]]
        oriented: list[list[list[float]]] = []
        edge_counts: Counter[tuple[tuple[int, int, int], tuple[int, int, int]]] = Counter()
        for pi in idxs:
            poly = list(raw_polys[pi])
            if _dot3(normals[pi], ref_n) < 0:
                poly.reverse()
            oriented.append(poly)
            n = len(poly)
            for i in range(n):
                ka, kb = pk(poly[i]), pk(poly[(i + 1) % n])
                if ka != kb:
                    edge_counts[(ka, kb) if ka < kb else (kb, ka)] += 1

        border_edges: list[
            tuple[tuple[int, int, int], tuple[int, int, int], list[float], list[float]]
        ] = []
        for poly in oriented:
            n = len(poly)
            for i in range(n):
                j = (i + 1) % n
                ka, kb = pk(poly[i]), pk(poly[j])
                if ka == kb:
                    continue
                if edge_counts[(ka, kb) if ka < kb else (kb, ka)] == 1:
                    border_edges.append((ka, kb, poly[i], poly[j]))

        chained = _chain_border_loops(border_edges)
        ref_mag = max_area if not flat else max(
            (abs(pt[3]) for poly in oriented for pt in poly), default=1.0
        )
        loops = (
            [_simplify_loop(lp, ref_mag) for lp in chained]
            if chained
            else oriented
        )
        all_pts = [pt for lp in loops for pt in lp]
        if not all_pts:
            continue
        cx = sum(p[0] for p in all_pts) / len(all_pts)
        cy = sum(p[1] for p in all_pts) / len(all_pts)
        cz = sum(p[2] for p in all_pts) / len(all_pts)
        cv = sum(p[3] for p in all_pts) / len(all_pts)
        centre = [round(cx, 6), round(cy, 6), round(cz, 6), round(cv, 6)]
        rounded_loops = [[[round(v, 6) for v in pt] for pt in lp] for lp in loops]

        if flat:
            patches.append({
                "loops": rounded_loops,
                "centre": centre,
                "labels": [[*centre, 70 + len(idxs)]],
                "flat": True,
            })
            continue

        vmin = min(p[3] for p in all_pts)
        vmax = max(p[3] for p in all_pts)
        v_range = vmax - vmin
        peak_abs = max(abs(vmin), abs(vmax), 1e-9)

        arrows: list[list[float]] = []
        corners: list[list[float]] = []
        for lp in loops:
            n = len(lp)
            lp_corners: list[int] = []
            for i in range(n):
                prev, curr, nxt = lp[i - 1], lp[i], lp[(i + 1) % n]
                kink = False
                if v_range > 0.02 * peak_abs:
                    d0 = math.dist(prev[:3], curr[:3])
                    d1 = math.dist(nxt[:3], curr[:3])
                    if d0 > 1e-9 and d1 > 1e-9:
                        s0 = (prev[3] - curr[3]) / d0
                        s1 = (nxt[3] - curr[3]) / d1
                        diff = abs(s0 + s1)
                        kink = (
                            diff > 0.3 * max(abs(s0), abs(s1))
                            and diff * min(d0, d1) > 0.01 * v_range
                        )
                if _is_turn(prev, curr, nxt) or kink:
                    lp_corners.append(i)
            # Smooth closed loop (e.g. full circle): pick up to 6 evenly spaced stations.
            if len(lp_corners) < 3 and n >= 3:
                step = max(1, round(n / 6))
                lp_corners = list(range(0, n, step))
            for i in lp_corners:
                pt = lp[i]
                corners.append(pt)
                if abs(pt[3]) >= 0.04 * max_area:
                    arrows.append([round(v, 6) for v in pt])
            # Balanced midpoint arrow on long edges of simple structural loops.
            if 3 <= len(lp_corners) <= 8 and n <= 16:
                corner_set = set(lp_corners)
                for i in range(n):
                    j = (i + 1) % n
                    if i not in corner_set or j not in corner_set:
                        continue
                    a, b = lp[i], lp[j]
                    if math.dist(a[:3], b[:3]) < long_edge:
                        continue
                    vm = 0.5 * (a[3] + b[3])
                    if abs(vm) < 0.04 * max_area:
                        continue
                    mid = _between((a[0], a[1], a[2]), (b[0], b[1], b[2]), 0.5)
                    arrows.append([round(v, 6) for v in (*mid, vm)])

        if v_range <= 0.02 * peak_abs or not corners:
            val = vmax if abs(vmax) >= abs(vmin) else vmin
            labels = [[centre[0], centre[1], centre[2], round(val, 6), 100 + len(idxs)]]
        else:
            labels = [
                [
                    round(pt[0], 6), round(pt[1], 6), round(pt[2], 6), round(pt[3], 6),
                    80 + len(idxs) + (10 if abs(pt[3]) >= 0.9 * peak_abs else 0),
                ]
                for pt in corners
            ]

        patches.append({
            "loops": rounded_loops,
            "centre": centre,
            "arrows": arrows,
            "labels": labels,
        })

    if len(patches) > MOST_POLYGONS:
        skipped["area load patches over limit"] += len(patches) - MOST_POLYGONS
        patches = patches[:MOST_POLYGONS]
    return patches


def _build_line_ribbons(
    raw_lines: list[list[list[float]]],
    direction: Sequence[float] | None,
    max_line: float,
    model_size: float,
    *,
    flat: bool,
) -> list[dict[str, Any]]:
    """Work out line-load ribbons, arrow stations, axial detection and labels."""
    ribbons: list[dict[str, Any]] = []
    for line in raw_lines:
        rounded = [[round(v, 6) for v in pt] for pt in line]
        if flat or direction is None:
            if len(line) == 2:
                mid = _between(
                    (line[0][0], line[0][1], line[0][2]),
                    (line[1][0], line[1][1], line[1][2]),
                    0.5,
                )
                mid_v = 0.5 * (line[0][3] + line[1][3])
            else:
                m = line[len(line) // 2]
                mid, mid_v = (m[0], m[1], m[2]), m[3]
            ribbons.append({
                "points": rounded,
                "flat": True,
                "labels": [[round(v, 6) for v in (*mid, mid_v)] + [75]],
            })
            continue

        # Straight line parallel to the load direction: axial load.
        if len(line) == 2:
            a, b = (line[0][0], line[0][1], line[0][2]), (line[1][0], line[1][1], line[1][2])
            seg = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            slen = math.hypot(*seg)
            if slen > 1e-9 and abs(_dot3(seg, direction) / slen) > 0.97:
                v0, v1 = line[0][3], line[1][3]
                peak = v0 if abs(v0) >= abs(v1) else v1
                mid = _between(a, b, 0.5)
                arrows = [[round(v, 6) for v in (*mid, peak)]] if peak else []
                peak_abs = max(abs(v0), abs(v1), 1e-9)
                if abs(v1 - v0) <= 0.02 * peak_abs:
                    labels = [[round(v, 6) for v in (*mid, peak)] + [90]]
                else:
                    labels = [
                        [*rounded[0], 90],
                        [*rounded[1], 90],
                    ]
                ribbons.append({
                    "points": rounded,
                    "axial": True,
                    "arrows": arrows,
                    "labels": labels,
                })
                continue

        # Transverse line load ribbon.
        arrows = []
        if len(line) == 2:
            a, b = (line[0][0], line[0][1], line[0][2]), (line[1][0], line[1][1], line[1][2])
            slen = math.dist(a, b)
            count = min(7, max(2, round(slen / (model_size * 0.14)) + 1))
            for k in range(count):
                u = k / (count - 1)
                val = line[0][3] + (line[1][3] - line[0][3]) * u
                if abs(val) < 0.04 * max_line:
                    continue
                pos = _between(a, b, u)
                arrows.append([round(v, 6) for v in (*pos, val)])
        else:
            step = max(1, round((len(line) - 1) / 5))
            for i, pt in enumerate(line):
                at = (
                    i == 0
                    or i == len(line) - 1
                    or i % step == 0
                    or _is_turn(line[i - 1], pt, line[i + 1])
                )
                if at and abs(pt[3]) >= 0.04 * max_line:
                    arrows.append([round(v, 6) for v in pt])

        vals = [pt[3] for pt in line]
        lo, hi = min(vals), max(vals)
        peak_abs = max(abs(lo), abs(hi), 1e-9)
        if hi - lo <= 0.02 * peak_abs:
            val = hi if abs(hi) >= abs(lo) else lo
            if len(line) == 2:
                mid = _between(
                    (line[0][0], line[0][1], line[0][2]),
                    (line[1][0], line[1][1], line[1][2]),
                    0.5,
                )
            else:
                m = line[len(line) // 2]
                mid = (m[0], m[1], m[2])
            labels = [[round(v, 6) for v in (*mid, val)] + [95]]
        else:
            labels = [[*rounded[0], 88], [*rounded[-1], 88]]

        ribbons.append({
            "points": rounded,
            "arrows": arrows,
            "labels": labels,
        })
    return ribbons


def _build_load_displays(walk: "_Walk", axes: list[dict[str, Any]]) -> None:
    """Resolve merged area patches, line ribbons, arrows and labels in Python."""
    model_size = _model_size(walk, axes)
    for case in walk.cases:
        max_area = 0.0
        max_line = 0.0
        for load in case["loads"]:
            if not load.get("direction") or load.get("moment"):
                continue
            for poly in load.get("_polygons") or ():
                for pt in poly:
                    max_area = max(max_area, abs(pt[3]))
            for line in load.get("_polylines") or ():
                for pt in line:
                    max_line = max(max_line, abs(pt[3]))

        for load in case["loads"]:
            raw_polys: list[list[list[float]]] | None = load.pop("_polygons", None)
            raw_lines: list[list[list[float]]] | None = load.pop("_polylines", None)
            if load.get("moment"):
                continue
            direction = load.get("direction")
            if raw_polys:
                if direction is not None:
                    peak = max((abs(pt[3]) for poly in raw_polys for pt in poly), default=0.0)
                    if peak == 0.0:
                        pts = [(pt[0], pt[1], pt[2]) for poly in raw_polys for pt in poly]
                        load["zero"] = True
                        load["zero_at"] = [round(v, 6) for v in _centre(pts)]
                    else:
                        load["patches"] = _build_area_patches(
                            raw_polys, max_area, model_size, walk.skipped, flat=False,
                        )
                else:
                    load["patches"] = _build_area_patches(
                        raw_polys, 0.0, model_size, walk.skipped, flat=True,
                    )
            elif raw_lines:
                if direction is not None:
                    peak = max((abs(pt[3]) for line in raw_lines for pt in line), default=0.0)
                    if peak == 0.0:
                        pts = [(pt[0], pt[1], pt[2]) for line in raw_lines for pt in line]
                        load["zero"] = True
                        load["zero_at"] = [round(v, 6) for v in _centre(pts)]
                    else:
                        load["ribbons"] = _build_line_ribbons(
                            raw_lines, direction, max_line, model_size, flat=False,
                        )
                else:
                    load["ribbons"] = _build_line_ribbons(
                        raw_lines, None, 0.0, model_size, flat=True,
                    )


# --------------------------------------------------------------------------
# Values
# --------------------------------------------------------------------------


def _metres(value: Any) -> float:
    """A coordinate, in metres. A missing one is zero, as in CADINP."""
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise Symbolic(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, Q) and value.unit in METRES and isinstance(value.value, (int, float)):
        return float(value.value) * METRES[value.unit]
    raise Symbolic(value)


#: The arithmetic a load value may hold, such as ``62.0/1.35``.
_OPERATORS: dict[type, Any] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _value(value: Any) -> float:
    """A load value, as a number. An expression of numbers alone is worked out."""
    if isinstance(value, bool) or value is None:
        raise Symbolic(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, Q) and isinstance(value.value, (int, float)):
        return float(value.value)
    if isinstance(value, (Expr, Raw)):
        try:
            return _arithmetic(ast.parse(value.text.replace("^", "**"), mode="eval").body)
        except (SyntaxError, KeyError, TypeError, ZeroDivisionError):
            raise Symbolic(value) from None
    raise Symbolic(value)


def _arithmetic(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp):
        return float(_OPERATORS[type(node.op)](_arithmetic(node.left), _arithmetic(node.right)))
    if isinstance(node, ast.UnaryOp):
        return float(_OPERATORS[type(node.op)](_arithmetic(node.operand)))
    raise TypeError(node)


def _number(value: Any) -> float | None:
    """A value that may be left unknown: a number, or None for a variable."""
    try:
        return None if value is None else _value(value)
    except Symbolic:
        return None


def _selects(params: dict[str | None, Any]) -> bool:
    """Whether an element record selects elements rather than defining one.

    Under a secondary group, ``QUAD GRP 11`` and ``QUAD 1651,3113`` name
    elements that exist already. They draw nothing, as a setting draws
    nothing, so they are neither drawn nor counted.
    """
    number = params.get("NO")
    return number is not None and _integer(number) is None


def _keyword(value: Any) -> str | None:
    return None if value is None else _text(value).upper()


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    number = getattr(value, "no", None)  # a Ref handle
    return number if isinstance(number, int) else None


def _items(value: Any) -> Sequence[Any]:
    """What a value holds: the items of a list, or itself."""
    if isinstance(value, List):
        return value.items
    if isinstance(value, (list, tuple)):
        return value
    return [] if value is None else [value]


def _integers(value: Any) -> list[int]:
    out = [_integer(item) for item in _items(value)]
    return [no for no in out if no is not None] if all(n is not None for n in out) else []


def _unless_dash(value: Any) -> Any:
    """A value, or None for the ``-`` that skips a position in a record."""
    return None if value is None or _text(value) == "-" else value


def _listed(value: Any) -> list[int]:
    """The numbers a value names, as handles, as integers or as ``"1,2"``."""
    items: Iterable[Any] = (
        value.items if isinstance(value, List)
        else value if isinstance(value, (list, tuple))
        else [value]
    )
    out: list[int] = []
    for item in items:
        number = _integer(item)
        if number is not None:
            out.append(number)
            continue
        for text in _text(item).split(","):
            if not text.strip().isdigit():
                raise Symbolic(value)
            out.append(int(text))
    return out


def _identifier(value: Any) -> str:
    """An identifier as CADINP reads it: the text, without its quotes."""
    name = getattr(value, "name", None)
    if isinstance(name, str):
        return name
    return _text(value).strip("'\"") if value is not None else ""


def _section_number(value: Any) -> Any:
    """A section value: a number in the units its coordinate uses, or an
    :class:`~bearskin.outline.Expression` of variables."""
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise Unresolved(f"{value!r} is not a number")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, Q) and isinstance(value.value, (int, float)):
        return float(value.value) * MILLIMETRES.get(value.unit.lower(), 1.0)
    term = getattr(value, "term", None)
    if callable(term):  # a SectionVariable, or a Formula of them
        return Expression(str(term()))
    if isinstance(value, (Expr, Raw)):
        return Expression(value.text.strip("'\"").lstrip("="))
    raise Unresolved(f"{_text(value)} is not a value the viewer works out")


def _slope(slope: Any, value: Any) -> Any:
    """A ``GAXV`` slope, in the units :func:`_section_number` gives its value.

    A bare slope is in the value's unit per metre of station, so a value
    given in metres scales its slope to millimetres with it.
    """
    if slope is None:
        return 0.0
    if isinstance(slope, (int, float)) and not isinstance(slope, bool)             and isinstance(value, Q) and isinstance(value.value, (int, float)):
        return float(slope) * MILLIMETRES.get(value.unit.lower(), 1.0)
    return _section_number(slope)


def _spot(params: dict[str | None, Any]) -> Spot:
    """A point, vertex or circle centre of a section, with its reference."""
    reference = params.get("REFP")
    direction = params.get("REFD")
    if direction is not None and not callable(getattr(direction, "term", None))             and not isinstance(direction, (int, float)):
        direction = _text(direction).strip("'\"")
    elif direction is not None:
        direction = _section_number(direction)
    name = params.get("NO")
    return Spot(
        _section_number(params.get("Y")),
        _section_number(params.get("Z")),
        None if name is None else _identifier(name),
        None if reference is None else _identifier(reference),
        direction,
    )


def _radius(value: Any) -> float | None:
    """A plan radius. CADINP's 0 is a straight, which bearskin.alignment
    spells None."""
    radius = _metres(value) if value is not None else 0.0
    return radius or None


#: Sides of the polygon a circular hole is drawn as.
CIRCLE_SIDES = 24

#: PLAT parameters that bend it or measure it from another point.
PLATE_PLACING = ("R", "PHI", "REFA", "RFDA", "RFSA", "REFE", "RFDE", "RFSE")


def stacked(plates: list[tuple[float, float, float, float]]) -> list[tuple[float, float]]:
    """The one outline round rectangles of y and z that stand on each other.

    Each level has to be in one piece and stand on the one before, as in an
    I, a T or a flat. A box does not, and raises.
    """
    levels: list[float] = []
    for level in sorted(z for _, _, a, b in plates for z in (a, b)):
        if not levels or level - levels[-1] > 1e-3:
            levels.append(level)
    right: list[tuple[float, float]] = []
    left: list[tuple[float, float]] = []
    for top, bottom in zip(levels, levels[1:]):
        middle = (top + bottom) / 2
        spans = sorted((a, b) for a, b, upper, lower in plates if upper < middle < lower)
        if not spans:
            raise Unresolved("plates with a gap between them")
        start, end = spans[0]
        for a, b in spans[1:]:
            if a > end + 1e-3:
                raise Unresolved("plates side by side")
            end = max(end, b)
        if right and min(end, right[-1][0]) - max(start, left[-1][0]) < 1e-3:
            raise Unresolved("plates that do not touch")
        for side, y in ((right, end), (left, start)):
            if side and abs(side[-1][0] - y) < 1e-6:
                side[-1] = (y, bottom)
            else:
                side += [(y, top), (y, bottom)]
    return right + left[::-1]


#: PROF parameters that give it another shape or place than its designation.
PROFILE_CHANGES = ("VD", "VB", "VS", "VT", "VR1", "VR2", "VB2", "VT2",
                   "SYM", "REFP", "REFD", "REFS", "REFR")


def _draw_sections(walk: "_Walk") -> None:
    """The outline of its section on every line and beam that has one.

    A section, or a direction of its local axes, that cannot be worked out is
    counted, once for each section, and nothing is drawn for it.
    """
    points = {point["no"]: point for point in walk.points}
    nodes = {node["no"]: node for node in walk.nodes}
    counted: set[str] = set()
    for things, ends in ((walk.lines, points), (walk.beams, nodes)):
        for thing in things:
            written = thing.pop("written")
            number, a, b = thing["section"], ends.get(thing["a"]), ends.get(thing["b"])
            if number is None or a is None or b is None:
                continue
            try:
                parts = walk.sections.get(number)
                if parts is None:
                    raise Unresolved(walk.unread_sections.get(
                        number, "no record the viewer reads gives it"))
                if not all(shape.outer for _, shape in parts):
                    raise Unresolved("no polygon in it")
                if thing.get("axis") is not None:
                    on = walk.on_axis(thing)
                    if on is None:
                        continue  # the axis, or the point on it, is counted
                    if any(written.get(key) is not None for key in BEAM_PLACING):
                        raise Unresolved("a line on an axis, turned or moved off it")
                    thing["outline"] = _along_axis(*on, number, parts)
                else:
                    start, end = (tuple(p[c] for c in "xyz") for p in (a, b))
                    outline = _along_beam(walk, written, start, end, number, parts,
                                          element=things is walk.beams)
                    if outline is not None:
                        thing["outline"] = outline
            except (Unresolved, Symbolic) as why:
                said = str(why) if isinstance(why, Unresolved) else "a value not known in Python"
                key = f"section {number} outline: {said}"
                if key not in counted:
                    counted.add(key)
                    walk.skipped[key] += 1


#: SLN and BEAM parameters that turn a section or move it off the line.
BEAM_PLACING = ("KR", "DRX", "DRY", "DRZ", "DROT",
                "EXA", "EYA", "EZA", "EXE", "EYE", "EZE",
                "XA", "YA", "ZA", "XE", "YE", "ZE")


def _along_axis(axis: "_AxisWalk", start: float, end: float, number: int,
                parts: list[tuple[int, Shape]]) -> dict[str, Any]:
    """A section's outline at stations along a line on an axis.

    The section's y and z are placed in the beam's frame at each station --
    x along the axis, y level, z towards gravity. The variables the axis
    does not give keep their master values.
    """
    alignment = axis.alignment
    assert alignment is not None
    defaults = parts[0][1].defaults
    unread = [name for name in defaults if axis.variables.get(name, []) is None]
    if unread:
        raise Unresolved(f"GAXV of {', '.join(unread)} along axis {axis.name}")
    varied = {name: Variation(list(rows)) for name, rows in axis.variables.items()
              if rows and name in defaults}
    count = max(2, math.ceil(abs(end - start) / max(0.5, (alignment.end - alignment.station) / 80)))
    stations = [start + (end - start) * i / count for i in range(count + 1)]
    frames = [alignment.axis_frame(s) for s in stations]
    return _outlines(
        number, parts, stations, {name: v.at for name, v in varied.items()},
        lambda i, y, z: alignment.local(frames[i], (0.0, y / 1000, z / 1000)),
    )


def _along_beam(walk: "_Walk", written: dict[str | None, Any], start: Any, end: Any, number: int,
                parts: list[tuple[int, Shape]], *, element: bool) -> dict[str, Any] | None:
    """A section's outline at both ends of a straight line or beam element.

    What lies on the axis is the section's origin, as for a reference axis
    beam, or its centroid. SOFiMSHC takes the origin unless ``STYP`` says
    otherwise, and SOFiMSHA the centroid unless ``NP`` is -1.
    """
    length = math.dist(start, end)
    if length < 1e-9:
        return None
    if element:
        centric = _integer(written.get("NP")) != -1 and _text(written.get("NP", "")) != "-1"
    else:
        centric = bool(set(_text(written.get("STYP", "")).upper()) & set("NOTC"))
    cy, cz = 0.0, 0.0
    if centric:
        if len(parts) > 1:
            raise Unresolved("several parts, on a beam through their centroid")
        cy, cz = parts[0][1].at().centroid
    y, z = _beam_axes(walk, written, start, end, element)
    eccentric = (("XA", "YA", "ZA"), ("XE", "YE", "ZE")) if element else (
        ("EXA", "EYA", "EZA"), ("EXE", "EYE", "EZE"))
    at = [[p + _metres(written.get(key)) for p, key in zip(point, keys)]
          for point, keys in zip((start, end), eccentric)]
    return _outlines(
        number, parts, [0.0, length], {},
        lambda i, py, pz: tuple(
            o + ((py - cy) * v + (pz - cz) * w) / 1000 for o, v, w in zip(at[i], y, z)),
    )


def _beam_axes(walk: "_Walk", written: dict[str | None, Any], start: Any, end: Any,
               element: bool) -> tuple[Any, Any]:
    """The local y and z of a straight beam, as SOFiSTiK stores them.

    By default z is towards gravity and y level. On a beam along gravity the
    two meshers differ: SOFiMSHA puts y on the first horizontal axis, and
    SOFiMSHC z against it. A direction given turns z in SOFiMSHC and y in
    SOFiMSHA. All of it was measured; ``tests/test_view_sections.py`` holds
    the comparison. ``sofimshc_1.pdf`` 5.7.1 and ``sofimsha_1.pdf`` 3.16.2.
    """
    if ("SOFIMSHA" if element else "SOFIMSHC") in walk.local_axes:
        raise Unresolved("the local axes under CTRL LOCA")
    if walk.gravity is None:
        raise Unresolved("the local axes without gravity")
    down = [float(g) for g in walk.gravity]
    length = math.dist(start, end)
    x = [(q - p) / length for p, q in zip(start, end)]

    def across(direction: list[float]) -> list[float]:
        along = sum(p * q for p, q in zip(direction, x))
        out = [p - along * q for p, q in zip(direction, x)]
        size = math.hypot(*out)
        if size < 1e-3:
            raise Unresolved("a direction along the beam")
        return [p / size for p in out]

    kr = _text(written.get("KR", "")).upper()
    turned = [_metres(written.get(key)) for key in ("DRX", "DRY", "DRZ")]
    which = "y" if element else "z"
    literal = {name: vector for name, vector in GRAVITY.items() if vector}.get(kr)
    if kr in ("LOCY", "LOCZ") and element:
        which = kr[-1].lower()
    elif kr and literal is None and kr != "0":
        raise Unresolved(f"KR {kr}")
    aim = [float(v) for v in literal] if literal else turned if any(turned) else None

    if walk.system not in ("3D", "2DSL", "SPAC", "GIRD"):
        if walk.system not in ("2D", "FRAM") or not walk.gravity[1]:
            raise Unresolved(f"the local axes in a system of TYPE {walk.system}")
        # A plane frame: y is one normal of the plane for every beam.
        if aim is not None:
            raise Unresolved("a direction in a plane frame")
        y = [0.0, 0.0, -down[1]]
        z = list(_cross3(x, y))
    elif aim is not None:
        if which == "z":
            z = across(aim)
            y = list(_cross3(z, x))
        else:
            y = across(aim)
            z = list(_cross3(x, y))
    else:
        level = _cross3(down, x)
        if math.hypot(*level) > 1e-3:
            y = across(list(level))
            z = list(_cross3(x, y))
        else:
            # The first horizontal axis, as SYST GDIR has it.
            axis = next(k for k in range(3) if down[k])
            first = [0.0, 0.0, 0.0]
            first[{2: 0, 1: 2, 0: 1}[axis]] = 1.0
            if element:
                y = across(first)
                z = list(_cross3(x, y))
            else:
                z = across([-down[axis] * f for f in first])
                y = list(_cross3(z, x))
    if written.get("DROT") is not None:
        angle = math.radians(_degrees(written["DROT"]))
        y = [p * math.cos(angle) + q * math.sin(angle) for p, q in zip(y, z)]
        z = list(_cross3(x, y))
    return y, z


def _degrees(value: Any) -> float:
    """An angle, in degrees. A missing one is zero, as in CADINP."""
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise Symbolic(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, Q) and isinstance(value.value, (int, float)):
        unit = value.unit.lower()
        if unit == "deg":
            return float(value.value)
        if unit == "rad":
            return math.degrees(float(value.value))
    raise Symbolic(value)


def _cross3(a: Any, b: Any) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _outlines(number: int, parts: list[tuple[int, Shape]], stations: list[float],
              varied: dict[str, Any], place: Any) -> dict[str, Any]:
    """The rings of a section at each station, as the page draws them.

    Every part has the outer polygon and every hole as rings of global
    points, and ``stage``, the construction stage it is there from. The
    parts after the first are in ``later``.
    """
    drawn = []
    for stage, shape in parts:
        outer, holes, areas = [], [], []
        for i, s in enumerate(stations):
            def ring(corners: Any) -> list[list[float]]:
                return [list(map(_round, place(i, y, z))) for y, z in corners]

            outline = shape.at({name: at(s) for name, at in varied.items()})
            outer.append(ring(outline.outer))
            holes.append([ring(h) for h in outline.holes] + [
                ring([(cy + r * math.cos(2 * math.pi * k / CIRCLE_SIDES),
                       cz + r * math.sin(2 * math.pi * k / CIRCLE_SIDES))
                      for k in range(CIRCLE_SIDES)])
                for cy, cz, r in outline.circles
            ])
            areas.append(round(outline.area / 1e6, 4))
        drawn.append({"stage": stage, "outer": outer, "holes": holes, "areas": areas})
    return {"section": number, "stations": list(map(_round, stations)),
            "varies": bool(varied), **drawn[0], "later": drawn[1:]}


def _round(value: float) -> float:
    return round(value, 6)


def _step(axis: "_AxisWalk") -> float:
    """How finely an axis is drawn: two hundred pieces, none under 0.25 m."""
    alignment = axis.alignment
    assert alignment is not None
    return max(0.25, (alignment.end - alignment.station) / 200)


class _AxisWalk:
    """One geometric axis, as its records arrive."""

    def __init__(self, name: str, title: str | None, source: str | None) -> None:
        self.name = name
        self.title = title
        self.source = source
        self.alignment: Alignment | None = None
        self.placements: dict[str, float] = {}
        #: GAXV rows by variable name; None for a variable not worked out.
        self.variables: dict[str, list[Row] | None] = {}
        self.failed: str | None = None

    def unread(self, why: str) -> None:
        """Give up on this axis: everything placed on it is counted instead."""
        self.failed = why
        self.alignment = None

    def scene(self) -> dict[str, Any]:
        alignment = self.alignment
        assert alignment is not None
        return {
            "name": self.name,
            "title": self.title,
            "start": alignment.station,
            "end": alignment.end,
            "path": [list(map(_round, p)) for p in alignment.polyline(step=_step(self))],
            "placements": [
                {"name": name, "station": station,
                 "at": list(map(_round, alignment.point(station)))}
                for name, station in self.placements.items()
                if alignment.station <= station <= alignment.end
            ],
            "source": self.source,
        }


def _text(value: Any) -> str:
    if isinstance(value, (Kw, Str, Raw)):
        return value.text
    render = getattr(value, "render", None)
    return render() if callable(render) else str(value)


def _fix(value: Any) -> str | None:
    return None if value is None else _text(value)


# --------------------------------------------------------------------------
# The page
# --------------------------------------------------------------------------


def page(document: dict[str, Any], *, live: bool = False) -> str:
    """One self-contained HTML page that draws a :func:`scene`.

    A ``live`` page also listens on ``/events`` for the next scene, which is
    what :func:`serve` hands out.
    """
    data = json.dumps(document, separators=(",", ":")).replace("</", "<\\/")
    template = (Path(__file__).parent / "view.html").read_text(encoding="utf-8")
    title = document.get("title") or "bearskin model"
    return (
        template.replace("{{TITLE}}", _html(title))
        .replace("{{SCENE}}", data)
        .replace("{{LIVE}}", "true" if live else "false")
    )


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --------------------------------------------------------------------------
# Loading a model script
# --------------------------------------------------------------------------


def load(script: str | Path) -> Deck:
    """Run a model script's ``build`` and return its deck.

    ``script`` is a ``.py`` file, or a folder holding a ``main.py``, as
    ``examples/integral_bridge`` does. Nothing under
    ``if __name__ == "__main__":`` runs.
    """
    path = _source(Path(script))
    if not path.is_file():
        raise FileNotFoundError(path)
    sys.path.insert(0, str(path.parent))
    try:
        namespace = runpy.run_path(str(path), run_name="__bearskin_view__")
    finally:
        sys.path.remove(str(path.parent))
    build = namespace.get("build")
    if build is None:
        raise AttributeError(f"{path} defines no build()")
    return resolve(build)


# --------------------------------------------------------------------------
# Watching a model script
# --------------------------------------------------------------------------

#: How often the watched files are polled, and how long they must stay still
#: before a rebuild starts, in seconds. A poll of a model folder and bearskin
#: takes a few milliseconds. An editor that saves and then formats writes
#: twice; a second write after the settle time costs one more rebuild.
POLL = 0.05
SETTLE = 0.05

#: How long an idle event stream waits before it writes a comment, so that a
#: closed browser tab is noticed.
KEEPALIVE = 15.0

#: The bearskin package, which a warm :class:`Worker` has imported already.
BEARSKIN = Path(__file__).resolve().parent


def watched(script: str | Path) -> list[Path]:
    """The folders whose ``.py`` files a change to ``script`` may be in.

    The script's own folder, which holds the rest of a model split over
    modules, and bearskin itself, so a change to layer 3 shows too.
    """
    path = Path(script).resolve()
    folder = path if path.is_dir() else path.parent
    return [folder, BEARSKIN]


def snapshot(roots: Iterable[Path]) -> dict[Path, int]:
    """The modification time of every ``.py`` file under ``roots``.

    Two snapshots differ when a file was saved, added or removed. Polling
    ``mtime`` needs nothing outside the standard library.
    """
    times: dict[Path, int] = {}
    for root in roots:
        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            try:
                times[path] = path.stat().st_mtime_ns
            except OSError:  # removed between the listing and the stat
                pass
    return times


class Worker:
    """A fresh Python process that builds one scene, started before it is needed.

    A fresh process is the only way to see a change to a module the script
    imports: ``importlib.reload`` reloads one module and none of its imports.
    But Python's start and bearskin's imports are most of a rebuild, so the
    watch loop starts the next worker as soon as one has built. It imports
    bearskin and waits; :meth:`build` tells it which script to load.

    It has imported nothing from the script's folder, so a change there is
    seen. A change to bearskin itself is not, and :attr:`fresh` says so: the
    watch loop then starts a new worker instead.
    """

    def __init__(self) -> None:
        self.bearskin = snapshot([BEARSKIN])
        self.process = subprocess.Popen(
            [sys.executable, "-m", "bearskin.view", "--worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    @property
    def fresh(self) -> bool:
        """True while the worker waits and bearskin is as it imported it."""
        return self.process.poll() is None and snapshot([BEARSKIN]) == self.bearskin

    def build(
        self, script: str | Path, dat: str | Path | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """Build ``script``, as :func:`rebuild` does. A worker builds once."""
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "scene.json"
            order = {
                # Absolute, not resolved: a symlinked script imports from
                # the folder it is linked into, as it does with --once.
                "script": str(Path(script).absolute()),
                "json": str(target),
                "dat": None if dat is None else str(dat),
            }
            out, err = self.process.communicate(json.dumps(order) + "\n")
            if self.process.returncode != 0 or not target.is_file():
                return None, (err or out).strip() or (
                    f"the build process exited with code "
                    f"{self.process.returncode} and wrote no scene"
                )
            return json.loads(target.read_text(encoding="utf-8")), ""

    def close(self) -> None:
        """Stop a worker that has not built, and release its pipes."""
        if self.process.poll() is None:
            self.process.kill()
        self.process.communicate()


def rebuild(
    script: str | Path, dat: str | Path | None = None
) -> tuple[dict[str, Any] | None, str]:
    """Build the scene of ``script`` in a fresh Python process.

    Returns the scene and an empty string, or ``None`` and the error output.
    With ``dat``, the same process also writes the deck there.
    """
    return Worker().build(script, dat)


def _work() -> int:
    """The worker's side of :class:`Worker`: import, wait, build once."""
    try:
        # What nearly every model script imports, so that the build does not.
        import bearskin.model  # noqa: F401
        from .modules import available

        for name in available():
            importlib.import_module(f"bearskin.modules.{name}")
    except Exception:
        pass  # the build imports them again and reports what is wrong
    # A .pyc is checked against the source's size and whole-second mtime,
    # so a same-size save within a second of the last build would load the
    # old code. Nothing imported from here on reads or writes a cache.
    sys.pycache_prefix = str(Path(tempfile.gettempdir()) / "bearskin-view-no-pycache")
    sys.dont_write_bytecode = True
    line = sys.stdin.readline()
    if not line.strip():
        return 0  # the watch loop stopped without a build
    order = json.loads(line)
    script = Path(order["script"])
    try:
        deck = load(script)
        document = scene(deck, title=_name(script))
        document["digest"] = stamp.digest(deck.render())
        if order["dat"] is not None:
            deck.write(order["dat"])
    except Exception as error:
        print(_traceback(error), file=sys.stderr, end="")
        return 1
    Path(order["json"]).write_text(json.dumps(document), encoding="utf-8")
    return 0


class Live:
    """The latest scene of one script, rebuilt on every save.

    ``version`` counts the rebuilds. A scene that fails to build keeps the
    last good one and sets ``error``, so the page can show the traceback over
    a drawing that is still there.

    With ``run``, each deck that builds is written there and run through
    SOFiSTiK, and a run still going when the next deck builds is cancelled.
    ``verdict`` is what the page shows of it, and ``runs`` counts its
    changes apart from ``version``, so a run that ends does not redraw the
    scene. A build that fails cancels nothing: the deck still running is the
    last one that built. ``runner`` is :func:`bearskin.run.start`, or a
    stand-in for a test.

    Without ``run``, ``verdict`` says whether the results of a run made
    elsewhere are still those of the script, and follows a save and a run
    alike. :func:`bearskin.stamp.find` looks for them in the script's folder
    and the current one, unless ``results`` names the ``.cdb`` or ``.dat``.
    """

    def __init__(
        self,
        script: str | Path,
        *,
        title: str = "",
        run: str | Path | None = None,
        runner: Callable[..., Any] = start,
        results: str | Path | None = None,
    ) -> None:
        self.script = Path(script)
        self.title = title
        self.document: dict[str, Any] = scene(Deck(), title=title)
        self.error = ""
        self.version = 0
        self.changed = threading.Condition()

        self.target = Path(run).resolve() if run is not None else None
        self.runner = runner
        self.verdict: dict[str, Any] | None = None
        self.runs = 0
        self.results = (
            stamp.database_path(results).resolve() if results is not None else None
        )
        self._digest: str | None = None
        self._running: Any = None
        self._waiter: threading.Thread | None = None
        self._staging = tempfile.TemporaryDirectory(prefix="bearskin-view-")
        self._spare: Worker | None = None

    @property
    def marker(self) -> tuple[int, int]:
        """Changes whenever there is something new to send."""
        return self.version, self.runs

    def update(self) -> None:
        """Rebuild once, and wake every page waiting on the result.

        The build uses the warm worker :meth:`watch` started, if it is still
        fresh, and a cold one if not.
        """
        staged = Path(self._staging.name) / "deck.dat" if self.target else None
        worker, self._spare = self._spare, None
        if worker is None or not worker.fresh:
            if worker is not None:
                worker.close()
            worker = Worker()
        document, error = worker.build(self.script, staged)
        self._digest = document.pop("digest", None) if document is not None else None
        with self.changed:
            if document is not None:
                document["title"] = self.title
                self.document = document
            self.error = error
            self.version += 1
            self.changed.notify_all()
        if document is not None and staged is not None:
            self._run(staged)
        self._compare()

    def _compare(self) -> None:
        """Say whether the results are current, if that has changed."""
        if self.target is not None:
            return  # the verdict is that of the run
        source = _source(self.script)
        # bearskin run names the results of a folder after the folder.
        resolved = source.resolve()
        name = resolved.parent.name if source.name == "main.py" else resolved.stem
        try:
            databases = [self.results] if self.results else stamp.find(
                source, name, [source.parent, Path.cwd()],
            )
        except OSError:
            return  # a folder that cannot be listed now; the next poll asks again
        if not databases:
            if self.verdict is None:
                return  # never run, so nothing can be out of date
            found = stamp.Freshness("unknown", "The results are gone. Run the model.")
        elif self._digest is None:
            found = stamp.Freshness("unknown", "The script does not build.")
        else:
            # A script may make several databases. One that matches settles it,
            # and otherwise the newest is the one to speak of.
            compared = [stamp.compare(self._digest, cdb) for cdb in databases]
            found = next((f for f in compared if f.state == "current"), compared[0])
        verdict = {"state": found.state, "note": found.note}
        if verdict != self.verdict:
            self._verdict(verdict)

    def _run(self, staged: Path) -> None:
        assert self.target is not None
        if self._running is not None:
            self._running.cancel()
        if self._waiter is not None:
            self._waiter.join()
        # SOFiSTiK writes its output beside the deck, so the deck goes where
        # it was asked for, and only once the last run has let go of it.
        shutil.copyfile(staged, self.target)
        try:
            running = self.runner(
                self.target, echo=False, script=_source(self.script)
            )
        except SofistikNotFound as error:
            self._verdict({"state": "unavailable", "note": str(error)})
            return
        self._running = running
        self._verdict({"state": "running", "deck": self.target.name})
        self._waiter = threading.Thread(
            target=self._wait, args=(running, time.monotonic()), daemon=True,
        )
        self._waiter.start()

    def _wait(self, running: Any, began: float) -> None:
        result = running.wait()
        if running.cancelled:
            return  # the next run has already said "running"
        self._verdict({
            "state": "done",
            "deck": self.target.name if self.target else "",
            "ok": result.ok,
            "seconds": round(time.monotonic() - began, 1),
            "errors": len(result.errors),
            "warnings": len(result.warnings),
            "messages": [str(message) for message in result.messages],
        })

    def _verdict(self, verdict: dict[str, Any]) -> None:
        with self.changed:
            self.verdict = verdict
            self.runs += 1
            self.changed.notify_all()

    def cancel(self) -> None:
        """Cancel the run still going, if there is one."""
        if self._running is not None:
            self._running.cancel()

    def events(self, since: tuple[int, int]) -> str:
        """Every Server-Sent Event the page has not had since ``since``.

        A new page passes ``(-1, -1)`` and gets the scene and the run both.
        """
        text = ""
        if since[0] != self.version:
            if self.error:
                name, data = "problem", json.dumps({"error": self.error})
            else:
                name, data = "scene", json.dumps(self.document, separators=(",", ":"))
            text += f"event: {name}\ndata: {data}\n\n"
        if since[1] != self.runs and self.verdict is not None:
            text += f"event: run\ndata: {json.dumps(self.verdict)}\n\n"
        return text

    def watch(self, stop: threading.Event) -> None:
        """Rebuild whenever a watched file changes, until ``stop`` is set."""
        roots = watched(self.script)
        seen = snapshot(roots)
        self._spare = Worker()
        try:
            while not stop.wait(POLL):
                now = snapshot(roots)
                if now == seen:
                    self._compare()  # a run elsewhere may have ended
                    continue
                # Wait for the files to stop changing, so one save is one rebuild.
                while not stop.wait(SETTLE):
                    later = snapshot(roots)
                    if later == now:
                        break
                    now = later
                if stop.is_set():
                    break
                seen = now
                self.update()
                self._spare = Worker()  # warm for the next save
        finally:
            if self._spare is not None:
                self._spare.close()
                self._spare = None


def server(live: Live, port: int = 0) -> ThreadingHTTPServer:
    """An HTTP server for ``live``, on the loopback address only.

    ``/`` is the page, with the latest scene inlined, and ``/events`` the
    stream that sends each later one. ``port`` 0 takes any free port.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            if self.path in ("/", "/index.html"):
                with live.changed:
                    document = live.document
                body = page(document, live=True).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/events":
                self.stream()
            else:
                self.send_error(404)

        def stream(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            seen = (-1, -1)
            try:
                while True:
                    with live.changed:
                        live.changed.wait_for(lambda: live.marker != seen, KEEPALIVE)
                        text = live.events(seen) or ": keepalive\n\n"
                        seen = live.marker
                    self.wfile.write(text.encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionError):
                return  # the page was closed

        def log_message(self, format: str, *args: Any) -> None:
            pass  # one line per request would bury the rebuild messages

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    return httpd


def serve(
    script: str | Path,
    *,
    port: int = 8765,
    browser: bool = True,
    run: str | Path | None = None,
    results: str | Path | None = None,
) -> int:
    """Serve the page of ``script`` and rebuild it on every save. Blocks.

    With ``run``, write each deck that builds there and run it. Without it,
    show whether the results of an earlier run are still current: those in
    ``results``, or those :class:`Live` finds.
    """
    live = Live(script, title=_name(Path(script)), run=run, results=results)
    stop = threading.Event()
    threading.Thread(target=_reporter, args=(live, stop), daemon=True).start()
    live.update()
    httpd = server(live, port)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"serving {url}  (Ctrl+C to stop)")
    watcher = threading.Thread(target=live.watch, args=(stop,), daemon=True)
    watcher.start()
    if browser:
        import webbrowser

        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        # Let a build in progress finish first, so it cannot start a run
        # after the cancel below.
        watcher.join(timeout=10)
        live.cancel()
        httpd.server_close()
    return 0


def _reporter(live: Live, stop: threading.Event) -> None:
    """Print one line to the console for every rebuild and every run."""
    seen = (0, 0)
    while not stop.is_set():
        with live.changed:
            live.changed.wait_for(lambda: live.marker != seen, 1.0)
            before, seen = seen, live.marker
        if seen[0] != before[0]:
            _report(live)
        if seen[1] != before[1] and live.verdict is not None:
            _report_run(live.verdict)


def _report(live: Live) -> None:
    now = time.strftime("%H:%M:%S")
    if live.error:
        print(f"{now}  build failed: {live.error.splitlines()[-1]}", file=sys.stderr)
    else:
        print(f"{now}  {_counts(live.document)}")


def _report_run(verdict: dict[str, Any]) -> None:
    now = time.strftime("%H:%M:%S")
    if verdict["state"] == "running":
        print(f"{now}  running {verdict['deck']}")
    elif verdict["state"] == "unavailable":
        print(f"{now}  not run: {verdict['note']}")
    elif verdict["state"] in ("current", "stale", "unknown"):
        print(f"{now}  results {verdict['state']}: {verdict['note']}")
    else:
        outcome = "ok" if verdict["ok"] else "failed"
        print(
            f"{now}  {verdict['deck']}: {outcome} in {verdict['seconds']} s, "
            f"{verdict['errors']} errors, {verdict['warnings']} warnings"
        )
        for message in verdict["messages"]:
            print(f"          {message}")


def _counts(document: dict[str, Any]) -> str:
    counts = ", ".join(
        f"{len(document[key])} {key}"
        for key in (
            "points", "lines", "areas", "nodes", "beams", "springs", "quads", "bricks", "tendons"
        )
        if document.get(key)
    )
    return counts or "no geometry"


def _traceback(error: BaseException) -> str:
    """The traceback of a failed build, without the frames that loaded it.

    ``runpy``, this module and ``cli.resolve`` stand between the process and
    the script in every traceback, and say nothing about the fault. Frames in
    the rest of bearskin stay: a layer-3 method that raises is the fault.
    """
    loaders = {Path(__file__).resolve(), (Path(__file__).parent / "cli.py").resolve()}

    def loader(filename: str) -> bool:
        if filename == "<frozen runpy>" or Path(filename).name == "runpy.py":
            return True
        return Path(filename).resolve() in loaders

    trace = traceback.TracebackException.from_exception(error)
    trace.stack = traceback.StackSummary.from_list(
        [frame for frame in trace.stack if not loader(frame.filename)]
    )
    return "".join(trace.format())


def _source(script: Path) -> Path:
    """The file a script argument means, which may be a folder's ``main.py``."""
    return script / "main.py" if script.is_dir() else script


def _name(script: Path) -> str:
    return script.stem if script.is_file() else script.name


def main(argv: list[str] | None = None, *, prog: str = "python -m bearskin.view") -> int:
    parser = argparse.ArgumentParser(
        prog=prog, allow_abbrev=False,
        description="Draw the structural geometry of a model script, "
        "and redraw it on every save.",
    )
    parser.add_argument(
        "script", nargs="?", help="a model script, or a folder with main.py",
    )
    parser.add_argument(
        "--once", metavar="HTML",
        help="write one self-contained page and stop, instead of serving",
    )
    parser.add_argument(
        "--summary", action="store_true",
        help="print a headless text summary of the model and stop",
    )
    parser.add_argument("--port", type=int, default=8765, help="default 8765; 0 for any")
    parser.add_argument(
        "--no-browser", action="store_true", help="do not open a browser tab",
    )
    results = parser.add_mutually_exclusive_group()
    results.add_argument(
        "--run", metavar="DAT",
        help="write each deck that builds to this file and run SOFiSTiK on it",
    )
    results.add_argument(
        "--results", metavar="DAT",
        help="where the results are, if not beside the script or in this folder; "
        "the page says when they are out of date",
    )
    # The watch loop's build process: it reads its script from stdin.
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.worker:
        return _work()
    if args.script is None:
        parser.error("the following arguments are required: script")
    script = Path(args.script)
    if args.results is not None and (args.summary or args.once is not None):
        parser.error("--results needs the live page; leave out --once and --summary")
    if args.summary:
        print(summary(load(script), title=_name(script)))
        return 0
    if args.once is None:
        return serve(
            script, port=args.port, browser=not args.no_browser,
            run=args.run, results=args.results,
        )
    if args.run is not None:
        parser.error("--run needs the live page; leave out --once")

    document = scene(load(script), title=_name(script))
    Path(args.once).write_text(page(document), encoding="utf-8")
    print(f"wrote {args.once}: {_counts(document)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
