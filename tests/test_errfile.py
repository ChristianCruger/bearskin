"""Tests for the .err parser, against a fixture and the local SOFiSTiK install."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bearskin.errfile import find_err_files, parse, unit_name  # noqa: E402

from conftest import INSTALL  # noqa: E402
FIXTURE = ROOT / "tests" / "reference" / "mymod.err"

needs_install = pytest.mark.skipif(
    INSTALL is None, reason="no local SOFiSTiK installation"
)


def test_fixture_parses():
    module = parse(FIXTURE)
    command = module["MYCD"]
    assert [p.name for p in command.params] == ["NO", "TYPE", "VAL", "TITL"]
    assert [p.kind for p in command.params] == ["int", "kw", "float", "str"]
    assert command.params[1].enums == ["A", "B", "C"]
    assert command.params[2].unit == "1001"
    assert command.help.startswith("MYCD")


def test_unit_name_resolves_implicit_and_explicit_codes():
    assert unit_name("1001") == "m"
    assert unit_name("1011") == "mm"
    assert unit_name("1029") == "cm2 or cm2/m"
    assert unit_name("1090") == "N/mm2"
    assert unit_name("1200") == "degree"
    assert unit_name("1291") == "sec or Hz"
    assert unit_name("5") == "degree"
    assert unit_name("0005") == "degree"
    assert unit_name("117") == "N/mm"
    assert unit_name("0117") == "N/mm"
    assert unit_name("9999") is None
    assert unit_name(None) is None
    assert unit_name("") is None


def test_an_enum_line_that_points_at_another_command_lists_nothing():
    """"-*13 ->  OPT @CTRL" redirects; it does not say VAL takes OPT or CTRL.

    Read literally it hands the parameter two keywords that are not values at
    all, and bearskin.check then rejects every real one. The redirect target
    is a CTRL option, which this model does not carry, so the parameter is
    left with no list.
    """
    command = parse(FIXTURE)["MYCD"]
    assert command.get("VAL").enums == []
    assert command.get("TYPE").enums == ["A", "B", "C"]


def test_fixture_registers_alias_only_commands():
    module = parse(FIXTURE)
    assert module["HEAD"].params == []
    assert module["END"].params == []


@needs_install
def test_enum_positions_land_on_the_right_parameter():
    module = parse(INSTALL / "sofimshc.err")
    assert module["SPT"].get("REF").enums[:3] == ["PT", "PCYL", "PPOL"]
    assert module["SYST"].get("GDIR").enums[:3] == ["POSX", "POSY", "POSZ"]


@needs_install
def test_units_align_with_the_parameter_line_above():
    module = parse(INSTALL / "sofimshc.err")
    spt = module["SPT"]
    assert spt.get("X").unit == "1001"
    assert spt.get("NO").unit is None
    assert module["SLN"].get("DROT").unit == "0005"


@needs_install
def test_continuation_lines_extend_the_current_command():
    module = parse(INSTALL / "sofiload.err")
    line = module["LINE"]
    # P1..Z2 only appear on the -*0 continuation lines.
    assert line.get("P1") is not None
    assert line.get("Z2").unit == "1001"


@needs_install
def test_every_shipped_err_file_with_a_command_section_parses():
    empty = []
    for name, path in find_err_files(INSTALL).items():
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        has_section = any(line.startswith("-") for line in text.splitlines())
        module = parse(path)
        if not has_section:
            # Some .err files carry only diagnostic messages, no syntax.
            empty.append(name)
            continue
        assert module.commands, f"{name} produced no commands"
    assert "COMREL" in empty


@needs_install
def test_every_shipped_err_unit_code_resolves():
    # ASE.NSTR.CW carries "1926" in ase.err (a SOFiSTiK typo for 1026).
    known_typos = {("ASE", "NSTR", "CW"): "1926"}
    unresolved: list[tuple[str, str, str, str]] = []
    for name, path in find_err_files(INSTALL).items():
        module = parse(path)
        for cmd in module.commands.values():
            for param in cmd.public_params():
                if not param.unit or param.unit == "9999":
                    continue
                if param.unit_name is None:
                    if known_typos.get((name, cmd.name, param.name)) != param.unit:
                        unresolved.append((name, cmd.name, param.name, param.unit))
    assert unresolved == []
