"""Rebuild steelfiberdesign.dat with bearskin.

The strip of ``examples/steel_fibre_concrete.py``, now a C 35 with fibres,
designed by BEMESS and then analysed non-linearly with the reinforcement
the design found. It ships with SOFiSTiK 2027 as
``bemess.dat/english/steelfiberdesign.dat``, and it is the reference model
for two things:

* a **hand-built stress-strain curve with a tensile branch**:
  :meth:`~bearskin.model.Model.stress_strain` with ``points=``. The
  serviceability curve of a fibre concrete after Figure R.1 of the DAfStb
  guideline, with every safety factor in the table and 1.0 in the header.
  The original says why: without it "the E-modulus jumps at the zero
  point";
* a **non-linear analysis that reads a design**:
  :meth:`~bearskin.model.Model.designed_reinforcement` for ``REIQ LCR 1``.
  Its two ASE blocks are written after the two BEMESS blocks, because
  they read the reinforcement BEMESS stored. ``Model`` derives that order.

The values of the curve, from the guideline (the original's ``<TEXT>``
block): f_ctm = 3.21 N/mm2 at 0.07 per mille, 1.04 f_ctR,L1 = 0.998 N/mm2
from 0.3 to 3.5 per mille, 1.04 f_ctR,L2 = 0.624 N/mm2 at 25 per mille. And
the design strengths, f_ctd,L1 = 0.85 x 0.96 / 1.25 = 0.653 N/mm2 (FEQR) and
f_ctd,L2 = 0.85 x 0.60 / 1.25 = 0.408 N/mm2 (FEQT).

**The original has a parameter block that does nothing, and the rebuild
leaves it out.** Its first BEMESS block sets a minimum bottom reinforcement
of 4.52 cm2 per 0.20 m "for the non-linear analysis". The second, after the
linear analysis, sets the cover, bar diameter and crack width of the
design, and it replaces the first entirely: the original run with the first
block deleted gives the same displacements to four digits, 12.0604 mm and
28.2066 mm, and with the first block's records merged into the second it
gives 10.51 mm and 23.88 mm. Layer 3 writes one parameter block, and the
rebuild gives it what the original's runs actually used.

The other omissions are those of ``steel_fibre_concrete.py``: the ``UNIT
5`` records, the ``QUAD PROP`` defaults record, and the support literals,
which are written from the degrees of freedom they hold.

It needs no ``model.add()`` escape into layer 2.

Run it::

    python examples/steel_fibre_design.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import CurvePoint, Model, ShellCover, ShellLayer
from bearskin.settings import MaterialCurve
from bearskin.values import Expr
from steel_fibre_concrete import strip

HEADER = """A strip of steel fibre concrete, designed and then analysed cracked.
Rebuilt from bemess.dat/english/steelfiberdesign.dat."""

#: The equivalent tensile strengths after cracking, f_ctd,L1 and f_ctd,L2,
#: N/mm2. See the module docstring for where they come from.
POST_CRACKING_L1 = 0.653
POST_CRACKING_L2 = 0.408

#: The serviceability curve: strain in per mille, stress in N/mm2, tension
#: positive. Listed from tension to compression, as the original does.
SERVICEABILITY_CURVE: list[CurvePoint] = [
    (25.00, 0.624),
    (3.50, 0.998),
    (0.30, 0.998),
    (0.07, 3.21),
    (0, 0),
    (-2.25, -43.0, "spline"),  # eps_c1 from table 3.1 of EN 1992-1-1
    (-3.5, -30.0),
]

#: The load, kN/m2: 12 kN/m over the 0.2 m width of the strip.
LOAD = Expr("12/0.20")


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials --------------------------------------------------------
    model.code("DIN", "en199X-200X")
    concrete = model.concrete(
        grade="C35/45", no=1,
        post_cracking_strength_l1=POST_CRACKING_L1,
        post_cracking_strength_l2=POST_CRACKING_L2,
    )
    # The safety factors are in the table, so the header carries 1.0.
    model.stress_strain(concrete, "serviceability", safety_factor=1.0,
                        points=SERVICEABILITY_CURVE)
    steel = model.steel(grade="S500", no=2)

    strip(model, concrete, steel)

    # -- the design parameters -------------------------------------------
    model.shell_reinforcement(
        top=ShellCover(main=40, transverse=10),
        bottom=ShellCover(main=40, transverse=10),
        directions=(0, 0),
    )
    model.reinforcement_zone(top=[ShellLayer(diameter=20, crack_width=0.20)])

    # -- the loading ------------------------------------------------------
    load = model.load_case(no=901)
    load.quad_load(group=1, kind="global_z", value=LOAD)

    model.analyse_case(901, title="1.0 linear")

    # -- the design -------------------------------------------------------
    model.bemess.control(task="ultimate")
    model.shell_design_load_cases(901, factor=1.50)
    with model.analysis("Serviceability", module="BEMESS"):
        model.bemess.control(task="serviceability", maximum_of=1, distribution=2)
        model.shell_crack_check(width="from_zone")
        model.shell_design_load_cases(901, factor=0.80)

    # -- the non-linear analyses, with the ULS reinforcement --------------
    analyses: list[tuple[int, float, MaterialCurve, str]] = [
        (101, 1.00, "serviceability", "1.0 SLS"),
        # Designed for 1.50, and nothing to redistribute to.
        (102, 1.40, "ultimate_design", "1.40 ULS"),
    ]
    for no, factor, curve, title in analyses:
        with model.analysis(title):
            model.analysis_system("nonlinear", nonlinear_material=True)
            model.designed_reinforcement(1)
            model.material_curves(curve)
            model.analyse_case(no, of=[load], factor=factor, title=title)

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
