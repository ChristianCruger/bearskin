"""Whether results on disk are known to belong to the model as it is now."""

from __future__ import annotations

import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from bearskin import stamp
from bearskin.emit import Deck, Record
from bearskin.run import (
    Result,
    Running,
    SofistikNotFound,
    _read_deck,
    find_sofistik,
    run,
)

try:
    find_sofistik()
    HAVE_SOFISTIK = True
except SofistikNotFound:
    HAVE_SOFISTIK = False

needs_sofistik = pytest.mark.skipif(not HAVE_SOFISTIK, reason="needs SOFiSTiK")


def _deck(load: float = 1.0, *, trace: bool = False, header: str | None = None) -> str:
    deck = Deck(header=header, trace=trace)
    deck.block("SOFILOAD", "Loads").add(Record("NODE", ((None, 1), ("P1", load))))
    return deck.render()


def test_the_digest_sees_the_model_and_not_the_comments():
    plain = stamp.digest(_deck())
    assert stamp.digest(_deck(2.0)) != plain
    assert stamp.digest(_deck(trace=True, header="Bridge, rev. B")) == plain
    assert stamp.digest(_deck().replace("\r\n", "\n\n")) == plain


def test_a_record_that_only_looks_like_a_comment_counts():
    """``$(NAME)`` is a variable and ``$$`` continues a record."""
    for line in ("$(CASE) 1", "$$ P1 2"):
        assert stamp.digest(line) != stamp.digest("")


def test_results_are_current_until_the_model_changes(tmp_path):
    cdb = tmp_path / "out.cdb"
    cdb.write_bytes(b"results")
    now, later = stamp.digest(_deck()), stamp.digest(_deck(2.0))
    stamp.write(now, cdb)
    assert stamp.compare(now, cdb).state == "current"
    assert stamp.compare(now, tmp_path / "out.dat").state == "current"
    assert stamp.compare(later, cdb).state == "stale"


def test_what_the_stamp_cannot_say_is_unknown(tmp_path):
    cdb, deck = tmp_path / "out.cdb", stamp.digest(_deck())
    assert "no out.cdb" in stamp.compare(deck, cdb).note

    cdb.write_bytes(b"results")
    assert "on record" in stamp.compare(deck, cdb).note

    stamp.write(deck, cdb)
    time = cdb.stat().st_mtime_ns + 5_000_000_000
    os.utime(cdb, ns=(time, time))  # same size, written by something else
    for found in (stamp.compare(deck, cdb), stamp.compare("other", cdb)):
        assert found.state == "unknown" and "has changed" in found.note

    stamp.stamp_path(cdb).write_text("[]")
    assert stamp.compare(deck, cdb).state == "unknown"


def _finished(code: int, dat: Path, deck: str | None) -> Running:
    process = subprocess.Popen(
        [sys.executable, "-c", f"raise SystemExit({code})"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    return Running(dat, process, deck=deck, database=dat.with_suffix(".cdb"))


@pytest.mark.parametrize(("code", "deck", "stamped"), [
    (0, "digest", True),
    (1, "digest", False),
    (0, None, False),  # a partial run
])
def test_only_a_complete_run_that_succeeds_is_stamped(tmp_path, code, deck, stamped):
    dat = tmp_path / "out.dat"
    dat.write_text("")
    dat.with_suffix(".cdb").write_bytes(b"results")
    _finished(code, dat, deck).wait()
    assert stamp.stamp_path(dat).is_file() is stamped


def test_the_results_of_a_script_are_found_by_its_stamp_or_its_name(tmp_path):
    script, other = tmp_path / "bridge.py", tmp_path / "other.py"
    for name, made_by in (("out", script), ("theirs", other)):
        (tmp_path / f"{name}.cdb").write_bytes(b"results")
        stamp.write("digest", tmp_path / f"{name}.cdb", made_by)
    assert stamp.find(script, "bridge", [tmp_path, tmp_path]) == [tmp_path / "out.cdb"]

    usual = tmp_path / "bridge.cdb"
    usual.write_bytes(b"results")  # run in SOFiSTiK itself: no stamp
    assert set(stamp.find(script, "bridge", [tmp_path])) == {tmp_path / "out.cdb", usual}
    stamp.write("digest", usual, other)
    assert stamp.find(script, "bridge", [tmp_path]) == [tmp_path / "out.cdb"]


def test_a_run_that_does_not_complete_still_names_its_script(tmp_path):
    cdb, script = tmp_path / "out.cdb", tmp_path / "bridge.py"
    stamp.write(None, cdb, script)
    cdb.write_bytes(b"half")
    assert stamp.find(script, "bridge", [tmp_path]) == [cdb]
    assert "on record" in stamp.compare("digest", cdb).note


SPS = """
import pathlib, sys
args = sys.argv[1:]
if "-Q" not in args:
    # SOFiSTiK 2026 and 2027: the first of several, without its folder.
    name = next((a[5:] for a in args if a.startswith("-cdb:")), args[-1])
    name = pathlib.Path(name.strip('"')).name
    path = pathlib.Path(name).with_suffix(".cdb")
    path.write_bytes((path.read_bytes() if path.is_file() else b"") + b"results")
"""


@pytest.fixture
def sps(tmp_path, monkeypatch):
    """Runs through ``start`` with a stand-in that only writes the database."""
    real = subprocess.Popen
    monkeypatch.setattr(
        subprocess, "Popen",
        lambda argv, **kwargs: real([sys.executable, "-c", SPS, *argv[1:]], **kwargs),
    )
    (tmp_path / "out.dat").write_text(_deck())

    def go(**kwargs) -> Result:
        return run(tmp_path / "out.dat", sofistik="sps", script=tmp_path / "m.py", **kwargs)

    return go


def _state(folder: Path, name: str = "out") -> str:
    return stamp.compare(stamp.digest(_deck()), folder / f"{name}.cdb").state


def test_a_run_stamps_the_database_it_wrote(tmp_path, sps):
    assert sps().ok and _state(tmp_path) == "current"
    # SOFiSTiK too takes what follows the last dot for an extension.
    sps(cdb="case_1.5")
    assert _state(tmp_path, "case_1") == "current"
    assert stamp.find(tmp_path / "m.py", "m", [tmp_path]) == [
        tmp_path / "case_1.cdb", tmp_path / "out.cdb",
    ]


@pytest.mark.parametrize("partial", [
    {"urs": 2}, {"extra_args": ["-URS:2"]}, {"extra_args": ["-Q"]},
])
def test_a_run_that_is_not_complete_voids_the_stamp(tmp_path, sps, partial):
    sps()
    sps(**partial)
    assert _state(tmp_path) == "unknown"


def test_a_stamp_that_cannot_be_written_does_not_fail_the_run(tmp_path, sps):
    stamp.stamp_path(tmp_path / "out.cdb").mkdir()
    with pytest.warns(UserWarning, match="cannot be stamped"):
        assert sps().ok
    assert _state(tmp_path) == "unknown"


def test_a_path_that_is_no_file_is_unknown():
    assert stamp.compare("digest", Path(Path.cwd().anchor)).state == "unknown"


def test_a_stamp_read_while_it_is_written_is_read_again(tmp_path, monkeypatch):
    cdb, script = tmp_path / "out.cdb", tmp_path / "m.py"
    cdb.write_bytes(b"results")
    stamp.write("digest", cdb, script)
    path = stamp.stamp_path(cdb)
    whole = path.read_text()
    # The writer finishes while the reader waits.
    monkeypatch.setattr(stamp.time, "sleep", lambda seconds: path.write_text(whole))
    path.write_text("")
    assert stamp.find(script, "m", [tmp_path]) == [cdb]
    path.write_text(whole[:20])
    assert stamp.compare("digest", cdb).state == "current"


@needs_sofistik
def test_a_model_opens_its_own_results_and_warns_about_old_ones(tmp_path, recwarn):
    from bearskin.model import Model

    def build(load: float) -> Model:
        model = Model()
        model.code("EN", "199X-200X")
        concrete = model.concrete(grade="C30/37")
        section = model.section(height=500, width=300, material=concrete)
        model.system("spatial", gravity="-z")
        model.sofimshc.control(element_size=0.5)
        start = model.point(0.0, fix=["ux", "uy", "uz", "rx"])
        lines = model.lines([start, model.point(5.0, fix=["uy", "uz"])], section=section)
        case = model.load_case(model.action("Q"), "live")
        case.line_load(lines[0], "gravity", load)
        model.analyse()
        return model

    dat = tmp_path / "out.dat"
    result = build(10.0).run(dat, echo=False)
    assert result.ok, result.summary()
    for _ in range(2):  # reading the database does not make it unknown
        with build(10.0).database(dat) as db:
            assert db.load_cases() is not None
    assert not [w for w in recwarn if w.category is stamp.StaleResults]

    with pytest.warns(stamp.StaleResults, match="has changed since the run"):
        build(20.0).database(dat).close()

    with warnings.catch_warnings():
        warnings.simplefilter("error", stamp.StaleResults)
        with pytest.raises(stamp.StaleResults):
            build(20.0).database(dat)
    build(10.0).database(dat).close()  # the refused one was closed again

    assert run(dat, echo=False, urs=2).returncode == 0
    with pytest.warns(stamp.StaleResults, match="on record"):
        build(10.0).database(dat).close()


# -- the database of a Result ----------------------------------------------


def test_the_result_names_the_database_the_run_wrote(tmp_path, sps):
    """Not the one named after the deck, which holds another run."""
    assert sps().cdb == tmp_path / "out.cdb"
    assert sps(cdb="other.cdb").cdb == tmp_path / "other.cdb"
    assert sps(cdb="case_1.5").cdb == tmp_path / "case_1.cdb"


@pytest.mark.parametrize(("argument", "name"), [
    ("-cdb:third.cdb", "third"), ("-CDB:third", "third"), ("/cdb:third", "third"),
    ("-cdb=third", "third"), ("-cdb:sub/third", "third"), (r"-cdb:sub\third", "third"),
    ('-cdb:"the third.cdb"', "the third"), ("-cdb:", "out"),
])
def test_a_database_named_by_an_sps_argument_is_the_one_read(tmp_path, sps, argument, name):
    """The database of the same name in the folder is not the one it writes."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "third.cdb").write_bytes(b"another run")
    assert sps(extra_args=[argument]).cdb == tmp_path / f"{name}.cdb"
    assert _state(tmp_path, name) == "current"


def test_a_database_named_twice_is_refused(tmp_path, sps):
    for arguments in ({"extra_args": ["-cdb:a", "-cdb:b"]},
                      {"cdb": "a", "extra_args": ["-cdb:b"]}):
        with pytest.raises(ValueError, match="more than once: a, b"):
            sps(**arguments)
    assert not list(tmp_path.glob("*.cdb"))


def test_results_a_run_did_not_touch_come_with_a_warning(tmp_path, sps):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        sps().open(str)
    with pytest.warns(stamp.StaleResults, match="did not change out.cdb"):
        assert sps(extra_args=["-Q"]).open(str)


def test_a_result_warns_when_a_later_run_has_replaced_it(tmp_path, sps):
    first = sps()
    second = sps()
    with pytest.warns(stamp.StaleResults, match="has changed since the run"):
        first.open(str)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        second.open(str)
        second.open(str)


def test_waiting_again_does_not_stamp_the_results_of_a_later_run(tmp_path):
    dat = tmp_path / "out.dat"
    dat.write_text("")
    cdb = dat.with_suffix(".cdb")
    cdb.write_bytes(b"results")
    running = _finished(0, dat, "digest")
    result = running.wait()
    cdb.write_bytes(b"another run")
    assert running.wait() is result
    assert stamp.compare("digest", cdb).state == "unknown"


@needs_sofistik
def test_sofistik_writes_the_database_the_result_names(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "other.cdb").write_bytes(b"another run")
    dat = tmp_path / "out.dat"
    dat.write_text("+PROG AQUA urs:1\nHEAD\nNORM EN 199X-200X\nCONC 1 C 30\nEND\n")
    result = run(dat, extra_args=["-cdb:sub/other"])
    assert result.ok, result.summary()
    assert result.cdb == tmp_path / "other.cdb"
    assert [path.name for path in tmp_path.glob("*.cdb")] == ["other.cdb"]


@pytest.mark.parametrize("code", [0, 1])
def test_results_after_a_failed_run_come_with_a_warning(tmp_path, code):
    dat = tmp_path / "out.dat"
    dat.write_text("")
    dat.with_suffix(".cdb").write_bytes(b"an earlier run")
    result = _finished(code, dat, "digest").wait()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert result.open(lambda path: path) == tmp_path / "out.cdb"
    assert [w.category for w in caught] == [stamp.StaleResults] * code
    assert all(w.filename == __file__ for w in caught)


def test_a_deck_with_letters_outside_ascii_is_current(tmp_path, sps):
    deck = Deck(trace=False)
    deck.block("SOFILOAD", "Br\u00fccke").add(Record("LC", ((None, 1), ("TITL", "\u03b3 \u0141"))))
    deck.write(tmp_path / "out.dat")
    sps()
    digest = stamp.digest(deck.render())
    assert stamp.compare(digest, tmp_path / "out.cdb").state == "current"


def test_a_deck_from_teddy_is_read_in_its_own_encoding(tmp_path):
    dat = tmp_path / "out.dat"
    for encoding in ("utf-8", "utf-8-sig", "cp1252"):
        dat.write_text("HEAD Br\u00fccke", encoding=encoding)
        assert _read_deck(dat) == "HEAD Br\u00fccke"
