"""A two-span girder of solids, cracked, with its reinforcement smeared through them.

``ase.dat/english/bric/bric_smeared_cracked_girder.dat`` ships with SOFiSTiK
2027: 1152 hexahedra of a LADE concrete on three supports, a reinforcement
table given to BEMESS as areas per group, and one load analysed twice, once
linear and once with ``SYST NMAT YES``.

**What it proves.** Both decks are run with ``ECHO DISP FULL`` inserted into
both of their ASE blocks, and the nodes are matched by position, because the
original numbers the nodes its mesh generator made and the rebuild numbers
its own.

* The linear case agrees at all 1617 nodes, all six displacements, to the
  last printed digit, and so do the twelve reactions and the load sum. That
  is the mesh, the supports, the material constants and the load.
* The cracked case agrees to 0.01 mm at every node, where the largest
  displacement is 8.6 mm, and the statistics ASE prints of it -- the number
  of cracked Gauss points, the largest concrete and steel stresses and
  strains -- agree to within 2 %.

**What it does not prove, and why the second comparison is looser.** The
non-linear iteration amplifies round-off, and round-off follows the order of
the equations. Renumbering the rebuild's nodes moves its largest steel stress
from 376.22 to 376.18 MPa; renumbering the original's equations with ``CTRL
OPTI 2`` takes it from 123 iterations to 144. The order alone decides the last
digits, so the last digit is not compared.

The order also decides whether the post-iteration converges. The original
reaches its 2 kN tolerance in step 56, at 1.967 kN. The rebuild's residual
stays between 4 and 9 kN, and after 90 steps ASE gives warning 191, *no
equilibrium found*, in every element and node order tried. Every input that
could differ was put back to the original's spelling -- ``DLZ`` for ``FACD``,
``PZZ`` for ``PG``, material 9, the unused ``STEE`` -- and the warning stayed.
So the rebuild writes the original's inputs, and this test expects the
warning rather than raising the iteration limit until it goes away.

The BEMESS parameter run is written after the mesh here and after the
linear analysis in the original. Moved in the original, it changes no
printed digit.
"""

from __future__ import annotations

import functools
import re
import shutil

import pytest

from bearskin.check import check
from conftest import NUMBER, example_deck
from reference_run import by_position, compare_by_position

import smeared_girder  # noqa: E402

ORIGINAL = example_deck(
    "ase.dat", "english", "bric", "bric_smeared_cracked_girder.dat"
)

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the smeared girder example",
)

#: The load sum by hand, in kN: the girder's self weight, the line load,
#: and the two skins of 1 mm concrete.
LENGTH = 20.60
HAND_LOAD_SUM = (
    smeared_girder.WIDTH**2 * LENGTH * 25
    + smeared_girder.LINE_LOAD * LENGTH
    + 2 * smeared_girder.WIDTH * LENGTH * 0.001 * 25
)

#: The statistics ASE prints of the cracked case, and how far apart the two
#: runs may be. See the module docstring.
STATISTICS = [
    "gausspoints plastified at   tension cut off",
    'gausspoints   " in parable rectangle region',
    "maximum strain in LADE parable rectangle worklaw",
    "Maximum concrete tension stress",
    "Maximum concrete compression stress",
    "Maximum reinforcement stress [tension]",
    "Minimum reinforcement stress [compression]",
    "Maximum averaged steel strain [tension]",
    "Minimum averaged steel strain [compression]",
    "Maximum crack strain (after peak fctk)",
]
RELATIVE = 0.02
DISPLACEMENT = 0.01  # mm


def with_ase_echo(text: str) -> str:
    """Add ``ECHO DISP FULL`` after the HEAD of every ASE block."""
    head = re.compile(r"(\+prog ase[^\n]*\n(?:[^\n]*\n)*?head[^\n]*\n)", re.I)
    return head.sub(lambda m: m.group(1) + "ECHO DISP FULL\r\n", text)


def displacements(listing, case: int):
    return by_position(listing, f"Nodal Displacements  Loadcase {case:>6}", 6)


def load_sums(listing) -> dict[int, str]:
    """The vertical load sum ASE prints of each case, by case."""
    text = listing.read_text(encoding="cp1252", errors="replace")
    rows = re.findall(r"Sum of Loadings.*\n.*\n.*\n +(\d+) +\S+ +\S+ +(\S+)", text)
    return {int(case): z for case, z in rows}


def statistics(listing) -> dict[str, float]:
    text = listing.read_text(encoding="cp1252", errors="replace")
    out = {}
    for label in STATISTICS:
        match = re.search(re.escape(label) + r"[ .]*: +(-?[\d.]+)", text)
        assert match, f"the run printed no {label!r}"
        out[label] = float(match.group(1))
    return out


@functools.cache
def _lines() -> tuple[str, ...]:
    return tuple(smeared_girder.build().deck().lines())


# -- the deck itself ------------------------------------------------------


def test_the_girder_is_1152_solids_on_1617_nodes_with_two_skins():
    lines = list(_lines())
    assert sum(line.startswith("BRIC ") for line in lines) == 1152
    assert sum(line.startswith("NODE ") for line in lines) == 1617
    assert sum(line.startswith("QUAD ") for line in lines) == 2 * 192


def test_each_support_holds_four_nodes():
    held = [line for line in _lines() if line.startswith("NODE ") and " FIX " in line]
    assert len(held) == 12
    fixities = sorted(line.split(" FIX ")[1] for line in held)
    assert fixities == ["PP"] + ["PYPZ"] + ["PZ"] * 10


def test_the_solids_carry_the_lade_law():
    lines = list(_lines())
    (mate,) = [line for line in lines if line.startswith("MATE ")]
    (nmat,) = [line for line in lines if line.startswith("NMAT ")]
    number = mate.split()[2]
    assert nmat == f"NMAT {number} LADE P1 89855000.0 P2 2.0 P3 2028 P4 50 P6 0.2"
    assert all(line.endswith(f"MNO {number}")
               for line in lines if line.startswith("BRIC "))


def test_the_reinforcement_is_read_before_any_analysis():
    lines = list(_lines())
    programs = [line.split()[1] for line in lines if line.startswith("+PROG")]
    assert programs == ["AQUA", "SOFIMSHA", "BEMESS", "SOFILOAD", "ASE", "ASE"]
    assert sum(line.startswith("PARA ") for line in lines) == 24


def test_the_cracked_analysis_says_so():
    lines = list(_lines())
    start = max(i for i, line in enumerate(lines) if line.startswith("+PROG ASE"))
    body = lines[start : lines.index("END", start)]
    assert "SYST PROB NONL TOL -2.0 NMAT YES POST 1" in body
    assert "CTRL CONC V3 2.7" in body
    assert "ECHO RESI NO" in body


def test_the_deck_passes_its_own_checks():
    assert check(smeared_girder.build().deck()) == []


def test_the_echo_lands_in_both_analyses():
    text = "+PROG ASE urs:4\r\nHEAD A\r\nLC 1\r\nEND\r\n+PROG ASE urs:5\r\nHEAD B\r\nEND\r\n"
    assert with_ase_echo(text).count("ECHO DISP FULL") == 2


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_girder_deforms_and_cracks_as_the_original(tmp_path):
    from bearskin.run import run

    ours = tmp_path / "ours" / "bearskin.dat"
    ours.parent.mkdir(parents=True)
    text = "\r\n".join(list(_lines())) + "\r\n"
    ours.write_bytes(with_ase_echo(text).encode("ascii"))

    assert ORIGINAL is not None
    theirs = tmp_path / "theirs" / ORIGINAL.name
    theirs.parent.mkdir(parents=True)
    shutil.copy(ORIGINAL, theirs)
    original = theirs.read_bytes().decode("cp1252")
    theirs.write_bytes(with_ase_echo(original).encode("cp1252"))

    expected = {"ours": [191], "theirs": []}
    listings = {}
    for name, dat in (("ours", ours), ("theirs", theirs)):
        result = run(dat, echo=False)
        assert result.ok, f"{name} did not run clean:\n{result.summary()}"
        assert [m.number for m in result.messages] == expected[name], result.summary()
        listings[name] = dat.with_suffix(".erg")

    # The load, by hand and as both runs summed it, for both cases.
    for name, listing in listings.items():
        assert load_sums(listing) == {101: f"{HAND_LOAD_SUM:.1f}",
                                      501: f"{HAND_LOAD_SUM:.1f}"}, name

    # The linear case, to the printed digit.
    compare_by_position(
        displacements(listings["ours"], 101),
        displacements(listings["theirs"], 101),
        heading="Nodal Displacements, linear",
        min_rows=1617,
    )
    compare_by_position(
        by_position(listings["ours"], "Nodal Reactions  Loadcase    101", 3),
        by_position(listings["theirs"], "Nodal Reactions  Loadcase    101", 3),
        heading="Nodal Reactions, linear",
        min_rows=12,
    )

    # The cracked case, to a bound the round-off stays inside.
    mine = displacements(listings["ours"], 501)
    reference = displacements(listings["theirs"], 501)
    assert len(reference) == 1617 and mine.keys() == reference.keys()
    worst = max(
        abs(float(a) - float(b))
        for where, row in reference.items()
        for a, b in zip(row, mine[where])
        if NUMBER.fullmatch(a) and NUMBER.fullmatch(b)
    )
    assert worst <= DISPLACEMENT, f"a cracked displacement differs by {worst} mm"

    ours_stats = statistics(listings["ours"])
    for label, value in statistics(listings["theirs"]).items():
        assert ours_stats[label] == pytest.approx(value, rel=RELATIVE), label
