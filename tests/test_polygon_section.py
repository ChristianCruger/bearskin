"""The polygonal-section reference model: results equivalence against AQUA.

``aqua.dat/english/aqua1_polygon.dat`` ships with SOFiSTiK 2027: one L-shaped
column section given twice, reinforced by named bars and by perimetric bars.
AQUA runs alone, so the run takes about a second.

**Which printed table is compared, and why.** The whole AQUA printout from
``Cross-sections  static  properties`` onwards, which with ``ECHO SECT EXTR``
is 176 rows: the summary of area, inertias and centroid, then per section the
stress points, the reinforcement, and the four shear cuts with their lever
arms. Comparing only the summary would prove less than it looks, because the
summary excludes the reinforcement -- the two sections have identical summaries
and different bars.

Two details of the harness this test needed, both now shared:

* the rows are read from ``.erg``, not ``.lst``. SOFiSTiK writes the last
  block's printout to ``.lst``, and here that is the reference deck's
  ``RESULTS`` block;
* the comparison stops at the ``RESULTS`` banner, because the rebuild drops
  that block and it prints numbers of its own.

The reference deck also writes ``LAY NO 0 TYPE MIN`` before each polygon. The
rebuild leaves it out: ``aqua_1.pdf`` 3.51 says ``MIN`` is already the default
for layer 0, and the 176 rows agree.
"""

from __future__ import annotations

import pytest

from bearskin.check import check
from conftest import example_deck
from reference_run import build_and_run, compare_designs

import polygon_section  # noqa: E402

ORIGINAL = example_deck("aqua.dat", "english", "aqua1_polygon.dat")

#: The AQUA report the comparison reads, where it stops, and how many numbers
#: a row of it holds.
REPORT = "Cross-sections  static  properties"
STOP = "RESULTS - OUTPUT"
VALUES = 3

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the polygonal-section example",
)


# -- the deck itself ------------------------------------------------------


def test_the_outline_becomes_a_polygon_and_its_vertices():
    lines = polygon_section.build().deck().lines()
    assert 'SECT 1 MNO 10 MRF 11 TITL "Polygonal Column Section 1"' in lines
    assert "POLY O" in lines
    assert " VERT NO 1 Y 0[mm] Z 0[mm]" in lines
    assert " VERT NO 4 Y -750[mm] Z -315[mm]" in lines


def test_a_single_bar_is_one_bar_of_its_diameter():
    """AS with the unit [-] is a count of bars, not an area. See aqua_1.pdf 3.51.1."""
    lines = polygon_section.build().deck().lines()
    assert " RF NO 101 Y -105[mm] Z -77[mm] AS 1[-] LAY 0 D 28" in lines


def test_perimetric_reinforcement_replaces_the_named_bars():
    lines = polygon_section.build().deck().lines()
    assert " CURF H 29[mm] TORS ACTI D 12" in lines
    section_two = lines[lines.index("POLY O SMAX 0[mm]") :]
    assert not [line for line in section_two if line.strip().startswith("RF ")]


def test_a_shear_cut_may_sit_at_the_centre_of_gravity():
    lines = polygon_section.build().deck().lines()
    assert " CUT 3 YB S LAY 3 TYPE FLAN" in lines
    assert " CUT 2 ZB -110[mm] LAY 2 TYPE WEB VYFK 0" in lines


def test_a_polygon_reports_the_z_extent_of_its_outline_as_its_depth():
    """The same quantity the Section.height field holds, from the vertices."""
    from bearskin.model import Model, Vertex

    model = Model(trace=False)
    section = model.polygon_section(
        outline=[Vertex(y, z) for y, z in polygon_section.OUTLINE]
    )
    assert section.height == pytest.approx(630)


def test_a_polygon_spaces_the_design_positions_like_a_rectangle():
    """Both section kinds hand design_positions the same kind of number."""
    from bearskin.model import Model, Vertex, design_positions

    model = Model(trace=False)
    section = model.polygon_section(
        outline=[Vertex(0, 0), Vertex(-400, 0), Vertex(-400, -800), Vertex(0, -800)]
    )
    model.design_line(
        1, step=0.25, section=section,
        positions=design_positions([0.0, 5.0], section.height / 1000, 0.25),
    )
    assert "      DSLC REF STRT S 0.8 TYPM SHEA" in model.deck().lines()


def test_the_effective_depth_is_the_caller_s_to_give():
    """EN 1992-1-1 6.2.1(8) wants the effective depth, which the outline is not.

    Because the depth is an argument of design_positions and not something
    design_line digs out of the section, using the real d is the same call
    with a different number.
    """
    from bearskin.model import Model, Vertex, design_positions

    model = Model(trace=False)
    section = model.polygon_section(
        outline=[Vertex(0, 0), Vertex(-400, 0), Vertex(-400, -800), Vertex(0, -800)]
    )
    model.design_line(
        1, step=0.25, section=section,
        positions=design_positions([0.0, 5.0], 0.63, 0.25),
    )
    lines = model.deck().lines()
    assert "      DSLC REF STRT S 0.63 TYPM SHEA" in lines
    assert "      DSLC REF STRT S 0.8 TYPM SHEA" not in lines


def test_the_deck_passes_its_own_checks():
    assert check(polygon_section.build().deck()) == []


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_deck_runs_clean(tmp_path):
    build_and_run(polygon_section.build().deck(), tmp_path / "polygon_section.dat")


@needs_sofistik
def test_the_section_properties_match_the_original(tmp_path):
    compare_designs(
        ORIGINAL,
        polygon_section.build().deck(),
        tmp_path,
        heading=REPORT,
        values=VALUES,
        stop=STOP,
        suffix=".erg",
        min_rows=100,
    )
