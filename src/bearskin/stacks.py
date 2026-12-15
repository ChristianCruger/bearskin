"""Integrate stacks of solid elements through their depth into shell forces.

A slab or a foundation given as solids prints stresses and no forces, and
BEMESS cannot design a stack of bricks as it designs a shell. A stack is the
other drawing an engineer makes of a solid, beside a :mod:`~bearskin.slices`
cut: the column of bricks under one cell of the plan, integrated through the
depth into the forces of a shell at that cell::

    nxx = int SX dz,          nyy = int SY dz,          nxy = int SXY dz    [kN/m]
    mxx = int SX (z - zc) dz, myy = int SY (z - zc) dz, mxy = int SXY (z - zc) dz
                                                                            [kNm/m]
    vx  = int SXZ dz,         vy  = int SYZ dz                              [kN/m]

The shell's local axes are the global ones, and ``zc`` is the middle of the
stack, half-way between its lowest and highest face. So ``mxx > 0`` is
tension on the **+Z face**: the underside when Z points down, as in every
model here that states its gravity. That is the convention of a SOFiSTiK QUAD
whose local z is global +Z.

Three halves, as :mod:`~bearskin.slices` has:

* :func:`integrate` is pure geometry and arithmetic over nodes, elements and
  Gauss-point stresses, and is tested without SOFiSTiK.
* :func:`read` takes the three from a :class:`~bearskin.cdb.Database`.
* :func:`plot` draws one force over the plan.

**The integral is the element's own.** Each hexahedron stores its stresses at
its eight Gauss points (``CBRIC_STR.SG``, key ``310/LC``), and the integral
runs over those points with their Jacobians, which is the 2 x 2 x 2 Gauss rule
the element itself uses. It is exact for a stress linear in each brick, so it
neither blends two layers at a node, as the nodal stresses do, nor loses
``1/n2`` of a moment, as the centre values do (the two costs
:mod:`~bearskin.slices` describes). A brick with sloping faces is integrated
as it is: the forces are the integral over the stack's volume divided by its
plan area.

**The order of the Gauss points is not in the manual.** It was found from
runs, by fitting each of the 48 possible orders to the nodal stresses
interpolated to the same points; :data:`GAUSS_POINTS` is the one that fits,
in all four meshes tried, in three runs. It refers to the corners as the
database stores them, ``CBRIC.NODE``, which is not always the order the
deck gave:
SOFiSTiK stores every hexahedron turned the same way, so ``(1->2) x (1->4)``
points away from corner 5. ``tests/test_stacks.py`` repeats the fit.

**What a stack is.** The hexahedra whose plan outlines coincide, each a
vertical prism -- the four edges between its lowest and highest face plumb --
one directly on the next. :func:`integrate` raises on a brick that is not a
vertical prism, on a stack with a gap in it, and on two stacks that overlap
in plan, which is a mesh whose plan grid changes between layers: each stack
would then hold part of the depth, and each is a shell force that would be
wrong in silence. A tetrahedron is no stack, and is listed in
:attr:`Stacks.skipped` rather than dropped.

Everything is in the units the database stores: m, kN/m2, kN/m and kNm/m.
Needs numpy, and matplotlib for :func:`plot`: ``pip install bearskin[results]``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable, Mapping, Sequence

try:
    import numpy as np
except ImportError:  # pragma: no cover - the message is the point
    raise ImportError(
        "bearskin.stacks needs numpy; install it with: pip install bearskin[results]"
    ) from None

if TYPE_CHECKING:
    import pandas

    from .cdb import Database

__all__ = [
    "FORCES", "GAUSS_POINTS", "Stacks", "envelope", "integrate", "plot", "read", "shell_forces",
]

#: The forces of a stack, in the order of :attr:`Stacks.forces`.
FORCES = ("nxx", "nyy", "nxy", "mxx", "myy", "mxy", "vx", "vy")

#: The unit of each force.
UNITS = {name: "kNm/m" if name[0] == "m" else "kN/m" for name in FORCES}

_G = 1 / math.sqrt(3)

#: The natural coordinates (xi, eta, zeta) of the eight Gauss points of a
#: hexahedron, in the order of ``CBRIC_STR.SG``. xi runs from corner 1 to 2,
#: eta from 1 to 4 and zeta from 1 to 5, corners as ``CBRIC.NODE`` stores
#: them. Bit 2 of the index is xi > 0, bit 1 eta > 0, and bit 0 zeta < 0.
GAUSS_POINTS = np.array([
    (_G if i & 4 else -_G, _G if i & 2 else -_G, -_G if i & 1 else _G) for i in range(8)
])

#: The natural coordinates of the eight corners, in the stored order.
_CORNERS = np.array([
    (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
    (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
], dtype=float)

#: For each natural direction, the face at -1 and the face at +1, each a loop
#: round its four corners, so that ``minus[i]`` and ``plus[i]`` are the two
#: ends of one edge along that direction.
_FACES = np.array([
    ((0, 3, 7, 4), (1, 2, 6, 5)),   # xi
    ((0, 1, 5, 4), (3, 2, 6, 7)),   # eta
    ((0, 1, 2, 3), (4, 5, 6, 7)),   # zeta
])

#: Columns of SX, SY, SXY, SXZ, SYZ in a stress of six components
#: ``sigx sigy sigz tvxy tvxz tvyz``.
_COMPONENTS = (0, 1, 3, 4, 5)

#: Two coordinates closer than this are the same, in m.
_SAME = 1e-6


@dataclass(frozen=True)
class Stacks:
    """The stacks of a mesh of solids, and the shell forces of each.

    One row per stack in every array. centres (n, 2) and outlines (n, 4, 2)
    are in plan, m; z_min and z_max are the mean Z of the stack's lowest and
    highest face; elements lists each stack's bricks from z_min up;
    forces (n, 8) holds :data:`FORCES`. skipped are the elements that are
    in no stack: tetrahedra, and elements with no stresses.
    """

    centres: Any
    outlines: Any
    z_min: Any
    z_max: Any
    elements: tuple[tuple[int, ...], ...]
    forces: Any
    case: int | None = None
    skipped: tuple[int, ...] = field(default=())

    def __len__(self) -> int:
        return len(self.elements)

    @property
    def thickness(self) -> Any:
        return self.z_max - self.z_min

    def force(self, name: str) -> Any:
        """One force of every stack, by its name in :data:`FORCES`."""
        if name not in FORCES:
            raise ValueError(f"a stack has the forces {', '.join(FORCES)}, not {name!r}")
        return self.forces[:, FORCES.index(name)]

    def within(
        self,
        x: tuple[float, float] = (-math.inf, math.inf),
        y: tuple[float, float] = (-math.inf, math.inf),
    ) -> "Stacks":
        """The stacks whose centre lies in a window of the plan (m)."""
        keep = (
            (x[0] <= self.centres[:, 0]) & (self.centres[:, 0] <= x[1])
            & (y[0] <= self.centres[:, 1]) & (self.centres[:, 1] <= y[1])
        )
        return Stacks(
            self.centres[keep], self.outlines[keep], self.z_min[keep], self.z_max[keep],
            tuple(e for e, k in zip(self.elements, keep) if k), self.forces[keep],
            self.case, self.skipped,
        )

    def frame(self) -> "pandas.DataFrame":
        """One row per stack: ``x``, ``y`` (its centre), ``z_min``,
        ``z_max``, ``thickness``, ``elements`` and :data:`FORCES`."""
        from .cdb import _pandas

        frame = _pandas().DataFrame({
            "x": self.centres[:, 0], "y": self.centres[:, 1],
            "z_min": self.z_min, "z_max": self.z_max, "thickness": self.thickness,
            "elements": list(self.elements),
            **{name: self.forces[:, k] for k, name in enumerate(FORCES)},
        })
        frame.attrs["units"] = {
            "x": "m", "y": "m", "z_min": "m", "z_max": "m", "thickness": "m", **UNITS,
        }
        return frame


def integrate(
    nodes: Mapping[int, Sequence[float]],
    elements: Mapping[int, Sequence[int]],
    gauss: Mapping[int, Any],
    *,
    case: int | None = None,
) -> Stacks:
    """Find the stacks of a mesh and integrate each into shell forces.

    nodes maps a node number to its coordinates; elements maps an element
    number to its corners as ``CBRIC.NODE`` stores them (eight for a
    hexahedron; zeros and repeats are ignored, so a tetrahedron has four and
    is skipped); gauss maps an element number to its stresses at the eight
    Gauss points, (8, 6), in the order of :data:`GAUSS_POINTS`, each
    ``sigx sigy sigz tvxy tvxz tvyz`` in global axes.
    """
    numbers: list[int] = []
    skipped: list[int] = []
    for no, corners in elements.items():
        distinct = tuple(dict.fromkeys(n for n in corners if n))
        (numbers if len(distinct) == 8 and no in gauss else skipped).append(no)
    if not numbers:
        raise ValueError("no hexahedron with stresses: there is nothing to stack")
    corners = np.array([[nodes[n] for n in elements[no]] for no in numbers], dtype=float)
    stresses = np.array([gauss[no] for no in numbers], dtype=float)
    if stresses.shape[1:] != (8, 6):
        raise ValueError(f"Gauss-point stresses must be (8, 6) per element, not {stresses.shape[1:]}")
    count = len(numbers)
    rows = np.arange(count)

    # The vertical direction of each brick is the natural one closest to Z.
    across = np.stack([
        corners[:, plus].mean(axis=1) - corners[:, minus].mean(axis=1) for minus, plus in _FACES
    ], axis=1)
    direction = np.argmax(np.abs(across[:, :, 2]) / np.linalg.norm(across, axis=2), axis=1)
    minus = corners[rows[:, None], _FACES[direction, 0]]
    plus = corners[rows[:, None], _FACES[direction, 1]]
    edges = plus - minus
    leaning = np.abs(edges[:, :, :2]).max(axis=(1, 2)) > _SAME
    if leaning.any():
        raise ValueError(
            f"element {numbers[int(np.argmax(leaning))]} is not a vertical prism: "
            "an edge between its lowest and highest face is not plumb"
        )
    low_is_minus = minus[:, :, 2].mean(axis=1) <= plus[:, :, 2].mean(axis=1)
    low = np.where(low_is_minus[:, None, None], minus, plus)
    high = np.where(low_is_minus[:, None, None], plus, minus)
    plan = low[:, :, :2]

    # The Gauss points: their Z and the volume each stands for.
    natural = GAUSS_POINTS[:, None, :]
    shape = np.prod(1 + _CORNERS[None] * natural, axis=2) / 8                # (8 points, 8 corners)
    slopes = np.stack([
        _CORNERS[None, :, k] * np.prod(
            1 + np.delete(_CORNERS, k, axis=1)[None] * np.delete(natural, k, axis=2), axis=2
        ) / 8
        for k in range(3)
    ], axis=2)                                                               # (8, 8, 3)
    jacobian = np.einsum("gak,eaj->egkj", slopes, corners)
    volume = np.abs(np.linalg.det(jacobian))                                 # (elements, 8)
    z = np.einsum("ga,ea->eg", shape, corners[:, :, 2])

    # Stacks: the bricks sharing an outline in plan, from the lowest up.
    keys: dict[tuple[tuple[int, ...], ...], list[int]] = {}
    for e in rows:
        key = tuple(sorted(tuple(int(round(c / _SAME)) for c in point) for point in plan[e]))
        keys.setdefault(key, []).append(int(e))
    stacks = [sorted(members, key=lambda e: float(low[e, :, 2].mean())) for members in keys.values()]
    stacks.sort(key=lambda s: (float(plan[s[0], :, 1].mean()), float(plan[s[0], :, 0].mean())))
    for stack in stacks:
        for below, above in zip(stack, stack[1:]):
            # Corner by corner: two faces of different slopes can share a mean.
            if np.abs(_by_plan(high[below])[:, 2] - _by_plan(low[above])[:, 2]).max() > _SAME:
                raise ValueError(
                    f"elements {numbers[below]} and {numbers[above]} are in one stack "
                    "and do not touch"
                )

    which = np.empty(count, dtype=int)
    for s, stack in enumerate(stacks):
        which[stack] = s
    first = np.array([s[0] for s in stacks])
    last = np.array([s[-1] for s in stacks])
    z_min = low[first, :, 2].mean(axis=1)
    z_max = high[last, :, 2].mean(axis=1)
    arm = z - ((z_min + z_max) / 2)[which][:, None]
    outline = plan[first]
    _no_overlap(outline, [numbers[s[0]] for s in stacks])
    x, y = outline[:, :, 0], outline[:, :, 1]
    area = np.abs(np.sum(x * np.roll(y, -1, axis=1) - np.roll(x, -1, axis=1) * y, axis=1)) / 2

    picked = stresses[:, :, _COMPONENTS]                                     # (elements, 8, 5)
    force = np.einsum("egc,eg->ec", picked, volume)
    moment = np.einsum("egc,eg->ec", picked, volume * arm)
    totals = np.zeros((len(stacks), 10))
    np.add.at(totals, which, np.hstack([force, moment]))
    totals /= area[:, None]
    nxx, nyy, nxy, vx, vy = totals[:, :5].T
    mxx, myy, mxy = totals[:, 5], totals[:, 6], totals[:, 7]

    return Stacks(
        centres=outline.mean(axis=1),
        outlines=outline,
        z_min=z_min,
        z_max=z_max,
        elements=tuple(tuple(numbers[e] for e in stack) for stack in stacks),
        forces=np.column_stack([nxx, nyy, nxy, mxx, myy, mxy, vx, vy]),
        case=case,
        skipped=tuple(skipped),
    )


def _by_plan(face: Any) -> Any:
    """The corners of a face, sorted by their plan position."""
    key = np.round(face[:, :2] / _SAME)
    return face[np.lexsort((key[:, 1], key[:, 0]))]


def _no_overlap(outlines: Any, first: list[int], chunk: int = 256) -> None:
    """Raise if two outlines overlap over a positive area.

    Each outline is a convex quadrilateral, so two overlap unless an axis
    separates them: the normal of one of their eight edges, on which their
    projections overlap by no more than :data:`_SAME`. Cells that share an
    edge or a corner touch and do not overlap. A test of the centres alone
    is not enough: two cells offset by half a cell each have their centre
    on the other's edge.
    """
    low, high = outlines.min(axis=1), outlines.max(axis=1)                   # (n, 2)
    normals = np.roll(outlines, -1, axis=1) - outlines                       # (n, 4, 2)
    normals = np.stack([-normals[..., 1], normals[..., 0]], axis=-1)
    normals /= np.maximum(np.linalg.norm(normals, axis=-1, keepdims=True), 1e-300)
    for start in range(0, len(outlines), chunk):
        stop = min(start + chunk, len(outlines))
        # Only pairs whose boxes overlap over an area can overlap at all.
        common = np.minimum(high[start:stop, None], high[None]) - np.maximum(
            low[start:stop, None], low[None]
        )                                                                     # (c, n, 2)
        boxed = (common > _SAME).all(axis=2)
        boxed &= np.arange(start, stop)[:, None] < np.arange(len(outlines))[None]
        i, j = np.nonzero(boxed)
        if not len(i):
            continue
        i += start
        axes = np.concatenate([normals[i], normals[j]], axis=1)              # (p, 8, 2)
        a = np.einsum("pkd,pvd->pkv", axes, outlines[i])
        b = np.einsum("pkd,pvd->pkv", axes, outlines[j])
        depth = np.minimum(a.max(axis=2), b.max(axis=2)) - np.maximum(a.min(axis=2), b.min(axis=2))
        overlapping = (depth > _SAME).all(axis=1)
        if overlapping.any():
            k = int(np.argmax(overlapping))
            i, j = i[k], j[k]
            raise ValueError(
                f"the stacks of elements {first[i]} and {first[j]} overlap in "
                "plan: the plan grid changes between layers, so neither runs through "
                "the whole depth"
            )


def read(
    database: "Database", case: Any, *, elements: Iterable[int] | None = None
) -> Stacks:
    """The stacks of the solid elements of a results database, for one load case.

    elements limits the mesh to those element numbers: a slab of bricks on a
    block of soil bricks is integrated alone by naming the slab's. A stack
    must still run through what is named, from face to face.
    """
    from .cdb import _numbered

    number = _numbered(case, "load_case")
    wanted = None if elements is None else set(elements)
    nodes = {r["nr"]: tuple(r["xyz"]) for r in database.records("CNODE", 0)}
    bricks = {
        r["nr"]: tuple(r["node"]) for r in database.records("CBRIC", 0)
        if wanted is None or r["nr"] in wanted
    }
    keys = ("sigx", "sigy", "sigz", "tvxy", "tvxz", "tvyz")
    gauss = {
        r["nr"]: [[point[k] for k in keys] for point in r["sg"]]
        for r in database.records("CBRIC_STR", number)
        if r["nr"] in bricks
    }
    if not gauss:
        raise LookupError(f"load case {number} stores no stresses of solid elements")
    return integrate(nodes, bricks, gauss, case=number)


def shell_forces(database: "Database", case: Any, stacks: Stacks) -> Any:
    """The QUAD forces of a shell model at the centre of each stack, (n, 8)
    in the order of :data:`FORCES`: the shell model's answer to the same
    question, row for row.

    database is the shell model's. A quad is matched to a stack by its
    centre in plan, so the shell mesh must have a quad on each cell to be
    compared; a stack with none gets NaN. A quad whose local axes are not
    the global ones raises, because its forces would then be in other axes
    than the stack's. ``CQUAD.t`` holds them. A quad whose corner 1 to 2
    runs along +Y and 1 to 4 along +X has the global axes; the other way
    round, SOFiSTiK gives it local y = -Y and z = -Z.
    """
    from .cdb import _numbered

    number = _numbered(case, "load_case")
    nodes = {r["nr"]: r["xyz"] for r in database.records("CNODE", 0)}
    at: dict[tuple[int, int], int] = {}
    for quad in database.records("CQUAD", 0):
        corners = np.array([nodes[n][:2] for n in quad["node"] if n], dtype=float)
        middle = corners.mean(axis=0)
        key = (int(round(middle[0] / _SAME)), int(round(middle[1] / _SAME)))
        if not np.allclose(np.asarray(quad["t"], dtype=float), np.eye(3), atol=1e-6):
            raise ValueError(
                f"quad {quad['nr']} has local axes other than the global ones; "
                "its forces cannot be compared with a stack's"
            )
        if key in at:
            raise ValueError(f"quads {at[key]} and {quad['nr']} have one centre in plan")
        at[key] = quad["nr"]
    names = ("nx", "ny", "nxy", "mxx", "myy", "mxy", "vx", "vy")
    forces = {r["nr"]: [r[k] for k in names] for r in database.records("CQUAD_FOR", number)}
    if not forces:
        raise LookupError(f"load case {number} stores no forces of quad elements")
    out = np.full((len(stacks), len(FORCES)), np.nan)
    for row, centre in enumerate(stacks.centres):
        found = at.get((int(round(centre[0] / _SAME)), int(round(centre[1] / _SAME))))
        if found is not None and found in forces:
            out[row] = forces[found]
    return out


def envelope(stacks: Iterable[Stacks]) -> tuple[Any, Any]:
    """The largest and the smallest of every force of every stack over several
    load cases, each (n, 8). The stacks must be those of one mesh."""
    given = list(stacks)
    if not given:
        raise ValueError("an envelope needs at least one load case")
    if any(s.elements != given[0].elements for s in given[1:]):
        raise ValueError("an envelope needs the stacks of one mesh in every load case")
    values = np.stack([s.forces for s in given])
    return values.max(axis=0), values.min(axis=0)


def plot(
    stacks: Stacks,
    force: str = "mxx",
    *,
    values: Any = None,
    ax: Any = None,
    cmap: str = "RdBu_r",
    title: str | None = None,
) -> Any:
    """Draw one force of every stack over the plan, each cell its colour.

    The scale is centred on zero. values draws something else on the same
    cells -- one column of an :func:`envelope` -- under the name force.
    Returns the matplotlib ``Axes``.
    """
    try:
        import matplotlib.pyplot as plt
        from matplotlib.collections import PolyCollection
        from matplotlib.colors import TwoSlopeNorm
    except ImportError:
        raise ImportError(
            "plotting stacks needs matplotlib; install it with: pip install bearskin[results]"
        ) from None
    drawn = stacks.force(force) if values is None else np.asarray(values, dtype=float)
    if len(drawn) != len(stacks) or not len(stacks):
        raise ValueError(f"{len(stacks)} stacks and {len(drawn)} values: nothing to draw")
    if ax is None:
        _, ax = plt.subplots(figsize=(8, 6))
    bound = max(float(np.abs(drawn).max()), 1e-12)
    cells = PolyCollection(
        list(stacks.outlines), array=drawn, cmap=cmap, norm=TwoSlopeNorm(0.0, -bound, bound),
        edgecolors="0.6", linewidths=0.3,
    )
    ax.add_collection(cells)
    ax.figure.colorbar(cells, ax=ax, label=f"{force} [{UNITS.get(force, '')}]", shrink=0.8)
    ax.set_aspect("equal")
    ax.autoscale_view()
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    if title is None:
        case = f"load case {stacks.case}, " if stacks.case is not None else ""
        title = f"{case}{force} of {len(stacks)} stacks"
    ax.set_title(title)
    return ax
