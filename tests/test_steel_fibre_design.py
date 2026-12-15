"""The fibre concrete design model: a hand-built curve, a design, and REIQ.

``bemess.dat/english/steelfiberdesign.dat`` ships with SOFiSTiK 2027: the
strip of ``steel_fibre_concrete.dat`` as a C 35 with fibres and a
hand-built serviceability curve, designed by BEMESS for ULS and SLS, and
then analysed non-linearly twice with the ULS reinforcement (``REIQ LCR
1``). ``examples/steel_fibre_design.py`` rebuilds it.

**What it proves.** Both decks are run, and the displacements of every node
in the linear case 901 and the two non-linear cases 101 (``NSTR KSV SL``)
and 102 (``KSV ULD``) are read from the databases and compared to 0.001 mm.
Both runs must be clean. Each feature is measured by a run of the rebuild
without it:

* without the hand-built ``SSLA`` curve, case 101 deflects 12.27 mm instead
  of 12.06 mm. Case 102 does not move, because it runs on the ``ULD`` curve
  and the hand-built one is a serviceability curve;
* without ``REIQ LCR 1`` the strip has no reinforcement: case 101 deflects
  224 mm and the run fails.

**What it does not prove.** The SLS design (distribution 2) is not read by
any analysis, so nothing here compares it; nor the reinforcement areas
themselves, only the displacements they produce. The original's first
BEMESS block is left out of the rebuild, for the reason the example's
docstring gives with the runs that show it.
"""

from __future__ import annotations

import functools
import shutil

import pytest

from bearskin.check import check
from conftest import example_deck

import steel_fibre_design  # noqa: E402

ORIGINAL = example_deck("bemess.dat", "english", "steelfiberdesign.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the steel fibre design example",
)

TOLERANCE = 1e-6


@functools.cache
def _lines() -> tuple[str, ...]:
    return tuple(steel_fibre_design.build().deck().lines())


def test_the_curve_is_written_under_its_concrete_in_the_original_order():
    lines = list(_lines())
    start = lines.index("CONC NO 1 TYPE C FCN 35 FEQR 0.653 FEQT 0.408")
    assert lines[start + 1:start + 9] == [
        "SSLA EPS SERV SIG 1.0",
        "SSLA EPS 25.0 SIG 0.624",
        "SSLA EPS 3.5 SIG 0.998",
        "SSLA EPS 0.3 SIG 0.998",
        "SSLA EPS 0.07 SIG 3.21",
        "SSLA EPS 0 SIG 0",
        "SSLA EPS -2.25 SIG -43.0 TYPE SPL",
        "SSLA EPS -3.5 SIG -30.0",
    ]


def test_the_analyses_that_read_the_design_follow_it():
    blocks = [line.split(" $ ")[0] for line in _lines() if line.startswith("+PROG")]
    assert [block.split()[1] for block in blocks] == [
        "AQUA", "SOFIMSHA", "BEMESS", "SOFILOAD", "ASE", "BEMESS", "BEMESS",
        "ASE", "ASE",
    ]


def test_each_nonlinear_analysis_takes_the_ultimate_reinforcement():
    lines = list(_lines())
    assert lines.count("REIQ LCR 1") == 2


def test_the_deck_passes_its_own_checks():
    assert check(steel_fibre_design.build().deck()) == []


@needs_sofistik
def test_the_strip_deflects_as_the_original(tmp_path):
    from bearskin.cdb import Database
    from bearskin.run import run

    ours = tmp_path / "ours" / "ours.dat"
    ours.parent.mkdir(parents=True)
    ours.write_bytes(("\r\n".join(_lines()) + "\r\n").encode("ascii"))
    assert ORIGINAL is not None
    theirs = tmp_path / "theirs" / ORIGINAL.name
    theirs.parent.mkdir(parents=True)
    shutil.copy(ORIGINAL, theirs)

    for name, dat in (("ours", ours), ("theirs", theirs)):
        result = run(dat, echo=False)
        assert result.ok, f"{name} did not run clean:\n{result.summary()}"

    def uz(dat, case):
        with Database(dat.with_suffix(".cdb")) as db:
            frame = db.displacements(case)
        return dict(zip(frame["node"], frame["uz"]))

    for case in (901, 101, 102):
        reference = uz(theirs, case)
        mine = uz(ours, case)
        assert len(reference) == 24
        assert mine.keys() == reference.keys()
        for node, value in reference.items():
            assert mine[node] == pytest.approx(value, abs=TOLERANCE), (case, node)


@needs_sofistik
def test_an_analysis_continued_from_the_designed_one_follows_the_design(tmp_path):
    """Case 102 reads the design, so its block is written after BEMESS. A
    further step that starts from 102, and reads no design itself, must be
    written after it too; left in canonical order, ASE stops with error
    2074, primary load case not stored.

    The step carries no REIQ, and the run shows what that costs: the
    reinforcement does not come with the primary case, and the strip fails
    (errors 350 and 353). So the test asks only that the primary case is
    found. A step that needs the design writes designed_reinforcement
    again."""
    from bearskin.model import LoadCaseRef
    from bearskin.run import run

    model = steel_fibre_design.build()
    model.load_steps(
        103, of=[901], factors=[1.40], primary_case=LoadCaseRef(102),
        each=lambda: model.material_curves("ultimate_design"),
    )
    lines = list(model.deck().lines())
    assert lines.index('LC 103 TITL "Load step 1.4"') > lines.index('LC 102 TITL "1.40 ULS"')
    dat = tmp_path / "continued.dat"
    dat.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    result = run(dat, echo=False)
    numbers = {message.number for message in result.messages}
    assert 2074 not in numbers, result.summary()
    assert numbers & {350, 353}, "without REIQ the strip should fail"
