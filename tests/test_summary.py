"""Tests for headless model and CDB summaries."""

from __future__ import annotations

from pathlib import Path

import pytest

from bearskin.emit import Deck, Record
from bearskin.modules import is_generated
from bearskin.run import SofistikNotFound, find_sofistik
from bearskin.view import main as view_main
from bearskin.view import summary as deck_summary

ROOT = Path(__file__).resolve().parents[1]

has_sofistik = True
try:
    find_sofistik()
except SofistikNotFound:
    has_sofistik = False


def test_deck_summary_reports_blocks_bounds_supports_and_checks():
    deck = Deck(header="Test beam", trace=False)
    mesh = deck.block("SOFIMSHC", "System")
    mesh.add(
        Record("SYST", [("TYPE", "3D"), ("GDIR", "NEGZ")]),
        Record("SPT", [("NO", 1), ("X", 0), ("Y", 0), ("Z", 0), ("FIX", "PPMX")]),
        Record("SPT", [("NO", 2), ("X", 6), ("Y", 0), ("Z", 0), ("FIX", "XP")]),
        Record("SLN", [("NO", 1), ("NPA", 1), ("NPE", 2)]),
    )
    text = deck_summary(deck)
    assert "Test beam" in text
    assert "Blocks (1): SOFIMSHC (System)" in text
    assert "Gravity: -z" in text
    assert "Bounds (m): x=[0, 6], y=[0, 0], z=[0, 0]" in text
    assert "Supports: 2 structural points" in text
    assert "Check: ok (0 problems)" in text


@pytest.mark.skipif(not is_generated(), reason="layer-2 bindings not generated")
def test_model_summary_and_view_cli_summary(capsys):
    import sys

    sys.path.insert(0, str(ROOT / "examples"))
    import beam_results

    text = beam_results.build().summary()
    assert "Two-span beam" in text
    assert "Gravity: -z" in text
    assert "x=[0, 12]" in text
    assert "LC 1 [G] 'self weight': self-weight=1" in text
    assert "LC 2 [Q] 'traffic, first span': 1 load(s)" in text
    assert "Check: ok (0 problems)" in text

    assert view_main([str(ROOT / "examples" / "beam_results.py"), "--summary"]) == 0
    out = capsys.readouterr().out
    assert "Gravity: -z" in out
    assert "LC 2 [Q]" in out


@pytest.mark.slow
@pytest.mark.skipif(
    not (is_generated() and has_sofistik),
    reason="needs SOFiSTiK installation and layer-2 bindings",
)
def test_database_summary_on_real_run(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "examples"))
    import beam_results

    beam = beam_results.assemble()
    result = beam.model.run(tmp_path / "beam.dat", check=True)
    with result.database() as db:
        text = db.summary()
    assert "Database: beam.cdb" in text
    assert "nodes" in text and "beams" in text
    assert "beam_forces" in text
    assert "LC 1 (linear) [G] 'self weight':" in text
    assert "LC 2 (linear) [Q] 'traffic, first span':" in text
    assert "max|u|=" in text
