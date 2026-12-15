"""A cube of Mohr-Coulomb soil, crushed by a limit load iteration.

No SOFiSTiK deck matches this one. Every shipped example that uses ``NMAT
MOHR`` in ASE is a tunnel or a dam of several hundred elements, built with
generators layer 3 does not write. So this is the smallest model whose
answer is known in closed form: one hexahedron of soil, on a smooth base,
under a uniform pressure on its top face and nothing on its sides. Its
stress state is uniaxial and the same at every Gauss point, and a
Mohr-Coulomb material in uniaxial compression yields at

    q_u = 2 c cos(phi) / (1 - sin(phi))

which is 34.641 kN/m2 for the cohesion and friction angle below. The
pressure is 1 kN/m2, so the limit load iteration should stop at a load
factor of 34.641, and ``tests/test_mohr_cube.py`` checks that it does.

Run it::

    python examples/mohr_cube.py out.dat
"""

from __future__ import annotations

import math

from bearskin.cli import main
from bearskin.model import Model, Mohr, Point, brick_grid
from bearskin.values import Q

HEADER = """A Mohr-Coulomb cube in unconfined compression, to its limit load."""

#: Edge of the cube, in metres.
EDGE = 1.0

#: The soil. Young's modulus in N/mm2, the cohesion in kN/m2.
MODULUS = 30
POISSON = 0.3
FRICTION_ANGLE = 30.0
COHESION = 10.0

#: The pressure on the top face, in kN/m2.
PRESSURE = 1.0


def unconfined_strength() -> float:
    """The uniaxial compressive strength of the soil, in kN/m2."""
    phi = math.radians(FRICTION_ANGLE)
    return 2 * COHESION * math.cos(phi) / (1 - math.sin(phi))


def build() -> Model:
    model = Model(header=HEADER)

    # -- the soil ---------------------------------------------------------
    # Weightless, so the pressure is the only load the iteration scales.
    soil = model.material("Soil", modulus=MODULUS, poisson=POISSON,
                          unit_weight=0, no=1)
    model.material_law(soil, Mohr(friction_angle=FRICTION_ANGLE,
                                  cohesion=Q(COHESION, "kPa")))

    # -- the cube ---------------------------------------------------------
    # Z points down: the base is at z = 0 and the top at z = -EDGE.
    model.block("SOFIMSHA", "Soil Cube")
    model.element_system("spatial", group_divisor=1000, gravity="+z")
    base = [Point(0, 0), Point(EDGE, 0), Point(EDGE, EDGE), Point(0, EDGE)]
    top = [Point(p.x, p.y, -EDGE) for p in base]
    grid = brick_grid(base + top, (1, 1, 1))

    # A smooth base: every base node is held vertically and free to slide,
    # and two of them hold just enough to stop the cube moving as a body.
    # The sides are free, so nothing confines the soil.
    def support(point: Point) -> list[str] | None:
        if point.z != 0:
            return None
        if point.x == 0 and point.y == 0:
            return ["ux", "uy", "uz"]
        if point.y == 0:
            return ["uy", "uz"]
        return ["uz"]

    nodes = {at: model.node(point, fix=support(point))
             for at, point in grid.points.items()}
    model.element_group(1, title="Soil")
    for cell in grid.cells():
        model.brick([nodes[at] for at in cell], material=soil)

    # -- the pressure -----------------------------------------------------
    # A quarter of the force on each corner of the top face. On one linear
    # hexahedron that is the uniform pressure exactly.
    corners = [node for at, node in nodes.items()
               if grid.coordinates[at][2] == -EDGE]
    pressure = model.load_case(title="Pressure", no=1)
    pressure.node_load(corners, "gravity", PRESSURE * EDGE**2 / len(corners))

    # -- the limit load ---------------------------------------------------
    # Steps of 5 from 5, halved at every divergence, until two factors agree
    # to 0.1 %.
    with model.analysis("Limit Load Iteration"):
        model.limit_load_iteration(
            40, start_factor=5, first_step=5, progression=1, accuracy=0.001
        )
        model.analysis_system("nonlinear", nonlinear_material=True)
        model.analyse_case(101, of=[pressure])

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
