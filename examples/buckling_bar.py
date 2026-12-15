"""Rebuild buckling_bar.dat with bearskin.

The limit load reference model. It ships with SOFiSTiK 2027 as
``verification.dat/benchmarks.dat/be13/buckling_bar.dat``: a cantilever of
ten metres, fixed at its foot and compressed at its tip, whose Euler load
is found twice -- once as a linear buckling eigenvalue, once by raising the
load step by step in a third-order analysis until it no longer converges.

It is the reason ``Model.limit_load_iteration()`` exists. The two answers
should agree, and the benchmark says they do: 38.553 kN from the
eigenvalue, 38.546 kN from the iteration, against ``pi**2 EI / (2 l)**2``.

Three things the original does that this rebuild leaves out, each
deliberate:

* ``beam mesh 1 100 div 20``, SOFiMSHA's generator, which creates the
  nineteen inner nodes and numbers them itself. This deck writes the
  twenty-one nodes and twenty beams one by one, as ``brick_grid`` does for
  solids, so no load names a node number the script did not produce;
* the ``ECHO`` and ``PAGE`` records, which change the printout and not the
  analysis;
* the ``PLOT``, ``RESULTS`` and ``WING`` blocks. They read results and
  compute none, and layer 3 covers none of them.

It needs no ``model.add()`` escape into layer 2.

See ``tests/test_buckling_bar.py``.

Run it::

    python examples/buckling_bar.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import Model
from bearskin.values import Q

HEADER = """Euler load of a cantilever, by buckling eigenvalue and by limit load.
Rebuilt from verification.dat/benchmarks.dat/be13/buckling_bar.dat."""

#: The bar runs from its fixed foot at the origin to its tip at y = -LENGTH.
LENGTH = 10.0

#: Beam elements along it.
ELEMENTS = 20

#: The axial load at the tip, in kN, and the transverse one that starts the
#: third-order iteration off the straight line.
AXIAL = 1
IMPERFECTION = 0.000001


def build() -> Model:
    model = Model(header=HEADER)

    # -- material and section ---------------------------------------------
    model.code("DIN", "18800")
    material = model.material(modulus=Q(300, "MPa"), no=1)
    section = model.section(
        height=500, width=500, material=material, shear_deformation=False, no=1
    )

    # -- the bar, as elements ---------------------------------------------
    # A plane frame, as the original: SYST FRAM. The bar stands on its foot
    # at the origin and runs up to y = -LENGTH, so gravity is +y. The
    # original states none; nothing here has weight, and the direction only
    # decides which way PG pushes.
    model.block("SOFIMSHA", "Beam Structure")
    model.element_system("plane_frame", gravity="+y")
    nodes = [
        model.node(x=0, y=0 - LENGTH * at / ELEMENTS,
                   fix="fixed" if at == 0 else None)
        for at in range(ELEMENTS + 1)
    ]
    for start, end in zip(nodes, nodes[1:]):
        model.beam_element(start, end, section=section)
    tip = nodes[-1]

    # -- the loading ------------------------------------------------------
    # The axial load acts with gravity, down the bar onto its foot: the
    # original's PYY. Neither case belongs to an action, as in the original.
    axial = model.load_case(title="PY", no=901)
    axial.node_load(tip, "gravity", AXIAL)
    imperfection = model.load_case(title="PX", no=902)
    imperfection.node_load(tip, "global_x", IMPERFECTION)

    # -- the buckling eigenvalue ------------------------------------------
    base = model.analyse_case(100, of=[axial])
    with model.analysis("Buckling Eigenvalues"):
        model.buckling_analysis(primary_case=base, modes=1, first_case=701)

    # -- the limit load ---------------------------------------------------
    # Load factors 1, 2, 3, ... with the step halved at every divergence,
    # until two factors agree to 0.01 %. The original writes PRO 0.5, and
    # its printout shows a constant step of 1 all the same; the manual does
    # not say what a progression below 1 does. Kept for its numbers.
    with model.analysis("Limit Load Iteration"):
        model.limit_load_iteration(steps=49, accuracy=0.0001, progression=0.5)
        model.analysis_system("third_order")
        model.analyse_case(101, of=[axial, imperfection])

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
