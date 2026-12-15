"""Solid elements: the grid, the records, their loads and their design.

``tests/test_brick_compression.py`` and ``tests/test_volume_beam.py`` cover
these methods through two reference models that are run. What is here is the
behaviour those two do not reach, or reach only inside a deck of thousands of
records: the grid arithmetic, which needs no SOFiSTiK at all, and each record
on its own.

Every test that renders a record needs layer 2; ``conftest`` skips those when
there is no SOFiSTiK installation to generate it from.
"""

from __future__ import annotations

import math

import pytest

from bearskin.check import check
from bearskin.model import (
    BoundingBox,
    IntegrationBox,
    Model,
    Point,
    StraightLine,
    brick_grid,
)

from conftest import block_body as body

UNIT_CUBE = [
    Point(0, 0, 0), Point(1, 0, 0), Point(1, 1, 0), Point(0, 1, 0),
    Point(0, 0, 1), Point(1, 0, 1), Point(1, 1, 1), Point(0, 1, 1),
]


# -- the grid ---------------------------------------------------------------


def test_a_grid_has_one_node_more_than_elements_along_each_edge():
    grid = brick_grid(UNIT_CUBE, (2, 3, 4))
    assert len(grid.coordinates) == 3 * 4 * 5
    assert len(grid.cells()) == 2 * 3 * 4


def test_the_first_division_runs_from_the_first_corner_to_the_second():
    grid = brick_grid(UNIT_CUBE, (2, 1, 1))
    assert grid.coordinates[1, 0, 0] == (0.5, 0.0, 0.0)
    assert grid.coordinates[2, 1, 1] == (1.0, 1.0, 1.0)


def test_a_cell_lists_its_corners_in_brick_order():
    grid = brick_grid(UNIT_CUBE, (1, 1, 1))
    (cell,) = grid.cells()
    assert [grid.coordinates[at] for at in cell] == [
        (p.x, p.y, p.z) for p in UNIT_CUBE
    ]


def test_points_are_the_coordinates_as_points():
    grid = brick_grid(UNIT_CUBE, (1, 1, 1))
    assert grid.points[1, 1, 1] == Point(1.0, 1.0, 1.0)


def test_a_coordinate_is_rounded_to_the_nanometre():
    corners = [Point(p.x, p.y, -1.6 * p.z) for p in UNIT_CUBE]
    grid = brick_grid(corners, (1, 1, 6))
    assert grid.coordinates[0, 0, 1] == (0.0, 0.0, -0.266666667)
    assert grid.coordinates[0, 0, 0] == (0.0, 0.0, 0.0)  # not -0.0


def test_a_block_has_eight_corners():
    with pytest.raises(ValueError, match="eight corners"):
        brick_grid(UNIT_CUBE[:4], (1, 1, 1))


def test_every_division_is_at_least_one():
    with pytest.raises(ValueError, match="at least 1"):
        brick_grid(UNIT_CUBE, (1, 0, 1))


def test_a_corner_must_be_numbers():
    from bearskin.values import Var

    corners = [Point(Var("a"))] + UNIT_CUBE[1:]
    with pytest.raises(TypeError, match="must be numbers"):
        brick_grid(corners, (1, 1, 1))


# -- the records ------------------------------------------------------------


def _cube(model: Model) -> list:
    concrete = model.concrete(grade=30, kind="C")
    nodes = [model.node(p) for p in UNIT_CUBE]
    model.brick(nodes, material=concrete)
    return nodes


def test_a_brick_names_its_eight_nodes_in_order():
    model = Model(trace=False)
    model.element_system("spatial")
    _cube(model)
    assert body(model, "SOFIMSHA")[-1] == "BRIC 1 1 2 3 4 5 6 7 8 MNO 1"


def test_a_brick_has_eight_nodes():
    model = Model(trace=False)
    nodes = [model.node(p) for p in UNIT_CUBE]
    with pytest.raises(ValueError, match="eight corner nodes"):
        model.brick(nodes[:4])


def test_elements_after_a_mesh_restart_it_once():
    model = Model(trace=False)
    model.system("spatial")
    model.point(x=0)
    _cube(model)
    records = body(model, "SOFIMSHA")
    assert records[0] == "SYST REST"
    assert records.count("SYST REST") == 1


def test_a_model_of_elements_alone_is_not_restarted():
    model = Model(trace=False)
    model.element_system("spatial")
    _cube(model)
    assert "SYST REST" not in body(model, "SOFIMSHA")


def test_an_area_that_bounds_a_volume_has_no_thickness_or_material():
    model = Model(trace=False)
    model.system("spatial")
    points = [model.point(x=x, y=y) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
    model.area(boundary=model.lines(points, closed=True))
    assert "SAR 1" in body(model, "SOFIMSHC")


def test_a_volume_names_the_areas_that_close_round_it():
    model = Model(trace=False)
    model.system("spatial")
    concrete = model.concrete(grade=30, kind="C")
    points = [model.point(x=x, y=y) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
    faces = [model.area(boundary=model.lines(points, closed=True)) for _ in range(2)]
    model.volume(boundary=faces, material=concrete, group=3, title="Core")
    assert body(model, "SOFIMSHC")[-2:] == [
        'SVO 1 GRP 3 MNO 1 TITL "Core"',
        "SVOB OUT 1,2",
    ]


# -- loads ------------------------------------------------------------------


def test_a_node_load_names_its_nodes():
    model = Model(trace=False)
    model.element_system("spatial")
    nodes = _cube(model)
    case = model.load_case(title="Patch")
    case.node_load(nodes[1], "PXX", -330)
    case.node_load(nodes[2:4], value=10)
    assert body(model, "SOFILOAD")[-2:] == [
        "   NODE 2 TYPE PXX P1 -330",
        "   NODE 3,4 TYPE PG P1 10",
    ]


def test_a_brick_load_takes_elements_or_groups():
    model = Model(trace=False)
    case = model.load_case(title="Weight")
    case.brick_load(group=[1, 2], kind="PZZ", value=5.0)
    case.brick_load(7, value=25)
    assert body(model, "SOFILOAD")[-2:] == [
        "   BRIC GRP 1,2 TYPE PZZ P 5.0",
        "   BRIC 7 TYPE PG P 25",
    ]


def test_a_brick_load_refuses_a_brick_handle():
    """A group offsets the number, so the handle would load the wrong one."""
    model = Model(trace=False)
    model.element_system("spatial", group_divisor=1000)
    corners = [model.node(x, y, z) for z in (0, 1) for x, y in
               ((0, 0), (1, 0), (1, 1), (0, 1))]
    model.element_group(2)
    brick = model.brick(corners)
    case = model.load_case(title="Weight")
    with pytest.raises(TypeError, match="element number in the database"):
        case.brick_load(brick, value=5)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="element number in the database"):
        case.brick_load([brick], value=5)  # type: ignore[list-item]
    case.brick_load(2001, value=5)
    assert body(model, "SOFILOAD")[-1] == "   BRIC 2001 TYPE PG P 5"


def test_a_brick_load_takes_one_target():
    case = Model(trace=False).load_case(title="Weight")
    with pytest.raises(TypeError, match="not both"):
        case.brick_load(7, group=1, value=5)
    with pytest.raises(TypeError, match="magnitude"):
        case.brick_load(group=1)


def test_a_load_case_without_a_title_writes_none():
    model = Model(trace=False)
    model.load_case(model.action("Q"), "", no=1)
    assert "LC 1 TYPE Q" in body(model, "SOFILOAD")


# -- design -----------------------------------------------------------------


def test_reinforcement_directions_are_written_in_radians():
    model = Model(trace=False)
    model.volume_reinforcement(directions=(90, 30), centre=Point(0, 0))
    (record,) = [r for r in model.deck().lines() if r.startswith("DI3D")]
    alpha, phi = record.split()[1:3]
    assert float(alpha) == pytest.approx(math.pi / 2)
    assert float(phi) == pytest.approx(math.pi / 6)
    assert record.endswith("X 0 Y 0")


def test_a_circular_reinforcement_writes_the_two_coordinates_across_its_axis():
    model = Model(trace=False)
    model.volume_reinforcement(centre=Point(2, 3, 4))
    model.volume_reinforcement(centre=Point(2, 3, 4), axis="x")
    model.volume_reinforcement(centre=Point(2, 3, 4), axis="y")
    assert [r for r in model.deck().lines() if r.startswith("DI3D")] == [
        "DI3D 0 0 X 2 Y 3",
        "DI3D 0 0 Y 3 Z 4",
        "DI3D 0 0 X 2 Z 4",
    ]


def test_a_circular_reinforcement_about_a_horizontal_axis_takes_no_angles():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="angles zero"):
        model.volume_reinforcement(
            directions=(90, 0), centre=Point(0, 0), axis="x"
        )


def test_zero_directions_stay_zero_and_go_with_the_design_parameters():
    model = Model(trace=False)
    model.volume_reinforcement(directions=(0, 0))
    model.shell_design_load_cases(1)
    lines = model.deck().lines()
    assert lines.index("DI3D 0 0") < lines.index("LC 1")
    assert "+PROG BEMESS urs:1 $ Design Parameters" in lines


def test_a_design_element_may_run_along_a_straight_line():
    model = Model(trace=False)
    model.design_line(
        StraightLine(Point(0, 0.5, -0.8), Point(8, 0.5, -0.8), (0, 0, 1)),
        step=0.5,
        integration=IntegrationBox(BoundingBox(ymin=-1, ymax=1)),
    )
    assert body(model, "DECREATOR")[:3] == [
        "DSLN 1 HDIV 0.5",
        "   DGEO LINE X1 0 Y1 0.5 Z1 -0.8 X2 8 Y2 0.5 Z2 -0.8 DRX 0 DRY 0 DRZ 1",
        "   DSEL BOX YMIN -1 YMAX 1",
    ]


def test_a_decreator_control_goes_ahead_of_the_design_elements():
    """DECREATOR applies a control only to the design elements after it."""
    model = Model(trace=False)
    model.design_line(1, step=0.5)
    model.decreator.control(gauss_points=True)
    assert body(model, "DECREATOR")[0] == "CTRL GAUS YES"


def test_aqb_designs_the_sections_of_design_elements():
    model = Model(trace=False)
    lines = [model.design_line(n, step=0.5) for n in (1, 2)]
    model.section_design(lines, cases=1)
    assert body(model, "AQB") == ["BEAM 1,2 TYPE DSLN", "LC 1", "DESI ULTI"]


def test_an_unnamed_design_situation_raises():
    with pytest.raises(ValueError, match="design situation"):
        Model(trace=False).section_design(1, cases=1, situation="ULTI")


# -- check ------------------------------------------------------------------


def test_a_bemess_distribution_is_a_parameter_of_ctrl():
    """``CTRL LCR 1`` is LCR = 1, not a design task called LCR."""
    model = Model(trace=False)
    model.bemess.control(distribution=1)
    assert check(model.deck()) == []


def test_a_brick_on_a_node_nothing_declares_is_reported():
    model = Model(trace=False)
    model.element_system("spatial")
    nodes = [model.node(p) for p in UNIT_CUBE[:7]]
    model.brick([*nodes, 99])
    problems = check(model.deck())
    assert [p.message for p in problems] == [
        "N8 names node 99, which is never declared"
    ]


def test_an_element_group_is_declared_and_may_be_opened_again():
    model = Model(trace=False)
    model.element_system("spatial")
    group = model.element_group(2)
    model.element_group(2)
    model.design_line(
        StraightLine(Point(0), Point(1)),
        step=0.5,
        integration=IntegrationBox(groups=[group]),
    )
    assert check(model.deck()) == []
