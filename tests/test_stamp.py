"""Whether results on disk are known to belong to the model as it is now."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from bearskin import stamp
from bearskin.emit import Deck, Record
from bearskin.run import Running, SofistikNotFound, find_sofistik, run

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
    import subprocess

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

    assert run(dat, echo=False, urs=2).returncode == 0
    with pytest.warns(stamp.StaleResults, match="on record"):
        build(10.0).database(dat).close()
