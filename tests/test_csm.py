"""The erection sequence: CSM.

A staged bridge is not the same structure at every point in its life, and the
forces it ends up with depend on the order it was built in: the deck does not
help the pier carry the pier's own weight. CSM is where that order is written
down, and `tests/test_wommelsdorf.py`'s beam has no use for any of it.
"""

from __future__ import annotations

import pytest

from bearskin.model import Model
from bearskin.values import Q

from conftest import block_body as body


def test_a_stage_is_one_record():
    model = Model(trace=False)
    model.construction_stages().stage(10, "G_1", title="Cast foundation and pier")
    assert body(model, "CSM") == ['CS 10 TYPE G_1 TITL "Cast foundation and pier"']


def test_a_creep_step_carries_its_climate():
    model = Model(trace=False)
    model.construction_stages().stage(
        12, "C_1", days=15, humidity=70, temperature=10, steps=2
    )
    assert body(model, "CSM") == ["CS 12 TYPE C_1 T 15 RH 70 TEMP 10 NCRE 2"]


def test_the_notional_thickness_rule_comes_first():
    model = Model(trace=False)
    model.construction_stages(creep_thickness="GRP").stage(10, "G_1")
    assert body(model, "CSM") == ["CREP DEFQ GRP", "CS 10 TYPE G_1"]


def test_groups_and_loads_are_activated_at_a_stage():
    model = Model(trace=False)
    stages = model.construction_stages()
    stages.stage(10, "G_1").activate_groups([1, 2])
    stages.stage(38, "G_2").activate_loads([11, 12], factor=1.0)
    assert body(model, "CSM") == [
        "CS 10 TYPE G_1",
        "CS 38 TYPE G_2",
        "GRP NO 1,2 ICS1 10",
        "LC NO 11,12 ICS1 38 FACT 1.0",
    ]


def test_falsework_is_a_group_with_an_end():
    model = Model(trace=False)
    stages = model.construction_stages()
    stages.stage(10, "G_1").activate_groups(9, until=38)
    assert body(model, "CSM")[-1] == "GRP NO 9 ICS1 10 ATIL 38"


def test_the_stage_table_is_ordered_by_stage_not_by_what_ran_first():
    """Geometry, loads and sequence may be written in different modules."""
    model = Model(trace=False)
    stages = model.construction_stages()
    late = stages.stage(90, "C_1", days=36500)
    early = stages.stage(10, "G_1")
    late.activate_loads(20)
    early.activate_groups(1)
    assert body(model, "CSM") == [
        "CS 10 TYPE G_1",
        "CS 90 TYPE C_1 T 36500",
        "GRP NO 1 ICS1 10",
        "LC NO 20 ICS1 90",
    ]


def test_two_activations_of_one_stage_keep_the_order_they_were_written_in():
    model = Model(trace=False)
    stage = model.construction_stages().stage(10, "G_1")
    stage.activate_groups(2)
    stage.activate_groups(1)
    assert body(model, "CSM")[1:] == ["GRP NO 2 ICS1 10", "GRP NO 1 ICS1 10"]


def test_activation_takes_the_handles_the_model_hands_out():
    model = Model(trace=False)
    group = model.group(91, title="Deck")
    case = model.load_case("G", "Self weight")
    stage = model.construction_stages().stage(10, "G_1")
    stage.activate_groups(group)
    stage.activate_loads(case)
    assert body(model, "CSM")[1:] == ["GRP NO 91 ICS1 10", "LC NO 1 ICS1 10"]


def test_a_stage_renders_as_its_number():
    model = Model(trace=False)
    stage = model.construction_stages().stage(10, "G_1")
    assert int(stage) == 10
    assert stage.render() == "10"


def test_activation_methods_chain():
    model = Model(trace=False)
    model.construction_stages().stage(10, "G_1").activate_groups(1).activate_loads(11)
    assert len(body(model, "CSM")) == 3


def test_csm_runs_after_the_loads_and_before_the_analysis():
    model = Model(trace=False)
    model.analyse()
    model.construction_stages().stage(10, "G_1")
    model.load_case("G", "Self weight")
    heads = [
        line.split(" urs:")[0]
        for line in model.deck().lines()
        if line.startswith("+PROG")
    ]
    assert heads == ["+PROG SOFILOAD", "+PROG CSM", "+PROG ASE"]


# -- the +apply that makes the stages run ----------------------------------


def test_the_stage_table_is_applied_after_its_block():
    """CSM writes a second deck and computes nothing itself. Without the
    `+apply` every record is accepted and no stage is analysed."""
    model = Model(trace=False)
    model.construction_stages().stage(10, "G_1")
    lines = [line for line in model.deck().lines() if line]
    assert lines[-1] == '+apply "$(NAME)_csm.dat"  $ run the stages CSM wrote'
    assert lines[-2] == "END"


def test_the_deck_is_applied_once_however_many_handles_are_taken():
    model = Model(trace=False)
    model.construction_stages().stage(10, "G_1")
    model.construction_stages().stage(20, "C_1")
    assert len([line for line in model.deck().lines()
                if line.startswith("+apply")]) == 1


def test_the_analysis_block_still_follows_the_applied_deck():
    model = Model(trace=False)
    model.construction_stages().stage(10, "G_1")
    model.analyse()
    lines = [line for line in model.deck().lines() if line]
    assert lines.index('+apply "$(NAME)_csm.dat"  $ run the stages CSM wrote') < \
        lines.index("+PROG ASE urs:2 $ Analysis")


# -- the whole life of a group, and what is printed -------------------------


def test_a_group_table_says_everything_about_one_group_at_once():
    """The other way of addressing GRP: by group, not by stage."""
    model = Model(trace=False)
    stages = model.construction_stages()
    stages.stage(101, "G_1")
    stages.groups(1, first_stage=1, hinge_fixed=103, age=7, creep_factor=1)
    assert body(model, "CSM")[-1] == "GRP NO 1 ICS1 1 HFIX 103 T0 7 PHIF 1"


def test_a_group_table_takes_the_handle_the_model_handed_out():
    """An element group renders as its number, so it needs no repeating."""
    model = Model(trace=False)
    deck = model.element_group(7)
    stages = model.construction_stages()
    stages.stage(101, "G_1")
    stages.groups(deck, first_stage=101)
    assert body(model, "CSM")[-1] == "GRP NO 7 ICS1 101"


def test_the_group_table_follows_the_timeline_however_it_was_written():
    model = Model(trace=False)
    stages = model.construction_stages()
    stages.groups(1, first_stage=1)
    stages.stage(101, "G_1")
    stages.stage(102, "C_1", days=10)
    assert body(model, "CSM") == [
        "CS 101 TYPE G_1",
        "CS 102 TYPE C_1 T 10",
        "GRP NO 1 ICS1 1",
    ]


def test_a_selected_section_is_printed_after_the_group_table():
    model = Model(trace=False)
    stages = model.construction_stages()
    stages.stage(101, "G_1")
    stages.groups(1, first_stage=1)
    stages.output_beam(1004, x=Q(0, "m"))
    assert body(model, "CSM")[-2:] == ["GRP NO 1 ICS1 1", "SELE BEAM 1004 X 0[m]"]


def test_the_self_weight_rule_leads_the_block():
    model = Model(trace=False)
    model.construction_stages(dead_load="AUTO").stage(101, "G_1")
    assert body(model, "CSM") == ["CTRL DL AUTO", "CS 101 TYPE G_1"]


def test_the_group_and_selection_methods_chain():
    model = Model(trace=False)
    model.construction_stages().groups(1, first_stage=1).output_beam(1004)
    assert len(body(model, "CSM")) == 2


# -- a stage is named by its handle, not by its number -----------------------


def test_the_group_table_takes_stage_handles():
    model = Model(trace=False)
    stages = model.construction_stages()
    cast = stages.stage(101, "G_1")
    joined = stages.stage(103, "C_1", days=20)
    stages.groups(1, first_stage=cast, hinge_fixed=joined, age=7)
    assert body(model, "CSM")[-1] == "GRP NO 1 ICS1 101 HFIX 103 T0 7"


def test_a_stage_keyword_reaches_the_deck_bare():
    """ACTU is the stage being analysed, and CSM reads it as a literal."""
    model = Model(trace=False)
    stages = model.construction_stages()
    stages.stage(101, "G_1")
    stages.groups("ALL", first_stage="ACTU", dead_load_from="ACT1")
    assert body(model, "CSM")[-1] == "GRP NO ALL ICS1 ACTU ICSD ACT1"


def test_a_stage_removes_a_group_again_by_handle():
    model = Model(trace=False)
    stages = model.construction_stages()
    cast = stages.stage(10, "G_1")
    struck = stages.stage(38, "G_2")
    cast.activate_groups(9, until=struck)
    assert body(model, "CSM")[-1] == "GRP NO 9 ICS1 10 ATIL 38"


def test_loads_come_off_again_at_a_stage_named_by_handle():
    model = Model(trace=False)
    stages = model.construction_stages()
    applied = stages.stage(10, "G_1")
    removed = stages.stage(38, "G_2")
    applied.activate_loads(11, until=removed, factor=1.0)
    assert body(model, "CSM")[-1] == "LC NO 11 ICS1 10 ATIL 38 FACT 1.0"


def test_one_concrete_takes_ages_of_its_own():
    model = Model(trace=False)
    slab = model.concrete(grade="C30/37", no=4)
    stages = model.construction_stages()
    stages.concrete_age(slab, age=1, shrinkage_from=1)
    stages.concrete_age(slab, age=7, groups=[10, 40])
    stages.groups("-", first_stage=10, age=3)
    assert body(model, "CSM") == [
        "GRP NO - ICS1 10 T0 3",
        "CREP MNO 4 T0 1 TS 1",
        "CREP MNO 4 GRP 10,40 T0 7",
    ]


def test_a_concrete_age_says_something():
    stages = Model(trace=False).construction_stages()
    with pytest.raises(ValueError, match="age"):
        stages.concrete_age(4)
