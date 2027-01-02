"""Tests for the SOFiSTiK runner.

The parsing and traceability tests use fixtures and run anywhere. The
end-to-end tests need a local SOFiSTiK installation and are skipped without
one.
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "examples"))

from bearskin.emit import Deck, Record  # noqa: E402
from bearskin.model import Model  # noqa: E402
from bearskin.modules import aqua  # noqa: E402
from bearskin.run import (  # noqa: E402
    ENV_VAR,
    Message,
    Result,
    SofistikError,
    SofistikNotFound,
    _attach_sources,
    _glob_installs,
    _licence_problem,
    _parse_console,
    _parse_positions,
    _parse_protocol,
    _read_messages,
    find_sofistik,
    run,
    start,
)
from bearskin.stamp import StaleResults  # noqa: E402
from bearskin.values import Kw  # noqa: E402

POSITIONS = (
    '{"errornumber":12110,"line":6,"isError":true,"position":'
    '{"filename":"C:\\\\work\\\\beam.dat","taskid":0,"line":18,'
    '"text":"Improper name of item at position 3\\nHint: check the manual"}}\n'
    '{"errornumber":9,"line":7,"isError":false,"position":'
    '{"filename":"C:\\\\work\\\\beam.dat","taskid":0,"line":20,"text":"a warning"}}\n'
)

CONSOLE = """   +++++ error no. 12110 ; input line:    6
   Improper name of item (or literal not allowed) at position 10
   Hint: This may be caused by a change of the structure of this record

    +++++    1 errors and    0 warnings +++++
"""

# Cut from real protocols: one clean run's warnings, and one failed run.
PROTOCOL = """   *** Start: Program Calculation - Version 2027-0.0.139
   *** Start: Program aqua :  Cross-Section & Material
   TIME NEEDED         0 SECONDS, TOTAL         0 SECONDS
   *** Start: Program ase :  Analysis
   load case     1
   +++++ warning no.  2055 in program RLAS ; input line:    8
   Load-copying 12- no loads found for loadcase 1
   
   *** Start: Program beam :  Design
   +++++ warning no.    68 in program readModel
   The design element DSLN 1 does not contain all necessary design sections.
   +++++ warning no.    15 in program readSuperpositionLoadcases
   The limited redistribution is deactivated.
   TIME NEEDED         1 SECONDS, TOTAL         1 SECONDS
   *** Start: Program aqua
   +++++ error no. 12110 ; input line:    5
   Improper name of item (or literal not allowed) at position 3
    +++++    1 errors and    0 warnings +++++
   *** Process canceled, error detected!
"""

UNLICENSED = """   *** Start: Program AQUA urs:1 $ Cross-Section & Material
   SOFiSTiK 2027-0.0.139    AQUA   - GENERAL SECTIONS
 Licensing problem!
 No CodeMeter with valid license for SOFiSTiK found -  (200)
 1 server searched
   *** Process canceled, error detected!
"""

has_sofistik = True
try:
    find_sofistik()
except SofistikNotFound:
    has_sofistik = False

needs_sofistik = pytest.mark.skipif(
    not has_sofistik, reason="no local SOFiSTiK installation"
)


# -- parsing --------------------------------------------------------------


def test_positions_use_the_dat_line_not_the_listing_line():
    messages = list(_parse_positions(POSITIONS))
    # Top-level "line" counts the echoed listing; position.line is the .dat.
    assert [m.line for m in messages] == [18, 20]
    assert [m.number for m in messages] == [12110, 9]
    assert [m.is_error for m in messages] == [True, False]
    assert messages[0].file == Path("C:\\work\\beam.dat")


def test_a_malformed_positions_line_is_reported_not_swallowed():
    with pytest.raises(ValueError, match="cannot parse"):
        list(_parse_positions("{not json}\n"))


def test_console_output_is_the_fallback_when_the_json_file_is_missing():
    messages = list(_parse_console(CONSOLE, Path("beam.dat")))
    assert len(messages) == 1
    assert messages[0].number == 12110
    assert messages[0].line == 6
    assert "Improper name" in messages[0].text


def test_the_protocol_holds_the_warnings_of_a_clean_run():
    messages = list(_parse_protocol(PROTOCOL, Path("beam.prt")))
    assert [(m.number, m.is_error) for m in messages] == [
        (2055, False), (68, False), (15, False), (12110, True)]
    # The summary line "1 errors and 0 warnings" is not a message.


def test_a_protocol_message_names_its_program_and_not_a_dat_line():
    first, second, *_ = _parse_protocol(PROTOCOL, Path("beam.prt"))
    # "input line: 8" counts the program's listing, not the .dat.
    assert first.line is None
    assert first.program == "ase : Analysis"
    assert first.text == "in RLAS\nLoad-copying 12- no loads found for loadcase 1"
    assert second.program == "beam : Design"
    assert str(second).startswith("beam.prt [beam : Design]: warning 68")


def test_the_protocol_is_read_when_there_is_no_positions_file(tmp_path):
    dat = tmp_path / "beam.dat"
    dat.with_suffix(".prt").write_text(PROTOCOL, encoding="cp1252")
    positions = dat.with_suffix(".error_positions")
    assert len(_read_messages(positions, "", dat)) == 4

    positions.write_text("\ufeff" + POSITIONS, encoding="utf-8")
    # The error is in both files and counted once, with its .dat line.
    messages = _read_messages(positions, "", dat)
    assert [(m.number, m.line) for m in messages] == [
        (2055, None), (68, None), (15, None), (12110, 18), (9, 20)]

    dat.with_suffix(".prt").unlink()
    assert [m.number for m in _read_messages(positions, "", dat)] == [12110, 9]


def test_an_error_without_an_input_line_is_not_lost(tmp_path):
    """SOFiSTiK gives a position to the warning and none to the error."""
    dat = tmp_path / "tube.dat"
    dat.with_suffix(".prt").write_text("""\
   *** Start: Program aqua :  Sections
   +++++ error no. 10474 in program aqustopo
   Section  1: Dimension of  99999 mm
   exceed the permissible maximum thickness
   +++++ warning no.   137 in program AQTOVA
   Section  1: Very short strokes in polygon
   +++++ warning no.   137 in program AQTOVA
   Section  2: Very short strokes in polygon
   TIME NEEDED         5 SECONDS, TOTAL         5 SECONDS
""", encoding="cp1252")
    positions = dat.with_suffix(".error_positions")
    positions.write_text(
        '{"errornumber":137,"line":12,"isError":false,"position":{"filename":"tube.dat",'
        '"line":10,"text":"Section  2: Very short strokes in polygon"}}\n', encoding="utf-8")
    messages = _read_messages(positions, "", dat)
    assert [(m.number, m.is_error, m.line) for m in messages] == [
        (10474, True, None), (137, False, None), (137, False, 10)]
    assert messages[0].program == "aqua : Sections"


def test_a_missing_licence_is_an_error_and_says_so():
    (message,) = _licence_problem(UNLICENSED, Path("beam.dat"))
    assert message.is_error
    assert str(message).startswith("beam.dat: error 0: licensing problem: No CodeMeter")
    assert list(_licence_problem(CONSOLE, Path("beam.dat"))) == []


# -- traceability ---------------------------------------------------------


def test_a_reported_line_is_traced_back_to_the_python_that_wrote_it(tmp_path):
    deck = Deck(trace=True)
    first = deck.block("AQUA", "Materials")
    first.source = "make_materials() in library.py"
    first.add(aqua.conc(no=1, type=Kw("C"), fcn=30))
    second = deck.block("AQUA", "Sections")
    second.source = "make_section() in library.py"
    second.add(Record("SREC", [("NO", 2), ("NOSUCH", 7)]))

    dat = tmp_path / "probe.dat"
    deck.write(dat)
    offending = deck.lines().index("SREC NO 2 NOSUCH 7") + 1

    messages = [Message(12110, "bad", True, line=offending, file=dat)]
    _attach_sources(messages, dat)
    assert messages[0].source == "make_section() in library.py"
    assert messages[0].context is not None
    assert f"> {offending}" in messages[0].context
    assert "SREC NO 2 NOSUCH 7" in messages[0].context
    result = Result(dat, 1, "", messages)
    assert "SREC NO 2 NOSUCH 7" in result.summary()
    assert "SREC NO 2 NOSUCH 7" not in result.summary(context=False)


def test_source_map_attributes_exact_record_lines(tmp_path):
    deck = Deck(trace=True)
    block = deck.block("AQUA", "Materials")
    block.source = "block_fn in lib.py:1"
    r1 = aqua.conc(no=1, type=Kw("C"), fcn=30)
    r1.source = "first_mat in lib.py:10"
    r2 = Record("SREC", [("NO", 2), ("NOSUCH", 7)], source="bad_sec in lib.py:42")
    block.add(r1, r2)

    dat = tmp_path / "exact.dat"
    deck.write(dat)
    offending = deck.lines().index("SREC NO 2 NOSUCH 7") + 1

    messages = [Message(12110, "bad", True, line=offending, file=dat)]
    _attach_sources(messages, dat, sources=deck.source_map())
    assert messages[0].source == "bad_sec in lib.py:42"


def test_model_run_precheck_raises_before_spawning_sofistik(tmp_path):
    from bearskin.check import CheckError

    model = Model()
    model.add("AQUA", Record("SREC", [("NO", 1), ("MNO", 99)]))
    with pytest.raises(CheckError) as exc:
        model.run(tmp_path / "broken.dat")
    assert exc.value.problems
    assert not (tmp_path / "broken.dat").exists()


def test_a_model_names_the_calling_function_without_being_told():
    def make_beam() -> Model:
        model = Model(trace=True)
        model.concrete("C30", grade="30")
        return model

    trace = make_beam().deck().lines()[0]
    assert trace.startswith("$ generated by make_beam in test_run.py:")


def test_trace_is_off_when_the_deck_asks_for_it():
    model = Model(trace=False)
    model.concrete("C30", grade="30")
    assert not any(l.startswith("$ generated by") for l in model.deck().lines())


def test_trace_skips_nested_bearskin_helpers_and_names_exact_line():
    def configure() -> tuple[Model, int]:
        model = Model(trace=True)
        frame = inspect.currentframe()
        assert frame is not None
        line = frame.f_lineno + 1
        model.beam.control(moment_smoothing=True)
        return model, line

    model, line = configure()
    assert model.deck().lines()[0] == f"$ generated by configure in test_run.py:{line}"


# -- results --------------------------------------------------------------


def test_a_run_with_errors_is_not_ok():
    result = Result(Path("x.dat"), 1, "", list(_parse_positions(POSITIONS)))
    assert not result.ok
    assert len(result.errors) == 1
    assert len(result.warnings) == 1


def test_a_clean_run_is_ok():
    assert Result(Path("x.dat"), 0, "", []).ok


def test_raise_for_status_carries_the_result():
    result = Result(Path("x.dat"), 1, "", list(_parse_positions(POSITIONS)))
    with pytest.raises(SofistikError) as info:
        result.raise_for_status()
    assert info.value.result is result
    assert "12110" in str(info.value)


# -- discovery ------------------------------------------------------------


def test_the_environment_variable_wins(tmp_path, monkeypatch):
    fake = tmp_path / "sps.exe"
    fake.write_text("")
    monkeypatch.setenv(ENV_VAR, str(tmp_path))
    assert find_sofistik() == fake


def test_a_bad_environment_variable_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(tmp_path / "nowhere"))
    with pytest.raises(SofistikNotFound, match=ENV_VAR):
        find_sofistik()


def test_running_a_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        run(tmp_path / "nope.dat")


# -- end to end -----------------------------------------------------------


@needs_sofistik
def test_the_reference_model_runs_clean(tmp_path):
    import continuous_beam

    dat = tmp_path / "beam.dat"
    continuous_beam.build().deck().write(dat)
    result = run(dat, echo=False, timeout=600)

    assert result.ok, result.summary()
    assert result.cdb is not None and result.cdb.is_file()
    assert result.listing is not None and result.listing.is_file()


@needs_sofistik
def test_a_started_run_can_be_cancelled(tmp_path):
    import continuous_beam

    dat = tmp_path / "beam.dat"
    continuous_beam.build().deck().write(dat)
    running = start(dat, echo=False)
    running.cancel()
    result = running.wait(timeout=60)

    assert running.cancelled
    assert not result.ok


@needs_sofistik
def test_a_broken_deck_reports_the_error_against_its_python_source(tmp_path):
    deck = Deck(trace=True)
    good = deck.block("AQUA", "Materials")
    good.source = "make_materials() in library.py"
    good.add(aqua.norm(dc="EN", ndc="199x-200x"), aqua.conc(no=1, type=Kw("C"), fcn=30))
    bad = deck.block("AQUA", "Sections")
    bad.source = "make_section() in library.py"
    bad.add(Record("SREC", [("NO", 2), ("H", 800), ("NOSUCH", 7)]))

    dat = tmp_path / "broken.dat"
    deck.write(dat)
    result = run(dat, echo=False, timeout=300)

    assert not result.ok
    assert result.errors
    assert result.errors[0].source == "make_section() in library.py"


@needs_sofistik
def test_a_failed_run_names_an_error_without_an_input_line(tmp_path):
    model = Model()
    model.code("EN", "199X-200X")
    # AQUA does not take VD for a tube, and reports it for the finished section.
    model.profile_section("CHS 200x10", material=model.steel(grade="S355"), vd=300)
    result = model.run(tmp_path / "tube.dat", echo=False, timeout=300)
    assert not result.ok
    assert [m.number for m in result.errors] == [10474]


@needs_sofistik
def test_check_raises_on_a_broken_deck(tmp_path):
    dat = tmp_path / "broken.dat"
    deck = Deck(trace=False)
    deck.block("AQUA", "x").add(Record("SREC", [("NO", 1), ("NOSUCH", 7)]))
    deck.write(dat)
    with pytest.raises(SofistikError):
        run(dat, echo=False, check=True, timeout=300)


def _hea_cantilever(factor: float = 1.0) -> Model:
    model = Model(header="Br\u00fccke")
    model.code("EN", "199X-200X")
    steel = model.steel(grade="S355")
    hea = model.profile_section("HEA 200", material=steel)
    model.system("spatial", gravity="-z")
    model.line(model.point(0, fix="fixed"), model.point(5), section=hea)
    model.load_case(
        model.action("G"), "Eigengewicht Br\u00fccke \u03b3", dead_load_factor=factor
    )
    model.analyse()
    return model


@needs_sofistik
@pytest.mark.parametrize("sps", _glob_installs(), ids=lambda path: path.parent.name[-4:])
def test_a_rolled_profile_runs_in_every_installed_release(tmp_path, sps):
    """A rolled section, a title outside ASCII, and a run that then fails."""
    dat = tmp_path / "hea.dat"
    result = _hea_cantilever().run(dat, sofistik=sps, echo=False, timeout=300)
    assert result.ok, result.summary()
    with result.database(install=sps.parent) as db:
        [case] = db.records("CLC_CTRL", 1)
        assert "'Eigengewicht Br\u00fccke \u03b3'" in db.summary()
    # EN 10365: 53.8 cm2, and steel at 78.5 kN/m3, over 5 m.
    assert abs(case["rz"]) == pytest.approx(53.8e-4 * 78.5 * 5, rel=0.01)

    broken = _hea_cantilever(2.0)
    broken.raw("AQUA", "SREC NO ABC XX YY")
    failed = broken.run(dat, sofistik=sps, echo=False, timeout=300)
    assert not failed.ok
    with pytest.warns(StaleResults, match="earlier run"):
        failed.database(install=sps.parent).close()


# -- handing results to a reader ------------------------------------------


class _FakeReader:
    """Stands in for whatever CDB reader the user supplies."""

    def __init__(self, path):
        self.path = path
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        return False


def test_open_passes_the_cdb_path_to_the_given_reader(tmp_path):
    cdb = tmp_path / "x.cdb"
    result = Result(tmp_path / "x.dat", 0, "", [], {"cdb": cdb})
    with result.open(_FakeReader) as reader:
        assert reader.path == cdb
    assert reader.closed


def test_open_says_so_when_there_is_no_database(tmp_path):
    result = Result(tmp_path / "x.dat", 1, "", [])
    with pytest.raises(FileNotFoundError, match="no results database"):
        result.open(_FakeReader)


def test_the_database_reader_loads_nothing_of_sofistik_until_used():
    # bearskin ships its own reader (bearskin.cdb) and nothing of SOFiSTiK's:
    # the DLL and sofistik_daten.py come from the installation, and only when
    # a database is opened. A fresh process, because another test may have
    # opened one already.
    import subprocess
    import sys

    code = (
        "import sys, bearskin, bearskin.cdb, bearskin.run;"
        "assert bearskin.cdb._LOADED == {};"
        "assert not [m for m in sys.modules if 'sofistik' in m.lower()]"
    )
    subprocess.run([sys.executable, "-c", code], check=True)

def test_the_cases_without_equilibrium_come_from_warning_191():
    from pathlib import Path

    from bearskin.run import Message, Result

    result = Result(Path("x.dat"), 0, "", messages=[
        Message(191, "No equilibrium found in the nonlinear analysis in loadcase 509", False),
        Message(191, "No equilibrium found in the nonlinear analysis in loadcase 103", False),
        Message(191, "No equilibrium found in the nonlinear analysis in loadcase 509", False),
        Message(475, "You can limit the tolerance to real 0.2 kN", False),
    ])
    assert result.unconverged == [103, 509]
