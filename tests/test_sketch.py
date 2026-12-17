"""``model.sketch()``: points by position, and edges that areas share.

``tests/test_volume_beam.py`` and ``tests/test_integral_bridge.py`` check the
decks of the two examples that use it.
"""

from __future__ import annotations

import pytest

from bearskin.model import Model, Point
from bearskin.values import Q

from conftest import block_body as body

A, B, C, D = Point(0, 0), Point(5, 0), Point(5, 5), Point(0, 5)
E, F = Point(9, 0), Point(9, 5)


def _model() -> Model:
    model = Model()
    model.system("spatial", gravity="-z")
    return model


def _records(model: Model, name: str) -> list[str]:
    return [line for line in body(model, "SOFIMSHC") if line.startswith(f"{name} ")]


def test_two_areas_share_the_line_between_them():
    model = _model()
    sketch = model.sketch()
    model.area(boundary=sketch.loop([A, B, C, D]), thickness=300)
    model.area(boundary=sketch.loop([B, E, F, C]), thickness=300)
    assert len(_records(model, "SPT")) == 6
    assert len(_records(model, "SLN")) == 7
    assert _records(model, "SARB") == ["SARB OUT 1,2,3,4", "SARB OUT 5,6,7,2"]


def test_a_line_is_the_same_in_both_directions():
    sketch = _model().sketch()
    assert sketch.line(A, B) == sketch.line(B, A)


@pytest.mark.parametrize("x", [0.3, 0.0078125, 1.0000005, -0.0078125, 0.0])
def test_arithmetic_noise_does_not_make_a_second_point(x):
    sketch = _model().sketch()
    for noise in (-1e-12, 1e-12):
        assert sketch.point(Point(x)) == sketch.point(Point(x + noise))


@pytest.mark.parametrize("a, b", [
    (0.48e-6, 0.52e-6), (-0.4e-6, 0.4e-6), (0.99e-6, 1.01e-6), (0.1e-6, 1.05e-6),
])
def test_positions_within_the_tolerance_are_one_point_in_either_order(a, b):
    for first, second in ((a, b), (b, a)):
        sketch = _model().sketch()
        assert sketch.point(Point(first)) == sketch.point(Point(second))


def test_a_later_point_does_not_change_what_a_position_means():
    """A supported edge must stay the edge its corners name."""
    sketch = _model().sketch()
    near = Point(0.505e-6)
    supported = sketch.line(near, B, fix="pinned")
    for x in (0, -0.6e-6, 1.6e-6, 1.2e-6):
        sketch.point(Point(x))
    assert sketch.line(near, B) == supported


def test_a_millimetre_is_another_point():
    sketch = _model().sketch()
    assert sketch.point(Point(1)) != sketch.point(Point(1.001))


def test_a_handle_stands_for_its_point():
    model = _model()
    sketch = model.sketch()
    foot = model.point(0, 0, -3, fix="fixed")
    edge = sketch.line(foot, A)
    assert sketch.line(sketch.point(A), foot) == edge
    assert len(_records(model, "SPT")) == 2


def test_options_go_to_the_record_the_first_time():
    model = _model()
    sketch = model.sketch()
    sketch.point(A, fix="fixed")
    edge = sketch.line(A, B, fix="pinned")
    assert edge in sketch.loop([A, B, C, D])
    assert _records(model, "SPT")[0].endswith("FIX F")
    assert _records(model, "SLN")[0].endswith("FIX PP")


def test_options_for_something_that_exists_raise():
    sketch = _model().sketch()
    sketch.loop([A, B, C, D])
    with pytest.raises(ValueError, match="line 1 exists already, so fix"):
        sketch.line(B, A, fix="pinned")
    with pytest.raises(ValueError, match="point 1 exists already, so fix"):
        sketch.point(A, fix="fixed")
    with pytest.raises(ValueError, match="point 1 exists already"):
        sketch.point(sketch.point(A), fix="fixed")
    sketch.line(A, B, fix=None, caption="Edges")


def test_what_is_no_position_raises():
    sketch = _model().sketch()
    with pytest.raises(TypeError, match="a Point or a PointRef, not tuple"):
        sketch.point((0, 0, 0))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="plain numbers in metres"):
        sketch.point(Point(Q(5, "m")))


def test_a_degenerate_line_or_loop_raises():
    sketch = _model().sketch()
    with pytest.raises(ValueError, match="same point"):
        sketch.line(A, Point(1e-9))
    with pytest.raises(ValueError, match="same point"):
        sketch.loop([A, B, C, D, A])
    with pytest.raises(ValueError, match="at least 3"):
        sketch.loop([A, B])
