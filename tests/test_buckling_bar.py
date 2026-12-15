"""The limit load reference model: ``ULTI`` against a SOFiSTiK benchmark.

``verification.dat/benchmarks.dat/be13/buckling_bar.dat`` ships with
SOFiSTiK 2027: a ten-metre cantilever, compressed at its tip, whose Euler
load is found by a buckling eigenvalue and again by a limit load iteration.

**What it proves.** The buckling factor, to the last printed digit, and the
whole summary table of the limit load iteration: all 49 steps, each one's
load case, load factor and verdict, exactly. The table is the iteration's
own record of how it got there, so a ``ULTI`` parameter that is read wrongly
moves a row of it. The displacements of the 38 steps before the first
divergence agree to the last printed digit too.

**What it compares more loosely, and why.** Past the first divergence the
bar is at its Euler load, the tangent stiffness is nearly singular, and
round-off decides the last digits. The converged displacements there agree
to 0.005 mm and 0.005 mrad -- the largest gap is 11.742 mm against 11.740 --
and the residual, the energy and the displacement of a step that did *not*
converge are not compared at all: they are the state of a diverging
iteration, and the original prints 3369999590 mm for one of them.

The rebuild writes the bar's nodes one by one where the original writes
``beam mesh 1 100 div 20``, so the node numbers differ; nothing compared
here names a node.
"""

from __future__ import annotations

import re
import shutil

import pytest

from bearskin.check import check
from conftest import example_deck
from reference_run import build_and_run

import buckling_bar  # noqa: E402

ORIGINAL = example_deck(
    "verification.dat", "benchmarks.dat", "be13", "buckling_bar.dat"
)

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the be13 buckling bar benchmark",
)

#: One row of ``Summary of the load step iterationen``: step, load case,
#: factor, iterations, residual and energy, the verdict, max_u and max_phi.
#: A diverged step can print ``*****`` that runs into the column before it,
#: so everything between the factor and the verdict is skipped.
ROW = re.compile(
    r"^\s+(\d+)\s+(\d+)\s+([-\d.]+)\s+.*?"
    r"(was convergent|was not convergent)\.\s*(.*?)\s*$"
)


def _blocks(lines: list[str]) -> list[str]:
    return [line.split(" $ ")[0] for line in lines if line.startswith("+PROG")]


def _body(lines: list[str], heading: str) -> list[str]:
    start = lines.index(heading)
    end = next(
        (at for at in range(start + 1, len(lines)) if lines[at].startswith("+PROG")),
        len(lines),
    )
    return [line for line in lines[start:end]
            if line.strip() and not line.startswith("$")]


# -- the deck itself ------------------------------------------------------


def test_the_three_analyses_are_three_blocks():
    assert _blocks(buckling_bar.build().deck().lines()) == [
        "+PROG AQUA urs:1",
        "+PROG SOFIMSHA urs:2",
        "+PROG SOFILOAD urs:3",
        "+PROG ASE urs:4",
        "+PROG ASE urs:5",
        "+PROG ASE urs:6",
    ]


def test_ulti_leads_the_limit_load_block():
    lines = buckling_bar.build().deck().lines()
    body = _body(lines, "+PROG ASE urs:6 $ Limit Load Iteration")
    assert body[2:] == [
        "ULTI 49 FAKE -0.0001 PRO 0.5",
        "SYST PROB TH3",
        "LC 101",
        "  LCC 901,902",
        "END",
    ]


def test_the_deck_passes_its_own_checks():
    assert check(buckling_bar.build().deck()) == []


# -- equivalence ----------------------------------------------------------


def _summary(erg) -> list[tuple[str, ...]]:
    """The summary rows, a non-convergent one cut to its first four fields."""
    text = erg.read_text(encoding="latin-1").splitlines()
    start = max(at for at, line in enumerate(text)
                if "Summary of the load step" in line)
    rows: list[tuple[str, ...]] = []
    for line in text[start + 1:]:
        found = ROW.match(line)
        if found is None:
            if rows:
                break
            continue
        step, case, factor, verdict, rest = found.groups()
        rows.append((step, case, factor, verdict)
                    + (tuple(rest.split()) if verdict == "was convergent" else ()))
    return rows


def _buckling_factor(erg) -> str:
    text = erg.read_text(encoding="latin-1")
    found = re.search(r"^\s+1\s+701\s+\S+\s+([\d.]+)\s*$", text, re.MULTILINE)
    assert found, "no buckling factor for load case 701"
    return found.group(1)


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    if ORIGINAL is None:
        pytest.skip("no local SOFiSTiK installation")
    from bearskin.run import run

    root = tmp_path_factory.mktemp("buckling_bar")
    ours = build_and_run(buckling_bar.build().deck(), root / "ours" / "bearskin.dat")
    theirs = root / "theirs" / ORIGINAL.name
    theirs.parent.mkdir()
    shutil.copy(ORIGINAL, theirs)
    result = run(theirs, echo=False)
    assert result.ok, result.summary()
    return ours.with_suffix(".erg"), theirs.with_suffix(".erg")


@needs_sofistik
def test_the_buckling_factor_matches_the_original(runs):
    ours, theirs = runs
    assert _buckling_factor(ours) == _buckling_factor(theirs) == "38.553"


@needs_sofistik
def test_the_limit_load_iteration_matches_the_original(runs):
    ours, theirs = runs
    mine, reference = _summary(ours), _summary(theirs)
    assert len(reference) == 49
    assert [row[:4] for row in mine] == [row[:4] for row in reference]

    diverged = next(at for at, row in enumerate(reference)
                    if row[3] == "was not convergent")
    assert diverged == 38
    assert mine[:diverged] == reference[:diverged]
    for got, want in zip(mine[diverged:], reference[diverged:]):
        for a, b in zip(got[4:], want[4:]):
            assert abs(float(a) - float(b)) <= 0.005, (got, want)


@needs_sofistik
def test_the_limit_load_agrees_with_the_eigenvalue(runs):
    """The benchmark's own check: within 0.5 kN of pi**2 EI / (2 l)**2."""
    ours, _ = runs
    last = _summary(ours)[-1]
    assert last[3] == "was convergent"
    assert abs(float(last[2]) - 38.553) < 0.5
