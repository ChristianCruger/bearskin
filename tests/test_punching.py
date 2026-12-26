"""The shell-design reference model: the acceptance gate for WP7.

``bemess.dat/english/bemess2_punching_check.dat`` ships with SOFiSTiK 2027: a
3 m square flat slab on one central column, loaded along its four edges, and
checked for punching shear to EN 1992-1-1 6.4. It is the German Betonverein
example 4.

**What it proves.** Every printed quantity of the punching check, against a
run of the original: the critical perimeter, the reinforcement ratio the check
settles at, v_Ed against v_Rd,c and V_Rd,max, the radial spacing, the three
shear reinforcement perimeters, and the summary row. Twenty-eight numbers, all
of them computed, and each agreeing to the last digit SOFiSTiK prints.

**The mesh is not the original's**, and that is the point of comparing results
rather than bytes. The reference deck meshes with SOFiMSHA element input --
four nodes and ``QUAD - 101 102 103 104 M 10 N 10`` -- which layer 3 does not
write, so ``examples/punching_check.py`` gives the same slab as a structural
area and lets SOFiMSHC mesh it at the same 0.3 m element size. The punching
check follows the column geometry and the reaction it carries, so it comes out
the same; the element and node numbers do not, and the node number is why the
summary row is compared by its printed decimals alone.

**What it does not prove.** The interim eccentricity table is deliberately
outside every region compared here. The original's mesh is exactly symmetric
about the column and prints ``Mxs= 0.0 Mys= 0.0``; the free mesh leaves a
small unbalanced moment and prints ``-14.5`` and ``-2.1``, which raises the
computed beta from 1.00 to 1.03. Neither reaches the design, because the flat
minimum beta of 1.10 governs in both. It is a real difference between the two
models, not a rounding one, and the test says so rather than hiding it inside
a looser tolerance.

**It is the test that ``PARAMETER_RUN`` was built for.** BEMESS refuses
``GEOM``, ``DIRE`` and ``PARA`` in a block that also designs -- *Global design
parameter PARA only allowed in sepatate BEMESS run!* -- so ``Model`` derives a
second block for them rather than asking the model script to open one. See
``docs/devlog.md``, "One module, more than one block, and a directive between two".
"""

from __future__ import annotations

import pytest

from bearskin.check import check
from conftest import design_rows, example_deck
from reference_run import build_and_run, compare_rows

import punching_check  # noqa: E402

ORIGINAL = example_deck("bemess.dat", "english", "bemess2_punching_check.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the BEMESS punching example",
)

#: The three regions of the punching printout that are compared, as
#: (heading, stop, least numbers per row). Together they cover the perimeter
#: geometry, the stress check, the shear reinforcement and the summary.
REGIONS = [
    ("1. perimeter at", "The final beta results", 2),
    ("1. shear reinforcement perimeter at", "Summary Punching Design", 2),
    ("Summary Punching Design", "Required Reinforcement", 3),
]


# -- the deck itself ------------------------------------------------------


def _blocks(lines: list[str]) -> list[str]:
    return [line.split(" $ ")[0] for line in lines if line.startswith("+PROG")]


def test_the_design_parameters_get_a_block_of_their_own():
    assert _blocks(punching_check.build().deck().lines()) == [
        "+PROG AQUA urs:1",
        "+PROG SOFIMSHC urs:2",
        "+PROG BEMESS urs:3",
        "+PROG SOFILOAD urs:4",
        "+PROG ASE urs:5",
        "+PROG BEMESS urs:6",
    ]


def test_geom_dire_and_para_lead_and_nothing_designs_with_them():
    lines = punching_check.build().deck().lines()
    start = lines.index("+PROG BEMESS urs:3 $ Design Parameters")
    end = lines.index("+PROG SOFILOAD urs:4 $ Load Definition")
    body = [line for line in lines[start:end] if line and not line.startswith("$")]
    assert body[1:] == [
        "HEAD Design Parameters",
        "GEOM - HA 50 DHA 0.01 HB 50 DHB 0.01",
        "DIRE 0 0",
        "PARA NOG - DU 10",
        "END",
    ]


def test_the_design_block_holds_the_checks():
    lines = punching_check.build().deck().lines()
    start = lines.index("+PROG BEMESS urs:6 $ Shell Design")
    body = [line for line in lines[start:] if line and not line.startswith("$")]
    assert body[1:] == [
        "HEAD Shell Design",
        "ECHO PUNC EXTR",
        "CTRL ULTI",
        "PUNC D 450 B 450 RO_L 1.66",
        "LC 9",
        "END",
    ]


def test_the_column_is_a_fixed_point_inside_the_area():
    assert "SPT 5 X 0 Y 0 Z 0 FIX F" in punching_check.build().deck().lines()


def test_the_edge_loads_name_their_corner_points():
    lines = [line.strip() for line in punching_check.build().deck().lines()
             if line.strip().startswith("LINE")]
    assert lines == [
        "LINE TYPE PZZ P1 67.41666666666667 X1 GPT Y1 1 X2 GPT Y2 2",
        "LINE TYPE PZZ P1 67.41666666666667 X1 GPT Y1 2 X2 GPT Y2 3",
        "LINE TYPE PZZ P1 67.41666666666667 X1 GPT Y1 3 X2 GPT Y2 4",
        "LINE TYPE PZZ P1 67.41666666666667 X1 GPT Y1 4 X2 GPT Y2 1",
    ]


def test_the_deck_passes_its_own_checks():
    assert check(punching_check.build().deck()) == []


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_deck_runs_clean(tmp_path):
    build_and_run(punching_check.build().deck(), tmp_path / "punching.dat")


@needs_sofistik
def test_the_punching_check_matches_the_original(tmp_path):
    import shutil

    from bearskin.run import run

    ours = build_and_run(punching_check.build().deck(), tmp_path / "ours" / "bearskin.dat")

    assert ORIGINAL is not None
    theirs_dat = tmp_path / "theirs" / ORIGINAL.name
    theirs_dat.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ORIGINAL, theirs_dat)
    result = run(theirs_dat, echo=False)
    assert result.ok, f"the reference deck did not run clean:\n{result.summary()}"
    theirs = result.listing or theirs_dat.with_suffix(".lst")

    # The reference deck ends with a WING plot block, so its BEMESS printout
    # is not in the .lst. Both are read from the .erg, which holds the whole
    # run either way.
    for heading, stop, values in REGIONS:
        compare_rows(
            design_rows(ours.with_suffix(".erg"), heading, values, stop),
            design_rows(theirs.with_suffix(".erg"), heading, values, stop),
            heading=heading,
        )
