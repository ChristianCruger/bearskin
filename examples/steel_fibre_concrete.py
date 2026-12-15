"""Rebuild steel_fibre_concrete.dat with bearskin.

A strip of slab, 5 m long and 0.35 m thick, under a uniform load, analysed
non-linearly with and without steel fibres. It ships with SOFiSTiK 2027 as
``ase.dat/english/nonlinear_quad/steel_fibre_concrete.dat``, and it is the
reference model for a fibre concrete in a cracked analysis of quads:

* :meth:`~bearskin.model.Model.concrete` with the post-cracking strengths of
  the DAfStb guideline, ``FEQR`` and ``FEQT``, and its design tensile
  strength ``FCTD``. Only with one of the first two does AQUA give the
  concrete a tensile strength a non-linear analysis uses;
* :meth:`~bearskin.model.Model.material_curves` for ``NSTR KSV ULD``, the
  design curves. Without it ASE takes the serviceability curve, and the
  strip deflects 17.92 mm in place of 25.49 mm;
* ``model.ase.control(plain_concrete_tensile_strength=0.0)`` for
  ``CTRL CONC V4 0.0``, the concrete without fibres that carries no tension.

The original gives its result in a comment at the end: at 0.9 times the
load the strip deflects 25.2 mm with fibres and 31.2 mm without. That
comment is from 2005, and SOFiSTiK 2027 computes 25.49 mm and 27.57 mm.

**One deck in the original, two models here.** The original defines the
concrete twice, in two AQUA blocks, and analyses the second without fibres
after the first. ``build(fibres=False)`` is the second model on its own:
the same strip, a plain C 25, and the analysis the original runs after its
second AQUA block. A material that changes between two analyses of one
deck is something a model script must not have to say in block structure,
and the two models are what the original compares.

Three things the original does that this rebuild leaves out, each
deliberate:

* the ``UNIT 5`` records. The thickness carries its own unit, as the
  original's ``QUAD PROP`` does, and every other value is in the units
  ``UNIT 5`` sets anyway;
* the ``QUAD PROP`` defaults record. Each quad carries its own ``T``,
  ``MNO`` and ``MRF``, which is the same element;
* the support literals. ``PP``, ``XP``, ``YP`` and ``PZ`` are written from
  the degrees of freedom they hold, so the letters are in bearskin's order.

It needs no ``model.add()`` escape into layer 2.

Run it::

    python examples/steel_fibre_concrete.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import MaterialRef, Model, ShellCover, ShellLayer
from bearskin.values import Expr, Q

HEADER = """A strip of steel fibre concrete, cracked under a uniform load.
Rebuilt from ase.dat/english/nonlinear_quad/steel_fibre_concrete.dat."""

#: The fibre concrete, N/mm2: design tensile strength, and the equivalent
#: tensile strengths after cracking, f_eq,ctd,L1 and f_eq,ctd,L2.
DESIGN_TENSILE = 1.564
POST_CRACKING_L1 = 0.650
POST_CRACKING_L2 = 0.466

#: The strip: 11 quads along X, 0.2 m wide, 0.35 m thick.
LENGTH = 5.0
QUADS = 11
WIDTH = 0.2
THICKNESS = Q(0.35, "m")

#: The load, kN/m2: 18.75 kN/m spread over the width of the strip.
LOAD = Expr("18.75/0.20")

#: The minimum reinforcement of the bottom face, cm2/m, which the
#: non-linear analysis takes as the reinforcement there is.
BOTTOM_MAIN = Expr("4.52/0.20")
BOTTOM_TRANSVERSE = 3.77


def strip(model: Model, concrete: MaterialRef, steel: MaterialRef) -> None:
    """The strip of 11 quads, simply supported at its two ends.

    ``examples/steel_fibre_design.py`` designs the same strip, so it is a
    function of its own.
    """
    # Given as elements. Z points down, and local y along global -Y.
    model.block("SOFIMSHA", "Steel fibre (reinforced) concrete")
    model.element_system(
        "spatial", group_divisor=10000, gravity="+z",
        xref=0, yref=0, zref=0, t11=1, t21=0, t31=0, t12=0, t22=-1, t32=0,
    )
    step = LENGTH / QUADS
    # The two rows of nodes: y = +0.1 is numbered from 1, y = -0.1 from
    # 101. The four corners carry the supports of a simply supported strip.
    supports = {
        1: ["ux", "uy", "uz"], QUADS + 1: ["uy", "uz"],
        101: ["ux", "uz"], 101 + QUADS: ["uz"],
    }
    rows = {
        base: [
            model.node(i * step, y, no=base + i, fix=supports.get(base + i))
            for i in range(QUADS + 1)
        ]
        for base, y in ((1, WIDTH / 2), (101, -WIDTH / 2))
    }
    model.element_group(1)
    for i in range(QUADS):
        corners = [rows[1][i], rows[1][i + 1], rows[101][i + 1], rows[101][i]]
        model.quad(corners, material=concrete, reinforcement=steel,
                   thickness=THICKNESS, no=i + 1)


def build(fibres: bool = True) -> Model:
    model = Model(header=HEADER)

    # -- materials --------------------------------------------------------
    model.code("NS", "en199X-200X")
    if fibres:
        concrete = model.concrete(
            grade="C25/30", no=1,
            design_tensile_strength=DESIGN_TENSILE,
            post_cracking_strength_l1=POST_CRACKING_L1,
            post_cracking_strength_l2=POST_CRACKING_L2,
        )
    else:
        concrete = model.concrete(grade="C25/30", no=1)
    steel = model.steel(grade="S500", no=2)

    strip(model, concrete, steel)

    # -- the reinforcement ------------------------------------------------
    model.shell_reinforcement(
        top=ShellCover(main=30, transverse=10),
        bottom=ShellCover(main=30, transverse=10),
        directions=(0, 0),
    )
    model.reinforcement_zone(
        top=[ShellLayer(diameter=12, minimum_area=0), ShellLayer(minimum_area=0)],
        bottom=[ShellLayer(minimum_area=BOTTOM_MAIN),
                ShellLayer(minimum_area=BOTTOM_TRANSVERSE)],
    )

    # -- the loading ------------------------------------------------------
    load = model.load_case(no=901)
    load.quad_load(group=1, kind="global_z", value=LOAD)

    # -- the analyses -----------------------------------------------------
    model.analyse_case(901, title="GZT_linear")

    def nonlinear(no: int, factor: float | None, title: str) -> None:
        with model.analysis(title):
            if not fibres:
                # The concrete between the cracks carries no tension: what
                # the original sets for its strip without fibres.
                model.ase.control(plain_concrete_tensile_strength=0.0)
            model.analysis_system("nonlinear", nonlinear_material=True,
                                  iterations=None if fibres else 50)
            model.analyse_case(no, of=[load], factor=factor, title="GZT_NONL")
            model.material_curves("ultimate_design")

    if fibres:
        nonlinear(101, None, "")
        nonlinear(109, 0.9, "0.9 times load to compare with the analysis "
                            "without steel fibre")
    else:
        nonlinear(209, 0.9, "Failure at load 1.00, so only 0.9 times load")

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
