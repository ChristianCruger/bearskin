"""Rebuild B11.5-Wommelsdorff_Plattenbalken.dat with bearskin.

The T-beam reference model, companion to B7.9. It ships with SOFiSTiK 2027 as
``beam.dat/B11.5-Wommelsdorff_Plattenbalken.dat``: a three-span reinforced
concrete T-beam on four columns, from Wommelsdorff, *Stahlbetonbau*, example 11.5.

Like B7.9, this one is **hand-written**, and exercises:
* flanged T-beam cross-section definition (`SREC` with `HO`, `BO`, `RTYP 'ASYM:F'`);
* point loads in load cases (`POIN TYPE PZZ P ... X ...`);
* three spans across four columns with distinct support widths;
* design sections at support faces and effective depths across multiple interior supports;
* explicit ULS and SLS design combinations in BEAM.

See ``tests/test_wommelsdorf_tbeam.py``.

Run it::

    python examples/wommelsdorf_tbeam.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import (
    Model,
    Point,
    RebarLayer,
    combination_title,
    face_positions,
)
from bearskin.modules import beam
from bearskin.values import Expr, Q

HEADER = """Wommelsdorff, Albert and Fischer, Stahlbetonbau
Bemessung und Konstruktion, Teil I, example 11.5
Three-span T-beam on four columns."""

#: Span layout, in metres.
SUPPORTS = [0.0, 6.5, 9.0, 15.5]
COLUMN_HEIGHT = 3.0

#: Stored constants: support widths and effective depth.
STORED = [
    ("rav", 0.30, "edge support width"),
    ("av", 0.30, "inner support width"),
    ("d", 0.60, "effective depth"),
]


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=HEADER, trace=False)
    model.block("BEAM", "Wommelsdorff Dreifeldtraeger Plattenbalken Kap. 11.5")

    # -- materials and sections ------------------------------------------
    model.code("DIN", "EN199X-200X")
    model.aqua.report(materials="extra")

    concrete = model.concrete(grade="C25/30")
    rebar = model.steel(grade="B500B")
    model.stress_strain(concrete, "ultimate", safety_factor=1.5, extend=False)
    model.stress_strain(rebar, "ultimate", safety_factor=1.15, extend=False)

    column_section = model.section(
        height=300, width=300, material=concrete, rebar=rebar,
        top=RebarLayer(cover=50, diameter=12),
        bottom=RebarLayer(diameter=12),
        layout="corners",
    )
    beam_section = model.section(
        height=650, width=300,
        flange_height=200, flange_width=2400,
        material=concrete, rebar=rebar,
        top=RebarLayer(cover=50, diameter=10),
        bottom=RebarLayer(cover=50, diameter=20),
        ss=50,
        layout="asymmetric", design_side_bars=True,
        aso=0.0, asu=0.0,
        dass=6,
        a=150, amax=300, incl=90,
        ref="C",
        it=Q(100, "o/o"),
        shear_deformation=False,
        # BCYZ is the buckling curve selector, written as the original does.
        bcyz="'0'",
        spt=0,
        titl="B/H/Bw/Hf 2400/650/300/200 mm",
    )

    # -- system ----------------------------------------------------------
    # Z points down, so the column bases at z=+COLUMN_HEIGHT are below the
    # beam. The hand-written original states no gravity and gets the same by
    # default.
    model.system("spatial", group_divisor=-1000, gravity="+z")
    model.sofimshc.control(meshing="beams", element_size=0.5)
    columns = model.group(1, title="Columns")
    girder = model.group(2, title="Beam")

    fixities = [["ux", "uy"], None, None, ["uy"]]
    deck_points = [
        model.point(x, fix=fix, no=index + 1, caption="Beam nodes")
        for index, (x, fix) in enumerate(zip(SUPPORTS, fixities))
    ]
    base_points = [
        model.point(x, z=COLUMN_HEIGHT, fix="pinned", no=11 + index,
                    caption="Column bases")
        for index, x in enumerate(SUPPORTS)
    ]

    for index, (base, top) in enumerate(zip(base_points, deck_points)):
        model.line(
            base, top, section=column_section, group=columns, no=1011 + index,
            caption="Columns, pinned at the top", release_end=["ry"],
        )
    spans = model.lines(
        deck_points, section=beam_section, group=girder, first=1, caption="Beam"
    )

    # -- loads -----------------------------------------------------------
    # Wommelsdorff tabulates design loads, but a load case holds characteristic
    # ones and the combinations below apply the partial safety factors again.
    # Each load is therefore the book's number over its factor. The division
    # stays an expression rather than a Python float so that the .dat keeps
    # both numbers, which is what the original deck does and what makes the
    # two readable side by side. SOFiSTiK divides exactly as Python would.
    GAMMA_G = 1.35
    GAMMA_Q = 1.5

    permanent = model.action("G")
    variable = model.action("Q")

    dead = model.load_case(permanent, "Eigengewicht", dead_load_factor=0.0)
    dead.line_load(spans, "gravity", Expr(f"62.0/{GAMMA_G}"))
    dead.point_load(at=Point(5.2), value=Expr(f"114.8/{GAMMA_G}"), title="Last Stuetze")

    left = model.load_case(variable, "Feld links")
    left.line_load(spans[0], "gravity", Expr(f"56.0/{GAMMA_Q}"))
    left.point_load(at=Point(5.2), value=Expr(f"52.5/{GAMMA_Q}"), title="Q Stuetze")

    mid = model.load_case(variable, "Feld Mitte")
    mid.line_load(spans[1], "gravity", Expr(f"56.0/{GAMMA_Q}"))

    right = model.load_case(variable, "Feld rechts")
    right.line_load(spans[2], "gravity", Expr(f"56.0/{GAMMA_Q}"))

    # -- analysis --------------------------------------------------------
    # The columns are made stiff so that the beam sees a rigid support.
    model.analysis_group(columns, stiffness_factor=1000000.0)
    model.analysis_group(girder)
    model.analyse()

    # -- design elements -------------------------------------------------
    model.decreator.report(design_lines="full")
    edge, inner_width, depth = (
        model.store(name, value, note) for name, value, note in STORED
    )
    beam_line = model.design_line(
        spans, no=99, step=0.25,
        positions=face_positions(
            SUPPORTS, [edge, inner_width, inner_width, edge], depth
        ),
        caption=None,
    )
    model.design_load_cases()

    # -- superposition ---------------------------------------------------
    for number, rule, base_case in [
        (101, "fundamental", 2100),      # ultimate limit state
        (102, "quasi_permanent", 1400),  # serviceability
    ]:
        model.superposition(
            number, rule=rule, base_case=base_case,
            cases=[dead, left, mid, right],
        ).include(element="design_line", forces=["Vz", "My"])

    # -- design ----------------------------------------------------------
    model.add("BEAM", beam.page(unii=0), group="control")
    model.beam.report(all="yes", deflection="full", combinations="full")
    model.beam.control(moment_smoothing=True)
    model.design(beam_line)

    model.design_positions_report(
        *zip(SUPPORTS, ("A1", "B1", "C1", "D1")),
        position="Dlt Achse A-C", place="5.OG", elevation=20.0,
    )

    for number, kind, parts in _combinations(dead, left, mid, right):
        model.combination(number, kind, parts, caption=None,
                          title=combination_title(parts))

    model.deflection(loading="long_term", age_at_loading=28,
                     age_at_drying=7, duration=3650, temperature=20)
    model.crack_check(width=0.3, tensile_strength=3.0)
    return model


def _combinations(dead, left, mid, right):
    yield (1001, "fundamental", [(dead, 1.35), ([left, mid, right], 1.5)])
    yield (1002, "fundamental", [(dead, 1.35), ([left, right], 1.5)])
    yield (1003, "fundamental", [(dead, 1.35), (left, 1.5)])
    yield (1004, "fundamental", [(dead, 1.35), (right, 1.5)])
    yield (1005, "fundamental", [(dead, 1.35), ([left, mid], 1.5)])
    yield (1006, "fundamental", [(dead, 1.35), ([mid, right], 1.5)])
    yield (1010, "quasi_permanent", [(dead, 1.0)])
    yield (1011, "quasi_permanent", [(dead, 1.0), (left, 0.3)])
    yield (1012, "quasi_permanent", [(dead, 1.0), (mid, 0.3)])
    yield (1013, "quasi_permanent", [(dead, 1.0), (right, 0.3)])
    yield (1014, "quasi_permanent", [(dead, 1.0), ([left, mid], 0.3)])
    yield (1015, "quasi_permanent", [(dead, 1.0), ([left, mid, right], 0.3)])


if __name__ == "__main__":
    raise SystemExit(main(build))
