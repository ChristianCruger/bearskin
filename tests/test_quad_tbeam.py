"""The quad-to-beam reference model: the acceptance gate for WP2, WP4 and WP5.

``decreator.dat/decreator_02_quads_simple.dat`` ships with SOFiSTiK 2027: a
T-beam meshed as two structural areas, integrated back into one design element
by DECREATOR, enveloped by MAXIMA and designed by BEAM.

It was the highest-value test of the first-release plan because it runs the whole
chain in seconds, and because every link in that chain is new: the areas
(WP2), the surface loads (WP4), the integration box and the element-type
envelope (WP5). A break anywhere moves the printed design table.

**Escapes into layer 2: none.** The example calls no ``model.add()``. One
thing still goes through a passthrough rather than a named parameter, and it
is deliberate: ``zm=-400`` on ``model.section()``, the offset of the section
ordinates. ``**extra`` on ``section()`` exists for exactly this.

**One record of the original is left out:** an empty ``LC 1001`` followed by a
bare ``COPY``. It defines no load and nothing combines it, and the design rows
below agree to the last digit without it.
"""

from __future__ import annotations

import pytest

from bearskin.check import check
from conftest import example_deck
from reference_run import build_and_run, compare_designs

import quad_tbeam  # noqa: E402

ORIGINAL = example_deck("decreator.dat", "decreator_02_quads_simple.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the quad T-beam example",
)


# -- the deck itself ------------------------------------------------------


def test_the_areas_are_bounded_by_their_structural_lines():
    lines = quad_tbeam.build().deck().lines()
    assert "SAR 1 T 200[mm] MNO 1 QREF ABOV" in lines
    assert "SARB OUT 1,2,3,4" in lines
    assert "SAR 2 T 200[mm] MNO 1" in lines
    assert "SARB OUT 11,12,13,14" in lines


def test_the_design_element_names_its_section_and_integration_box():
    lines = quad_tbeam.build().deck().lines()
    assert "DSLN 1 NCS 1 HDIV 0.2" in lines
    assert "   DGEO SLN 11" in lines
    assert "   DSLC REF MID TYPM SECT" in lines
    assert "   DSEL BOX" in lines


def test_an_empty_integration_box_selects_everything():
    """A bare DSEL BOX is the reference deck's own spelling for 'all of it'."""
    from bearskin.model import IntegrationBox

    assert [n.render(None) for n in IntegrationBox().nodes()] == [["DSEL BOX"]]


def test_the_envelope_names_the_element_type_and_the_forces():
    assert "SUPP 101 EXTR MAMI ETYP DSLN TYPE Vz,My" in quad_tbeam.build().deck().lines()


def test_a_combination_over_every_load_case_writes_no_copy_records():
    lines = quad_tbeam.build().deck().lines()
    assert "COMB LC ALL TYPE (D)" in lines
    assert not [line for line in lines if line.strip().startswith("COPY")]


def test_the_deck_passes_its_own_checks():
    assert check(quad_tbeam.build().deck()) == []


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_deck_runs_clean(tmp_path):
    build_and_run(quad_tbeam.build().deck(), tmp_path / "quad_tbeam.dat")


@needs_sofistik
def test_the_design_results_match_the_original(tmp_path):
    compare_designs(ORIGINAL, quad_tbeam.build().deck(), tmp_path, min_rows=40)
