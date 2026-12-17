"""Structured meshes: a box or a plane grid, its nodes by position, its elements.

The decks these write are checked by the reference models that use them,
``tests/test_brick_compression.py``, ``tests/test_volume_beam.py`` and
``tests/test_mohr_cube.py`` among them. What is here is the arithmetic, and
the mistakes that would otherwise reach SOFiSTiK in silence.
"""

from __future__ import annotations

import pytest

from bearskin.model import Model, Point, brick_box, brick_grid, quad_grid

from conftest import block_body as body


def _normal(grid, cell) -> float:
    """The z component of a quad's local z: 1 to 4 crossed with 1 to 2."""
    a, b, _, d = (grid.coordinates[at] for at in cell)
    return (d[0] - a[0]) * (b[1] - a[1]) - (d[1] - a[1]) * (b[0] - a[0])


def _model() -> Model:
    model = Model()
    model.system("spatial", group_divisor=1000, gravity="+z")
    return model


# -- the box ----------------------------------------------------------------


def test_a_box_is_the_grid_of_its_eight_corners():
    corners = [Point(x, y, z) for z in (0, 0.5)
               for x, y in ((0, 2), (4, 2), (4, 3), (0, 3))]
    assert (brick_box(Point(0, 2, 0), Point(4, 3, 0.5), (8, 2, 4)).coordinates
            == brick_grid(corners, (8, 2, 4)).coordinates)


@pytest.mark.parametrize("order", ["xyz", "yxz", "zxy"])
def test_divisions_are_along_x_y_and_z_whatever_the_order(order):
    grid = brick_box(Point(0, 0, 0), Point(1, 1, -1), (2, 3, 4), order=order)
    counts = [len({xyz[axis] for xyz in grid.coordinates.values()}) for axis in range(3)]
    assert counts == [3, 4, 5]


def test_the_order_says_which_axis_each_index_runs_along():
    grid = brick_box(Point(0, 0, 0), Point(1, 2, 3), (1, 1, 1), order="zxy")
    assert grid.coordinates[1, 0, 0] == (0.0, 0.0, 3.0)
    assert grid.coordinates[0, 1, 0] == (1.0, 0.0, 0.0)
    assert grid.coordinates[0, 0, 1] == (0.0, 2.0, 0.0)


def test_a_box_needs_an_extent_and_a_whole_order():
    with pytest.raises(ValueError, match="no extent along z"):
        brick_box(Point(0, 0), Point(1, 1), (1, 1, 1))
    with pytest.raises(ValueError, match="once each"):
        brick_box(Point(0, 0, 0), Point(1, 1, 1), (1, 1, 1), order="xxz")


# -- the direction of a quad ------------------------------------------------


@pytest.mark.parametrize("normal, sign", [("+z", 1), ("-z", -1)])
def test_the_normal_turns_every_quad(normal, sign):
    grid = quad_grid([0, 1, 2], [0, 1], normal=normal)
    assert [_normal(grid, cell) for cell in grid.cells()] == [sign, sign]
    assert grid.centre(grid.cells()[1]) == (1.5, 0.5)


def test_a_normal_is_plus_or_minus_z():
    with pytest.raises(ValueError, match="normal"):
        quad_grid([0, 1], [0, 1], normal="up")  # type: ignore[arg-type]


# -- nodes by position --------------------------------------------------------


def test_nodes_are_found_by_coordinate_and_by_index():
    nodes = _model().nodes(brick_box(Point(0, 0, 0), Point(1, 1, 0.8), (1, 2, 6)))
    assert len(nodes) == 2 * 3 * 7
    # 0.8 / 6 is written as 0.133333333, and is still found.
    assert nodes.select(x=1, y=0.5, z=0.8 / 6) == [nodes[1, 1, 1]]
    assert nodes.select(x=0, y=(0.5, 1), z=0) == [nodes[0, 1, 0], nodes[0, 2, 0]]
    assert nodes.select() == list(nodes.values())


def test_a_selection_of_nothing_raises():
    nodes = _model().nodes(quad_grid([0, 1], [0, 1]))
    with pytest.raises(ValueError, match="no node"):
        nodes.select(x=0.4)
    with pytest.raises(ValueError, match="low to high"):
        nodes.select(x=(1, 0))


def test_the_support_is_a_function_of_the_position():
    model = _model()
    model.nodes(quad_grid([0, 1], [0, 1]),
                fix=lambda x, y, z: "pinned" if x < 0.5 else None)
    fixed = [line for line in body(model, "SOFIMSHA") if "FIX" in line]
    assert len(fixed) == 2 and all(" X 0.0 " in line for line in fixed)


def test_a_support_that_is_not_a_function_raises():
    with pytest.raises(TypeError, match="function of the node's position"):
        _model().nodes(quad_grid([0, 1], [0, 1]), fix="fixed")  # type: ignore[arg-type]


# -- the elements -------------------------------------------------------------


def test_two_groups_share_the_nodes_between_them():
    model = _model()
    nodes = model.nodes(quad_grid([0, 1, 2, 3], [0, 1, 2]))
    with model.element_group(1):
        left = model.quads(nodes, x=(0, 1), thickness=200)
    with model.element_group(2):
        right = model.quads(nodes, x=(1, 3), thickness=300)
    assert (len(left), len(right)) == (2, 4)
    lines = body(model, "SOFIMSHA")
    assert sum(line.startswith("NODE") for line in lines) == 12
    assert sum(line.startswith("QUAD") for line in lines) == 6


def test_a_range_that_cuts_an_element_raises():
    model = _model()
    nodes = model.nodes(quad_grid([0, 1, 2], [0, 1]))
    with pytest.raises(ValueError, match="cuts through an element"):
        model.quads(nodes, x=(0, 1.5))
    with pytest.raises(ValueError, match="no element"):
        model.quads(nodes, y=(5, 6))
    with pytest.raises(ValueError, match="low to high"):
        model.quads(nodes, x=(2, 0))
    with pytest.raises(TypeError, match="range"):
        model.quads(nodes, x=1)  # type: ignore[arg-type]


def test_a_range_takes_both_axes_and_a_rounded_node_line():
    lines = [0.8 * i / 6 for i in range(7)]
    model = _model()
    nodes = model.nodes(quad_grid([round(x, 9) for x in lines], [0, 1, 2]))
    assert len(model.quads(nodes, x=(lines[1], lines[4]), y=(1, 2))) == 3


def test_the_normal_reaches_the_corners_of_the_record():
    model = _model()
    nodes = model.nodes(quad_grid([0, 1], [0, 1], normal="-z"))
    model.quads(nodes)
    (quad,) = [line for line in body(model, "SOFIMSHA") if line.startswith("QUAD")]
    assert quad.split()[2:6] == [
        str(nodes[at].no) for at in ((0, 0), (1, 0), (1, 1), (0, 1))
    ]


def test_bricks_fill_the_grid():
    model = _model()
    nodes = model.nodes(brick_box(Point(0, 0, 0), Point(1, 1, 1), (2, 3, 4)))
    assert len(model.bricks(nodes)) == 24


def test_each_grid_has_its_own_kind_of_element():
    model = _model()
    plane = model.nodes(quad_grid([0, 1], [0, 1]))
    solid = model.nodes(brick_box(Point(0, 0, 0), Point(1, 1, 1), (1, 1, 1)))
    with pytest.raises(TypeError, match=r"call quads\(\)"):
        model.bricks(plane)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match=r"call bricks\(\)"):
        model.quads(solid)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="not the grid itself"):
        model.quads(plane.grid)  # type: ignore[arg-type]
