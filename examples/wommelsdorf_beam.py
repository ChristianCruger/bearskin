"""Rebuild B7.9-Wommelsdorff_Rechteck.dat with bearskin.

The second reference model, and the more informative one. It ships with
SOFiSTiK 2027 as ``beam.dat/B7.9-Wommelsdorff_Rechteck.dat``: a two-span
reinforced concrete beam on three columns, from Wommelsdorff, *Stahlbetonbau*,
example 7.9.

Unlike the VIKTOR deck, this one is **hand-written**, so it exercises the
idioms an engineer actually uses and a generator never emits:

* ``STO#`` run-time variables, and arithmetic on them in a parameter position
  (``dslc ... s 7.0-#av-#d``). Those values stay symbolic in the ``.dat`` so
  they can be changed without regenerating.
* comma lists (``line SLN 1,2``, ``COPY NO 2,3``, ``TYPE Vz,My``);
* the MAXIMA superposition module;
* stress-strain sub-records, member end releases, and a section that fixes bar
  diameters but leaves the steel area to the design.

The target here is **not** a byte-for-byte match. The original is lowercase,
hand-spaced and German-commented; reproducing that would test the typist, not
the library. The test is that this deck runs clean in SOFiSTiK and produces
the same design results. See ``tests/test_wommelsdorf.py``.

Run it::

    python examples/wommelsdorf_beam.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import (
    Model,
    RebarLayer,
    combination_title,
    face_positions,
)
from bearskin.modules import beam

HEADER = """Wommelsdorff, Albert and Fischer, Stahlbetonbau
Bemessung und Konstruktion, Teil I, example 7.9
Two-span beam on three columns."""

#: Span layout, in metres.
SUPPORTS = [0.0, 7.0, 14.0]
COLUMN_HEIGHT = 3.0

#: Support widths and the effective depth are stored in the database rather
#: than folded into numbers. This is the static/runtime boundary: the geometry
#: above is fixed at build time, these three stay editable in the .dat and are
#: readable from the .cdb afterwards. Everything else should be a plain Python
#: variable.
STORED = [
    ("rav", 0.35, "edge support width"),
    # The original stores 0.20 here and names it the inner support width,
    # but writes its faces at 7.0-#av: it is half the width. face_positions
    # takes the full width, so the full width is what is stored.
    ("av", 0.40, "inner support width"),
    ("d", 0.74, "effective depth"),
]


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=HEADER, trace=False)
    model.block("BEAM", 'Zweifeldtraeger Wommelsdorf Kap. 7.9')

    # -- materials and sections ------------------------------------------
    model.code("DIN", "EN199X-200X")
    model.aqua.report(materials="extra")

    concrete = model.concrete(grade="C25/30")
    rebar = model.steel(grade="B500B")
    model.stress_strain(concrete, "ultimate", safety_factor=1.5, extend=False)
    model.stress_strain(rebar, "ultimate", safety_factor=1.15, extend=False)

    # The beam section leaves the steel area to the design and fixes only the
    # bar diameters, which is why RebarLayer allows any of its values to be
    # left out.
    column_section = model.section(
        height=400, width=400, material=concrete, rebar=rebar,
        top=RebarLayer(cover=50, diameter=12),
        bottom=RebarLayer(diameter=12),
        layout="corners",
    )
    beam_section = model.section(
        height=800, width=400, material=concrete, rebar=rebar,
        top=RebarLayer(cover=60, diameter=10),
        bottom=RebarLayer(diameter=20),
        layout="asymmetric",
        shear_deformation=False,
        # BCYZ is the buckling curve selector, written as the original does.
        bcyz="'0'",
    )

    # -- system ----------------------------------------------------------
    # Z points down, so the column bases at z=+COLUMN_HEIGHT are below the
    # beam. The hand-written original states no gravity and gets the same by
    # default.
    model.system("spatial", group_divisor=-1000, gravity="+z")
    model.sofimshc.control(meshing="beams", element_size=0.5)
    columns = model.group(1, title="Columns")
    girder = model.group(2, title="Beam")

    fixities = [["ux", "uy"], None, ["uy"]]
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
    permanent = model.action("G")
    variable = model.action("Q")

    dead = model.load_case(permanent, "Eigengewicht", dead_load_factor=0.0)
    dead.line_load(spans, "gravity", 70.0)

    left = model.load_case(variable, "Feld links")
    left.line_load(spans[0], "gravity", 30.0)

    right = model.load_case(variable, "Feld rechts")
    right.line_load(spans[1], "gravity", 30.0)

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
        positions=face_positions(SUPPORTS, [edge, inner_width, edge], depth),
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
            cases=[dead, left, right],
        ).include(element="design_line", forces=["Vz", "My"])

    # -- design ----------------------------------------------------------
    # The one record left to layer 2, to show the escape hatch still works.
    model.add("BEAM", beam.page(unii=0), group="control")
    model.beam.report(all="yes", deflection="full")
    model.beam.control(moment_smoothing=True, forces="uniaxial")
    model.design(beam_line)

    model.design_positions_report(
        *zip(SUPPORTS, ("A1", "B1", "C1")),
        position="Dlt Achse A-C", place="5.OG", elevation=20.0,
    )

    for number, kind, parts in _combinations(dead, left, right):
        model.combination(number, kind, parts, caption=None,
                          title=combination_title(parts))

    model.deflection(loading="long_term", age_at_loading=28,
                     age_at_drying=7, duration=3650, temperature=20)
    model.crack_check(width=0.3, tensile_strength=3.0)
    return model


def _combinations(dead, left, right):
    """The ultimate and serviceability combinations, as in the original."""
    for offset, (kind, permanent, variable) in enumerate(
        [("fundamental", 1.35, 1.5), ("quasi_permanent", 1.0, 0.3)]
    ):
        base = 1001 + offset * 9
        yield base + 0, kind, [(dead, permanent)]
        yield base + 1, kind, [(dead, permanent), (left, variable)]
        yield base + 2, kind, [(dead, permanent), (right, variable)]
        yield base + 3, kind, [(dead, permanent), ([left, right], variable)]


if __name__ == "__main__":
    raise SystemExit(main(build))
