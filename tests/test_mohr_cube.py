"""A Mohr-Coulomb cube crushed by a limit load iteration: ``NMAT MOHR`` and ``ULTI``.

No SOFiSTiK deck matches ``examples/mohr_cube.py``; every shipped ASE
example with ``NMAT MOHR`` is a tunnel or a dam built with generators layer 3
does not write. So it is checked against a closed form instead: one
hexahedron in unconfined compression yields at ``2 c cos(phi) / (1 -
sin(phi))``, 34.641 kN/m2 here, under a pressure of 1 kN/m2.

**What it proves.** That ASE reads the law as the friction angle and the
cohesion the dataclass names: every step that converges elastically, in one
iteration, lies below the limit, and every step that does not converge lies
above it. Swap ``P1`` and ``P2`` and the limit moves to 71.5, which the
bracket catches. And that the elastic constants arrive: at a factor of 30
the top moves ``30 / 30000`` m, 1.000 mm, as printed.

**What it does not prove.** The limit to better than 0.3 %. A perfectly
plastic material has no equilibrium above its limit, but ASE calls a step
convergent once the residual is below its tolerance, even after 90
iterations, and two such steps land at 34.720 and 34.743. So the last
convergent factor is bounded to 0.5 % of the closed form, not equated with
it. Nothing here checks the dilatancy angle or the tension cut-off, which a
uniaxial state does not reach.
"""

from __future__ import annotations

import re

import pytest

from bearskin.check import check
from conftest import INSTALL
from reference_run import build_and_run

import mohr_cube  # noqa: E402


needs_sofistik = pytest.mark.skipif(
    INSTALL is None, reason="no local SOFiSTiK installation"
)

#: step, load case, factor, iterations, then the verdict and max_u.
ROW = re.compile(
    r"^\s+(\d+)\s+(\d+)\s+([-\d.]+)\s+(\d+)\s*.*?"
    r"(was convergent|was not convergent)\.\s+(\S+)"
)


# -- the deck itself ------------------------------------------------------


def test_the_law_follows_its_material():
    lines = [line for line in mohr_cube.build().deck().lines()
             if line.startswith(("MATE", "NMAT"))]
    assert lines == [
        'MATE NO 1 E 30 MUE 0.3 GAM 0 TITL "Soil"',
        "NMAT 1 MOHR P1 30.0 P2 10",
    ]


def test_ulti_leads_the_limit_load_block():
    lines = mohr_cube.build().deck().lines()
    assert "ULTI 40 FAK1 5 FAKE -0.001 DFAK 5 PRO 1" in lines
    assert "SYST PROB NONL NMAT YES" in lines


def test_the_deck_passes_its_own_checks():
    assert check(mohr_cube.build().deck()) == []


def test_the_closed_form():
    assert mohr_cube.unconfined_strength() == pytest.approx(34.641, abs=5e-4)


# -- the run --------------------------------------------------------------


@pytest.fixture(scope="module")
def summary(tmp_path_factory):
    listing = build_and_run(
        mohr_cube.build().deck(),
        tmp_path_factory.mktemp("mohr_cube") / "mohr_cube.dat",
    )
    text = listing.with_suffix(".erg").read_text(encoding="latin-1").splitlines()
    start = max(at for at, line in enumerate(text)
                if "Summary of the load step" in line)
    rows: list[tuple[float, int, bool, float]] = []
    for line in text[start + 1:]:
        found = ROW.match(line)
        if found is None:
            if rows:
                break
            continue
        _, _, factor, iterations, verdict, u = found.groups()
        rows.append((float(factor), int(iterations),
                     verdict == "was convergent", float(u)))
    assert rows, "no limit load summary in the printout"
    return rows


@needs_sofistik
def test_the_limit_is_bracketed_by_the_closed_form(summary):
    limit = mohr_cube.unconfined_strength()
    elastic = [factor for factor, iterations, ok, _ in summary
               if ok and iterations == 1]
    failed = [factor for factor, _, ok, _ in summary if not ok]
    assert failed, "the iteration never reached the limit"
    assert max(elastic) < limit < min(failed)


@needs_sofistik
def test_the_last_convergent_factor_is_the_limit(summary):
    last = [factor for factor, _, ok, _ in summary if ok][-1]
    assert last == pytest.approx(mohr_cube.unconfined_strength(), rel=0.005)


@needs_sofistik
def test_the_elastic_shortening_is_stress_over_modulus(summary):
    factor, _, ok, u = next(row for row in summary if row[0] == 30.0)
    assert ok
    expected = factor * mohr_cube.PRESSURE / (mohr_cube.MODULUS * 1000) * 1000
    assert u == pytest.approx(expected, abs=0.0005)
