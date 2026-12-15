"""SOFiMSHC: the deck, the walls, the columns, the footings and the soil.

The columns are fixed at their feet. The pier foundation is not modelled:
that keeps the example simple, and a fixed foot is close to a pier on rock
or on a stiff pile group.

Every structural area is a polygon of corner coordinates. Areas that touch
share their edges, and a shared edge has to be *one* structural line, or the
mesh generator sees two coincident edges and the two areas are not joined.
:class:`Sketch` is what makes that automatic: it hands out one point per
coordinate and one line per pair of points, however many polygons ask.

The same rule applies where a wall stands on a footing or a column meets the
deck. SOFiMSHC takes a line lying inside an area as a constraint on its mesh,
so the foot of a wall needs no special treatment; but a line that crosses the
boundary between two areas is split there, explicitly, so that both areas
see the same node.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from bearskin.model import Area, GroupRef, LineRef, MaterialRef, Model, PointRef

from . import config
from .materials import Materials

Coordinate = tuple[float, float, float]


class Sketch:
    """One structural point per coordinate, one structural line per edge."""

    def __init__(self, model: Model) -> None:
        self.model = model
        self._points: dict[Coordinate, PointRef] = {}
        self._lines: dict[frozenset[PointRef], LineRef] = {}

    def point(self, x: float, y: float, z: float) -> PointRef:
        key = self._key(x, y, z)
        if key not in self._points:
            self._points[key] = self.model.point(*key)
        return self._points[key]

    def line(self, start: Coordinate, end: Coordinate) -> LineRef:
        """The line between two coordinates, declared the first time only."""
        a, b = self.point(*start), self.point(*end)
        key = frozenset((a, b))
        if key not in self._lines:
            self._lines[key] = self.model.line(a, b)
        return self._lines[key]

    @staticmethod
    def _key(x: float, y: float, z: float) -> Coordinate:
        return (round(x, 6), round(y, 6), round(z, 6))

    def loop(self, corners: Sequence[Coordinate]) -> list[LineRef]:
        """The lines round a closed polygon, the last corner back to the first."""
        return [
            self.line(corners[i], corners[(i + 1) % len(corners)])
            for i in range(len(corners))
        ]


@dataclass(frozen=True)
class Groups:
    """Every element group. A construction stage switches them on by handle."""

    deck: tuple[GroupRef, GroupRef]
    walls: tuple[GroupRef, GroupRef]
    columns: tuple[GroupRef, ...]
    footings: tuple[GroupRef, GroupRef]
    springs: tuple[GroupRef, GroupRef]
    links: tuple[GroupRef, ...]

    @property
    def concrete(self) -> list[GroupRef]:
        """Every group of shell elements: what a temperature change acts on."""
        return [*self.deck, *self.walls, *self.footings]


@dataclass(frozen=True)
class Geometry:
    """What the rest of the model needs from this one."""

    groups: Groups
    #: The two casts of the deck, first abutment first.
    deck: tuple[Area, Area]
    #: The part of each abutment footing behind the wall, under the fill.
    heels: tuple[Area, Area]
    #: The deck edges, cast by cast: at y = -WIDTH/2 and at y = +WIDTH/2.
    left_edge: list[LineRef]
    right_edge: list[LineRef]


def build(model: Model, materials: Materials) -> Geometry:
    """Mesh the whole bridge, and hand back the handles."""
    model.system("spatial", gravity="-z", group_divisor=-1000)
    model.sofimshc.control(
        meshing="beams_and_shells", element_size=config.ELEMENT_SIZE
    )

    groups = _groups(model)
    sketch = Sketch(model)
    concrete = materials.concrete

    first, second = config.SPANS
    length = first + second
    pier = first
    half = config.WIDTH / 2
    top = config.DECK_LEVEL

    # -- the columns, and what joins them to the deck --------------------
    # Each column is a beam from a fixed foot at z = 0 to a head on the
    # soffit of the deck, which is on no area. Stiff springs on a ring round
    # the column outline carry the vertical load into the slab, and a
    # coupling at the centre carries the horizontal forces and the torsion.
    # That is how a column is joined to a shell without a singular point
    # load.
    feet: list[PointRef] = []
    heads: list[PointRef] = []
    for offset in config.COLUMNS:
        feet.append(model.point(x=pier, y=offset, z=0, fix="fixed"))
        heads.append(sketch.point(pier, offset, top - config.DECK_THICKNESS / 2000))
    for head, link, offset in zip(heads, groups.links, config.COLUMNS):
        centre = sketch.point(pier, offset, top)
        model.point_coupling(centre, ["ux", "uy", "rz"], to=head, group=link)
    for index in range(len(config.COLUMNS)):
        model.line(feet[index], heads[index], section=materials.column,
                   group=groups.columns[index], caption="Columns")
    for head, link, offset in zip(heads, groups.links, config.COLUMNS):
        corners = _ring(pier, offset, top)
        for corner in corners:
            sketch.point(*corner)
        for edge in sketch.loop(corners):
            model.line_support(
                edge,
                reference=head,
                axial=config.LINK_STIFFNESS,
                direction=(0, 0, 1),
                group=link,
            )

    # -- the deck ---------------------------------------------------------
    # Two casts, meeting at the construction joint in the second span. The
    # rings and the coupled centre points at the column heads lie inside the
    # first cast, which SOFiMSHC takes as constraints on its mesh.
    joint = config.JOINT
    casts = (
        [(0.0, -half, top), (joint, -half, top), (joint, half, top), (0.0, half, top)],
        [(joint, -half, top), (length, -half, top), (length, half, top),
         (joint, half, top)],
    )
    deck = tuple(
        model.area(
            thickness=config.DECK_THICKNESS, material=concrete,
            boundary=sketch.loop(corners), group=group,
            caption="Deck" if group is groups.deck[0] else None,
        )
        for corners, group in zip(casts, groups.deck)
    )

    # -- the two abutments ------------------------------------------------
    heels = [
        _abutment(model, sketch, groups, concrete, index, wall_x, into_span)
        for index, (wall_x, into_span) in enumerate(((0.0, 1.0), (length, -1.0)))
    ]

    left = [sketch.line((0.0, -half, top), (joint, -half, top)),
            sketch.line((joint, -half, top), (length, -half, top))]
    right = [sketch.line((0.0, half, top), (joint, half, top)),
             sketch.line((joint, half, top), (length, half, top))]
    return Geometry(
        groups,
        (deck[0], deck[1]),
        (heels[0], heels[1]),
        left,
        right,
    )


def _abutment(
    model: Model,
    sketch: Sketch,
    groups: Groups,
    concrete: MaterialRef,
    index: int,
    wall_x: float,
    into_span: float,
) -> Area:
    """One abutment: the wall, its rectangular footing, and the soil.

    The footing is one rectangle, given as two areas -- the toe in front of
    the wall and the heel behind it -- because the fill loads the heel
    alone. Returns the heel.

    u is the distance from the wall towards the span, so the toe is at
    positive u and the heel at negative u. into_span turns it into a global
    x, which is how one function builds both ends.
    """
    half = config.WIDTH / 2
    top = config.DECK_LEVEL
    edge = half + config.FOOTING_OVERHANG

    def at(u: float, y: float, z: float = 0.0) -> Coordinate:
        return (wall_x + into_span * u, y, z)

    toe = config.TOE
    heel = -config.HEEL

    # The wall stands on the edge between toe and heel. The two ends of its
    # foot are corners of both, so the three areas share one line.
    model.area(
        thickness=config.WALL_THICKNESS, material=concrete,
        boundary=sketch.loop([at(0, -half), at(0, half), at(0, half, top),
                              at(0, -half, top)]),
        group=groups.walls[index], caption=f"Abutment {index + 1}",
    )

    toe_area = model.area(
        thickness=config.FOOTING_THICKNESS, material=concrete,
        boundary=sketch.loop([at(0, -edge), at(toe, -edge), at(toe, edge),
                              at(0, edge), at(0, half), at(0, -half)]),
        group=groups.footings[index], caption=None,
    )
    _bed(model, toe_area, groups.springs[index])
    heel_area = model.area(
        thickness=config.FOOTING_THICKNESS, material=concrete,
        boundary=sketch.loop([at(0, -edge), at(0, -half), at(0, half),
                              at(0, edge), at(heel, edge), at(heel, -edge)]),
        group=groups.footings[index], caption=None,
    )
    _bed(model, heel_area, groups.springs[index])
    return heel_area


def _ring(x: float, y: float, z: float) -> list[Coordinate]:
    """The rectangle round the column outline at one level."""
    dx = config.COLUMN_DEPTH / 2
    dy = config.COLUMN_WIDTH / 2
    return [(x - dx, y - dy, z), (x + dx, y - dy, z),
            (x + dx, y + dy, z), (x - dx, y + dy, z)]


def _bed(model: Model, area: Area, springs: GroupRef) -> None:
    """Bed an area on soil."""
    model.area_support(
        area,
        axial=config.BEDDING,
        lateral=config.BEDDING * config.LATERAL_BEDDING_RATIO,
        group=springs,
    )


def _groups(model: Model) -> Groups:
    """Declare every element group with its title, and hand back the handles.

    The numbers are grouped by tens so that a report reads by part: tens for
    the superstructure, twenties for the walls, forties for the columns,
    fifties for the footings, sixties for the soil, seventies for the column
    links.
    """
    def pair(first: int, title: str) -> tuple[GroupRef, GroupRef]:
        return (
            model.group(first, title=f"{title} 1"),
            model.group(first + 1, title=f"{title} 2"),
        )

    return Groups(
        deck=(model.group(11, title="Deck, first cast"),
              model.group(12, title="Deck, second cast")),
        walls=pair(21, "Abutment wall"),
        columns=tuple(
            model.group(41 + i, title=f"Column {i + 1}")
            for i in range(len(config.COLUMNS))
        ),
        footings=pair(51, "Footing, abutment"),
        springs=pair(61, "Soil, abutment"),
        links=tuple(
            model.group(71 + i, title=f"Links, column {i + 1} head")
            for i in range(len(config.COLUMNS))
        ),
    )
