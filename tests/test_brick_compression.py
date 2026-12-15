"""The first solid-element reference model: a concrete block under a patch load.

``bemess.dat/english/special/bric_design_compression.dat`` ships with SOFiSTiK
2027: a 1 m x 1 m x 0.25 m block of 500 hexahedra, held on its base, with
twelve nodal loads of 330 kN on one side, designed by BEMESS for the
reinforcement of a solid.

**What it proves.** The original prints no computed number of its own beyond
the load sum: BEMESS designs solid elements and says so, but *the BRIC
reinforcement can be plotted in WINGRAF (not printed here)*, and no ``ECHO``
option changes that. So the test asks ASE for two tables, by inserting
``ECHO DISP FULL`` and ``ECHO REAC FULL`` into the ASE block of **both**
decks, and compares them node by node: the six displacements of all 726
nodes and the three reactions of all 121 supported ones, each to the last
digit SOFiSTiK prints. That is the whole stiffness of the block, its supports
and its loading, compared. Beyond it, both runs must end in the same BEMESS
warning 461, *compression reinforcement necessary*, which is the design's one
printed verdict.

The nodes are matched by position, because the two decks number them
differently: the original lets SOFiMSHA generate the block from one ``BRIC``
record, and the rebuild writes every node and element itself.

**What it does not prove.** The reinforcement areas BEMESS found. They are
stored in the database and drawn by WINGRAF, and this repository reads
neither. The original's own hand check -- 1247 cm2/m2 by hand against 1438 from
BEMESS -- is kept in ``examples/brick_compression.py`` as constants, not
asserted against a run.

It also shows that ``FIX KF`` with no reference node, which the original
writes, and the plain ``FIX F`` the rebuild writes carry the load the same:
every reaction agrees.
"""

from __future__ import annotations

import functools
import re
import shutil

import pytest

from bearskin.check import check
from conftest import block_body, example_deck
from reference_run import by_position, compare_by_position

import brick_compression  # noqa: E402

ORIGINAL = example_deck(
    "bemess.dat", "english", "special", "bric_design_compression.dat"
)

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the BEMESS solid design example",
)

#: The two tables the test asks ASE for, and how many columns each prints.
TABLES = [("Nodal Displacements", 6, 726), ("Nodal Reactions", 3, 121)]

ECHO = "ECHO DISP FULL\r\nECHO REAC FULL\r\n"


def with_ase_echo(text: str) -> str:
    """Insert the two ECHO records after the HEAD of the deck's ASE block."""
    head = re.compile(r"(\+prog ase[^\n]*\n(?:[^\n]*\n)*?head[^\n]*\n)", re.I)
    match = head.search(text)
    assert match, "the deck has no ASE block with a HEAD record"
    return text[: match.end()] + ECHO + text[match.end() :]


@functools.cache
def _lines() -> tuple[str, ...]:
    return tuple(brick_compression.build().deck().lines())


# -- the deck itself ------------------------------------------------------


def test_the_block_is_500_solids_on_726_nodes():
    lines = list(_lines())
    assert sum(line.startswith("BRIC ") for line in lines) == 500
    assert sum(line.startswith("NODE ") for line in lines) == 726


def test_the_whole_base_is_held():
    lines = list(_lines())
    held = [line for line in lines if line.startswith("NODE ") and "FIX F" in line]
    assert len(held) == 11 * 11
    assert all(line.split()[7] == "0.0" for line in held)


def test_twelve_nodes_carry_the_patch_load():
    body = block_body(brick_compression.build(), "SOFILOAD")
    (load,) = [line.strip() for line in body if line.strip().startswith("NODE")]
    nodes, kind = load.split()[1], load.split()[3]
    assert len(nodes.split(",")) == 12
    assert kind == "PXX"
    assert load.endswith("P1 -330.0")


def test_the_reinforcement_directions_lead_the_design_parameters():
    lines = list(_lines())
    start = next(i for i, line in enumerate(lines) if "$ Design Parameters" in line)
    end = lines.index("END", start)
    body = [line for line in lines[start:end] if line and not line.startswith("$")]
    assert body[1:] == [
        "HEAD Design Parameters",
        "DI3D 0 0",
        "PARA NOG - DU 26 ASU 50 ASU2 40 ASU3 25",
    ]


def test_the_design_block_selects_the_distribution_and_the_case():
    lines = list(_lines())
    start = lines.index("+PROG BEMESS urs:6 $ Solid Design")
    body = [line for line in lines[start:] if line and not line.startswith("$")]
    assert body[1:4] == ["HEAD Solid Design", "CTRL LCR 1", "LC 2"]


def test_the_deck_passes_its_own_checks():
    assert check(brick_compression.build().deck()) == []


def test_the_echo_lands_after_the_ase_head():
    text = "+PROG ASE urs:4\r\nHEAD Analysis\r\nLC 2\r\nEND\r\n"
    assert with_ase_echo(text) == (
        "+PROG ASE urs:4\r\nHEAD Analysis\r\n" + ECHO + "LC 2\r\nEND\r\n"
    )


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_block_deforms_and_bears_as_the_original(tmp_path):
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

    results = {}
    for name, dat in (("ours", ours), ("theirs", theirs)):
        result = run(dat, echo=False)
        assert result.ok, f"{name} did not run clean:\n{result.summary()}"
        assert [m.number for m in result.messages] == [461], result.summary()
        results[name] = dat.with_suffix(".erg")

    for heading, columns, nodes in TABLES:
        compare_by_position(
            by_position(results["ours"], heading, columns),
            by_position(results["theirs"], heading, columns),
            heading=heading,
            min_rows=nodes,
        )
