"""The T-beam reference model: results equivalence against B11.5 Plattenbalken.

``B11.5-Wommelsdorff_Plattenbalken.dat`` ships with SOFiSTiK 2027 in ``beam.dat``:
a 3-span reinforced concrete T-beam on four columns.
"""

from __future__ import annotations

import pytest

from conftest import example_deck
from reference_run import build_and_run, compare_designs

import wommelsdorf_tbeam  # noqa: E402

ORIGINAL = example_deck("beam.dat", "B11.5-Wommelsdorff_Plattenbalken.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the B11.5 reference example",
)


# -- the deck itself ------------------------------------------------------


def test_the_deck_builds():
    lines = wommelsdorf_tbeam.build().deck().lines()
    assert "+PROG MAXIMA urs:6 $ Superposition" in lines
    assert any("+PROG BEAM urs:7" in line for line in lines)


def test_runtime_variables_stay_symbolic():
    lines = wommelsdorf_tbeam.build().deck().lines()
    assert "STO#rav 0.3  $ edge support width" in lines
    assert "STO#av 0.3  $ inner support width" in lines
    assert "STO#d 0.6  $ effective depth" in lines
    assert any("S #rav/2 TYPM CFAC" in line for line in lines)
    assert any("S (6.5-(#av/2))-#d TYPM SHEA" in line for line in lines)


def test_flanged_section_emitted():
    lines = wommelsdorf_tbeam.build().deck().lines()
    beam_section = next(l for l in lines if l.startswith("SREC") and "H 650" in l)
    assert "HO 200" in beam_section
    assert "BO 2400" in beam_section
    assert "RTYP 'ASYM:F'" in beam_section


def test_point_loads_emitted():
    lines = wommelsdorf_tbeam.build().deck().lines()
    poin_lines = [l for l in lines if "POIN" in l]
    assert len(poin_lines) == 2
    assert any('TITL "Last Stuetze"' in l and "X 5.2" in l for l in poin_lines)
    assert any('TITL "Q Stuetze"' in l and "X 5.2" in l for l in poin_lines)


def test_combinations_emitted():
    lines = wommelsdorf_tbeam.build().deck().lines()
    assert any('COMB 1001 TYPE (D) TITL "1.35G(1)+1.5Q(2+3+4)"' in l for l in lines)
    assert any('COMB 1010 TYPE (P) TITL "1G(1)"' in l for l in lines)
    assert any("COPY NO 2,3,4 FACT 1.500" in l for l in lines)


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_deck_runs_clean(tmp_path):
    build_and_run(wommelsdorf_tbeam.build().deck(), tmp_path / "womm_tbeam.dat")


@needs_sofistik
def test_the_design_results_match_the_original(tmp_path):
    compare_designs(ORIGINAL, wommelsdorf_tbeam.build().deck(), tmp_path, min_rows=100)
