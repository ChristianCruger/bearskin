"""The secondary-group reference model: results equivalence against SOFiMSHA.

``sofimsha.dat/deutsch/sekundaere_gruppen_01.dat`` ships with SOFiSTiK 2027: a
slab of four structural areas on three beam lines, cut into named selections by
SOFiMSHA.

**Which printed table is compared, and why.** This deck runs no design module,
so there is no design table. It sets no ``ECHO``, so ASE prints only two things:
the element-group list and the ``Sum of Reactions and Loadings`` table. The
reaction sums are the one table here that is a real number rather than an echo
of the input, so that is what the comparison reads.

**What that comparison proves, and what it does not.** It proves the whole path
this work package adds: the four areas meshed, their primary group numbers
landed where the model said, the secondary group found the quads of groups 12
and 14, the surface load found that secondary group by name, and ASE restricted
itself to it. Six hundred kilonewtons over sixty square metres is all of that at
once, and any break in the chain moves the number or empties the table.

It does not prove the element stiffness, because a reaction sum only balances
the applied load. That is also why ``examples/secondary_groups.py`` can leave
out the original's second SOFiMSHA block, which changes the thickness of the
selected quads: a thickness change cannot move a reaction sum. Proving the
stiffness needs a deck that prints displacements, which this one does not.
"""

from __future__ import annotations

import shutil

import pytest

from bearskin.check import check
from conftest import design_rows, example_deck
from reference_run import build_and_run, compare_rows

import secondary_groups  # noqa: E402

ORIGINAL = example_deck("sofimsha.dat", "deutsch", "sekundaere_gruppen_01.dat")

#: The ASE report the comparison reads, and how many numbers a row of it holds.
REPORT = "Sum of Reactions and Loadings"
VALUES = 3

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the secondary-group example",
)


# -- the deck itself ------------------------------------------------------


def test_sofimsha_runs_after_sofimshc():
    heads = [
        line.split(" $ ")[0]
        for line in secondary_groups.build().deck().lines()
        if line.startswith("+PROG")
    ]
    assert heads.index("+PROG SOFIMSHA urs:3") > heads.index("+PROG SOFIMSHC urs:2")


def test_the_sofimsha_block_restarts_the_database_by_itself():
    lines = secondary_groups.build().deck().lines()
    block = lines[lines.index("+PROG SOFIMSHA urs:3 $ Secondary Groups") :]
    assert block[: block.index("END")].count("SYST REST") == 1


def test_an_area_boundary_of_points_is_written_as_edge_pairs():
    lines = secondary_groups.build().deck().lines()
    assert "SAR 1 T 200[mm] GRP 11 MNO 1" in lines
    assert "SARB OUT NA 1,2,5,4 NE 2,5,4,1" in lines


def test_a_bounding_box_becomes_one_sbox_record():
    lines = secondary_groups.build().deck().lines()
    assert 'GRP "BXAN" TITL "SBOX selection AND"' in lines
    assert " SBOX A1X 5.0 A1Y 5.0 B1X 10.0 B1Y 10.0 OPT AND" in lines


def test_a_secondary_group_selects_whole_primary_groups():
    lines = secondary_groups.build().deck().lines()
    assert 'GRP "GSEL" TITL "Quads in Group 12 and 14"' in lines
    assert " QUAD GRP 12,14" in lines


def test_loads_name_the_secondary_group_they_act_on():
    lines = secondary_groups.build().deck().lines()
    assert '   AREA QGRP "GSEL" TYPE PG P1 10.0' in lines
    assert '   LINE BGRP "BXAN" TYPE PG P1 10.0' in lines


def test_the_deck_passes_its_own_checks():
    assert check(secondary_groups.build().deck()) == []


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_deck_runs_clean(tmp_path):
    build_and_run(secondary_groups.build().deck(), tmp_path / "secondary_groups.dat")


@needs_sofistik
def test_the_reaction_sums_match_the_original(tmp_path):
    from bearskin.run import run

    ours = build_and_run(secondary_groups.build().deck(), tmp_path / "ours" / "bearskin.dat")

    theirs_dat = tmp_path / "theirs" / ORIGINAL.name
    theirs_dat.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ORIGINAL, theirs_dat)
    result = run(theirs_dat, echo=False)
    assert result.ok, f"the reference deck did not run clean:\n{result.summary()}"

    compare_rows(
        design_rows(ours, REPORT, VALUES),
        design_rows(result.listing or theirs_dat.with_suffix(".lst"), REPORT, VALUES),
        heading=REPORT,
        min_rows=2,
    )
