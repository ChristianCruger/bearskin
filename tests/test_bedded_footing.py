"""A footing on compression-only bedding: a model nothing is compared against.

``examples/bedded_footing.py`` is the workflow of a parametric foundation
study, in miniature: unit loads above a bedded slab, combinations built from
them, one non-linear ASE run per combination, a non-linear envelope, and a
BEMESS design in three cumulative steps. No SOFiSTiK example deck does all of
that, so this test checks it as ``tests/test_integral_bridge.py`` checks the
bridge.

**What it checks:**

* SOFiSTiK runs both builds clean, with no error and no warning in the
  protocol: the slab given as elements and the slab meshed from an area.
* ASE prints the sum of every combination it applies, and each agrees with a
  hand calculation from the constants of the example: the ``LCC`` factors,
  the self weight ``COPY`` brought in, and the wall's nodal loads.
* The stiff half, scaled by :func:`~bearskin.model.thickness_factors` to act
  1.5 times as thick, deforms as the same half meshed at the real
  thickness: all six displacements of all 63 nodes, in every combination,
  to the printed digit. Both decks run here, the second one made from the
  first by changing the thickness of the stiff quads and dropping the
  factors. ``FACS`` with ``QU_M``, the first answer, failed this: ``QU_M``
  scales the transverse shear too.
* ASE prints the group factors it read, so the factors reach it.
* The combination whose resultant lies outside the middle third iterates:
  the bedding lifts off, which a linear bedding never does.

**What it does not check:** any internal force, bedding stress or
reinforcement area. Nothing here knows what they should be.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bearskin.check import check
from bearskin.model import thickness_factors
from bearskin.printout import load_sums, read
from bearskin.run import SofistikNotFound, find_sofistik, run

import bedded_footing as footing  # noqa: E402
from reference_run import node_rows, within_one_printed_digit

try:
    find_sofistik()
    HAS_SOFISTIK = True
except SofistikNotFound:
    HAS_SOFISTIK = False

needs_sofistik = pytest.mark.skipif(
    not HAS_SOFISTIK, reason="no local SOFiSTiK installation"
)

BUILDS = {"elements": footing.build, "meshed": footing.build_meshed}


def real_thickness(lines: list[str]) -> list[str]:
    """The same deck with the stiff half meshed thicker and no factors."""
    thick = f"T {round(footing.THICKNESS * footing.RATIO)}[mm]"
    out, inside = [], False
    for line in lines:
        if line.startswith("GRP 2 TITL"):
            inside = True
        elif line.startswith("GRP *"):
            inside = False
        if inside and line.startswith("QUAD"):
            line = line.replace(f"T {footing.THICKNESS}[mm]", thick)
        if re.match(r"GRP 2 FACS|GRP2 2 ", line):
            continue
        out.append(line)
    return out


def with_displacements(lines: list[str]) -> list[str]:
    """Ask every ASE block to print its displacements."""
    out = []
    for before, line in zip([""] + lines, lines):
        out.append(line)
        if line.startswith("HEAD") and before.startswith("+PROG ASE"):
            out.append("ECHO DISP FULL")
    return out


def displacements(listing: Path) -> dict[int, dict[int, tuple[str, ...]]]:
    """The displacement table of each load case ASE analysed, by case."""
    text = listing.read_text(encoding="cp1252", errors="replace")
    parts = re.split(r"\n\s+Load Case\s+(\d+)[^\n]*\n", text)
    found = {}
    for case, chunk in zip(parts[1::2], parts[2::2]):
        piece = listing.with_name(f"case_{case}.txt")
        piece.write_text(chunk, encoding="cp1252")
        rows = node_rows(piece, "Nodal Displacements", 6)
        if rows:
            found[int(case)] = rows
    return found


def expected_sums() -> dict[int, tuple[float, float, float]]:
    """The sum of loads of every combination, worked out by hand."""
    weight = footing.SELF_WEIGHT * footing.LENGTH * footing.WIDTH
    sums = {
        no: (shear * footing.SHEAR, 0.0, axial * footing.AXIAL + weight)
        for no, (axial, shear) in footing.COMBINATIONS.items()
    }
    x, y, z = footing.DIRECT_FORCE
    sums[footing.DIRECT] = (x, y, z + weight)
    return sums


# -- the deck itself ------------------------------------------------------


@pytest.mark.parametrize("name", BUILDS)
def test_the_deck_passes_its_own_checks(name):
    assert check(BUILDS[name]().deck()) == []


def test_every_combination_is_an_analysis_of_its_own():
    heads = [line for line in footing.build().deck().lines()
             if line.startswith("+PROG ASE")]
    assert len(heads) == len(footing.COMBINATIONS) + 1


def test_the_wall_load_acts_its_lever_arm_above_the_shell():
    loads = [line.strip() for line in footing.build().deck().lines()
             if line.strip().startswith("NODE ") and "TYPE PP" in line]
    assert len(loads) == 3
    assert all(line.endswith(f"EZZ {-footing.LEVER_ARM}") for line in loads)


def test_the_real_thickness_deck_changes_only_the_stiff_half():
    real = real_thickness(footing.build().deck().lines())
    quads = [line for line in real if line.startswith("QUAD")]
    assert sum(line.endswith("T 750[mm]") for line in quads) == len(quads) // 2
    assert not [line for line in real if re.match(r"GRP 2 FACS|GRP2 ", line)]
    assert 'GRP 2 TITL "Stiff"' in real


def test_thickness_factors_scale_membrane_bending_and_shear_as_the_thickness():
    """Membrane FACS*QUEA*QEMX, bending FACS*QEMX, shear FACS*sqrt(QEMX):
    r, r**3 and r, as a slab r times thicker (ase_1.pdf 3.12)."""
    r = 1.5
    f = thickness_factors(r)
    assert f.stiffness * f.membrane * f.modulus == pytest.approx(r)
    assert f.stiffness * f.modulus == pytest.approx(r**3)
    assert f.stiffness * f.modulus**0.5 == pytest.approx(r)


def test_the_hand_calculation_lifts_one_combination_off():
    """The resultant of 1001 lies outside the middle third of the slab, and
    its shear stays below what friction carries. Otherwise the run below
    would prove nothing about lift-off, or would slide."""
    axial, shear = footing.COMBINATIONS[1001]
    vertical = expected_sums()[1001][2]
    eccentricity = shear * footing.SHEAR * footing.LEVER_ARM / vertical
    assert eccentricity > footing.LENGTH / 6
    assert shear * footing.SHEAR < footing.FRICTION * vertical


# -- the run ---------------------------------------------------------------


@pytest.fixture(scope="module")
def listings(tmp_path_factory) -> dict[str, Path]:
    """Run both builds once, and return the printout of each."""
    out = {}
    for name, build in BUILDS.items():
        dat = tmp_path_factory.mktemp(name) / "footing.dat"
        build().deck().write(dat)
        result = run(dat, timeout=900)
        assert result.ok and not result.warnings, result.summary()
        out[name] = dat.with_suffix(".erg")
    return out


@needs_sofistik
def test_every_combination_carries_the_loads_of_the_hand_calculation(listings):
    assert load_sums(listings["elements"]) == pytest.approx(expected_sums())


@needs_sofistik
def test_the_meshed_slab_carries_the_same_loads(listings):
    assert load_sums(listings["meshed"]) == {1002: pytest.approx(expected_sums()[1002])}


@needs_sofistik
def test_ase_reads_the_factors_of_the_stiffer_half(listings):
    f = thickness_factors(footing.RATIO)
    groups = re.search(
        r"Elementgroups\s+No\.\s+Fac-S\s+Fac-B.*?\n((?:\s+\d+\s+\S+\s+\S+.*\n)+)",
        read(listings["elements"]),
    )
    assert groups, "ASE printed no group table"
    rows = {int(g[0]): (float(g[1]), float(g[2]))
            for g in (line.split() for line in groups.group(1).splitlines())}
    assert rows[2] == pytest.approx((f.stiffness, 1.0), abs=1e-3)

    extra = re.search(r"GRP2\s+No\.\s+QUEA\s+QUEX\s+QUEY\s+QEMX\s+QEMY\s*\n"
                      r"((?:\s+\d+(?:\s+\S+){5}\s*\n)+)", read(listings["elements"]))
    assert extra, "ASE printed no GRP2 table"
    table = {int(g[0]): [float(v) for v in g[1:]]
             for g in (line.split() for line in extra.group(1).splitlines())
             if g}
    assert table[2] == pytest.approx(
        [f.membrane, 1.0, 1.0, f.modulus, f.modulus], abs=1e-3
    )


@needs_sofistik
def test_the_scaled_half_deforms_as_a_slab_of_the_real_thickness(tmp_path):
    lines = footing.build().deck().lines()
    tables = {}
    for name, variant in (("scaled", lines), ("real", real_thickness(lines))):
        dat = tmp_path / name / "footing.dat"
        dat.parent.mkdir()
        text = "\r\n".join(with_displacements(variant)) + "\r\n"
        dat.write_bytes(text.encode("ascii"))
        result = run(dat, echo=False, timeout=900)
        assert result.ok and not result.warnings, result.summary()
        tables[name] = displacements(dat.with_suffix(".erg"))

    cases = sorted([*footing.COMBINATIONS, footing.DIRECT])
    assert sorted(tables["real"]) == cases
    for case in cases:
        real, scaled = tables["real"][case], tables["scaled"][case]
        assert len(real) == 63 and real.keys() == scaled.keys()
        mismatches = [
            (node, a, b)
            for node, row in real.items()
            for a, b in zip(row, scaled[node])
            if not within_one_printed_digit(a, b)
        ]
        assert not mismatches, f"combination {case}: {mismatches[:5]}"


@needs_sofistik
def test_the_slab_lifts_off_under_the_eccentric_combination(listings):
    """A bedding in full contact converges at once; one that lifts off has to
    find where the contact ends, and iterates."""
    sequence = read(listings["elements"]).split("Iteration sequence Loadcase  1001")[1]
    sequence = sequence.split("Iteration sequence")[0]
    assert len(re.findall(r"Iteration\s+\d+ Residual", sequence)) > 2
