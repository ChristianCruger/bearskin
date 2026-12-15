"""The bedded-slab reference model: a floor slab that lifts off its bedding.

``ase.dat/english/nonlinear_quad/ase_bed_uplift.dat`` ships with SOFiSTiK
2027: 80 quads on 99 nodes, a bedding that carries no tension and whose shear
is limited by friction, two edge loads, and one non-linear ASE run.

**What it proves.** The original prints the load and the iteration, and no
result table for a system of this size. So the test asks ASE for the
displacements by inserting ``ECHO DISP FULL`` into the ASE block of **both**
decks, and compares all six components at all 99 nodes, each to the last
digit SOFiSTiK prints. A bedding that did not lift off, or lifted off in the
wrong place, moves every one of them; so does a friction limit that does
not act, because the slab then slides differently. Both runs must also report
the same messages.

The comparison is sharp where it matters. Run linearly, the same deck lifts
the far corner by 4.0 mm instead of 29.4 mm, so a deck that lost its
``SYST PROB NONL`` fails here at once.

**What it does not prove.** Three things, each measured by running variants
of this deck:

* that ``CRAC 0`` reaches ASE. ASE gives a quad bedding ``CRAC 0`` when
  AQUA gives it none (``ase_1.pdf`` 3.42, note 5), and AQUA presets ``CRAC``
  to 0 when ``MUE`` is given (``aqua_1.pdf`` 3.12). So the deck with
  ``CRAC`` left out, with ``CRAC`` and ``MUE`` left out, and with ``CRAC 0``
  alone all give the same 99 rows. The cut-off itself does act: with
  ``CRAC 1E9`` the far corner lifts 3.7 mm, not 29.4 mm, so the bedding
  goes into tension when nothing cuts it off. ``CRAC 5`` gives 29.1 mm, so
  the parameter is read;
* that the friction limit acts. Both loads are vertical, so no bedding
  shear reaches it;
* the bedding stresses and the internal forces of the slab. They follow from
  the displacements of the same mesh, but they are not compared here.
"""

from __future__ import annotations

import functools
import re
import shutil

import pytest

from bearskin.check import check
from conftest import block_body, example_deck
from reference_run import by_position, compare_by_position

import bed_uplift  # noqa: E402

ORIGINAL = example_deck("ase.dat", "english", "nonlinear_quad", "ase_bed_uplift.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the ASE bedding uplift example",
)

ECHO = "ECHO DISP FULL\r\n"


def with_ase_echo(text: str) -> str:
    """Insert the ECHO record after the HEAD of the deck's ASE block."""
    head = re.compile(r"(prog ase[^\n]*\n(?:[^\n]*\n)*?head[^\n]*\n)", re.I)
    match = head.search(text)
    assert match, "the deck has no ASE block with a HEAD record"
    return text[: match.end()] + ECHO + text[match.end() :]


@functools.cache
def _lines() -> tuple[str, ...]:
    return tuple(bed_uplift.build().deck().lines())


# -- the deck itself ------------------------------------------------------


def test_the_slab_is_80_quads_on_99_nodes():
    lines = list(_lines())
    assert sum(line.startswith("QUAD ") for line in lines) == 80
    assert sum(line.startswith("NODE ") for line in lines) == 99


def test_every_quad_carries_the_slab_and_its_bedding():
    quads = [line for line in _lines() if line.startswith("QUAD ")]
    assert all(line.endswith("MNO 1 MRF 2 T 0.3[m]") for line in quads)
    assert quads[0] == "QUAD 101 101 102 202 201 MNO 1 MRF 2 T 0.3[m]"


def test_the_bedding_carries_no_tension_and_slides_on_friction():
    assert "BMAT 1 C 5000 CT 200 CRAC 0 MUE 0.8" in block_body(
        bed_uplift.build(), "AQUA"
    )


def test_the_analysis_is_nonlinear():
    assert block_body(bed_uplift.build(), "ASE") == ["SYST PROB NONL", "LC 1"]


def test_the_deck_passes_its_own_checks():
    assert check(bed_uplift.build().deck()) == []


def test_the_echo_lands_after_the_ase_head():
    text = "PROG ASE URS:3\r\nHEAD\r\nSYST PROB NONL\r\nEND\r\n"
    assert with_ase_echo(text) == (
        "PROG ASE URS:3\r\nHEAD\r\n" + ECHO + "SYST PROB NONL\r\nEND\r\n"
    )


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_slab_lifts_off_as_the_original(tmp_path):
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
    messages = {}
    for name, dat in (("ours", ours), ("theirs", theirs)):
        result = run(dat, echo=False)
        assert result.ok, f"{name} did not run clean:\n{result.summary()}"
        messages[name] = sorted(m.number for m in result.messages)
        results[name] = dat.with_suffix(".erg")
    assert messages["ours"] == messages["theirs"]

    heading = "Nodal Displacements"
    mine = by_position(results["ours"], heading, 6)
    reference = by_position(results["theirs"], heading, 6)
    compare_by_position(mine, reference, heading=heading, min_rows=99)

    # The point of the model: some of the slab lifts off. With Z down a node
    # that rises has a negative uz, and a linear bedding would allow none.
    uz = [float(row[2]) for row in reference.values()]
    assert min(uz) < 0 < max(uz)
