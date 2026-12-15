"""Bindingless tests for source_map, diagnostics, advisories, and typo hints.

Imports no Layer-2 modules so every test here runs in CI without a SOFiSTiK
installation.
"""

from __future__ import annotations

import inspect

import pytest

import conftest
from bearskin.cadinp import CommandSpec, ParamSpec, build
from bearskin.check import CheckError, advisories
from bearskin.emit import Deck, Directive, Record
from bearskin.model import Model
from bearskin.run import Message, Result, _attach_sources
from bearskin.run import run as run_deck
from bearskin.settings import _choice
from bearskin.values import Q
from bearskin.view import summary as deck_summary


def test_diagnostics_module_needs_no_layer_2_bindings():
    assert not conftest._needs_bindings("test_diagnostics")


def test_source_map_matches_rendered_lines_with_multiline_raw_wrapping_and_directives():
    deck = Deck(header="Bridge\nHeader", width=36, trace=True)

    b1 = deck.block("AQUA", "Materials", source="mat_block in m.py:1")
    b1.add(
        Record("CONC", [("NO", 1), ("FCN", 30)], source="c30 in m.py:5"),
        Record("RAW_A 1\nRAW_B 2", (), source="raw_block in m.py:9"),
    )
    deck.add(Directive("+apply stage_a.dat\n+sys echo done"))

    b2 = deck.block("SOFIMSHC", "", source="mesh_block in m.py:20")
    b2.add(
        Record(
            "SPT",
            [("NO", 1), ("X", 0), ("Y", 0), ("Z", 0), ("FIX", "PPMX"), ("TITL", "'long_point_name'")],
            source="pt1 in m.py:25",
        ),
        Record("SPT", [("NO", 2), ("X", 5)], source="pt2 in m.py:26"),
    )

    rendered = deck.render().splitlines()
    smap = deck.source_map()

    assert rendered == deck.lines()
    assert smap[rendered.index("CONC NO 1 FCN 30") + 1] == "c30 in m.py:5"
    assert smap[rendered.index("RAW_A 1") + 1] == "raw_block in m.py:9"
    assert smap[rendered.index("RAW_B 2") + 1] == "raw_block in m.py:9"
    assert smap[rendered.index("SPT NO 2 X 5") + 1] == "pt2 in m.py:26"
    # Every wrapped continuation line of SPT 1 maps to pt1.
    pt1_lines = [
        i + 1
        for i, line in enumerate(rendered)
        if "SPT NO 1" in line or "long_point_name" in line
    ]
    assert len(pt1_lines) >= 2
    for line_no in pt1_lines:
        assert smap[line_no] == "pt1 in m.py:25"


def test_source_map_and_context_attach_to_messages(tmp_path):
    deck = Deck(trace=True)
    block = deck.block("AQUA", "Materials", source="block_fn in lib.py:1")
    block.add(
        Record("CONC", [("NO", 1)], source="first in lib.py:10"),
        Record("SREC", [("NO", 2), ("BAD", 7)], source="second in lib.py:42"),
    )
    dat = tmp_path / "probe.dat"
    deck.write(dat)
    offending = deck.lines().index("SREC NO 2 BAD 7") + 1

    # Exact record-level attribution via source_map.
    msg = Message(12110, "bad param", True, line=offending, file=dat)
    _attach_sources([msg], dat, sources=deck.source_map())
    assert msg.source == "second in lib.py:42"
    assert msg.context is not None
    assert f"> {offending}" in msg.context
    assert "SREC NO 2 BAD 7" in msg.context

    result = Result(dat, 1, "", [msg])
    assert "SREC NO 2 BAD 7" in result.summary()
    assert "SREC NO 2 BAD 7" not in result.summary(context=False)

    # Without source_map, falls back to block trace comment.
    msg2 = Message(12110, "bad param", True, line=offending, file=dat)
    _attach_sources([msg2], dat)
    assert msg2.source == "block_fn in lib.py:1"


def test_model_run_precheck_and_signature_parity(tmp_path):
    model = Model()
    model.add("AQUA", Record("SREC", [("NO", 1), ("MNO", 99)]))
    with pytest.raises(CheckError) as exc:
        model.run(tmp_path / "broken.dat")
    assert exc.value.problems
    assert not (tmp_path / "broken.dat").exists()

    run_params = set(inspect.signature(run_deck).parameters) - {"dat", "sources"}
    model_run_params = set(inspect.signature(Model.run).parameters) - {
        "self",
        "dat",
        "precheck",
    }
    assert model_run_params == run_params


def test_advisories_handle_sar_plain_metres_and_explicit_mm():
    deck = Deck(trace=False)
    aqua = deck.block("AQUA", "Sections")
    aqua.add(
        Record("SREC", [("NO", 1), ("H", Q(0.6, "mm")), ("HO", Q(0.2, "mm"))]),
        Record("SREC", [("NO", 2), ("H", Q(0.6, "m")), ("B", Q(0.3, "m"))]),
    )
    mesh = deck.block("SOFIMSHC", "System")
    # Plain SAR T=0.25 is metres in SOFiSTiK's .err spec and must NOT be flagged.
    mesh.add(Record("SAR", [("NO", 1), ("T", 0.25)]))
    # Explicit Q(0.25, "mm") (as Model.area(thickness=0.25) emits) MUST be flagged.
    mesh.add(Record("SAR", [("NO", 2), ("T", Q(0.25, "mm"))]))
    elems = deck.block("SOFIMSHA", "Elements")
    elems.add(Record("QUAD", [("NO", 1), ("T", Q(0.3, "mm")), ("T1", Q(0.2, "mm"))]))
    loads = deck.block("SOFILOAD", "Loads")
    loads.add(Record("LC", [("NO", 1)]))

    notes = advisories(deck)
    mag = [(n.module, n.record, n.message) for n in notes if n.kind == "magnitude"]
    assert len(mag) == 5
    assert any(m == "SOFIMSHC" and "T=0.25 mm" in msg for m, _, msg in mag)
    assert any(m == "SOFIMSHA" and "T1=0.2 mm" in msg for m, _, msg in mag)
    assert any(m == "AQUA" and "HO=0.2 mm" in msg for m, _, msg in mag)
    assert any(n.kind == "workflow" for n in notes)

    deck.block("ASE", "Analysis")
    assert not any(n.kind == "workflow" for n in advisories(deck))


def test_typo_hints_without_bindings():
    spec = CommandSpec(
        "SPT",
        params=(ParamSpec("NO", "int"), ParamSpec("FIX", "kw"), ParamSpec("FIXA", "kw")),
    )
    with pytest.raises(TypeError, match="did you mean 'fix'"):
        build(spec, (1,), {"fixx": "PPMX"})

    with pytest.raises(ValueError, match="did you mean 'uniaxial'"):
        _choice("uniaxal", {"uniaxial": "UNIA", "biaxial": "BIAX"}, "forces")


def test_view_summary_marks_unstated_default_gravity():
    deck = Deck(header="No GDIR", trace=False)
    mesh = deck.block("SOFIMSHC", "System")
    mesh.add(Record("SYST", [("TYPE", "3D")]))
    text = deck_summary(deck)
    assert "Gravity: +z (SOFiSTiK default, not stated)" in text
