"""Rebuild bric_design_compression.dat with bearskin.

The first model here built of solid elements. It ships with SOFiSTiK 2027 as
``bemess.dat/english/special/bric_design_compression.dat``: a concrete block
1 m by 1 m in plan and 0.25 m deep, held on its whole base, with twelve nodal
loads of 330 kN pushing on a small patch of one side. BEMESS designs the
block's reinforcement and finds that the concrete alone cannot carry the
pressure under the patch, so it asks for compression reinforcement.

The original ends with the hand check, which this file keeps as constants
below: the patch carries 330 kN on 0.1 m x 0.05 m per node, which is
66 N/mm2; C 40 carries 34.0 / 1.5 = 22.6 N/mm2 of it, and the remaining
43.4 N/mm2 at 400 / 1.15 N/mm2 of steel stress needs 1247 cm2/m2. BEMESS
gives 1438, which the original's author puts down to the shear the block also
carries.

It exercises the solid-element part of layer 3: :func:`~bearskin.model.
brick_grid` and :meth:`~bearskin.model.Model.brick` for the mesh,
:meth:`~bearskin.model.LoadCase.node_load` for the loads, and
:meth:`~bearskin.model.Model.volume_reinforcement` for BEMESS's ``DI3D``.

**The mesh is the original's, given element by element.** The reference deck
writes one ``BRIC - N1 1 2 3 4 5 6 7 8 M 10 N 10 K 5`` and lets SOFiMSHA
generate the 500 elements and 726 nodes; it then supports and loads nodes by
the numbers SOFiMSHA happened to give them, ``(1001 1036 1)``, ``(1314 1394
1)`` and ``(1209 1220 1)``. Here every node is a handle, the base is
"every node at z = 0", and the patch is "the nodes on the face x = 1 inside
these bounds". The geometry is the same to the nanometre; the node and
element numbers are not.

Three things the original does that this rebuild leaves out, each deliberate:

* load case 1, the self weight. It is declared and never analysed;
* the ``WING`` and ``+sys`` lines at the end, which plot and clean up;
* the ``FIX KF`` of the supports. ``KF`` is a rigid coupling to a reference
  node, and with no reference node SOFiSTiK prints it as a plain ``F``. The
  rebuild writes the fixed support it amounts to, and
  ``tests/test_brick_compression.py`` shows the two carry the load the same.

It needs no ``model.add()`` escape into layer 2.

Run it::

    python examples/brick_compression.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import Model, Point, ShellLayer, brick_grid

HEADER = """Compression reinforcement in a concrete block of solid elements.
Rebuilt from bemess.dat/english/special/bric_design_compression.dat."""

#: The block, in metres: 1 m square in plan, 0.25 m deep. Z points down, so
#: the base is at z = 0 and the top at z = -0.25.
WIDTH = 1.0
DEPTH = 0.25

#: Elements along y, along x and through the depth. The original's M, N, K.
DIVISIONS = (10, 10, 5)

#: The load: twelve nodes on the face x = 1 m, each pushed in -x by 330 kN.
NODE_LOAD = -330.0
PATCH_Y = (0.4, 0.6)
PATCH_Z = (-0.20, -0.05)

#: The original's hand check, in cm2/m2: what the pressure under the patch
#: needs by hand, and what BEMESS asked for in the reference run.
HAND_CHECK = 1247
REFERENCE_DESIGN = 1438


def _on_patch(xyz: tuple[float, float, float]) -> bool:
    x, y, z = xyz
    return (
        x == WIDTH
        and PATCH_Y[0] <= y <= PATCH_Y[1]
        and PATCH_Z[0] <= z <= PATCH_Z[1]
    )


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials --------------------------------------------------------
    model.code("DIN", "en199X-200X")
    concrete = model.concrete(grade="C40/50", no=1)
    model.steel(grade="S500", no=11)

    # -- the block --------------------------------------------------------
    # Given as elements, so there is no SOFiMSHC block. Z points down, as the
    # original says with GDIR POSZ.
    model.block("SOFIMSHA", "Solid elements")
    model.element_system("spatial", group_divisor=10000, gravity="+z")

    # The corners in the order BRIC reads them: round the base, then round
    # the top, the fifth corner above the first.
    base = [Point(0, 0), Point(0, WIDTH), Point(WIDTH, WIDTH), Point(WIDTH, 0)]
    top = [Point(p.x, p.y, -DEPTH) for p in base]
    grid = brick_grid(base + top, DIVISIONS)

    # The whole base is held.
    nodes = {
        at: model.node(point, fix="fixed" if grid.coordinates[at][2] == 0 else None)
        for at, point in grid.points.items()
    }
    model.element_group(1)
    for cell in grid.cells():
        model.brick([nodes[at] for at in cell], material=concrete)

    # -- the loading ------------------------------------------------------
    restraint = model.action("Q")
    loading = model.load_case(restraint, "Restraint", no=2)
    patch = [node for at, node in nodes.items() if _on_patch(grid.coordinates[at])]
    loading.node_load(patch, "global_x", NODE_LOAD)

    # -- the analysis -----------------------------------------------------
    model.analyse([loading])

    # -- the design -------------------------------------------------------
    # The bars run along the three global axes, 26 mm in diameter, with a
    # minimum of 50, 40 and 25 cm2/m2 in the three directions.
    model.block("BEMESS", "Solid Design")
    model.volume_reinforcement(directions=(0, 0))
    model.reinforcement_zone(top=[
        ShellLayer(diameter=26, minimum_area=50),
        ShellLayer(minimum_area=40),
        ShellLayer(minimum_area=25),
    ])
    model.bemess.control(distribution=1)
    model.shell_design_load_cases(loading)

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
