"""Rebuild eccs_plate_buckling.dat with bearskin.

The buckling reference model. It ships with SOFiSTiK 2027 as
``verification.dat/dcbenchmarks.dat/dce-en34/eccs_plate_buckling.dat``: a
stiffened steel web panel, simply held along its four edges, compressed along
one axis, and screened for its elastic critical load factor.

It is the reason ``Model.analysis()`` exists. The base state is computed in one
ASE block and buckled in a second, because ``SYST PLC`` reads a load case that
has to be stored already::

    base = model.analyse_case(1, of=[axial, shear], title="Base state")
    with model.analysis("Buckling factor"):
        model.buckling_analysis(primary_case=base, modes=5)

Four things the original does that this rebuild leaves out, each deliberate:

* ``UNIT 5``, which reads every section dimension as millimetres. This deck
  writes ``[mm]`` on the one dimension that needs it, which is what the other
  examples here do;
* the ``WING`` plot block and the ``TEMPLATE`` block that prints the critical
  stresses. Both read results and neither computes one, and layer 3 covers
  neither module. Leaving them out is why ``tests/test_plate_buckling.py``
  reads the ``.erg`` rather than the ``.lst``;
* the shear loading, which the original sets to zero at ``#define tau=0.00``
  and then writes anyway. This deck keeps the load case and leaves it empty,
  so the base state is still a superposition of two cases;
* the commented-out ``PROF``/``BARF`` spellings of the stiffener section.

It needs no ``model.add()`` escape into layer 2.

See ``tests/test_plate_buckling.py``.

Run it::

    python examples/plate_buckling.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import Model
from bearskin.values import Kw, Raw

HEADER = """Elastic critical plate buckling factor of a stiffened web panel.
Rebuilt from verification.dat/dcbenchmarks.dat/dce-en34/eccs_plate_buckling.dat."""

#: Panel length and height, in metres, and plate thickness in millimetres.
LENGTH = 1.800
HEIGHT = 1.800
THICKNESS = 12.00

#: Membrane stresses on the loaded edges, in N/mm2, at the top and at the
#: bottom of the panel. Negative is compression, which is what buckles.
SIGMA_TOP = -1.00
SIGMA_BOTTOM = -1.00

#: Shear stress on all four edges, in N/mm2. The benchmark leaves it at zero
#: and varies the two above.
TAU = 0.00

#: The two horizontal stiffeners, as a fraction of the panel height.
STIFFENERS = [0.333, 0.666]

#: How many buckling modes to extract.
MODES = 5

#: Longest element edge, in metres. The eigenvalue depends on it, so it is the
#: one number in this file that the comparison against the original really
#: rests on.
MESH_SIZE = 0.05

#: A stress in N/mm2 over a plate this thick is this many kN/m along its edge.
LINE = THICKNESS * 0.001 * 1000


def build() -> Model:
    model = Model(header=HEADER)

    # -- material and the stiffener section -------------------------------
    model.code("EN", "199x-200x")
    steel = model.steel(grade="S355")
    stiffener = model.section(
        height=100, width=10, material=steel, no=101, ref=Kw("UM")
    )

    # -- the panel --------------------------------------------------------
    # Z points down. The original states no gravity and so gets SOFiSTiK's
    # default, which is the same. Nothing here has weight; the convention
    # decides only that z=0 is the top edge and which way PZZ pushes.
    model.system("spatial", group_divisor=10000, gravity="+z")
    model.sofimshc.control(meshing="beams_and_shells", element_size=MESH_SIZE)

    # The panel stands in the global XZ plane, so it buckles out of it, along
    # global Y. Two corners carry the in-plane supports that stop it sliding.
    top_left = model.point(x=0, z=0, no=1)
    bottom_left = model.point(x=0, z=HEIGHT, fix="pinned", no=2)
    top_right = model.point(x=LENGTH, z=0, no=3)
    bottom_right = model.point(x=LENGTH, z=HEIGHT, fix=["uz"], no=4)

    # The edges are numbered 1 to 4 and the stiffeners 100 upwards, as the
    # original numbers them. SOFiMSHC meshes in number order, not in
    # declaration order, so the numbers decide where the nodes fall.
    levels = [
        (model.point(x=0, z=level * HEIGHT, no=100 * (index + 1) + 1),
         model.point(x=LENGTH, z=level * HEIGHT, no=100 * (index + 1) + 2))
        for index, level in enumerate(STIFFENERS)
    ]
    for index, (left, right) in enumerate(levels):
        model.line(left, right, section=stiffener, group=101,
                   styp=Kw("B"), dry=1, no=100 * (index + 1))

    # The four edges, as a closed loop, each held out of plane. A bedding of
    # 1E20 is a rigid line support written as a spring: the panel is simply
    # supported along all four edges and free to rotate about them.
    edges = model.lines(
        [top_left, bottom_left, bottom_right, top_right], closed=True, first=1
    )
    for edge in edges:
        model.line_support(edge, direction=(0, 1, 0), axial=Raw("1E20"))

    # The thickness is written bare, as the original writes it. SAR reads a
    # plain number as millimetres already, and a plain 12.00 and 12.0[mm] are
    # not the same deck: the second meshes two stiffness entries differently
    # and moves the fifth buckling factor by 0.04. So the model script asks
    # for the spelling the reference file uses.
    model.area(
        thickness=Raw(f"{THICKNESS:.2f}"),
        material=steel,
        boundary=edges,
        group=0,
        mctl=1,
    )

    # -- the loading ------------------------------------------------------
    # Each loaded edge carries the stress as a linearly varying line load,
    # top value to bottom value. The right-hand edge runs bottom to top, so
    # its two values are the other way round.
    # The loads are free: they name the two corner points they run between
    # and know nothing of the mesh. A load on the structural line instead
    # distributes differently, and the first eigenvalue moves by 0.003.
    axial = model.load_case(title="Axial stress", no=11)
    axial.line_load(kind="global_x", value=-SIGMA_TOP * LINE,
                    value_end=-SIGMA_BOTTOM * LINE,
                    start=top_left, end=bottom_left)
    axial.line_load(kind="global_x", value=SIGMA_TOP * LINE,
                    value_end=SIGMA_BOTTOM * LINE,
                    start=top_right, end=bottom_right)

    shear = model.load_case(title="Shear stress", no=12)
    if TAU:
        shear.line_load(kind="global_z", value=-TAU * THICKNESS,
                        start=top_left, end=bottom_left)
        shear.line_load(kind="global_z", value=TAU * THICKNESS,
                        start=top_right, end=bottom_right)
        shear.line_load(kind="global_x", value=-TAU * THICKNESS,
                        start=top_left, end=top_right)
        shear.line_load(kind="global_x", value=TAU * THICKNESS,
                        start=bottom_right, end=bottom_left)

    # -- the two analyses -------------------------------------------------
    model.ase.control(silence_warnings=[42])
    base = model.analyse_case(1, of=[axial, shear], title="Buckling base state")

    with model.analysis("Buckling factor"):
        model.buckling_analysis(primary_case=base, modes=MODES)

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
