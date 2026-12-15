"""Secondary groups and result sets: SOFIMSHA.

SOFIMSHA is used here the way a bridge model uses it --
not to build a system, but to add to one SOFIMSHC has already meshed. That is
what `SYST REST` means, and why the block has to open with it.

`tests/test_secondary_groups.py` covers the same records through a reference
model that is run. What is here is the behaviour that model does not reach:
the restart appearing once however many declarations follow it, and the
result-set records, which `sekundaere_gruppen_01.dat` does not use.

Every test that renders a record needs layer 2; `conftest` skips those when
there is no SOFiSTiK installation to generate it from.
"""

from __future__ import annotations

import pytest

from bearskin.model import Model, Point

from conftest import block_body as body


def meshed() -> Model:
    """A model with a SOFIMSHC system, which is what SOFIMSHA restarts."""
    model = Model(trace=False)
    model.system("spatial")
    model.point(0.0)
    return model


# -- the restart -----------------------------------------------------------


def test_the_block_opens_on_the_existing_database():
    model = meshed()
    model.secondary_group("CORN", title="Singular corners", quads=[1651, 3113])
    assert body(model, "SOFIMSHA")[0] == "SYST REST"


def test_the_restart_is_written_once_however_many_declarations():
    model = meshed()
    model.secondary_group("SD1", quads=[1651])
    model.secondary_group("SD2", quads=[3113])
    model.result_set("PIER")
    assert body(model, "SOFIMSHA").count("SYST REST") == 1


def test_sofimsha_runs_after_sofimshc():
    """It modifies a meshed database, so it cannot run before the mesh."""
    model = meshed()
    model.secondary_group("CORN", quads=[1651])
    heads = [
        line.split(" urs:")[0]
        for line in model.deck().lines()
        if line.startswith("+PROG")
    ]
    assert heads == ["+PROG SOFIMSHC", "+PROG SOFIMSHA"]


# -- secondary groups ------------------------------------------------------


def test_a_secondary_group_is_named_not_numbered():
    """A primary group is a number 1-999; a secondary group is four letters.

    `sofimsha_1.pdf` 3.9.2. Numbering one turns its selection records back
    into element definitions, and `QUAD 1651` then means a new quad whose
    nodes are all zero.
    """
    model = meshed()
    group = model.secondary_group("CORN", title="Singular corners", quads=[1651])
    assert group.render() == '"CORN"'
    assert body(model, "SOFIMSHA")[1:] == [
        'GRP "CORN" TITL "Singular corners"',
        " QUAD 1651",
    ]


def test_a_secondary_group_takes_beams_too():
    model = meshed()
    model.secondary_group("PIER", beams=[13001, 13002])
    assert body(model, "SOFIMSHA")[1:] == ['GRP "PIER"', " BEAM 13001,13002"]


def test_a_secondary_group_may_name_both():
    model = meshed()
    model.secondary_group("MIX", quads=1651, beams=13001)
    assert body(model, "SOFIMSHA")[1:] == [
        'GRP "MIX"',
        " QUAD 1651",
        " BEAM 13001",
    ]


def test_a_secondary_group_that_selects_nothing_is_refused():
    """An empty group is a typo, not a group to be filled in later."""
    model = meshed()
    with pytest.raises(TypeError, match="selects nothing"):
        model.secondary_group("EMPT")


# -- result sets -----------------------------------------------------------


def test_a_result_set_is_declared_then_tracked():
    """The header record is not decoration.

    Without it SOFiSTiK reports "RSET has to start with a headder-Record".
    """
    model = meshed()
    base = model.result_set("PIER", title="Pier base, concurrent forces")
    base.track_beam(13001, items=["N", "VY", "MY"], position=0.0)
    assert body(model, "SOFIMSHA")[1:] == [
        'RSET "PIER" TITL "Pier base, concurrent forces"',
        ' RSET "N" BEAM N NO 13001 X 0.0',
        ' RSET "VY" BEAM VY NO 13001 X 0.0',
        ' RSET "MY" BEAM MY NO 13001 X 0.0',
    ]


def test_each_tracked_item_carries_its_own_id():
    """Reusing the set's id for its items gets "has already been defined"."""
    model = meshed()
    base = model.result_set("PIER")
    base.track_beam(13001, items=["N", "VY"])
    ids = [line.split('"')[1] for line in body(model, "SOFIMSHA") if "RSET" in line]
    assert len(set(ids)) == len(ids)


def test_tracked_items_land_with_the_declaration_however_late_they_are_added():
    """The same rule as loads on a LoadCase."""
    model = meshed()
    base = model.result_set("PIER")
    base.track_beam(13001, items=["N"])
    model.secondary_group("CORN", quads=[1651])
    lines = body(model, "SOFIMSHA")[1:]
    assert lines[1].startswith(' RSET "N"')
    assert lines[2] == 'GRP "CORN"'


def test_a_result_set_renders_as_its_name():
    model = meshed()
    assert model.result_set("PIER").render() == '"PIER"'


# -- a model given as elements ---------------------------------------------
#
# The other use of SOFIMSHA, and the opposite one: not adding to a mesh
# SOFIMSHC built, but building the mesh. `tests/test_creep_two_span.py` covers
# these records through a reference model that is run; what is here is the
# behaviour that model does not reach.


def elements() -> Model:
    model = Model(trace=False)
    model.element_system("spatial", group_divisor=1000, gravity="+z")
    return model


def test_a_model_of_elements_writes_its_own_system_not_a_restart():
    model = elements()
    model.node(Point(0))
    assert body(model, "SOFIMSHA")[0] == "SYST 3D GDIV 1000 GDIR POSZ"


def test_a_node_is_not_a_structural_point():
    from bearskin.model import NodeRef, PointRef

    model = elements()
    node = model.node(Point(5, z=2), fix="PP")
    assert isinstance(node, NodeRef) and not isinstance(node, PointRef)
    assert body(model, "SOFIMSHA")[1] == "NODE 1 X 5 Y 0 Z 2 FIX PP"


def test_nodes_and_beams_are_numbered_apart():
    model = elements()
    first = model.node(Point(0))
    second = model.node(Point(1))
    beam = model.beam_element(first, second, section=3, divisions=2)
    assert (int(first), int(second), int(beam)) == (1, 2, 1)


def test_a_hinge_is_written_at_the_end_it_belongs_to():
    model = elements()
    a, b = model.node(Point(0)), model.node(Point(1))
    model.beam_element(a, b, hinge_end="MY")
    model.beam_element(b, a, hinge_start="MZ")
    assert body(model, "SOFIMSHA")[3:] == [
        "BEAM 1 NA 1 NE 2 EHIN MY",
        "BEAM 2 NA 2 NE 1 AHIN MZ",
    ]


def test_a_spring_supports_one_node_along_a_named_axis():
    model = elements()
    node = model.node(Point(0))
    model.spring(node, direction=(0, 0, 1.0), stiffness=1e6, transverse=1)
    assert body(model, "SOFIMSHA")[-1] == "SPRI 1 NA 1 DX 0 DY 0 DZ 1.0 CP 1000000.0 CT 1"


def test_a_spring_between_two_nodes_names_both():
    model = elements()
    a, b = model.node(Point(0)), model.node(Point(1))
    model.spring(a, to=b, direction=(1.0, 0, 0), stiffness=500)
    assert body(model, "SOFIMSHA")[-1] == "SPRI 1 NA 1 NE 2 DX 1.0 DY 0 DZ 0 CP 500"


def test_a_group_may_be_given_again_to_be_titled_later():
    """A hand-written deck labels a group once its elements exist, and the
    number is taken by then. One record does both, so this is a choice."""
    model = elements()
    model.element_group(1)
    model.node(x=0)
    model.element_group(1, title="Superstructure")
    assert [line for line in body(model, "SOFIMSHA") if line.startswith("GRP")] == [
        "GRP 1",
        'GRP 1 TITL "Superstructure"',
    ]


def test_a_group_used_as_a_context_closes_itself():
    """GRP is a mode. GRP * is how CADINP turns it off again."""
    model = elements()
    with model.element_group(1, title="Superstructure"):
        model.node(x=0)
    model.node(x=5)
    assert [line for line in body(model, "SOFIMSHA") if line.startswith("GRP")] == [
        'GRP 1 TITL "Superstructure"',
        "GRP *",
    ]


def test_a_group_used_without_a_context_closes_nothing():
    """What the reference decks write, and it must stay reachable."""
    model = elements()
    model.element_group(1)
    model.node(x=0)
    assert [line for line in body(model, "SOFIMSHA") if line.startswith("GRP")] == [
        "GRP 1"
    ]


def test_a_nested_group_goes_back_to_the_one_outside_it():
    model = elements()
    with model.element_group(1):
        with model.element_group(2):
            model.node(x=0)
    assert [line for line in body(model, "SOFIMSHA") if line.startswith("GRP")] == [
        "GRP 1",
        "GRP 2",
        "GRP 1",
        "GRP *",
    ]


def test_an_open_group_renders_as_its_number():
    """So it goes wherever the number does, CSM's group table included."""
    model = elements()
    group = model.element_group(7)
    assert (int(group), group.no, group.render()) == (7, 7, "7")
