"""A cantilever slab of hexahedra, integrated through its depth into shell forces.

A slab given as solids prints stresses and no forces, and BEMESS cannot design
a stack of bricks the way it designs a shell. :mod:`bearskin.stacks`
integrates the bricks of every plan cell through the depth into the forces of
a shell at that cell. This model is there to check it: a cantilever has
section forces a hand calculation gives exactly.

The slab is 4 m long, 1 m wide and 0.5 m thick, fixed along its whole end
face at x = 0 and loaded on the free end by P = 100 kN, pushed down. Z points
down. Away from the two ends, every plan cell carries

    mxx = -P (L - x) / B        (hogging: tension on top, the -z face)
    vx  = +P / B

and nothing else.

**It is built twice, side by side, and the two halves are the point.** The
first slab's bricks are right-handed as the deck gives them: corner 1 to 2
along +x, 1 to 4 along +y, 1 to 5 down, along +z. The second slab's go 1 to
2 along +y and 1 to 4 along +x, which makes them left-handed. SOFiSTiK
stores the eight Gauss-point stresses of a brick (``CBRIC_STR.SG``) in an
order the manual does not give. It refers to the corners as the database
stores them, and the database stores both slabs turned the same way, so
:data:`bearskin.stacks.GAUSS_POINTS` serves both. ``tests/test_stacks.py``
runs this model, finds the order from the stresses of each half, and checks
the integration against the statics.

Run it::

    pip install -e ".[results]"
    python examples/brick_cantilever.py out.dat

It writes ``out.dat``, runs SOFiSTiK beside it, prints the shell forces of
both halves along the span, and draws ``out_mxx.png``. Without a path it
prints the deck, as every other example does.
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import Model, Point, brick_grid
from bearskin.run import Result

HEADER = """A cantilever slab of hexahedra, twice: right- and left-handed bricks.
For bearskin.stacks: shell forces from a stack of solids."""

#: The slab, in metres. Z points down: the top face is at z = 0.
LENGTH = 4.0
WIDTH = 1.0
THICKNESS = 0.5

#: Elements along x, along y and through the depth.
DIVISIONS = (8, 2, 4)

#: The end load of each slab, in kN, acting down (+z).
LOAD = 100.0

#: Where the two slabs lie across y. The gap keeps them apart.
RIGHT_HANDED_Y = 0.0
LEFT_HANDED_Y = 2.0

#: Element groups of the two slabs.
RIGHT_HANDED = 1
LEFT_HANDED = 2

#: The one load case.
CASE = 1


def _slab(y0: float, *, right_handed: bool) -> tuple[list[Point], tuple[int, int, int]]:
    """The eight corners of one slab, and its divisions in their order."""
    m, n, k = DIVISIONS
    if right_handed:
        plan = [(0, y0), (LENGTH, y0), (LENGTH, y0 + WIDTH), (0, y0 + WIDTH)]
        divisions = (m, n, k)
    else:
        plan = [(0, y0), (0, y0 + WIDTH), (LENGTH, y0 + WIDTH), (LENGTH, y0)]
        divisions = (n, m, k)
    top = [Point(x, y, 0) for x, y in plan]
    below = [Point(x, y, THICKNESS) for x, y in plan]
    return top + below, divisions


def build() -> Model:
    model = Model(header=HEADER)

    model.code("EN", "199X-200X")
    concrete = model.concrete(grade="C30/37", no=1)

    model.element_system("spatial", group_divisor=10000, gravity="+z")

    loading = model.load_case(model.action("Q"), "End load", no=CASE)
    for y0, right_handed, group in (
        (RIGHT_HANDED_Y, True, RIGHT_HANDED),
        (LEFT_HANDED_Y, False, LEFT_HANDED),
    ):
        corners, divisions = _slab(y0, right_handed=right_handed)
        grid = brick_grid(corners, divisions)
        nodes = {
            at: model.node(point, fix="fixed" if grid.coordinates[at][0] == 0 else None)
            for at, point in grid.points.items()
        }
        model.element_group(group)
        for cell in grid.cells():
            model.brick([nodes[at] for at in cell], material=concrete)
        end = [node for at, node in nodes.items() if grid.coordinates[at][0] == LENGTH]
        loading.node_load(end, "gravity", LOAD / len(end))

    model.analyse([loading])
    return model


def report(result: Result) -> None:
    """Print the shell forces of both slabs along the span, and draw mxx."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from bearskin.stacks import plot, read

    with result.database() as db:
        stacks = read(db, CASE)
    for name, y0 in (("right-handed", RIGHT_HANDED_Y), ("left-handed", LEFT_HANDED_Y)):
        half = stacks.within(y=(y0, y0 + WIDTH))
        print(f"{name} bricks: x, mxx and vx against the statics")
        for (x, _), forces in zip(half.centres, half.forces):
            hand = -LOAD * (LENGTH - x) / WIDTH
            print(f"  {x:5.2f}  {forces[3]:8.2f} {hand:8.2f}  {forces[6]:7.2f} {LOAD / WIDTH:7.2f}")
    ax = plot(stacks, "mxx")
    ax.figure.savefig(result.dat.with_name(f"{result.dat.stem}_mxx.png"), dpi=130)
    plt.close(ax.figure)


if __name__ == "__main__":
    raise SystemExit(main(build, after=report))
