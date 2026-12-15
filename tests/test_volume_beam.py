"""The second solid-element reference model: two beams, integrated and designed.

``decreator.dat/decreator_06_volume_elements.dat`` ships with SOFiSTiK 2027:
two simply supported beams 8 m long, 1.0 m wide and 1.6 m deep under a volume
load of 5 kN/m3, one meshed with tetrahedra and one with hexahedra. DECREATOR
turns each into a design element and AQB designs it.

**What it proves.** For beam 20, the hexahedra: every force DECREATOR
integrates at every one of its 17 design sections -- N, Vy, Vz, Mt, My and Mz
-- and the AQB design rows of its three result sections, against a run of the
original, each to the last digit SOFiSTiK prints. The mesh is the original's:
same corners, same divisions, given element by element rather than from
SOFiMSHA's one-record generator. For the whole model: the load sum ASE
prints, against the hand calculation of two beams of 12.8 m3 at 5 kN/m3.

**What it does not prove, and why.** Beam 10 is not compared with the
original. The original meshes its tetrahedra in SOFiMSHA from six
triangulated helper surfaces; the rebuild gives the same beam as a SOFiMSHC
structural volume, which is the form layer 3 writes, and a free tetrahedral
mesh is never the same twice. Its integrated forces carry noise of their own
-- the original prints an axial force of -3.16 kN at the support of a beam
that carries none, the rebuild prints 0.75 -- and the two noises do not
agree. Measured in October 2026: midspan moment 62.82 kNm in the rebuild,
63.99 in the original, qL2/8 = 64.0 by hand; the original's own beam 10 is up
to 0.57 kNm off the statics at x = 4.5 m and the rebuild's up to 1.18 at
x = 4.0 m.

So beam 10 is checked against the statics, with a bound that is deliberately
coarse: every interior moment within 5 % of qL2/8. It is there to catch a
fault -- a design element that selects the wrong elements, a load that misses
a group, a volume that does not close -- each of which moves the moment by
far more. It does not claim the two tetrahedral meshes agree, and it is not
a tolerance widened until a comparison passed.
"""

from __future__ import annotations

import functools
import re
import shutil

import pytest

from bearskin.check import check
from conftest import NUMBER, design_rows, example_deck
from reference_run import build_and_run, compare_rows

import volume_beam  # noqa: E402

ORIGINAL = example_deck("decreator.dat", "decreator_06_volume_elements.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the DECREATOR volume example",
)

#: The line load each beam carries, in kN/m: the volume load over its section.
LINE_LOAD = volume_beam.LOAD * volume_beam.WIDTH * volume_beam.DEPTH

#: Midspan moment by hand, in kNm.
MIDSPAN = LINE_LOAD * volume_beam.SPAN**2 / 8


@functools.cache
def _lines() -> tuple[str, ...]:
    return tuple(volume_beam.build().deck().lines())


def _block(module: str) -> list[str]:
    lines = list(_lines())
    start = next(i for i, line in enumerate(lines) if line.startswith(f"+PROG {module} "))
    end = lines.index("END", start)
    return [line.strip() for line in lines[start + 2 : end] if line and not line.startswith("$")]


# -- the deck itself ------------------------------------------------------


def test_the_hexahedral_beam_is_the_originals_mesh():
    lines = _lines()
    assert sum(line.startswith("BRIC ") for line in lines) == 6 * 67 * 6
    assert sum(line.startswith("NODE ") for line in lines) == 7 * 68 * 7


def test_the_tetrahedral_beam_is_a_closed_structural_volume():
    body = _block("SOFIMSHC")
    assert "CTRL MESH 3" in body
    assert body[-2:] == ["SVO 1 GRP 1 MNO 1", "SVOB OUT 1,2,3,4,5,6,7,8"]
    # Eight faces with 18 edges between them, each edge one structural line
    # that both of its faces name.
    edges = [line for line in body if line.startswith("SLN ")]
    assert len(edges) == 18
    named = [int(n) for line in body if line.startswith("SARB")
             for n in line.split()[2].split(",")]
    assert sorted(named) == sorted(list(range(1, 19)) * 2)


def test_each_beam_is_held_on_the_mid_height_line_of_its_end_faces():
    body = _block("SOFIMSHC")
    assert [line for line in body if "FIX" in line] == [
        "SLN 1 NPA 2 NPE 5 FIX PP",
        "SLN 8 NPA 8 NPE 11 FIX PZ",
    ]
    held = [line for line in _lines() if line.startswith("NODE ") and "FIX" in line]
    assert len(held) == 2 * 7
    assert {line.split()[7] for line in held} == {"-0.8"}


def test_the_solids_are_added_to_the_mesh_sofimshc_built():
    body = _block("SOFIMSHA")
    assert body[0] == "SYST REST"
    assert "GRP 2" in body
    first = next(line for line in body if line.startswith("NODE"))
    assert first.split()[1] == str(volume_beam.BRICK_NODES)


def test_one_volume_load_covers_both_beams():
    assert _block("SOFILOAD") == ["ACT Q", "LC 1 TYPE Q", "BRIC GRP 1,2 TYPE PZZ P 5.0"]


def test_the_design_elements_run_along_straight_lines_from_gauss_points():
    body = _block("DECREATOR")
    assert body[0] == "CTRL GAUS YES"
    assert [line for line in body if line.startswith(("DGEO", "DSEL"))] == [
        "DGEO LINE X1 0 Y1 0.5 Z1 -0.8 X2 8.0 Y2 0.5 Z2 -0.8 DRX 0 DRY 0 DRZ 1",
        "DSEL BOX YMIN -1 ZMIN -1 YMAX 1 ZMAX 1",
        "DGEO LINE X1 0 Y1 5.5 Z1 -0.8 X2 8.0 Y2 5.5 Z2 -0.8 DRX 0 DRY 0 DRZ 1",
        "DSEL BOX",
        "DSEL GRP 2",
    ]


def test_aqb_designs_both_design_elements():
    assert _block("AQB") == ["BEAM 10,20 TYPE DSLN", "LC 1", "DESI ULTI"]


def test_the_deck_passes_its_own_checks():
    assert check(volume_beam.build().deck()) == []


# -- equivalence ----------------------------------------------------------


#: What each force table ends at, in both printouts. The original's
#: ``ECHO SPLT`` also prints a "Sectional Plots" heading, which the rebuild
#: leaves out, so that cannot be the stop.
STOPS = {10: "Design Element 20", 20: "+PROG AQB"}


def _forces(erg, element: int) -> list[tuple[str, ...]]:
    """The integrated forces of one design element: S N Vy Vz Mt My Mz."""
    return design_rows(erg, f"Design Element {element}", 7, stop=STOPS[element])


def _aqb_rows(erg, element: int) -> list[tuple[str, ...]]:
    """The AQB design rows of one design element, continuation lines included.

    The table runs from its heading to the next title line, which is the
    footnote under it: six spaces and a character.
    """
    text = erg.read_text(encoding="cp1252", errors="replace")
    text = text[text.rfind("Required Reinforcements") :]
    rows: list[tuple[str, ...]] = []
    current = None
    for line in text.splitlines()[1:]:
        if re.match(r"^ {6}\S", line):
            break
        lead = re.match(r"^\s{6,12}(\d+)\s+\d+\.\d+", line)
        if lead:
            current = int(lead.group(1))
        if current == element and NUMBER.findall(line):
            rows.append(tuple(NUMBER.findall(line)))
    return rows


@needs_sofistik
def test_the_hexahedral_beam_matches_the_original(tmp_path):
    from bearskin.run import run

    ours = build_and_run(volume_beam.build().deck(), tmp_path / "ours" / "bearskin.dat")
    ours = ours.with_suffix(".erg")

    assert ORIGINAL is not None
    theirs_dat = tmp_path / "theirs" / ORIGINAL.name
    theirs_dat.parent.mkdir(parents=True)
    shutil.copy(ORIGINAL, theirs_dat)
    result = run(theirs_dat, echo=False)
    assert result.ok, f"the reference deck did not run clean:\n{result.summary()}"
    theirs = theirs_dat.with_suffix(".erg")

    # The load sum, against the hand calculation and the original.
    sums = [design_rows(erg, "Sum of Loadings", 3, stop="Nodal") for erg in (ours, theirs)]
    assert sums[0] == sums[1] == [("0.0", "0.0", f"{2 * LINE_LOAD * volume_beam.SPAN:.1f}")]

    # Beam 20: every integrated force and every design row.
    compare_rows(_forces(ours, 20), _forces(theirs, 20), heading="Design Element 20", min_rows=17)
    compare_rows(_aqb_rows(ours, 20), _aqb_rows(theirs, 20), heading="AQB DSLN 20", min_rows=4)

    # Beam 10: the statics, to a bound that catches a fault and nothing finer.
    rows = _forces(ours, 10)
    assert len(rows) == 17
    for station, *_, moment, _mz in rows[1:-1]:
        x = float(station)
        statics = LINE_LOAD * x * (volume_beam.SPAN - x) / 2
        assert abs(float(moment) - statics) <= 0.05 * MIDSPAN, (x, moment, statics)
