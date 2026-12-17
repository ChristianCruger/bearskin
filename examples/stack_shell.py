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
from bearskin.model import (
    LoadCase,
    Model,
    NodeGrid,
    Point,
    brick_box,
    graded_axis,
    quad_grid,
)
from bearskin.run import Result, run
from bearskin.settings import Support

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

#: The corner of each slab nearest the origin.
ORIGINS = {"x": ALONG_X, "y": ALONG_Y}


def _cases(model: Model) -> dict[int, LoadCase]:
    action = model.action("Q")
    return {
        BENDING: model.load_case(action, "Bending", no=BENDING),
        TWISTING: model.load_case(action, "Twisting", no=TWISTING),
        IN_PLANE: model.load_case(action, "In plane", no=IN_PLANE),
    }


def _clamped(slab: str) -> Callable[[float, float, float], Support | None]:
    """The support of the slab's nodes: fixed where the slab starts."""
    x0, y0 = ORIGINS[slab]
    if slab == "x":
        return lambda x, y, z: "fixed" if x == x0 else None
    return lambda x, y, z: "fixed" if y == y0 else None


def _load(cases: dict[int, LoadCase], slab: str, nodes: NodeGrid) -> None:
    """Load the free end of one slab, on the nodes of its grid."""
    x0, y0 = ORIGINS[slab]
    if slab == "x":
        end = nodes.select(x=x0 + LENGTH)
        edges = [nodes.select(x=x0 + LENGTH, y=y) for y in (y0, y0 + WIDTH)]
        along, across = "global_x", "global_y"
    else:
        end = nodes.select(y=y0 + LENGTH)
        edges = [nodes.select(y=y0 + LENGTH, x=x) for x in (x0, x0 + WIDTH)]
        along, across = "global_y", "global_x"
    cases[BENDING].node_load(end, "gravity", BEND / len(end))
    # Up on the first long edge, down on the second: a couple about the
    # slab's axis, T = F x WIDTH with F on each edge.
    for edge, sign in zip(edges, (-1, 1)):
        for node in edge:
            cases[TWISTING].node_load(node, "gravity", sign * TWIST / WIDTH / len(edge))
    cases[IN_PLANE].node_load(end, along, PULL / len(end))
    cases[IN_PLANE].node_load(end, across, SHEAR / len(end))


def build() -> Model:
    """The solid model: each slab a block of hexahedra."""
    model = Model(header=HEADER + "\nSolid elements.")
    model.code("EN", "199X-200X")
    concrete = model.concrete(grade="C30/37", no=1)
    model.system("spatial", group_divisor=10000, gravity="+z")
    cases = _cases(model)
    m, n, k = DIVISIONS
    for group, slab in enumerate(("x", "y"), start=1):
        x0, y0 = ORIGINS[slab]
        # The grid runs along the slab first, then across it, then down.
        if slab == "x":
            grid = brick_box(Point(x0, y0, 0), Point(x0 + LENGTH, y0 + WIDTH, THICKNESS),
                             (m, n, k))
        else:
            grid = brick_box(Point(x0, y0, 0), Point(x0 + WIDTH, y0 + LENGTH, THICKNESS),
                             (n, m, k), order="yxz")
        nodes = model.nodes(grid, fix=_clamped(slab))
        model.element_group(group)
        model.bricks(nodes, material=concrete)
        _load(cases, slab, nodes)
    model.analyse(list(cases.values()))
    return model


def build_shell() -> Model:
    """The shell model: each slab a mesh of quads on its mid-surface."""
    model = Model(header=HEADER + "\nShell elements.")
    model.code("EN", "199X-200X")
    concrete = model.concrete(grade="C30/37", no=1)
    model.system("spatial", group_divisor=10000, gravity="+z")
    cases = _cases(model)
    m, n, _ = DIVISIONS
    for group, slab in enumerate(("x", "y"), start=1):
        x0, y0 = ORIGINS[slab]
        size_x, size_y = (LENGTH, WIDTH) if slab == "x" else (WIDTH, LENGTH)
        count_x, count_y = (m, n) if slab == "x" else (n, m)
        # normal="+z" gives every quad the global axes, whichever way its
        # slab runs, so the forces of both slabs have the same names.
        grid = quad_grid(
            graded_axis(size_x, size=size_x / count_x, start=x0),
            graded_axis(size_y, size=size_y / count_y, start=y0),
            z=THICKNESS / 2, normal="+z",
        )
        nodes = model.nodes(grid, fix=_clamped(slab))
        model.element_group(group)
        model.quads(nodes, material=concrete, thickness=THICKNESS * 1000)
        _load(cases, slab, nodes)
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
