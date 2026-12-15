"""A model split across Python modules: the acceptance gate for WP11.

``examples/quad_bridge/`` is ``examples/quad_tbeam.py`` cut into six files --
config, materials, geometry, loads, design and main -- and it writes the same
deck. That is what this test asserts, line for line, because it is the whole
claim: **splitting a model across Python modules changes nothing about the
deck.** A Teddy project of the same size would be split across ``.dat`` files
held together by ``#include``, and bearskin does not reproduce that. The split
happens in Python and one resolved file comes out.

**There is no results run here.** ``tests/test_quad_tbeam.py`` runs the same
deck against the original and compares the design table. Running it twice
would prove nothing new and cost a minute.

**What it proves.** That block order is derived and not written: ``design.py``
declares ASE, DECREATOR, MAXIMA and BEAM records in one function, after
``materials.py`` has declared AQUA, and the blocks still come out in canonical
order. That handles cross module boundaries without an object number being
typed. And that the only difference between the two decks is the one line of
header text the package deliberately changes.
"""

from __future__ import annotations

from bearskin.check import check

import quad_tbeam  # noqa: E402
from quad_bridge import main as quad_bridge  # noqa: E402


def test_the_package_writes_the_same_deck_as_the_single_file():
    """Only the header differs, and only because the package says so."""
    ours = quad_bridge.build().deck().lines()
    theirs = quad_tbeam.build().deck().lines()
    assert len(ours) == len(theirs)
    differing = [
        (mine, other) for mine, other in zip(ours, theirs) if mine != other
    ]
    rebuilt = "! Rebuilt from decreator.dat/decreator_02_quads_simple.dat"
    assert differing == [(f"{rebuilt}, as a Python package.", f"{rebuilt}.")]


def test_the_blocks_come_out_in_canonical_order():
    """design.py declares four modules in one function; deck() orders them."""
    lines = quad_bridge.build().deck().lines()
    assert [line.split(" $ ")[0] for line in lines if line.startswith("+PROG")] == [
        "+PROG AQUA urs:1",
        "+PROG SOFIMSHC urs:2",
        "+PROG SOFILOAD urs:3",
        "+PROG ASE urs:4",
        "+PROG DECREATOR urs:5",
        "+PROG MAXIMA urs:6",
        "+PROG BEAM urs:7",
    ]


def test_each_module_hands_back_handles_rather_than_numbers():
    """The handles carry the numbers across the module boundaries."""
    from bearskin.model import Model

    from quad_bridge import geometry, materials

    model = Model(trace=False)
    grades = materials.build(model)
    shape = geometry.build(model, grades)
    assert int(grades.section) == 1
    assert int(shape.flange) == 1 and int(shape.web) == 2
    assert int(shape.soffit) == 11


def test_the_deck_passes_its_own_checks():
    assert check(quad_bridge.build().deck()) == []
