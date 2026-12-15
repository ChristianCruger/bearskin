"""Bridge actions and loads on a meshed surface: SOFILOAD.

An action is a cause -- self weight, traffic, wind -- and its factors say how
load cases of that cause combine with every other. A beam model can take the
design code's defaults; a bridge states them, because EN 1990 Annex A2 differs
from Annex A1 and the national annexes differ again.
"""

from __future__ import annotations

import pytest

from bearskin.model import Model, NamedRef, Point, at_point
from conftest import block_body as body


def quads(model: Model) -> list[str]:
    return [line.strip() for line in body(model, "SOFILOAD") if "QUAD" in line]


def test_an_action_with_no_factors_takes_the_code_defaults():
    """What all three beam examples write, and it must not change."""
    model = Model(trace=False)
    model.action("G")
    assert body(model, "SOFILOAD") == ["ACT G"]


def test_the_eurocode_factors_are_named_and_emitted_in_the_manual_order():
    model = Model(trace=False)
    model.action(
        "G_1",
        partial_uls=1.35,
        partial_fav=1.00,
        psi0=1.0,
        psi1=1.0,
        psi2=1.0,
        part="G",
        superposition="perm",
        title="Self weight",
    )
    assert body(model, "SOFILOAD") == [
        'ACT G_1 GAMU 1.35 GAMF 1.0 PSI0 1.0 PSI1 1.0 PSI2 1.0 '
        'PART G SUP PERM TITL "Self weight"'
    ]


def test_the_order_is_the_declared_order_not_the_call_order():
    """The settings rule: a curated signature fixes emission order."""
    model = Model(trace=False)
    model.action("Q", superposition="exclusive", part="Q", partial_uls=1.35)
    assert body(model, "SOFILOAD") == ["ACT Q GAMU 1.35 PART Q SUP EXCL"]


def test_an_unset_factor_is_not_written():
    model = Model(trace=False)
    model.action("Q", partial_uls=1.35, psi2=0.5)
    assert body(model, "SOFILOAD") == ["ACT Q GAMU 1.35 PSI2 0.5"]


def test_a_zero_factor_is_a_real_value():
    """Traffic that relieves is traffic that can be absent: GAMF 0, not unset."""
    model = Model(trace=False)
    model.action("Gr1a", partial_uls=1.35, partial_fav=0.0)
    assert body(model, "SOFILOAD") == ["ACT Gr1a GAMU 1.35 GAMF 0.0"]


def test_a_keyword_value_is_emitted_bare_not_quoted():
    model = Model(trace=False)
    model.action("Q", part="Q", superposition="exclusive")
    assert "PART Q SUP EXCL" in body(model, "SOFILOAD")[0]


# -- loads on a meshed surface --------------------------------------------


def test_a_pressure_loads_a_whole_group_of_quads():
    model = Model(trace=False)
    model.load_case("G", "Surfacing").surface_pressure(3.5, group=3)
    assert quads(model) == ["QUAD GRP 3 TYPE PG P 3.5"]


def test_a_temperature_gradient_keeps_its_sign():
    """The sign says which face is warmer, so it is not an absolute value."""
    model = Model(trace=False)
    model.load_case("T", "Deck warmer on top").temperature_gradient(-15.0, group=3)
    assert quads(model) == ["QUAD GRP 3 TYPE DTZ P -15.0"]


def test_any_other_quad_load_type_is_reachable():
    model = Model(trace=False)
    model.load_case("G", "Something else").quad_load(kind="PZZ", value=2.0, group=4)
    assert quads(model) == ["QUAD GRP 4 TYPE PZZ P 2.0"]


def test_a_quad_load_takes_a_secondary_group_handle():
    model = Model(trace=False)
    zone = model.secondary_group("CORN", quads=[1651, 3113])
    model.load_case("G", "Zoned").surface_pressure(3.5, group=zone)
    assert quads(model) == ['QUAD GRP "CORN" TYPE PG P 3.5']


def test_several_loads_stay_in_the_order_they_were_added():
    model = Model(trace=False)
    case = model.load_case("G", "Two surfaces")
    case.surface_pressure(3.5, group=3)
    case.surface_pressure(1.5, group=4)
    assert quads(model) == [
        "QUAD GRP 3 TYPE PG P 3.5",
        "QUAD GRP 4 TYPE PG P 1.5",
    ]


def test_quad_loads_chain():
    model = Model(trace=False)
    case = model.load_case("G", "Chained")
    assert case.surface_pressure(3.5, group=3).temperature_gradient(-15.0, group=3)
    assert len(quads(model)) == 2


# -- a position given by naming an object ----------------------------------


def lines(model: Model) -> list[str]:
    return [line.strip() for line in body(model, "SOFILOAD") if "LINE" in line]


def _two_points(model: Model) -> tuple:
    return model.point(Point(0)), model.point(Point(6))


def test_a_free_line_load_names_its_two_points_and_no_line():
    """The keyword fills X and the object number fills Y. See AtPoint."""
    model = Model(trace=False)
    start, end = _two_points(model)
    case = model.load_case(title="Axial stress")
    case.line_load(None, "PXX", 12.0, value_end=13.0,
                   start=at_point(start), end=at_point(end))
    assert lines(model) == [
        "LINE TYPE PXX P1 12.0 P2 13.0 X1 GPT Y1 1 X2 GPT Y2 2"
    ]


def test_a_named_position_may_be_a_mesh_node_instead():
    model = Model(trace=False)
    start, end = _two_points(model)
    case = model.load_case(title="x")
    case.line_load(None, "PZZ", 1.0,
                   start=at_point(start, "SPT"), end=at_point(end, "SPT"))
    assert lines(model)[0].endswith("X1 SPT Y1 1 X2 SPT Y2 2")


def test_a_load_on_a_structural_line_still_writes_its_reference():
    model = Model(trace=False)
    start, end = _two_points(model)
    span = model.line(start, end)
    case = model.load_case(title="x")
    case.line_load(span, "PG", 70)
    assert lines(model) == ["LINE SLN 1 TYPE PG P1 70"]


def test_a_named_position_is_not_a_point_and_neither_is_a_kind_of_the_other():
    model = Model(trace=False)
    start, _ = _two_points(model)
    named = at_point(start)
    assert not isinstance(named, Point)
    assert not hasattr(named, "render")


def test_one_end_named_and_the_other_a_coordinate_is_allowed():
    """CADINP reads the two ends apart, so nothing here has to match them."""
    model = Model(trace=False)
    start, end = _two_points(model)
    case = model.load_case(title="x")
    case.line_load(None, "PXX", 1.0, start=at_point(start), end=Point(6, z=0.2))
    assert lines(model)[0].endswith("X1 GPT Y1 1 X2 6 Y2 0 Z2 0.2")



def test_a_point_handle_is_a_named_position_without_at_point():
    """The handle says what it names, so the record is the same as at_point's."""
    model = Model(trace=False)
    start, end = _two_points(model)
    case = model.load_case(title="x")
    case.line_load(kind="PXX", value=12.0, start=start, end=end)
    case.line_load(kind="PXX", value=12.0, start=at_point(start), end=at_point(end))
    first, second = lines(model)
    assert first == second == "LINE TYPE PXX P1 12.0 X1 GPT Y1 1 X2 GPT Y2 2"


def test_a_node_handle_names_a_mesh_node():
    model = Model(trace=False)
    a, b = model.node(x=0), model.node(x=1)
    case = model.load_case(title="x")
    case.line_load(kind="PZZ", value=1.0, start=a, end=b)
    assert lines(model)[0].endswith("X1 SPT Y1 1 X2 SPT Y2 2")


def test_a_line_load_on_a_beam_group_takes_group_as_area_load_does():
    model = Model(trace=False)
    case = model.load_case(title="x")
    case.line_load(group=NamedRef("BXAN"), value=10.0)
    case.line_load(group=3, value=10.0)
    assert lines(model) == [
        'LINE BGRP "BXAN" TYPE PG P1 10.0',
        "LINE BGRP 3 TYPE PG P1 10.0",
    ]
    start, end = _two_points(model)
    with pytest.raises(TypeError, match="line, or a group"):
        case.line_load(model.line(start, end), group=3, value=1.0)


def test_a_load_case_of_no_action_needs_no_placeholder():
    model = Model(trace=False)
    model.load_case(title="Unit axial", no=1)
    model.load_case(no=2)
    assert [line for line in body(model, "SOFILOAD") if line.startswith("LC")] == [
        'LC 1 TYPE NONE TITL "Unit axial"',
        "LC 2 TYPE NONE",
    ]


# -- an action is a handle, not a repeated letter ---------------------------


def test_an_action_hands_back_a_handle_that_writes_the_keyword_bare():
    model = Model(trace=False)
    permanent = model.action("G_1")
    model.load_case(permanent, "Self weight", dead_load_factor=1.0)
    assert body(model, "SOFILOAD") == [
        "ACT G_1",
        'LC 1 TYPE G_1 FACD 1.0 TITL "Self weight"',
    ]


def test_an_action_prints_as_its_keyword_so_a_title_still_reads():
    """combination_title reads the action off a load case."""
    from bearskin.model import combination_title

    model = Model(trace=False)
    permanent = model.action("G")
    variable = model.action("Q")
    dead = model.load_case(permanent, "dead")
    live = model.load_case(variable, "live")
    assert combination_title([(dead, 1.35), (live, 1.5)]) == "1.35G(1)+1.5Q(2)"


def test_a_plain_keyword_still_works_where_the_handle_does():
    model = Model(trace=False)
    model.action("G")
    model.load_case("G", "Self weight")
    assert body(model, "SOFILOAD")[1] == 'LC 1 TYPE G TITL "Self weight"'


def test_an_action_is_not_a_ref_and_carries_no_number():
    from bearskin.model import ActionRef, Ref

    model = Model(trace=False)
    permanent = model.action("G")
    assert isinstance(permanent, ActionRef) and not isinstance(permanent, Ref)
    assert str(permanent) == "G" and permanent.render() == "G"


def test_a_line_load_on_nothing_or_with_two_references_raises():
    model = Model(trace=False)
    case = model.load_case(title="x")
    with pytest.raises(TypeError, match="names a line"):
        case.line_load(value=10.0)
    with pytest.raises(TypeError, match="leave reference= out"):
        case.line_load(group=3, value=10.0, reference="QGRP")
