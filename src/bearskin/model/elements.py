"""SOFiMSHA: elements, element groups and result sets."""

from __future__ import annotations

import functools
import itertools
import math
import warnings
from dataclasses import dataclass, field
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Iterator,
    Literal,
    Mapping,
    Sequence,
    TypeAlias,
    TypeVar,
    overload,
)

from ..settings import (
    element_position,
    element_stiffness,
    release,
    support,
)
from ..values import Kw, Str
from ._bindings import sofimsha
from .core import ModelCore, _millimetres
from .handles import (
    BeamRef,
    BrickRef,
    GroupRef,
    NamedRef,
    NodeRef,
    Point,
    QuadRef,
    SpringRef,
    _section,
)

if TYPE_CHECKING:
    from ..emit import Node, Record
    from ..settings import (
        ElementPosition,
        ElementStiffness,
        GravityDirection,
        Release,
        Support,
        SystemType,
    )
    from ..values import Number
    from .handles import BoundingBox, MaterialRef, SectionRef
    from .materials import PlateGirder, PolygonSection, ProfileSection, Section


# --------------------------------------------------------------------------
# SOFIMSHA: an open element group
# --------------------------------------------------------------------------


@dataclass
class ElementGroup:
    """An element group that is open: ``GRP``, in SOFiMSHA.

    ``GRP`` is a mode, not a declaration. Every element written after it
    joins the group, until another ``GRP`` changes it or ``GRP *`` puts the
    group back to being read off the element number. That is a span of the
    script, so this closes it::

        with model.element_group(1, title="Superstructure"):
            model.beam_element(a, b, section=deck)
            model.spring(a, direction=(0, 0, 1), stiffness=1e6)

    and the ``GRP *`` at the end of the block is the ``__exit__``. Used
    without ``with`` it stays a plain mode switch and closes nothing, which
    is what a model of one group wants and what the reference decks write.
    :meth:`Model.numbers_from` makes the same bargain.

    It renders as the group number, so it goes wherever the number does --
    :meth:`ConstructionStages.groups` and :meth:`Model.analysis_group` among
    them.
    """

    ref: GroupRef
    model: "ModelCore"
    #: The group that was open before, as CADINP spells it. ``"*"`` is the
    #: default state: no group, and the number read off each element.
    previous: str = "*"

    @property
    def no(self) -> int:
        return self.ref.no

    def render(self) -> str:
        return str(self.ref.no)

    def __int__(self) -> int:
        return self.ref.no

    def __enter__(self) -> "ElementGroup":
        return self

    def __exit__(self, *exc: object) -> None:
        self.model.add(
            "SOFIMSHA",
            sofimsha.grp(Kw(self.previous)),
            group="element_group",
            caption=None,
        )
        self.model._open_group = self.previous


# --------------------------------------------------------------------------
# SOFIMSHA: result sets
# --------------------------------------------------------------------------


#: ``RSET SET`` values this layer names, and the item each accepts. Condensed
#: from ``sofimsha_1.pdf`` 3.34, which lists the rest.
RESULT_SETS = {
    "beam": "BEAM",
    "node": "NODE",
    "quad": "QUAD",
    "spri": "SPRI",
}


@dataclass
class ResultSet:
    """A named set of single results, tracked through a superposition.

    A result set is a header record naming the set, then one record per
    tracked value. Each tracked value carries its own identifier of at most
    four characters, because MAXIMA and ELLA refer to it by that name.

    Entries are collected after the set is declared, exactly as a
    :class:`LoadCase` collects its loads, so the set keeps the position where
    it was declared however many values are added later.

    Manual: ``sofimsha_1.pdf`` 3.34.
    """

    ref: NamedRef
    title: str = ""
    entries: list[Record] = field(default_factory=list)
    indent: int = 1

    def render(self) -> str:
        return self.ref.render()

    def track_beam(
        self,
        element: Any,
        *,
        items: "Sequence[str]",
        position: Number = 0.0,
        ids: "Sequence[str] | None" = None,
    ) -> "ResultSet":
        """Track beam forces at one station: ``RSET <id> BEAM <item> NO .. X ..``.

        items names the force components, such as ``["N", "VY", "VZ", "MY"]``.
        position is the abscissa along the element, in metres.

        Each entry needs an identifier. Without ids the item name is used,
        which is unique as long as one element is tracked; give ids where two
        elements are tracked for the same component.
        """
        return self._track("beam", element, items, ids, x=position)

    def track_node(
        self,
        node: Any,
        *,
        items: "Sequence[str]",
        ids: "Sequence[str] | None" = None,
    ) -> "ResultSet":
        """Track nodal displacements or support reactions: ``RSET <id> NODE ..``."""
        return self._track("node", node, items, ids)

    def _track(
        self,
        kind: str,
        element: Any,
        items: "Sequence[str]",
        ids: "Sequence[str] | None",
        **params: Any,
    ) -> "ResultSet":
        names = list(ids) if ids is not None else [item.upper()[:4] for item in items]
        if len(names) != len(items):
            raise ValueError(
                f"{len(items)} items but {len(names)} ids; give one id per item"
            )
        for name, item in zip(names, items):
            self.entries.append(
                sofimsha.rset(
                    Str(name),
                    Kw(RESULT_SETS.get(kind, kind.upper())),
                    Kw(item),
                    no=element,
                    **params,
                    _indent=self.indent,
                )
            )
        return self

    def nodes(self) -> list[Node]:
        header = sofimsha.rset(self.ref, titl=self.title or None)
        return [header, *self.entries]


def selection_box(
    box: BoundingBox, *, option: str = "AND", indent: int = 0
) -> Node:
    """One geometric selection body from a :class:`BoundingBox`: ``SBOX``.

    A bound left at ``None`` is not written, and SOFiSTiK then takes the
    extreme model coordinate in that direction, so a box may be a slab, a
    column of space, or the whole model.

    option (``OPT``) says how this body combines with the ones before it:
    ``"AND"`` an element must lie in all of them, ``"OR"`` in at least one,
    ``"NOT"`` in none. One record with ``"AND"`` is the plain rectangular box.

    Manual: ``sofimsha_1.pdf`` 3.25.
    """
    names = ("a1x", "a1y", "a1z", "b1x", "b1y", "b1z")
    values = box.lower() + box.upper()
    params: dict[str, Any] = {
        name: value for name, value in zip(names, values) if value is not None
    }
    return sofimsha.sbox(**params, opt=Kw(option), _indent=indent)


# --------------------------------------------------------------------------
# A structured block of solid elements
# --------------------------------------------------------------------------

GridIndex: TypeAlias = "tuple[int, int, int]"

#: The corners of one cell, as offsets from its first node in the grid, in the
#: order :meth:`Model.brick` takes them: round the base face, then the face
#: above it in the same order.
_CELL_CORNERS = (
    (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
    (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
)


@dataclass(frozen=True)
class BrickGrid:
    """A structured block of hexahedra: where its nodes go, and how they join.

    coordinates maps the grid index ``(i, j, k)`` of every node to its
    position, as three floats a model script can compare and select by.
    points is the same as a :class:`Point` each, ready for :meth:`Model.node`.
    i runs along the edge from the first corner to the second, j from the
    second to the third and k from the first to the fifth; those are the
    edges SOFiMSHA divides by ``M``, ``N`` and ``K``. :meth:`cells` gives the
    eight indices of every element, in the order :meth:`Model.brick` takes
    them. See :func:`brick_grid`.
    """

    divisions: "tuple[int, int, int]"
    coordinates: "dict[GridIndex, tuple[float, float, float]]"

    @functools.cached_property
    def points(self) -> "dict[GridIndex, Point]":
        return {at: Point(*xyz) for at, xyz in self.coordinates.items()}

    def cells(self) -> "list[tuple[GridIndex, ...]]":
        m, n, k = self.divisions
        return [
            tuple((i + a, j + b, l + c) for a, b, c in _CELL_CORNERS)
            for i in range(m)
            for j in range(n)
            for l in range(k)
        ]


def brick_grid(
    corners: "Sequence[Point]", divisions: "tuple[int, int, int]"
) -> BrickGrid:
    """Divide a six-sided block into ``m x n x k`` hexahedra.

    corners are the eight corners of the block, in the order of
    :meth:`Model.brick`: round the base face, then the face above it.
    divisions is the number of elements along the edges from the first
    corner to the second, the second to the third, and the first to the
    fifth. Every node is placed by trilinear interpolation between the
    corners, so the edges are straight and evenly divided::

        nodes = model.nodes(brick_grid(corners, (10, 10, 5)))
        model.bricks(nodes, material=concrete)

    A block whose edges follow the global axes is shorter to give with
    :func:`brick_box`.

    SOFiMSHA generates the same block from one record, ``BRIC - N1 ... N8 M
    10 N 10 K 5``, and layer 3 deliberately does not write that form. The
    nodes it creates are numbered by SOFiSTiK, so a support or a load on one
    of them has to type a number nothing in the model script produced. Here
    every node is a handle, which :meth:`NodeGrid.select` finds by coordinate.

    A coordinate is rounded to the nanometre, so that a division of 0.8 m in
    six writes ``0.133333333`` and the deck stays readable.

    Manual: ``sofimsha_1.pdf`` 3.19.
    """
    if len(corners) != 8:
        raise ValueError(f"a block has eight corners, not {len(corners)}")
    m, n, k = divisions
    if min(m, n, k) < 1:
        raise ValueError(f"every division must be at least 1, not {divisions}")
    xyz: list[tuple[float, float, float]] = []
    for corner in corners:
        numbers = [
            float(v) for v in (corner.x, corner.y, corner.z) if isinstance(v, (int, float))
        ]
        if len(numbers) != 3:
            raise TypeError(f"the corners of a block must be numbers, not {corner}")
        xyz.append((numbers[0], numbers[1], numbers[2]))

    def at(u: float, v: float, w: float) -> "tuple[float, float, float]":
        weights = (
            (1 - u) * (1 - v) * (1 - w), u * (1 - v) * (1 - w),
            u * v * (1 - w), (1 - u) * v * (1 - w),
            (1 - u) * (1 - v) * w, u * (1 - v) * w,
            u * v * w, (1 - u) * v * w,
        )
        x, y, z = (
            round(sum(f * c[axis] for f, c in zip(weights, xyz)), 9) + 0.0
            for axis in range(3)
        )
        return x, y, z

    return BrickGrid(
        divisions=(m, n, k),
        coordinates={
            (i, j, l): at(i / m, j / n, l / k)
            for i in range(m + 1)
            for j in range(n + 1)
            for l in range(k + 1)
        },
    )


def brick_box(
    start: "Point",
    end: "Point",
    divisions: "tuple[int, int, int]",
    *,
    order: str = "xyz",
) -> BrickGrid:
    """Divide a box along the global axes into hexahedra.

    start and end are two opposite corners, in metres, and divisions is the
    number of elements along global x, y and z::

        grid = brick_box(Point(0, 0, 0), Point(4, 1, 0.5), (8, 2, 4))

    order
        The global axes that the grid indices i, j and k run along. It sets
        the order of the nodes and the local axes of the elements, and it
        never changes what divisions means. ``"yxz"`` numbers along y first.

    A block that is skewed or tapered is :func:`brick_grid` with its eight
    corners.
    """
    if sorted(order) != ["x", "y", "z"]:
        raise ValueError(f'order names x, y and z once each, as "xyz", not {order!r}')
    low = {"x": start.x, "y": start.y, "z": start.z}
    high = {"x": end.x, "y": end.y, "z": end.z}
    counts = dict(zip("xyz", divisions, strict=True))
    corners = [
        Point(**{
            axis: high[axis] if far else low[axis] for axis, far in zip(order, offsets)
        })
        for offsets in _CELL_CORNERS
    ]
    grid = brick_grid(
        corners, (counts[order[0]], counts[order[1]], counts[order[2]])
    )
    for axis in "xyz":
        if low[axis] == high[axis]:
            raise ValueError(f"the box has no extent along {axis}: {start} to {end}")
    return grid


# --------------------------------------------------------------------------
# A structured mesh of plane elements, fine where it matters
# --------------------------------------------------------------------------


Zone: TypeAlias = "tuple[float, float]"


def graded_axis(
    length: float,
    *,
    size: float,
    fine: "Zone | Sequence[Zone] | None" = None,
    coarse: float | None = None,
    growth: float = 1.2,
    start: float = 0.0,
) -> list[float]:
    """The node coordinates along one axis: uniform in zones, growing outside.

    ::

        xs = graded_axis(10.0, size=0.1, fine=(0.0, 1.5), coarse=0.5)

    gives nodes 0.1 m apart from 0 to 1.5 m, and then elements growing by
    growth each, up to 0.5 m, to the end at 10 m. Two wheels 1.8 m apart
    want two zones::

        xs = graded_axis(10.0, size=0.05, fine=[(0.0, 0.5), (1.6, 2.4)],
                         coarse=0.5)

    length
        From start to the last node, in metres.
    size
        The element size in each fine zone. A zone is divided into equal
        elements no longer than this, so its two ends are nodes.
    fine
        One zone as two coordinates, or a list of zones. Zones must not
        overlap; two that touch are one zone. Default: the whole axis, which
        is a uniform division.
    coarse
        The largest element outside the zones. Default: size, which keeps
        the axis uniform.
    growth
        The ratio of each element outside a zone to the one before it,
        counted away from the zone.

    Outside a zone the sizes run ``size * growth``, ``size * growth**2``
    ... up to coarse, and each run is then scaled, all by one factor, so it
    ends exactly where it must. Scaling never takes an element past coarse:
    a run that would have to stretch is squeezed instead. Before the first zone and after the last
    that is the end of the axis. **Between two zones the gap is split at its
    middle**, and each half grows away from its own zone, so the elements
    are largest half way between them. A crack-band law needs one element
    size where the cracks are, which the zones give, and the coarse part
    keeps a slab ten times the radius of relative stiffness affordable.

    A coordinate is rounded to the nanometre, as in :func:`brick_grid`.
    """
    end = start + length
    if length <= 0 or size <= 0:
        raise ValueError(f"a length and an element size are positive: {length}, {size}")
    zones = _zones(fine, start, end)
    coarse = size if coarse is None else coarse
    if coarse < size or growth < 1:
        raise ValueError("a coarse element is no smaller than a fine one, and growth >= 1")

    def outward(distance: float, first: float) -> list[float]:
        """Element sizes away from a zone, which add up to distance."""
        if distance <= 1e-12:
            return []
        sizes: list[float] = []
        while sum(sizes) < distance:
            previous = sizes[-1] if sizes else first
            sizes.append(min(previous * growth, coarse) if growth > 1 else coarse)
        short = sizes[:-1]
        # Scale the run that needs the smaller change: all of them squeezed,
        # or the last one dropped and the rest stretched -- but only where no
        # stretched element grows past coarse, which is a bound.
        if (
            short
            and abs(distance / sum(short) - 1) < abs(distance / sum(sizes) - 1)
            and max(short) * distance / sum(short) <= coarse * (1 + 1e-9)
        ):
            sizes = short
        factor = distance / sum(sizes)
        return [s * factor for s in sizes]

    def divided(low: float, high: float) -> tuple[list[float], float]:
        count = max(1, math.ceil((high - low) / size - 1e-9))
        return [low + (high - low) * i / count for i in range(count + 1)], (high - low) / count

    nodes: list[float] = []
    steps = [divided(low, high) for low, high in zones]
    first_low = zones[0][0]
    below = itertools.accumulate(outward(first_low - start, steps[0][1]))
    nodes += [first_low - d for d in reversed(list(below))]
    for index, ((low, high), (zone, step)) in enumerate(zip(zones, steps)):
        nodes += zone if not nodes else zone[1:] if nodes[-1] == zone[0] else zone
        if index + 1 < len(zones):
            following, next_step = zones[index + 1][0], steps[index + 1][1]
            middle = (high + following) / 2
            right = list(itertools.accumulate(outward(middle - high, step)))
            left = list(itertools.accumulate(outward(following - middle, next_step)))
            nodes += [high + d for d in right]
            nodes += [following - d for d in reversed(left[:-1])]
    last_high = zones[-1][1]
    above = itertools.accumulate(outward(end - last_high, steps[-1][1]))
    nodes += [last_high + d for d in above]
    nodes[0], nodes[-1] = start, end
    return [round(x, 9) + 0.0 for x in nodes]


def _zones(fine: Any, start: float, end: float) -> list[tuple[float, float]]:
    """The fine zones of :func:`graded_axis`, sorted, touching ones merged."""
    if fine is None:
        given: list[tuple[float, float]] = [(start, end)]
    elif len(fine) == 2 and all(isinstance(v, (int, float)) for v in fine):
        given = [(float(fine[0]), float(fine[1]))]
    else:
        given = [(float(low), float(high)) for low, high in fine]
    if not given:
        raise ValueError("graded_axis needs at least one fine zone")
    zones: list[tuple[float, float]] = []
    for low, high in sorted(given):
        if not start <= low < high <= end:
            raise ValueError(
                f"the fine zone {(low, high)} must lie inside the axis, {start} to {end}"
            )
        if zones and low < zones[-1][1] - 1e-12:
            raise ValueError(f"the fine zones {zones[-1]} and {(low, high)} overlap")
        if zones and abs(low - zones[-1][1]) <= 1e-12:
            zones[-1] = (zones[-1][0], high)
        else:
            zones.append((low, high))
    return zones


GridCell: TypeAlias = "tuple[int, int]"

#: The global direction of a horizontal quad's local z axis.
Normal: TypeAlias = Literal["+z", "-z"]


@dataclass(frozen=True)
class QuadGrid:
    """A structured mesh of quads in a plane of constant z: nodes and cells.

    coordinates maps the grid index ``(i, j)`` of every node to its
    position, with i along x and j along y. points is the same as a
    :class:`Point` each, ready for :meth:`Model.node`. :meth:`cells` gives
    the four indices of every element, in the order :meth:`Model.quad`
    takes them, and :meth:`centre` the middle of one. normal is the global
    direction of the elements' local z. See :func:`quad_grid`.
    """

    xs: "tuple[float, ...]"
    ys: "tuple[float, ...]"
    z: float = 0.0
    normal: "Normal" = "+z"

    @functools.cached_property
    def coordinates(self) -> "dict[GridCell, tuple[float, float, float]]":
        return {
            (i, j): (x, y, self.z)
            for i, x in enumerate(self.xs)
            for j, y in enumerate(self.ys)
        }

    @functools.cached_property
    def points(self) -> "dict[GridCell, Point]":
        return {at: Point(*xyz) for at, xyz in self.coordinates.items()}

    def cells(self) -> "list[tuple[GridCell, ...]]":
        """The corners of each quad, from ``(i, j)`` round to the side that
        points its local z along normal."""
        up = self.normal == "+z"
        return [
            ((i, j), (i, j + 1), (i + 1, j + 1), (i + 1, j)) if up
            else ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))
            for i in range(len(self.xs) - 1)
            for j in range(len(self.ys) - 1)
        ]

    def centre(self, cell: "tuple[GridCell, ...]") -> "tuple[float, float]":
        (i, j) = cell[0]
        return (
            (self.xs[i] + self.xs[i + 1]) / 2, (self.ys[j] + self.ys[j + 1]) / 2
        )


def quad_grid(
    xs: "Sequence[float]",
    ys: "Sequence[float]",
    z: float = 0.0,
    *,
    normal: Normal = "+z",
) -> QuadGrid:
    """A mesh of rectangular quads over the node lines xs and ys.

    ::

        grid = quad_grid(graded_axis(8.0, size=0.1, fine=(0, 1.5), coarse=0.5),
                         graded_axis(8.0, size=0.1, fine=(0, 1.5), coarse=0.5))
        nodes = model.nodes(grid)
        model.quads(nodes, material=slab, thickness=200)

    normal
        The global direction of each quad's local z. With ``"+z"`` the local
        x, y and z are the global X, Y and Z. With ``"-z"`` local x is still
        global X, and local y and z are reversed. A bedding that carries no
        tension must lie on the local +z side, along gravity, or ASE stops
        with error 449: use ``"+z"`` where gravity is ``"+z"``, and ``"-z"``
        where gravity is ``"-z"``.

    A support or a load is placed by coordinate: see :meth:`Model.nodes` and
    :meth:`NodeGrid.select`.

    Layer 3 does not write SOFiMSHA's own generator, for the reason
    :func:`brick_grid` gives: every node here is a handle.
    """
    for name, axis in (("xs", xs), ("ys", ys)):
        if len(axis) < 2 or any(b <= a for a, b in zip(axis, axis[1:])):
            raise ValueError(f"{name} must rise, with at least two values: {list(axis)}")
    if normal not in ("+z", "-z"):
        raise ValueError(f'normal is "+z" or "-z", not {normal!r}')
    return QuadGrid(
        tuple(float(x) for x in xs), tuple(float(y) for y in ys), float(z), normal
    )


# --------------------------------------------------------------------------
# The nodes of a grid, found again by position
# --------------------------------------------------------------------------

Index = TypeVar("Index", GridIndex, GridCell)

#: How near a coordinate has to be to count as the one asked for, in metres.
#: Grid coordinates are rounded to the nanometre, so 0.8 / 6 is not exact.
_SAME_PLACE = 1e-8


@dataclass(frozen=True, eq=False)
class NodeGrid(Mapping[Index, NodeRef]):
    """The nodes :meth:`Model.nodes` defined over a grid.

    A mapping from grid index to node, ``nodes[i, j]`` or ``nodes[i, j, k]``.
    :meth:`select` finds nodes by coordinate. grid is the :class:`BrickGrid`
    or :class:`QuadGrid` it was made from.
    """

    grid: "BrickGrid | QuadGrid"
    nodes: "Mapping[Index, NodeRef]"

    def __getitem__(self, at: Index) -> NodeRef:
        return self.nodes[at]

    def __iter__(self) -> "Iterator[Index]":
        return iter(self.nodes)

    def __len__(self) -> int:
        return len(self.nodes)

    def select(
        self,
        *,
        x: "float | Zone | None" = None,
        y: "float | Zone | None" = None,
        z: "float | Zone | None" = None,
    ) -> "list[NodeRef]":
        """The nodes at a position, in grid order.

        Each of x, y and z is one global coordinate in metres, or a range
        ``(low, high)`` that includes both ends. One left out is not
        checked::

            end = nodes.select(x=LENGTH)
            patch = nodes.select(x=WIDTH, y=(0.4, 0.6), z=(-0.20, -0.05))

        A selection that finds no node raises ``ValueError``, because a load
        on nothing is a mistake the deck does not show.
        """
        wanted = [_span(name, value) for name, value in (("x", x), ("y", y), ("z", z))]
        coordinates: Mapping[Any, tuple[float, float, float]] = self.grid.coordinates
        found = [
            node
            for at, node in self.nodes.items()
            if all(
                low - _SAME_PLACE <= value <= high + _SAME_PLACE
                for value, (low, high) in zip(coordinates[at], wanted)
            )
        ]
        if not found:
            raise ValueError(f"no node of the grid lies at x={x}, y={y}, z={z}")
        return found


def _span(name: str, value: "float | Zone | None") -> "tuple[float, float]":
    """One coordinate, a range, or nothing, as a range."""
    if value is None:
        return -math.inf, math.inf
    low, high = value if isinstance(value, (tuple, list)) else (value, value)
    if low > high:
        raise ValueError(f"the range {name}={value} must run from low to high")
    return low, high


def _cells_within(grid: QuadGrid, x: "Zone | None", y: "Zone | None") -> list[Any]:
    """The cells of grid inside two ranges, none of them cut by an end."""
    sides = []
    for name, value, axis in (("x", x, grid.xs), ("y", y, grid.ys)):
        if value is not None and not isinstance(value, (tuple, list)):
            raise TypeError(f"{name} is a range (low, high) of elements, not {value!r}")
        low, high = _span(name, value)
        for bound in (low, high):
            if axis[0] < bound < axis[-1] and all(
                abs(bound - line) > _SAME_PLACE for line in axis
            ):
                raise ValueError(
                    f"{name}={bound} cuts through an element; "
                    "end the range on a node line of the grid"
                )
        sides.append({
            i for i, (a, b) in enumerate(zip(axis, axis[1:]))
            if low - _SAME_PLACE <= a and b <= high + _SAME_PLACE
        })
    cells = [c for c in grid.cells() if c[0][0] in sides[0] and c[0][1] in sides[1]]
    if not cells:
        raise ValueError(f"no element of the grid lies within x={x}, y={y}")
    return cells


class Elements(ModelCore):
    """SOFiMSHA: a model given as elements, and groups over a mesh."""

    #
    # SOFiMSHC builds a mesh out of structural geometry: points, lines and
    # areas, and a mesh generator. SOFiMSHA takes the elements themselves.
    # The bridge models here are the first kind; the reference decks of the
    # erection sequence are the second, because a hand-written beam model is
    # quicker to type as twelve beams than as a line with a hinge in it.
    #
    # A model script does not choose between them. It calls :meth:`system`,
    # and ``ModelCore._placed`` writes the ``SYST`` where it belongs: in
    # SOFiMSHA for a model of elements alone, and in SOFiMSHC otherwise, with
    # ``SYST REST`` in SOFiMSHA so that it adds to the mesh.

    def element_system(
        self,
        kind: SystemType | Any = "spatial",
        *,
        group_divisor: float | None = None,
        gravity: GravityDirection | Any = None,
        **extra: Any,
    ) -> None:
        """Deprecated: call :meth:`system`, which takes the same arguments.

        ``Model`` derives from the declarations whether ``SYST`` belongs in
        SOFiMSHC or in SOFiMSHA.
        """
        warnings.warn(
            "element_system() is deprecated; call system(), which takes the "
            "same arguments and finds the right block itself",
            DeprecationWarning,
            stacklevel=2,
        )
        self._declare_system(kind, group_divisor, gravity, extra)

    def element_group(
        self,
        no: int | None = None,
        *,
        title: str | None = None,
        name: str = "",
        caption: str | None = "Element groups",
        **extra: Any,
    ) -> ElementGroup:
        """Open an element group in SOFiMSHA: ``GRP``.

        Every element written after this joins the group, until another
        ``GRP`` changes it. It is a mode, not a declaration, and it is not
        :meth:`group`, which declares a group that SOFiMSHC's structural lines
        and areas then *name*.

        Because it is a span rather than a statement, the handle it returns
        closes it::

            with model.element_group(1, title="Superstructure"):
                model.beam_element(a, b, section=deck)

        writes ``GRP *`` after the last element, which is how CADINP says *no
        group; read it off the element number again*. Used without ``with``
        the mode simply stays on, which is what a model of one group wants.
        See :class:`ElementGroup`.

        title (``TITL``) names the group in every report that prints it. The
        name and the mode are one record, so a group titled here needs no
        second ``GRP``; giving the same number again is allowed, and is how a
        hand-written deck labels a group once its elements exist.

        Manual: ``sofimsha_1.pdf`` 3.9.
        """
        if no is not None and self.ids.holds("group", no):
            ref = GroupRef(no, name=name)
        else:
            ref = GroupRef(self.ids.take("group", no), name=name)
        self.add(
            "SOFIMSHA",
            sofimsha.grp(ref, titl=Str(title) if title else None, **extra),
            group="element_group",
            caption=caption,
        )
        open_group = ElementGroup(ref, self, self._open_group)
        self._open_group = str(ref.no)
        return open_group

    def node(
        self,
        x: "float | Point",
        y: float = 0,
        z: float = 0,
        *,
        fix: Support | None = None,
        no: int | None = None,
        caption: str | None = "Nodes",
        **extra: Any,
    ) -> NodeRef:
        """Define a finite-element node, in metres: ``NODE``.

        The same shape as :meth:`point`, and a different object: a ``NODE`` is
        a degree of freedom in the mesh, and an ``SPT`` is a point of the
        geometry a mesh is later generated from. Nothing turns one into the
        other, and they are numbered apart.

        fix (``FIX``) is the support condition, as :meth:`point` takes it:
        ``"pinned"``, ``"fixed"``, or the global degrees of freedom held, as
        ``["rx"]`` for the rotation about global X alone. See
        :func:`~bearskin.settings.support`.

        In a model that also has a structural system, the nodes are added
        to the mesh SOFiMSHC built, and ``SYST REST`` is written ahead of
        them to keep it. See :meth:`brick`.

        Manual: ``sofimsha_1.pdf`` 3.13.
        """
        if isinstance(x, Point):
            if y or z:
                raise TypeError("give a Point, or x, y and z, but not both")
            here = x
        else:
            here = Point(x, y, z)
        ref = NodeRef(self.ids.take("node", no))
        self.add(
            "SOFIMSHA",
            sofimsha.node(
                ref, x=here.x, y=here.y, z=here.z, fix=support(fix), **extra
            ),
            group="node",
            caption=caption,
        )
        return ref

    @overload
    def nodes(
        self,
        grid: BrickGrid,
        *,
        fix: "Callable[[float, float, float], Support | None] | None" = None,
        caption: str | None = "Nodes",
        **extra: Any,
    ) -> "NodeGrid[GridIndex]": ...

    @overload
    def nodes(
        self,
        grid: QuadGrid,
        *,
        fix: "Callable[[float, float, float], Support | None] | None" = None,
        caption: str | None = "Nodes",
        **extra: Any,
    ) -> "NodeGrid[GridCell]": ...

    def nodes(
        self,
        grid: "BrickGrid | QuadGrid",
        *,
        fix: "Callable[[float, float, float], Support | None] | None" = None,
        caption: str | None = "Nodes",
        **extra: Any,
    ) -> "NodeGrid[Any]":
        """Define every node of a grid, and return them by index and position.

        grid comes from :func:`brick_box`, :func:`brick_grid` or
        :func:`quad_grid`. The nodes are numbered in its order, the last
        index fastest::

            nodes = model.nodes(
                grid, fix=lambda x, y, z: "fixed" if z == 0 else None
            )
            model.bricks(nodes, material=concrete)
            case.node_load(nodes.select(x=LENGTH), "gravity", 10)

        fix
            A function that takes the x, y and z of a node, in metres, and
            returns its support as :meth:`node` takes it, or ``None`` for a
            free node. The numbers are rounded to the nanometre, so compare
            with a tolerance where a coordinate is not a round one.

        extra is given to every node. Elements follow with :meth:`bricks` or
        :meth:`quads`, in one or more groups over the same nodes.
        """
        if fix is not None and not callable(fix):
            raise TypeError(
                "fix is a function of the node's position, such as "
                f'lambda x, y, z: "fixed" if z == 0 else None, not {fix!r}'
            )
        coordinates: Mapping[Any, tuple[float, float, float]] = grid.coordinates
        return NodeGrid(grid, {
            at: self.node(
                Point(*xyz), fix=fix(*xyz) if fix else None, caption=caption, **extra
            )
            for at, xyz in coordinates.items()
        })

    def beam_element(
        self,
        start: NodeRef,
        end: NodeRef,
        *,
        section: "Section | PolygonSection | ProfileSection | PlateGirder | SectionRef | int | None" = None,
        divisions: int | None = None,
        hinge_start: Release | None = None,
        hinge_end: Release | None = None,
        no: int | None = None,
        caption: str | None = "Beam elements",
        **extra: Any,
    ) -> BeamRef:
        """Define one beam element between two nodes: ``BEAM``.

        Named in full because ``model.beam`` is already the BEAM design
        module's settings facade -- ``model.beam.control(...)``. The two are
        different things and the longer name says which this is.

        section (``NCS``) is the cross section, as the handle :meth:`section`
        returned. divisions (``DIV``) splits the element into that many
        sub-beams for the printout, without adding degrees of freedom.

        hinge_start (``AHIN``) and hinge_end (``EHIN``) release degrees of
        freedom at one end, in the local axes of the beam, as
        :meth:`line` takes ``release_end``. ``["ry"]`` is the bending hinge a
        two-span beam is built with, and it belongs to *one* of the two
        elements meeting there, never to both. See
        :func:`~bearskin.settings.release`.

        **The handle carries the number written here, which is not always the
        number the element ends up with.** Inside an :meth:`element_group`
        SOFiSTiK offsets every element number by the group's base, so
        ``BEAM 4`` in group 1 under ``group_divisor=1000`` is element 1004 in
        the database, and that is the number a later ``SELE`` or ``RSET``
        wants. With a negative divisor the bases are chosen after the whole
        mesh exists, so the final number cannot be known while the deck is
        being written at all. Anything reading results back therefore takes
        the number, not this handle. Manual: ``sofimsha_1.pdf`` 3.9.1.

        Manual: ``sofimsha_1.pdf`` 3.16.
        """
        ref = BeamRef(self.ids.take("beam", no))
        self.add(
            "SOFIMSHA",
            sofimsha.beam(
                ref,
                na=start,
                ne=end,
                ncs=_section(section),
                div=divisions,
                ahin=release(hinge_start),
                ehin=release(hinge_end),
                **extra,
            ),
            group="beam",
            caption=caption,
        )
        return ref

    def spring(
        self,
        node: NodeRef,
        *,
        to: NodeRef | None = None,
        direction: "tuple[Number, Number, Number] | None" = None,
        stiffness: Number | None = None,
        transverse: Number | None = None,
        rotational: Number | None = None,
        no: int | None = None,
        caption: str | None = "Springs",
        **extra: Any,
    ) -> SpringRef:
        """Support a node on a spring: ``SPRI``.

        node (``NA``) is the node the spring acts at, and to (``NE``) the node
        at its far end. Without to the far end is fixed, which is what a
        support is.

        direction (``DX``, ``DY``, ``DZ``)
            The axis the spring acts along, as a vector. ``(0, 0, 1)`` is a
            vertical support.
        stiffness (``CP``), transverse (``CT``), rotational (``CM``)
            Spring constants in kN/m, kN/m and kNm/rad: along that axis,
            across it, and about it. A support written as a stiff spring
            rather than as a fixity prints its reaction as an element force.

        Manual: ``sofimsha_1.pdf`` 3.22.
        """
        dx, dy, dz = direction if direction is not None else (None, None, None)
        ref = SpringRef(self.ids.take("spring", no))
        self.add(
            "SOFIMSHA",
            sofimsha.spri(
                ref,
                na=node,
                ne=to,
                dx=dx,
                dy=dy,
                dz=dz,
                cp=stiffness,
                ct=transverse,
                cm=rotational,
                **extra,
            ),
            group="spring",
            caption=caption,
        )
        return ref

    def quad(
        self,
        corners: "Sequence[NodeRef]",
        *,
        material: MaterialRef | None = None,
        reinforcement: MaterialRef | None = None,
        thickness: "Number | Sequence[Number] | None" = None,
        position: "ElementPosition | Any" = None,
        stiffness: "ElementStiffness | Any" = None,
        no: int | None = None,
        caption: str | None = "Plane elements",
        **extra: Any,
    ) -> QuadRef:
        """Define one plane element, a shell, between three or four nodes: ``QUAD``.

        The element counterpart of :meth:`area`, and the plane counterpart of
        :meth:`brick`. Give the corners round the element in one direction;
        the order sets the local axes, and a bedded quad wants its local z
        pointing into the soil. On a horizontal element, corner 1 to 2 along
        +Y and 1 to 4 along +X gives the global axes; the other way round
        gives local y = -Y and z = -Z. Local x follows global X either way
        (``CQUAD.t`` of a run, ``examples/stack_shell.py``).

        material (``MNO``)
            The material of the element. A material that :meth:`bedding`
            gave a bedding beds every element of it, so one number carries
            both the slab and the soil under it.
        reinforcement (``MRF``)
            The reinforcing steel a later BEMESS design uses.
        thickness (``T``, or ``T1`` to ``T4``)
            One value for the whole element, or one per corner. In
            millimetres, as for :meth:`area`: a plain number gets a
            ``[mm]`` suffix, and a value that renders itself is written as
            it is.
        position (``POSI``)
            Where the element lies relative to its nodes: ``"centre"``,
            ``"above"`` or ``"below"``. Default: centred. See
            :func:`~bearskin.settings.element_position`.
        stiffness (``NRA``)
            Which actions the element is stiff for: ``"full"``, the default,
            ``"none"`` for geometry only, or a list of ``"plate"``,
            ``"membrane"`` and ``"in_plane_bending"``. A quad of no stiffness
            and no thickness still beds what it lies under through the
            ``BMAT`` of its material, which is how a solid is put on the soil.
            See :func:`~bearskin.settings.element_stiffness`.

        A structured mesh is :meth:`quads` over a :func:`quad_grid`. The
        element number is subject to the same group offset. The
        number in a model given whole under ``group_divisor=1000`` is the
        one written here, which is how ``QUAD 3004`` lands in group 3.

        Manual: ``sofimsha_1.pdf`` 3.18.
        """
        if len(corners) not in (3, 4):
            raise ValueError(
                f"a plane element has three or four corner nodes, not {len(corners)}"
            )
        thick: dict[str, Any] = {}
        if isinstance(thickness, (list, tuple)):
            if len(thickness) != len(corners):
                raise ValueError(
                    f"{len(corners)} corners but {len(thickness)} thicknesses; "
                    "give one per corner, or one for the element"
                )
            thick = {f"t{index}": _millimetres(value)
                     for index, value in enumerate(thickness, start=1)}
        elif thickness is not None:
            thick = {"t": _millimetres(thickness)}
        ref = QuadRef(self.ids.take("quad", no))
        self.add(
            "SOFIMSHA",
            sofimsha.quad(
                ref,
                *corners,
                mno=material,
                mrf=reinforcement,
                nra=element_stiffness(stiffness),
                posi=element_position(position),
                **thick,
                **extra,
            ),
            group="quad",
            caption=caption,
        )
        return ref

    def quads(
        self,
        nodes: "NodeGrid[GridCell]",
        *,
        x: "Zone | None" = None,
        y: "Zone | None" = None,
        material: MaterialRef | None = None,
        reinforcement: MaterialRef | None = None,
        thickness: "Number | Sequence[Number] | None" = None,
        position: "ElementPosition | Any" = None,
        stiffness: "ElementStiffness | Any" = None,
        caption: str | None = "Plane elements",
        **extra: Any,
    ) -> list[QuadRef]:
        """Define the plane elements of a :func:`quad_grid`.

        nodes is what :meth:`nodes` returned for the grid. x and y limit the
        elements to a range ``(low, high)`` in metres, so two groups can
        share the nodes between them::

            with model.element_group(1):
                model.quads(nodes, x=(0, 2), material=concrete, thickness=500)
            with model.element_group(2):
                model.quads(nodes, x=(2, 4), material=concrete, thickness=750)

        A range must end on a node line. One that cuts through an element
        raises ``ValueError``. The other arguments are given to every
        element, as :meth:`quad` takes them; thickness is in millimetres.
        The grid's normal sets the direction of local z.
        """
        if not isinstance(nodes, NodeGrid):
            raise TypeError("give what model.nodes(grid) returned, not the grid itself")
        if not isinstance(nodes.grid, QuadGrid):
            raise TypeError("these are the nodes of a brick grid; call bricks()")
        return [
            self.quad(
                [nodes[at] for at in cell],
                material=material,
                reinforcement=reinforcement,
                thickness=thickness,
                position=position,
                stiffness=stiffness,
                caption=caption,
                **extra,
            )
            for cell in _cells_within(nodes.grid, x, y)
        ]

    def bricks(
        self,
        nodes: "NodeGrid[GridIndex]",
        *,
        material: MaterialRef | None = None,
        caption: str | None = "Solid elements",
        **extra: Any,
    ) -> list[BrickRef]:
        """Define the solid elements of a :func:`brick_box` or :func:`brick_grid`.

        nodes is what :meth:`nodes` returned for the grid. material and
        extra are given to every element, as :meth:`brick` takes them.
        """
        if not isinstance(nodes, NodeGrid):
            raise TypeError("give what model.nodes(grid) returned, not the grid itself")
        if not isinstance(nodes.grid, BrickGrid):
            raise TypeError("these are the nodes of a quad grid; call quads()")
        return [
            self.brick(
                [nodes[at] for at in cell], material=material, caption=caption, **extra
            )
            for cell in nodes.grid.cells()
        ]

    def brick(
        self,
        corners: "Sequence[NodeRef]",
        *,
        material: MaterialRef | None = None,
        no: int | None = None,
        caption: str | None = "Solid elements",
        **extra: Any,
    ) -> BrickRef:
        """Define one hexahedral solid element between eight nodes: ``BRIC``.

        corners (``N1`` ... ``N8``) go round the base face first and then
        round the face above it in the same order, so the fifth node is the
        one above the first. material (``MNO``) is the material of the
        element; SOFiSTiK takes material 1 without it.

        A structured block of them is :meth:`bricks` over a
        :func:`brick_box`; :func:`brick_grid` says why it is not SOFiMSHA's
        own generator.

        A model may give its solids here and still have a structural system
        that SOFiMSHC meshes, as a beam of hexahedra beside a beam of
        tetrahedra does. SOFiMSHA then adds to that mesh rather than
        replacing it, and ``Model`` writes the ``SYST REST`` that says so,
        once, ahead of the first node. Number the nodes clear of the mesh,
        with :meth:`numbers_from`: SOFiMSHC numbers its own from 1, and a
        node given the same number moves the meshed one.

        The element number is subject to the same group offset as
        :meth:`beam_element`'s, which is why :meth:`LoadCase.brick_load`
        refuses the handle.

        Manual: ``sofimsha_1.pdf`` 3.19.
        """
        if len(corners) != 8:
            raise ValueError(
                f"a hexahedron has eight corner nodes, not {len(corners)}"
            )
        ref = BrickRef(self.ids.take("brick", no))
        self.add(
            "SOFIMSHA",
            sofimsha.bric(ref, *corners, mno=material, **extra),
            group="brick",
            caption=caption,
        )
        return ref

    def secondary_group(
        self,
        name: str,
        *,
        title: str | None = None,
        quads: Any = None,
        quads_in_group: Any = None,
        beams: Any = None,
        beams_in_group: Any = None,
        box: BoundingBox | None = None,
        caption: str | None = "Secondary Group",
    ) -> NamedRef:
        """Collect elements into a named secondary group: ``GRP``.

        A primary group is a number, and an element belongs to exactly one.
        A secondary group is a name of at most four characters, and an element
        may belong to any number of them. That is what makes it the handle for
        a selection that cuts across the mesh: the quads of one span, the
        columns of one pier.

        Three ways of selecting, and they combine::

            model.secondary_group("PRQ1", quads_in_group=[12, 14])
            model.secondary_group("DECK", box=BoundingBox(xmin=5, xmax=10))
            model.secondary_group("PIER", beams=[1651, 3113])

        quads and beams name elements by number. quads_in_group and
        beams_in_group name primary groups, and take every element of them.
        box takes every element inside it, and is written as one ``SBOX``
        record with ``OPT AND``, the intersection of the bounds that are set.

        The manual's other selections -- by element property, by number
        pattern, and the union, difference and complement of several groups --
        go through :meth:`add` with the SOFiMSHA bindings.

        Manual: ``sofimsha_1.pdf`` 3.9.2.
        """
        ref = NamedRef(name, "secondary_group")
        nodes: list[Node] = [sofimsha.grp(ref, titl=Str(title) if title else None)]
        if box is not None:
            nodes.append(selection_box(box, indent=1))
        for elements, in_group, record in (
            (quads, quads_in_group, sofimsha.quad),
            (beams, beams_in_group, sofimsha.beam),
        ):
            if elements is not None:
                # One element is still a list: QUAD 7 with no corners would
                # read as an element definition that lost its nodes.
                if isinstance(elements, int):
                    elements = [elements]
                nodes.append(record(elements, _indent=1))
            if in_group is not None:
                nodes.append(record(Kw("GRP"), in_group, _indent=1))
        if len(nodes) == 1:
            raise TypeError(
                f"secondary group {name!r} selects nothing; give quads, beams, "
                "quads_in_group, beams_in_group or box"
            )
        self.add("SOFIMSHA", *nodes, group=("secondary_group", name), caption=caption)
        return ref

    def result_set(
        self,
        name: str,
        *,
        title: str = "",
        caption: str | None = "Result Set",
    ) -> ResultSet:
        """Declare a set of single results: ``RSET``.

        Values are added to the set afterwards, with
        :meth:`ResultSet.track_beam` and :meth:`ResultSet.track_node`. A
        superposition can then envelope the whole set at once, which is how
        concurrent forces at one section stay together -- the axial force that
        goes with the largest moment, rather than the largest of each.

        Manual: ``sofimsha_1.pdf`` 3.34.
        """
        result_set = ResultSet(NamedRef(name, "result_set"), title)
        self.add("SOFIMSHA", result_set, group=result_set, caption=caption)
        return result_set
