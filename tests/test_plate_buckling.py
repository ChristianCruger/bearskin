"""The buckling reference model: the acceptance gate for WP8.

``verification.dat/dcbenchmarks.dat/dce-en34/eccs_plate_buckling.dat`` ships
with SOFiSTiK 2027: a stiffened steel web panel, compressed along one axis and
screened for its elastic critical load factor.

**Why this deck, and not the two the first-release plan named.**
``verification.dat/benchmarks.dat/be40/frame.dat`` turned out not to buckle at
all -- it is a second-order imperfection benchmark and writes no ``EIGE``.
``ase.dat/deutsch/ase9_quad_eulerstab.dat`` does, but it builds its mesh with
SOFiMSHA element input, which layer 3 does not write, and wraps the buckling
run in a limit-load iteration, a ``RESULTS`` block and two ``TEMPLATE``
blocks. This one is the smallest deck in the installation that computes a
buckling eigenvalue over SOFiMSHC structural geometry, which is the geometry
layer 3 does write.

**What it proves.** The five printed buckling factors, against a deck run from
the installation, to the last digit SOFiSTiK prints. That is a stronger
comparison than the reaction sums of ``tests/test_secondary_groups.py`` and a
narrower one than a design table: it is one number per mode, and it depends on
the whole model -- the mesh, the edge supports, the stiffeners and the
membrane stress state -- so nothing in the chain can move without moving it.
It says nothing about anything the deck does not print, and the deck prints
nothing else that is computed.

**It is the test that ``Model.analysis()`` was built for.** The base state is
computed in one ASE block and buckled in a second. In one block SOFiSTiK
reports *Primary loadcase 1 group 0 not stored or incompatible*. See
``docs/devlog.md``, "One module, more than one block, and a directive between two".

**Two spellings the rebuild had to ask for**, both found by running it:

* the loads name their two corner points (``LINE X1 GPT 1 X2 GPT 2``) rather
  than the structural line between them. A load on the line distributes to
  the mesh differently, and the first factor moves from 275.777 to 275.780;
* the area thickness is written bare. ``SAR T 12.00`` and ``SAR T 12.0[mm]``
  are the same 12 mm and not the same deck: the second meshes two stiffness
  entries differently and moves the fifth factor by 0.04.
"""

from __future__ import annotations

import pytest

from bearskin.check import check
from conftest import example_deck
from reference_run import build_and_run, compare_designs

import plate_buckling  # noqa: E402

ORIGINAL = example_deck(
    "verification.dat", "dcbenchmarks.dat", "dce-en34", "eccs_plate_buckling.dat"
)

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the ECCS plate buckling example",
)

#: The buckling table is printed by the second ASE block, so it is in the
#: ``.erg`` rather than the ``.lst``, and it is read from the one line above it
#: that no other block writes. ``stop`` ends the region before the reference
#: deck's plot block, which the rebuild does not have; the rebuild holds no
#: such line, and a stop a file does not hold cuts nothing.
HEADING = "Eigenvalueshift"
STOP = "+PROG WING"


# -- the deck itself ------------------------------------------------------


def _blocks(lines: list[str]) -> list[str]:
    return [line.split(" $ ")[0] for line in lines if line.startswith("+PROG")]


def test_the_base_state_and_the_buckling_run_are_two_blocks():
    assert _blocks(plate_buckling.build().deck().lines()) == [
        "+PROG AQUA urs:1",
        "+PROG SOFIMSHC urs:2",
        "+PROG SOFILOAD urs:3",
        "+PROG ASE urs:4",
        "+PROG ASE urs:5",
    ]


def test_the_base_state_is_one_load_case_built_from_two():
    lines = plate_buckling.build().deck().lines()
    assert 'LC 1 TITL "Buckling base state"' in lines
    assert "  LCC 11,12" in lines


def test_syst_leads_the_buckling_block_and_eige_closes_it():
    lines = plate_buckling.build().deck().lines()
    start = lines.index("+PROG ASE urs:5 $ Buckling factor")
    body = [line for line in lines[start:] if line and not line.startswith("$")]
    assert body[2] == "SYST PLC 1 FACV 0.0"
    assert body[-2] == "EIGE NEIG 5 ETYP BUCK LMIN AUTO"


def test_every_edge_carries_its_own_support():
    """SLNS binds to the SLN above it, so the two alternate."""
    lines = [line for line in plate_buckling.build().deck().lines()
             if line.startswith(("SLN ", "SLNS "))]
    assert lines[2:] == [
        "SLN 1 NPA 1 NPE 2",
        "SLNS CA 1E20 DRX 0 DRY 1 DRZ 0",
        "SLN 2 NPA 2 NPE 4",
        "SLNS CA 1E20 DRX 0 DRY 1 DRZ 0",
        "SLN 3 NPA 4 NPE 3",
        "SLNS CA 1E20 DRX 0 DRY 1 DRZ 0",
        "SLN 4 NPA 3 NPE 1",
        "SLNS CA 1E20 DRX 0 DRY 1 DRZ 0",
    ]


def test_the_loads_name_their_corner_points_and_no_structural_line():
    lines = [line.strip() for line in plate_buckling.build().deck().lines()
             if line.strip().startswith("LINE")]
    assert lines == [
        "LINE TYPE PXX P1 12.0 P2 12.0 X1 GPT Y1 1 X2 GPT Y2 2",
        "LINE TYPE PXX P1 -12.0 P2 -12.0 X1 GPT Y1 3 X2 GPT Y2 4",
    ]


def test_the_thickness_is_written_bare():
    assert "SAR 1 T 12.00 GRP 0 MNO 1 MCTL 1" in plate_buckling.build().deck().lines()


def test_the_deck_passes_its_own_checks():
    assert check(plate_buckling.build().deck()) == []


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_deck_runs_clean(tmp_path):
    build_and_run(plate_buckling.build().deck(), tmp_path / "plate_buckling.dat")


@needs_sofistik
def test_the_buckling_factors_match_the_original(tmp_path):
    compare_designs(
        ORIGINAL,
        plate_buckling.build().deck(),
        tmp_path,
        heading=HEADING,
        values=2,
        stop=STOP,
        min_rows=5,
        suffix=".erg",
        # The factor, not the solver's relative error printed before it.
        columns=slice(-1, None),
    )
