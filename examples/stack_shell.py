"""Two cantilever slabs, as solids and as shells, to compare their shell forces.

:mod:`bearskin.stacks` integrates a stack of solid elements into the forces
of a shell, and claims the sign convention of a SOFiSTiK QUAD whose local
axes are the global ones. The cantilever of ``brick_cantilever.py`` checks
``mxx`` and ``vx`` against statics; this model checks all eight forces,
against a shell model of the same slabs.

Two slabs, each 4 m long, 1 m wide and 0.5 m thick, clamped at one end:
one along x and one along y, so that every force has a slab that carries
it. Z points down. Three load cases on each free end:

1. **Bending**: P = 100 kN down. ``mxx``/``vx`` on the first slab,
   ``myy``/``vy`` on the second.
2. **Twisting**: a couple T = 20 kNm about the slab's axis, as two
   opposite vertical loads on the two long edges. ``mxy``.
3. **In plane**: N = 200 kN pulling along the slab and V = 50 kN across
   it, in its plane. ``nxx``/``nyy`` and ``nxy``.

:func:`build` is the solid model and :func:`build_shell` the shell model,
the shells on the mid-surface, on the same plan grid, so that each quad
lies at the centre of one stack. ``tests/test_stack_shell.py`` runs both.

Run it::

    pip install -e ".[results]"
    python examples/stack_shell.py out.dat

It writes and runs ``out.dat`` and ``out_shell.dat``, and prints the
comparison for each case. Without a path it prints the solid deck.
"""

from __future__ import annotations

from typing import Callable

from bearskin.cli import main
from bearskin.model import LoadCase, Model, NodeRef, Point, brick_grid
from bearskin.run import Result, run

HEADER = "Two cantilever slabs, to compare the forces of solids and of shells."

#: Each slab, in metres. Z points down: the top face is at z = 0.
LENGTH = 4.0
WIDTH = 1.0
THICKNESS = 0.5

#: Elements along the slab, across it and through the depth.
DIVISIONS = (8, 4, 4)

#: Where each slab starts. The one along y lies clear of the one along x.
ALONG_X = (0.0, 0.0)
ALONG_Y = (2.0, 2.0)

#: The loads on each free end.
BEND = 100.0       # kN, down
TWIST = 20.0       # kNm, about the slab's axis
PULL = 200.0       # kN, along the slab
SHEAR = 50.0       # kN, across the slab, in its plane

BENDING, TWISTING, IN_PLANE = 1, 2, 3
CASES = (BENDING, TWISTING, IN_PLANE)

#: (along, across): the unit vectors of each slab in plan.
_AXES = {"x": ((1.0, 0.0), (0.0, 1.0)), "y": ((0.0, 1.0), (1.0, 0.0))}


def _plan(slab: str, s: float, t: float) -> tuple[float, float]:
    """A point at s along the slab and t across it, in global x and y."""
    (ax, ay), (bx, by) = _AXES[slab]
    x0, y0 = ALONG_X if slab == "x" else ALONG_Y
    return x0 + s * ax + t * bx, y0 + s * ay + t * by


def _cases(model: Model) -> dict[int, LoadCase]:
    action = model.action("Q")
    return {
        BENDING: model.load_case(action, "Bending", no=BENDING),
        TWISTING: model.load_case(action, "Twisting", no=TWISTING),
        IN_PLANE: model.load_case(action, "In plane", no=IN_PLANE),
    }


def _load(
    cases: dict[int, LoadCase], slab: str, end: list[NodeRef], edge: Callable[[NodeRef], float]
) -> None:
    """Load the free end: end are its nodes, edge(node) is -1 or +1 on the
    two long edges and 0 between them."""
    count = len(end)
    cases[BENDING].node_load(end, "gravity", BEND / count)
    edges = [n for n in end if edge(n)]
    for node in edges:
        # Down on the edge at +t, up on the edge at -t: a couple about the
        # slab's axis, T = F x WIDTH with F on each edge.
        cases[TWISTING].node_load(node, "gravity", edge(node) * TWIST / WIDTH / (len(edges) / 2))
    along, across = ("global_x", "global_y") if slab == "x" else ("global_y", "global_x")
    cases[IN_PLANE].node_load(end, along, PULL / count)
    cases[IN_PLANE].node_load(end, across, SHEAR / count)


def build() -> Model:
    """The solid model: each slab a block of hexahedra."""
    model = Model(header=HEADER + "\nSolid elements.")
    model.code("EN", "199X-200X")
    concrete = model.concrete(grade="C30/37", no=1)
    model.element_system("spatial", group_divisor=10000, gravity="+z")
    cases = _cases(model)
    m, n, k = DIVISIONS
    for group, slab in enumerate(("x", "y"), start=1):
        # Corner 1 to 2 along the slab, 1 to 4 across it, 1 to 5 down.
        plan = [_plan(slab, s, t) for s, t in ((0, 0), (LENGTH, 0), (LENGTH, WIDTH), (0, WIDTH))]
        corners = [Point(x, y, 0) for x, y in plan] + [Point(x, y, THICKNESS) for x, y in plan]
        grid = brick_grid(corners, (m, n, k))
        nodes = {
            at: model.node(point, fix="fixed" if at[0] == 0 else None)
            for at, point in grid.points.items()
        }
        model.element_group(group)
        for cell in grid.cells():
            model.brick([nodes[at] for at in cell], material=concrete)
        end = [node for at, node in nodes.items() if at[0] == m]
        across = {node: at[1] for at, node in nodes.items() if at[0] == m}
        _load(cases, slab, end, lambda node: (across[node] == n) - (across[node] == 0))
    model.analyse(list(cases.values()))
    return model


def build_shell() -> Model:
    """The shell model: each slab a mesh of quads on its mid-surface."""
    model = Model(header=HEADER + "\nShell elements.")
    model.code("EN", "199X-200X")
    concrete = model.concrete(grade="C30/37", no=1)
    model.element_system("spatial", group_divisor=10000, gravity="+z")
    cases = _cases(model)
    m, n, _ = DIVISIONS
    for group, slab in enumerate(("x", "y"), start=1):
        nodes = {}
        for i in range(m + 1):
            for j in range(n + 1):
                x, y = _plan(slab, LENGTH * i / m, WIDTH * j / n)
                nodes[i, j] = model.node(
                    x=round(x, 9), y=round(y, 9), z=THICKNESS / 2,
                    fix="fixed" if i == 0 else None,
                )
        model.element_group(group)
        for i in range(m):
            for j in range(n):
                # Corner 1 to 2 along +Y and 1 to 4 along +X: then SOFiSTiK
                # gives the quad the global axes. The other way round gives
                # local y = -Y and z = -Z. Along x, i runs along +X and j
                # along +Y; along y, the other way.
                if slab == "x":
                    ring = [nodes[i, j], nodes[i, j + 1], nodes[i + 1, j + 1], nodes[i + 1, j]]
                else:
                    ring = [nodes[i, j], nodes[i + 1, j], nodes[i + 1, j + 1], nodes[i, j + 1]]
                model.quad(ring, material=concrete, thickness=THICKNESS * 1000)
        end = [nodes[m, j] for j in range(n + 1)]
        across = {nodes[m, j]: j for j in range(n + 1)}
        _load(cases, slab, end, lambda node: (across[node] == n) - (across[node] == 0))
    model.analyse(list(cases.values()))
    return model


def report(solid: Result, shell: Result) -> None:
    """Print, for each case and force, the largest value of each model in
    the cells away from the two ends, and the largest difference."""
    import numpy as np

    from bearskin.stacks import FORCES, read, shell_forces

    for case in CASES:
        with solid.database() as db:
            stacks = read(db, case)
        with shell.database() as db:
            shells = shell_forces(db, case, stacks)
        inner = interior(stacks.centres)
        solid_f, shell_f = stacks.forces[inner], shells[inner]
        print(f"load case {case}: largest |solid|, largest |shell|, largest |difference|")
        for k, name in enumerate(FORCES):
            print(f"  {name:4} {np.abs(solid_f[:, k]).max():9.2f} {np.abs(shell_f[:, k]).max():9.2f}"
                  f" {np.abs(solid_f[:, k] - shell_f[:, k]).max():9.2f}")


def interior(centres: object) -> object:
    """The cells more than one cell away from the clamp and the loaded end."""
    import numpy as np

    step = LENGTH / DIVISIONS[0]
    xy = np.asarray(centres)
    s = np.where(xy[:, 1] < ALONG_Y[1], xy[:, 0] - ALONG_X[0], xy[:, 1] - ALONG_Y[1])
    return (s > step) & (s < LENGTH - step)


def _compare(solid: Result) -> None:
    shell_dat = solid.dat.with_name(f"{solid.dat.stem}_shell.dat")
    build_shell().deck().write(shell_dat)
    shell = run(shell_dat, echo=False)
    print(shell.summary())
    if shell.ok:
        report(solid, shell)


if __name__ == "__main__":
    raise SystemExit(main(build, after=_compare))
