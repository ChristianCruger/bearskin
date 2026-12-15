"""Rebuild ase_bed_uplift.dat with bearskin.

A floor slab that lifts off its bedding. It ships with SOFiSTiK 2027 as
``ase.dat/english/nonlinear_quad/ase_bed_uplift.dat``: a 0.30 m concrete
slab, 10 m by 6 m, on an elastic bedding that carries no tension and whose
shear is limited by friction. Two line loads of 70 kN/m along two edges push
those edges down, and the far corner lifts. Only a non-linear analysis finds
that, because a linear bedding would pull the corner back down.

It is the reference model for the methods a slab on the ground needs:
:meth:`~bearskin.model.Model.quad` for the mesh, given element by element
as SOFiMSHA takes it, :meth:`~bearskin.model.Model.bedding` for the
compression-only bedding with friction, and
:meth:`~bearskin.model.Model.analysis_system` for ``SYST PROB NONL``.

**The mesh is the original's, node for node and element for element.** The
original writes all 99 nodes and 80 quads by number, so the rebuild does the
same in two loops, with the same numbers.

The original's ``SYST`` turns the global axes about X -- ``T12 0 -1 0`` puts
the local y axis along global -Y -- and the rebuild writes the same
transformation through the escape hatch, because no workflow here has needed
a name for it.

Four things the original does that this rebuild leaves out, each deliberate:

* the ``UNIT 5`` records. The rebuild states the one unit that matters, the
  thickness, as ``0.30[m]`` itself, as the original's ``QUAD PROP`` does;
* steels 3, 4 and 7, which nothing uses;
* the ``QUAD PROP`` defaults record. Each quad carries its own ``MNO``,
  ``MRF`` and ``T`` instead, which is the same element;
* the ``-PROG WING`` block, switched off in the original, and the
  ``+sys del`` that cleans up after the run.

It needs no ``model.add()`` escape into layer 2.

Run it::

    python examples/bed_uplift.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import Model, Point
from bearskin.values import Kw, Q

HEADER = """A floor slab on a bedding that lifts off.
Rebuilt from ase.dat/english/nonlinear_quad/ase_bed_uplift.dat."""

#: The node grid: 11 lines of nodes along X, 1 m apart, and 9 along Y,
#: 0.75 m apart. Node (i, j) is number 100 i + j, both counted from 1.
X_LINES = 11
Y_LINES = 9
X_STEP = 1.0
Y_STEP = 0.75

#: The slab and its bedding: moduli in kN/m3, a bedding that carries no
#: tension (CRAC 0), and a friction coefficient for the shear in its plane.
THICKNESS = Q(0.30, "m")
BEDDING = 5000
BEDDING_SHEAR = 200
FRICTION = 0.80

#: The two line loads, kN/m, projected, along the edges y = 0.1 m and
#: x = 9.9 m.
LINE_LOAD = 70
EDGE_LOADS = [
    (Point(0.100, 0.100), Point(9.900, 0.100)),
    (Point(9.900, 0.100), Point(9.900, 5.900)),
]


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials --------------------------------------------------------
    model.code("NS", "en199X-200X")
    concrete = model.concrete(grade="C30/37", no=1)
    model.bedding(concrete, normal=BEDDING, tangential=BEDDING_SHEAR,
                  tension_limit=0, friction=FRICTION)
    steel = model.steel(grade="S500", no=2)

    # -- the slab ---------------------------------------------------------
    # Given as elements, so there is no SOFiMSHC block. Z points down.
    model.block("SOFIMSHA", "Slab")
    model.element_system(
        "spatial", group_divisor=50000, gravity="+z",
        xref=0, yref=0, zref=0, t11=1, t21=0, t31=0, t12=0, t22=-1, t32=0,
    )
    nodes = {
        (i, j): model.node(Point((i - 1) * X_STEP, (j - 1) * Y_STEP),
                           no=100 * i + j)
        for i in range(1, X_LINES + 1)
        for j in range(1, Y_LINES + 1)
    }
    model.element_group(0)
    for i in range(1, X_LINES):
        for j in range(1, Y_LINES):
            corners = [nodes[i, j], nodes[i, j + 1],
                       nodes[i + 1, j + 1], nodes[i + 1, j]]
            model.quad(corners, material=concrete, reinforcement=steel,
                       thickness=THICKNESS, no=100 * i + j)

    # -- the loading ------------------------------------------------------
    loading = model.load_case(no=1)
    for start, end in EDGE_LOADS:
        loading.line_load(kind="projected_z", value=LINE_LOAD, start=start, end=end,
                          value_end=LINE_LOAD,
                          ref=Kw("QGRP"), proj=Kw("N"), wide=0)

    # -- the analysis -----------------------------------------------------
    # Non-linear, so the bedding can lift off and its shear stays below
    # friction times the contact pressure.
    model.analysis_system("nonlinear")
    model.analyse([loading])

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
