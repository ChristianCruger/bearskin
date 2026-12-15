"""Tests for bearskin.lookup: discovery across Layer 3, settings, CDB and Layer 2."""

from __future__ import annotations

import pytest

import conftest
from bearskin import lookup
from bearskin.modules import is_generated


def test_lookup_does_not_require_layer_2_at_import_time():
    assert not conftest._needs_bindings("bearskin.lookup")


def test_overview_lists_model_settings_and_database():
    text = lookup.overview()
    assert "Model.concrete" in text
    assert "Model.punching_check" in text
    assert "model.beam:" in text
    assert "Database.beam_forces" in text
    # Internal emitter methods on handle classes are excluded.
    assert "LoadCase:" in text
    handle_section = text.split("## Handle methods")[1].split("## Curated")[0]
    assert "render" not in handle_section
    assert "nodes" not in handle_section


def test_signature_preserves_string_default_quotes():
    doc = lookup.describe("LoadCase.line_load")
    assert "= 'gravity'" in doc
    area_doc = lookup.describe("Model.area")
    assert "title: str = ''" in area_doc


def test_search_ranks_layer_3_and_exact_matches_first():
    hits = lookup.search("punching")
    assert hits
    assert hits[0].layer == "model"
    assert "punching" in hits[0].name.lower()


def test_search_finds_curated_settings_and_results():
    hits = lookup.search("moment_smoothing", layer="settings")
    assert any(h.name == "model.beam.control" for h in hits)

    db_hits = lookup.search("beam_forces", layer="results")
    assert db_hits and db_hits[0].name == "Database.beam_forces"


def test_describe_resolves_qualified_and_short_names():
    doc = lookup.describe("beam.control")
    assert "moment_smoothing" in doc
    assert "CTRL SMOO" in doc

    short = lookup.describe("punching_check")
    assert "Model.punching_check" in short

    with pytest.raises(KeyError):
        lookup.describe("no_such_symbol_anywhere")


@pytest.mark.skipif(not is_generated(), reason="layer-2 bindings not generated")
def test_describe_and_search_cover_generated_layer_2():
    doc = lookup.describe("sofimshc.sln")
    assert "CADINP record ``SLN`` of module SOFIMSHC" in doc
    assert "Parameters:" in doc

    hits = lookup.search("sln", layer="cadinp")
    assert any(h.name == "sofimshc.sln" for h in hits)


def test_cli_overview_search_and_show(capsys):
    assert lookup.main([]) == 0
    assert "Model.section" in capsys.readouterr().out

    assert lookup.main(["-s", "Database.reactions"]) == 0
    assert "Database.reactions" in capsys.readouterr().out

    assert lookup.main(["-s", "no_such_symbol"]) == 1
    capsys.readouterr()
