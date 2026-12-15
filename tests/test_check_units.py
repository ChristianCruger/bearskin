"""Pure unit tests for unit validation with synthetic CommandSpec tables.

This module imports no generated layer-2 bindings, so it collects and runs
even when no SOFiSTiK installation is present.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bearskin.cadinp import CommandSpec, ParamSpec  # noqa: E402
from bearskin.check import _expected_dimensions, check  # noqa: E402
from bearskin.emit import Block, Deck, Record  # noqa: E402
from bearskin.errfile import EXPLICIT_UNITS, UNITS, unit_name  # noqa: E402
from bearskin.values import List, Q  # noqa: E402


def _synthetic_deck(
    monkeypatch: pytest.MonkeyPatch,
    spec: dict[str, CommandSpec],
    *records: Record,
    module: str = "SYNTH",
) -> Deck:
    monkeypatch.setitem(sys.modules["bearskin.check"]._SPECS, module, spec)
    return Deck(blocks=[Block(module, body=list(records))])


def test_nested_list_and_tuple_items_are_validated(monkeypatch: pytest.MonkeyPatch):
    spec = {
        "ITEM": CommandSpec(
            "ITEM",
            (ParamSpec("VAL", "float", "m", unit_code="1001"),),
        )
    }
    deck = _synthetic_deck(
        monkeypatch,
        spec,
        Record("ITEM", [("VAL", List(Q(1, "m"), List(Q(2, "badunit"), [Q(3, "kN")])))]),
    )
    problems = check(deck)
    assert [p.kind for p in problems] == ["unit", "unit"]
    assert "unknown CADINP unit 'badunit'" in problems[0].message
    assert "VAL expects m, got 'kN'" in problems[1].message


def test_temperature_gradient_and_curvature_share_label_but_not_family(
    monkeypatch: pytest.MonkeyPatch,
):
    spec = {
        "GRAD": CommandSpec(
            "GRAD",
            (
                ParamSpec("TEMP", "float", "degree/m", unit_code="7"),
                ParamSpec("IMP_TEMP", "float", "degree/m", unit_code="1235"),
                ParamSpec("CURV", "float", "degree/m", unit_code="19"),
                ParamSpec("IMP_CURV", "float", "degree/m", unit_code="1034"),
            ),
        )
    }
    good = _synthetic_deck(
        monkeypatch,
        spec,
        Record(
            "GRAD",
            [
                ("TEMP", Q(1, "F/in")),
                ("IMP_TEMP", Q(2, "F/in")),
                ("CURV", Q(0.1, "rad/m")),
                ("IMP_CURV", Q(0.2, "1/m")),
            ],
        ),
    )
    assert check(good) == []

    bad = _synthetic_deck(
        monkeypatch,
        spec,
        Record(
            "GRAD",
            [
                ("TEMP", Q(0.1, "rad/m")),
                ("IMP_TEMP", Q(0.1, "rad/m")),
                ("CURV", Q(1, "F/in")),
                ("IMP_CURV", Q(1, "F/in")),
            ],
        ),
    )
    problems = check(bad)
    assert [p.kind for p in problems] == ["unit"] * 4
    assert "TEMP expects degree/m, got 'rad/m'" in problems[0].message
    assert "IMP_TEMP expects degree/m, got 'rad/m'" in problems[1].message
    assert "CURV expects degree/m, got 'F/in'" in problems[2].message
    assert "IMP_CURV expects degree/m, got 'F/in'" in problems[3].message


def test_frequency_angular_velocity_and_twisting_velocity_are_distinct(
    monkeypatch: pytest.MonkeyPatch,
):
    spec = {
        "RATES": CommandSpec(
            "RATES",
            (
                ParamSpec("FREQ", "float", "Hz", unit_code="1250"),
                ParamSpec("WVEL", "float", "rad/sec", unit_code="1206"),
                ParamSpec("TVEL", "float", "1/msec", unit_code="1208"),
                ParamSpec("WACC", "float", "rad/sec2", unit_code="1207"),
                ParamSpec("TACC", "float", "1/msec2", unit_code="1209"),
            ),
        )
    }
    good = _synthetic_deck(
        monkeypatch,
        spec,
        Record(
            "RATES",
            [
                ("FREQ", Q(5, "Hz")),
                ("WVEL", Q(2, "rad/sec")),
                ("TVEL", Q(1, "1/msec")),
                ("WACC", Q(3, "rad/sec2")),
                ("TACC", Q(4, "1/msec2")),
            ],
        ),
    )
    assert check(good) == []

    bad = _synthetic_deck(
        monkeypatch,
        spec,
        Record(
            "RATES",
            [
                ("FREQ", Q(2, "rad/sec")),
                ("WVEL", Q(5, "Hz")),
                ("TVEL", Q(5, "Hz")),
                ("TVEL", Q(1, "1/sec")),
                ("WACC", Q(1, "1/msec2")),
                ("TACC", Q(1, "rad/sec2")),
            ],
        ),
    )
    problems = check(bad)
    assert [p.kind for p in problems] == ["unit"] * 6
    assert "FREQ expects Hz, got 'rad/sec'" in problems[0].message
    assert "WVEL expects rad/sec, got 'Hz'" in problems[1].message
    assert "TVEL expects 1/msec, got 'Hz'" in problems[2].message
    assert "TVEL expects 1/msec, got '1/sec'" in problems[3].message
    assert "WACC expects rad/sec2, got '1/msec2'" in problems[4].message
    assert "TACC expects 1/msec2, got 'rad/sec2'" in problems[5].message


def test_code_1029_is_not_globally_dimensionless(monkeypatch: pytest.MonkeyPatch):
    spec = {
        "REIN": CommandSpec(
            "REIN",
            (ParamSpec("AS", "float", "cm2 or cm2/m", unit_code="1029"),),
        )
    }
    good = _synthetic_deck(
        monkeypatch, spec, Record("REIN", [("AS", Q(5, "cm2"))]),
    )
    assert check(good) == []

    bad = _synthetic_deck(
        monkeypatch, spec, Record("REIN", [("AS", Q(4, "-"))]),
    )
    [problem] = check(bad)
    assert problem.kind == "unit"
    assert "AS expects cm2 or cm2/m, got '-'" in problem.message


def test_spec_with_only_unit_code_validates(monkeypatch: pytest.MonkeyPatch):
    spec = {
        "RAW": CommandSpec(
            "RAW",
            (
                ParamSpec("X", unit_code="1001"),
                ParamSpec("E", unit_code="0013"),
                ParamSpec("U", unit_code="9999"),
            ),
        )
    }
    good = _synthetic_deck(
        monkeypatch,
        spec,
        Record("RAW", [("X", Q(1, "m")), ("E", Q(50, "mm")), ("U", Q(2, "kN"))]),
    )
    assert check(good) == []

    bad = _synthetic_deck(
        monkeypatch,
        spec,
        Record("RAW", [("X", Q(1, "kN")), ("E", Q(1, "kN"))]),
    )
    problems = check(bad)
    assert [p.kind for p in problems] == ["unit", "unit"]
    assert "X expects m, got 'kN'" in problems[0].message
    assert "E expects m, got 'kN'" in problems[1].message


def test_nominal_weight_1091_and_1189_vs_strict_force_per_volume(
    monkeypatch: pytest.MonkeyPatch,
):
    spec = {
        "MATW": CommandSpec(
            "MATW",
            (
                ParamSpec("GAM", "float", "kN/m3", unit_code="1091"),
                ParamSpec("RHO", "float", "kg/m3", unit_code="1189"),
                ParamSpec("CP", "float", "kN/m3", unit_code="1097"),
                ParamSpec("DPZ", "float", "kN/m3", unit_code="1193"),
                ParamSpec("AIR", "float", "kg/m3", unit_code="1236"),
            ),
        )
    }
    good = _synthetic_deck(
        monkeypatch,
        spec,
        Record(
            "MATW",
            [
                ("GAM", Q(25, "kN/m3")),
                ("GAM", Q(2500, "kg/m3")),
                ("GAM", Q(150, "lb/ft3")),
                ("RHO", Q(2500, "kg/m3")),
                ("RHO", Q(25, "kN/m3")),
                ("CP", Q(1000, "kN/m3")),
                ("CP", Q(1, "MN/m3")),
                ("DPZ", Q(25, "kN/m3")),
                ("AIR", Q(1.25, "kg/m3")),
            ],
        ),
    )
    assert check(good) == []

    bad = _synthetic_deck(
        monkeypatch,
        spec,
        Record(
            "MATW",
            [
                ("GAM", Q(2.5, "t/m3")),
                ("GAM", Q(25000, "N/m3")),
                ("RHO", Q(2.5, "t/m3")),
                ("CP", Q(2500, "kg/m3")),
                ("DPZ", Q(2500, "kg/m3")),
                ("AIR", Q(0.0125, "kN/m3")),
            ],
        ),
    )
    problems = check(bad)
    assert [p.kind for p in problems] == ["unit"] * 6
    assert "GAM expects kN/m3, got 't/m3'" in problems[0].message
    assert "GAM expects kN/m3, got 'N/m3'" in problems[1].message
    assert "RHO expects kg/m3, got 't/m3'" in problems[2].message
    assert "CP expects kN/m3, got 'kg/m3'" in problems[3].message
    assert "DPZ expects kN/m3, got 'kg/m3'" in problems[4].message
    assert "AIR expects kg/m3, got 'kN/m3'" in problems[5].message


def test_explicit_0002_display_label_not_accepted_as_input_token(
    monkeypatch: pytest.MonkeyPatch,
):
    spec = {
        "DEFL": CommandSpec(
            "DEFL",
            (ParamSpec("EPCS", "float", "0.001", unit_code="2"),),
        )
    }
    good = _synthetic_deck(
        monkeypatch, spec, Record("DEFL", [("EPCS", Q(1, "o/oo"))]),
    )
    assert check(good) == []

    bad = _synthetic_deck(
        monkeypatch, spec, Record("DEFL", [("EPCS", Q(1, "0.001"))]),
    )
    [problem] = check(bad)
    assert problem.kind == "unit"
    assert "unknown CADINP unit '0.001'" in problem.message


def test_every_known_errfile_unit_code_maps_to_a_dimension():
    unmapped = []
    for table in (UNITS, EXPLICIT_UNITS):
        for code, label in table.items():
            param = ParamSpec("P", "float", unit_name(code) or label, unit_code=code)
            if _expected_dimensions("SYNTH", "CMD", param) is None:
                unmapped.append((code, label))
    assert unmapped == []
