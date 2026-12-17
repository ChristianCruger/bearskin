"""What `Model` derives about the mesh: CTRL MESH, and which mesher has SYST.

The rules are in `ModelCore._placed`. The reference models run them through
SOFiSTiK; what is here is each rule on its own, and each way to override it.
"""

from __future__ import annotations

from typing import Any

import pytest

from bearskin.model import Area, LineRef, Model
from bearskin.modules import sofimsha, sofimshc
from bearskin.values import Kw

from conftest import block_body as body


def plate(kind: Any = "spatial") -> Model:
    """A system and four corners joined by lines."""
    model = Model(trace=False)
    model.system(kind)
    corners = [model.point(x, y) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
    model.lines(corners, closed=True)
    return model


def add_area(model: Model) -> Area:
    edges = [LineRef(no) for no in (1, 2, 3, 4)]
    return model.area(boundary=edges, thickness=200)


def mesh(model: Model) -> list[str]:
    return [line for line in body(model, "SOFIMSHC") if line.startswith("CTRL MESH")]


def heads(model: Model) -> list[str]:
    return [line for line in model.deck().lines() if line.startswith("+PROG")]


# -- CTRL MESH ---------------------------------------------------------------


def test_the_mesh_follows_the_highest_geometry_declared():
    model = plate()
    assert mesh(model) == ["CTRL MESH 1"]
    area = add_area(model)
    assert mesh(model) == ["CTRL MESH 2"]
    model.volume(boundary=[area])
    assert mesh(model) == ["CTRL MESH 3"]


def test_points_alone_are_meshed():
    model = Model(trace=False)
    model.system("spatial")
    assert mesh(model) == []
    model.point(0)
    assert mesh(model) == ["CTRL MESH 1"]


def test_the_derived_mesh_follows_the_system():
    model = Model(trace=False)
    model.sofimshc.control(element_size=0.5)
    model.system("spatial")
    model.point(0)
    assert body(model, "SOFIMSHC")[:3] == ["CTRL HMIN 0.5", "SYST 3D", "CTRL MESH 1"]


def test_a_stated_meshing_wins():
    model = plate()
    add_area(model)
    model.sofimshc.control(meshing="off")
    assert mesh(model) == ["CTRL MESH 0"]


@pytest.mark.parametrize("state", [
    lambda m: m.control("SOFIMSHC", Kw("MESH"), 33),
    lambda m: m.control("SOFIMSHC", "MESH", 33),
    lambda m: m.add("SOFIMSHC", sofimshc.ctrl(Kw("MESH"), 33)),
    lambda m: m.add("SOFIMSHC", sofimshc.ctrl(val=33, opt=Kw("MESH"))),
    lambda m: m.raw("SOFIMSHC", "CTRL HMIN 1\nctrl mesh 33"),
    lambda m: m.raw("SOFIMSHC", "CTRL HMIN 1; CTRL VAL 33 OPT MESH"),
])
def test_an_escape_hatch_states_it_too(state):
    model = plate()
    state(model)
    assert "CTRL MESH 1" not in body(model, "SOFIMSHC")


def test_geometry_written_as_text_counts():
    model = plate()
    model.raw("SOFIMSHC", "SAR 1 T 200[mm]\nSARB OUT 1,2,3,4")
    assert mesh(model) == ["CTRL MESH 2"]


def test_a_comment_or_a_title_states_nothing():
    model = plate()
    model.raw("SOFIMSHC", "CTRL HMIN 1 $ no mesh; SAR")
    model.raw("SOFIMSHC", "GRP 1 TITL 'a; SAR 1'")
    assert mesh(model) == ["CTRL MESH 1"]


def test_a_kept_system_derives_no_mesh():
    assert mesh(plate("keep")) == []
    assert mesh(plate(Kw("rest"))) == []


def test_a_second_mesher_block_does_not_change_the_first():
    model = plate()
    with model.analysis("Second", module="SOFIMSHC"):
        model.add("SOFIMSHC", sofimshc.syst(Kw("REST")))
        model.sofimshc.control(meshing="off")
        add_area(model)
    first = model.deck().programs[0]
    assert "CTRL MESH 1" in [line for node in first.body for line in node.render(None)]


def test_an_element_shape_is_added_to_the_derived_mesh():
    model = plate()
    model.sofimshc.control(element_shape="quadrilateral", element_size=0.5)
    add_area(model)
    assert mesh(model) == ["CTRL MESH 66"]


def test_an_element_shape_with_no_derived_mesh_is_refused():
    model = plate()
    model.sofimshc.control(element_shape="quadrilateral")
    model.sofimshc.control(meshing="beams_and_shells")
    with pytest.raises(ValueError, match="one control\\(\\) call"):
        model.deck()
    model.sofimshc.control(meshing="beams", element_shape="triangular")
    model.deck()
    with pytest.raises(ValueError, match="element shape"):
        plate().sofimshc.control(element_shape="round")  # type: ignore[arg-type]


# -- which mesher has the system ---------------------------------------------


def test_a_model_of_elements_has_no_sofimshc_block():
    model = Model(trace=False)
    model.system("spatial", gravity="+z")
    model.node(0)
    assert heads(model) == ["+PROG SOFIMSHA urs:1 $ Elements"]


def test_the_system_heads_the_block_however_late_it_is_declared():
    model = Model(trace=False)
    model.element_group(1)
    model.node(0)
    model.system("spatial")
    assert body(model, "SOFIMSHA")[0] == "SYST 3D"


def test_the_system_goes_ahead_of_geometry_declared_before_it():
    model = Model(trace=False)
    model.point(0)
    model.system("spatial")
    assert body(model, "SOFIMSHC")[:2] == ["SYST 3D", "CTRL MESH 1"]


def test_a_control_declared_before_the_system_stays_before_it():
    """CTRL REST says what SYST REST may delete."""
    model = Model(trace=False)
    model.control("SOFIMSHA", Kw("REST"), 2)
    model.system("keep")
    model.node(0)
    assert body(model, "SOFIMSHA")[:2] == ["CTRL REST 2", "SYST REST"]


def programs(model: Model) -> list[tuple[str, list[str]]]:
    return [
        (block.module, [line for node in block.body for line in node.render(None)
                        if line.startswith("SYST")])
        for block in model.deck().programs
    ]


def test_every_later_block_of_elements_restarts():
    """Whichever was declared first: blocks are written in run order."""
    model = Model(trace=False)
    model.system("spatial")
    with model.analysis("Later pass", module="SOFIMSHA"):
        model.node(1)
    model.node(0)
    assert programs(model) == [("SOFIMSHA", ["SYST 3D"]), ("SOFIMSHA", ["SYST REST"])]
    model.point(0)
    assert programs(model) == [
        ("SOFIMSHC", ["SYST 3D"]),
        ("SOFIMSHA", ["SYST REST"]),
        ("SOFIMSHA", ["SYST REST"]),
    ]


def test_groups_over_a_kept_system_need_no_sofimshc_block():
    model = Model(trace=False)
    model.system("keep")
    model.secondary_group("CORN", quads=[1])
    assert programs(model) == [("SOFIMSHA", ["SYST REST"])]


def test_nodes_written_as_text_are_a_model_of_elements():
    model = Model(trace=False)
    model.system("spatial")
    model.raw("SOFIMSHA", "GRP 1; NODE 1 X 0 Y 0 Z 0")
    assert heads(model) == ["+PROG SOFIMSHA urs:1 $ Elements"]


def test_a_block_laid_out_without_a_title_keeps_the_derived_one():
    model = Model(trace=False)
    model.block("SOFIMSHA", pad_top=True)
    model.system("spatial")
    model.node(0)
    assert heads(model) == ["+PROG SOFIMSHA urs:1 $ Elements"]


def test_a_directive_after_a_block_that_is_not_written_is_refused():
    model = Model(trace=False)
    model.system("spatial")
    model.node(0)
    model.directive("+sys echo", after="SOFIMSHC")
    with pytest.raises(ValueError, match="follows SOFIMSHC"):
        model.deck()


def test_geometry_declared_after_the_elements_moves_the_system_back():
    """A deck can be built twice, so nothing may be decided for good."""
    model = Model(trace=False)
    model.system("spatial")
    model.node(0)
    assert body(model, "SOFIMSHA")[0] == "SYST 3D"
    model.point(0)
    assert body(model, "SOFIMSHC")[0] == "SYST 3D"
    assert body(model, "SOFIMSHA")[0] == "SYST REST"
    assert model.deck().render() == model.deck().render()


def test_a_stated_restart_is_not_repeated():
    model = plate()
    model.add("SOFIMSHA", sofimsha.syst(Kw("REST"), gdiv=1000))
    model.node(0)
    assert [x for x in body(model, "SOFIMSHA") if x.startswith("SYST")] == [
        "SYST REST GDIV 1000"
    ]


def test_groups_over_a_mesh_keep_their_title():
    model = plate()
    model.secondary_group("CORN", quads=[1])
    assert heads(model)[-1].endswith("$ Secondary Groups")


def test_a_second_system_is_refused():
    with pytest.raises(ValueError, match="already has a system"):
        plate().system("spatial")


def test_element_system_still_works_and_says_what_replaces_it():
    model = Model(trace=False)
    with pytest.warns(DeprecationWarning, match="call system\\(\\)"):
        model.element_system("spatial", group_divisor=1000)
    model.node(0)
    assert body(model, "SOFIMSHA")[0] == "SYST 3D GDIV 1000"


def test_the_derived_records_trace_to_the_model_script():
    model = Model()
    model.system("spatial")
    model.point(0)
    model.node(1)
    sources = [
        record.source for block in model.deck().programs for record in block.body
        if getattr(record, "name", "") in ("SYST", "CTRL")
    ]
    assert len(sources) == 3
    assert all(s and "test_meshing.py" in s for s in sources)
