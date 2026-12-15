"""A steel fibre concrete slab on grade under an interior wheel load.

No SOFiSTiK deck matches this one. It is the workflow of a non-linear study
of fibre slabs on grade in miniature: a quarter of a square slab on a
Winkler bedding that carries no tension, a circular load at the centre,
the load raised in steps until the slab cracks, and the results of every
step read back from the database.

* :func:`~bearskin.model.graded_axis` and :func:`~bearskin.model.quad_grid`
  for the mesh: uniform under the load and out to the expected yield lines,
  coarser beyond. A crack-band law needs one element size where the cracks
  are;
* :meth:`~bearskin.model.Model.concrete` with the post-cracking strengths of
  the DAfStb guideline, and no reinforcement;
* :meth:`~bearskin.model.Model.bedding` with ``tension_limit=0``;
* :meth:`~bearskin.model.Model.load_steps`, each step a non-linear analysis
  starting from the one before, and
  :meth:`~bearskin.model.Model.material_curves` in every one;
* :func:`results`, which reads the steps back: factor, central deflection,
  bedding force, and how many quads cracked.

**The first check is Westergaard's.** In the linear case the centre of an
interior load deflects w0 = 0.125 P / (k L^2), with L = (D / k)^0.25 the
radius of relative stiffness and D = E t^3 / (12 (1 - nu^2)). That is for a
circular load of radius a = 0.2 L on an infinite slab;
``tests/test_fibre_slab_on_grade.py`` compares it with the quarter model.

The study that uses this keeps its own post-processing -- hinge rotations,
mechanisms -- and none of it belongs in bearskin.

Run it::

    python examples/fibre_slab_on_grade.py out.dat
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from bearskin.cli import main
from bearskin.model import Model, Point, graded_axis, quad_grid

if TYPE_CHECKING:
    import pandas

HEADER = """A steel fibre concrete slab on grade under an interior wheel load.
A quarter model: symmetric about x = 0 and y = 0."""

#: The slab: C 30/37 with fibres, 0.20 m thick, on a bedding of 50 MN/m3.
THICKNESS = 0.20
MODULUS = 33_000_000.0  # kN/m2, E_cm of C 30/37
POISSON = 0.2
BEDDING = 50_000.0  # kN/m3

#: The post-cracking design strengths of the fibres, N/mm2: those of
#: bemess.dat/english/steelfiberdesign.dat, performance class L2.4/L2.4.
POST_CRACKING_L1 = 0.653
POST_CRACKING_L2 = 0.408

#: The radius of relative stiffness, m: 0.82 m for these values.
STIFFNESS = MODULUS * THICKNESS**3 / (12 * (1 - POISSON**2))
RADIUS = (STIFFNESS / BEDDING) ** 0.25

#: The quarter slab, m: half of a slab about 10 L square.
HALF_SIDE = 4.0
#: The fine zone, from the centre out to about two radii, and its element.
FINE = 1.5
ELEMENT = 0.05
COARSE = 0.40

#: The load: P on a circle of radius 0.2 L, 0.165 m, the case Westergaard's
#: 0.125 is for. A quarter of it is in the model.
LOAD = 100.0  # kN
CONTACT = 0.2 * RADIUS

#: The load steps, as factors on LOAD. The first quads crack between 1.0
#: and 1.5.
FACTORS = [0.25, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
FIRST_STEP = 101


def westergaard() -> float:
    """The linear central deflection of an infinite slab, m."""
    return 0.125 * LOAD / (BEDDING * RADIUS**2)


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials --------------------------------------------------------
    model.code("DIN", "en199X-200X")
    slab = model.concrete(
        grade="C30/37",
        post_cracking_strength_l1=POST_CRACKING_L1,
        post_cracking_strength_l2=POST_CRACKING_L2,
    )
    # The quads of this material are bedded. CRAC 0: no tension.
    model.bedding(slab, normal=BEDDING, tension_limit=0)

    # -- the mesh ---------------------------------------------------------
    # Z down. quad_grid gives each quad the global axes, and a bedding that
    # carries no tension must lie on the local +z face, along gravity: with
    # Z up ASE stops with error 449, "bedded quad points up".
    model.element_system("spatial", group_divisor=100_000, gravity="+z")
    axis = graded_axis(HALF_SIDE, size=ELEMENT, fine=(0.0, FINE), coarse=COARSE)
    grid = quad_grid(axis, axis)
    nodes = {}
    for (i, j), point in grid.points.items():
        # The two planes of symmetry: no displacement across them, and no
        # rotation about the axis that lies in them.
        fix: list[str] = []
        if i == 0:
            fix += ["ux", "ry", "rz"]
        if j == 0:
            fix += ["uy", "rx", "rz"]
        nodes[i, j] = model.node(point, fix=sorted(set(fix)) or None)
    model.element_group(0)
    for cell in grid.cells():
        model.quad([nodes[at] for at in cell], material=slab,
                    thickness=THICKNESS * 1000)

    # -- the loading ------------------------------------------------------
    wheel = model.load_case(title="Wheel", no=1)
    # The quarter of the circle on the positive side of both axes.
    wheel.circular_load(Point(0, 0), CONTACT, "gravity", LOAD / (math.pi * CONTACT**2),
                        angles=(0, 90))

    # -- the analyses -----------------------------------------------------
    model.analyse([wheel])  # linear, the check against Westergaard

    def settings() -> None:
        model.material_curves("serviceability")
        model.ase.control(layers=10)

    model.load_steps(
        FIRST_STEP, of=[wheel], factors=FACTORS, iterations=150, each=settings,
    )
    return model


def results(db: Any, unconverged: Any = ()) -> "pandas.DataFrame":
    """One row per load step, read from the database of a run.

    ``factor`` is the load factor, ``w`` the central deflection (mm, down
    positive), ``bedding`` the total force the bedding pushes the quarter up with (kN),
    ``cracked`` the number of quads with a crack on their lower face, and
    ``converged`` whether ASE found equilibrium, from the run's warnings
    (:attr:`~bearskin.run.Result.unconverged`).
    """
    import pandas

    rows = []
    for index, factor in enumerate(FACTORS):
        case = FIRST_STEP + index
        displacements = db.displacements(case)
        states = db.quad_states(case)
        rows.append({
            "case": case,
            "factor": factor,
            "w": displacements["uz"].max() * 1000,
            "bedding": -db.bedding_pressures(case)["pre"].sum(),
            "cracked": int((states["w1u"] > 0).sum()) if "w1u" in states else 0,
            "converged": case not in set(unconverged),
        })
    return pandas.DataFrame(rows)


if __name__ == "__main__":
    raise SystemExit(main(build))

