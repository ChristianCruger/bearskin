"""The second reference model: equivalence rather than byte-for-byte.

``B7.9-Wommelsdorff_Rechteck.dat`` is hand-written, lowercase and hand-spaced.
Reproducing its characters would test the typist. What matters is that the
model is the same, so the test runs both decks and compares SOFiSTiK's design
results.
"""

from __future__ import annotations

import shutil

import pytest

from conftest import design_rows, example_deck, within_one_printed_digit

import wommelsdorf_beam  # noqa: E402
from bearskin.run import run  # noqa: E402

# Hand-written by SOFiSTiK, and read from the installation rather than copied
# into this repository.
ORIGINAL = example_deck("beam.dat", "B7.9-Wommelsdorff_Rechteck.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the reference example",
)


# -- the deck itself ------------------------------------------------------


def test_the_deck_builds():
    lines = wommelsdorf_beam.build().deck().lines()
    assert "+PROG MAXIMA urs:6 $ Superposition" in lines


def test_runtime_variables_stay_symbolic():
    lines = wommelsdorf_beam.build().deck().lines()
    # The support widths must remain editable in the .dat, so Python must not
    # fold them into numbers.
    assert "STO#rav 0.35  $ edge support width" in lines
    assert any("S #rav/2 TYPM CFAC" in line for line in lines)
    assert any("S 7.0-(#av/2) TYPM CFAC" in line for line in lines)


def test_comma_lists_are_emitted_as_one_value():
    lines = wommelsdorf_beam.build().deck().lines()
    assert any("LINE SLN 1,2 TYPE PG" in line for line in lines)
    assert any("TYPE Vz,My" in line for line in lines)
    assert any("COPY NO 2,3" in line for line in lines)


def test_a_combination_over_several_cases_titles_itself():
    lines = wommelsdorf_beam.build().deck().lines()
    assert any('TITL "1.35G(1)+1.5Q(2+3)"' in line for line in lines)


def test_a_section_may_fix_diameters_and_leave_the_area_to_the_design():
    lines = wommelsdorf_beam.build().deck().lines()
    beam_section = next(l for l in lines if l.startswith("SREC") and "H 800" in l)
    assert "DASU 20[mm]" in beam_section
    # No steel area is given; ASU as a token, not the tail of DASU.
    assert "ASU" not in beam_section.split()


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_deck_runs_clean(tmp_path):
    dat = tmp_path / "womm.dat"
    wommelsdorf_beam.build().deck().write(dat)
    assert run(dat, echo=False, timeout=900).ok


@needs_sofistik
def test_the_design_results_match_the_original(tmp_path):
    ours = tmp_path / "ours" / "womm.dat"
    ours.parent.mkdir()
    wommelsdorf_beam.build().deck().write(ours)
    assert run(ours, echo=False, timeout=900).ok

    theirs = tmp_path / "theirs" / "orig.dat"
    theirs.parent.mkdir()
    shutil.copy(ORIGINAL, theirs)
    assert run(theirs, echo=False, timeout=900).ok

    mine = design_rows(ours.with_suffix(".lst"))
    reference = design_rows(theirs.with_suffix(".lst"))
    assert len(mine) == len(reference) > 100

    mismatches = [
        (a, b)
        for row_a, row_b in zip(reference, mine)
        for a, b in zip(row_a, row_b)
        if not within_one_printed_digit(a, b)
    ]
    assert not mismatches, f"{len(mismatches)} values differ by more than one digit"
