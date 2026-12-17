"""Section outlines worked out in Python, against what AQUA prints.

:mod:`bearskin.outline` resolves a master section's references and
interpolates its variables along an axis, so the viewer can draw a varying
section before the run. Two of its rules are not in the manual and were
fitted to SOFiSTiK output, so both are checked against it here:

* **the interpolation of a GAXV table with slopes.** SOFiMSHC prints the
  slope it derives at a plain row: -0.150 at station 40 and -0.100 at 120 of
  ``aqua33_bridge.dat``. Both are the slope of the parabola this module draws
  from that row to the next, so they are asserted below without a run.
* **the whole outline**, references and interpolation together: the area of
  the master section and of all 33 interpolated sections against the areas
  AQUA prints, to the five digits it prints them with.
"""

from __future__ import annotations

import math
import re

import pytest

from bearskin.outline import Expression, Row, Shape, Spot, Unresolved, Variation
from conftest import example_deck

import varying_section  # noqa: E402

ORIGINAL = example_deck("aqua.dat", "english", "aqua33_bridge.dat")

HEIGHT = Variation([
    Row(0.0, 3500, 0.0, "D+"), Row(40.0, 6000), Row(60.0, 4500, 0.0, "D*"),
    Row(100.0, 4500, 0.0, "D*"), Row(120.0, 6000), Row(160.0, 4000, 0.0, "D-"),
])


def _slope(variation: Variation, station: float, step: float = 1e-6) -> float:
    return (variation.at(station + step) - variation.at(station)) / step


# -- interpolation ---------------------------------------------------------


def test_a_table_passes_through_every_row():
    for row in HEIGHT.rows:
        assert HEIGHT.at(row.station) == pytest.approx(row.value)


def test_the_slopes_sofimshc_prints_at_plain_rows_follow():
    """DV -0.150 at 40 and -0.100 at 120, in metres per metre."""
    assert _slope(HEIGHT, 40.0) / 1000 == pytest.approx(-0.150, abs=1e-5)
    assert _slope(HEIGHT, 120.0) / 1000 == pytest.approx(-0.100, abs=1e-5)


def test_a_fixed_slope_holds_on_its_side():
    assert _slope(HEIGHT, 0.0) == pytest.approx(0.0, abs=1e-3)       # D+ at 0
    assert _slope(HEIGHT, 60.0) == pytest.approx(0.0, abs=1e-3)      # D* at 60
    assert HEIGHT.at(80.0) == pytest.approx(4500)                     # flat between


def test_rows_without_slopes_are_joined_straight():
    plain = Variation([Row(0.0, 0.0), Row(10.0, 5.0)])
    assert plain.at(4.0) == pytest.approx(2.0)


def test_a_table_holds_its_end_values_beyond_its_ends():
    assert HEIGHT.at(-5.0) == 3500 and HEIGHT.at(200.0) == 4000


def test_a_spline_or_a_formula_row_is_not_guessed():
    with pytest.raises(Unresolved, match="FUNC"):
        Variation([Row(0.0, 1.0, kind="FUNC")])


# -- references -------------------------------------------------------------


def _shape(*vertices: Spot) -> Shape:
    return Shape(
        defaults={"W": 3600.0},
        points=[Spot(0, 0, "OM"), Spot(Expression("#W"), 0, "OR")],
        outer=list(vertices),
    )


def test_a_reference_point_moves_the_origin():
    outline = _shape(Spot(100, 50, reference="OR")).at()
    assert outline.outer == [(3700, 50)]


def test_a_bare_second_point_measures_z_from_it():
    """REFE OR OM puts the end of L2A at (3700, -120) in aqua33_bridge.dat."""
    outline = _shape(Spot(100, -120, reference="OR", direction="OM")).at()
    assert outline.outer == [(3700, -120)]


def test_towards_is_polar_with_z_to_the_left():
    """REFE OR ~OM puts it at (3500, 120)."""
    outline = _shape(Spot(100, -120, reference="OR", direction="~OM")).at()
    assert outline.outer[0] == pytest.approx((3500, 120))


def test_along_scales_with_the_reference_line():
    shape = _shape(Spot(1800, 100, reference="OM", direction="+OR"))
    assert shape.at().outer[0] == pytest.approx((1800, 100))
    assert shape.at({"W": 7200.0}).outer[0] == pytest.approx((3600, 100))


def test_an_angle_is_a_polar_direction():
    shape = Shape(points=[Spot(0, 0, "OM")],
                  outer=[Spot(2000, 0, reference="OM", direction=math.pi)])
    assert shape.at().outer[0] == pytest.approx((-2000, 0), abs=1e-9)


def test_a_mirrored_reference_is_not_guessed():
    with pytest.raises(Unresolved, match="mirrored"):
        _shape(Spot(1, 1, reference="OM", direction="-OR")).at()


def test_an_expression_is_arithmetic_on_variables():
    assert Expression("(-#W)*#INC")({"W": 3600.0, "INC": 0.02}) == pytest.approx(-72.0)
    with pytest.raises(Unresolved, match="#X"):
        Expression("#X+1")({})


# -- against AQUA -------------------------------------------------------------


def _printed_areas(listing) -> list[float]:
    text = listing.read_text(encoding="utf-8", errors="replace")
    return [float(m.group(1)) for m in re.finditer(r"^\s+1\d\d\s+1\s+([0-9.E+-]+)", text, re.M)]


def _outlines():
    from bearskin.view import _walk

    walk = _walk(varying_section.build().deck())
    shape, axis = walk.sections[10][0][1], walk.axes["AXIS"]
    varied = {name: Variation(list(rows)) for name, rows in axis.variables.items() if rows}
    return shape, varied


def test_the_master_section_has_the_printed_area():
    """AQUA prints 1.5930E+01 m2 for section 10."""
    shape, _ = _outlines()
    assert shape.at().area / 1e6 == pytest.approx(15.930, abs=5e-4)


@pytest.mark.slow
@pytest.mark.skipif(ORIGINAL is None, reason="no aqua33_bridge.dat to run")
def test_every_interpolated_section_has_the_printed_area(tmp_path):
    """33 sections, one per node, each to the five digits AQUA prints."""
    from reference_run import build_and_run

    listing = build_and_run(varying_section.build().deck(), tmp_path / "varying.dat")
    printed = _printed_areas(listing)
    assert len(printed) == len(varying_section.NODES) == 33
    shape, varied = _outlines()
    for station, area in zip(varying_section.NODES, printed):
        ours = shape.at({n: v.at(station) for n, v in varied.items()}).area / 1e6
        assert ours == pytest.approx(area, rel=5e-5), f"station {station}"


def test_a_negative_value_is_substituted_in_brackets():
    """-2 in #A^2 is (-2)**2, not -(2**2)."""
    assert Expression("#A^2")({"A": -2}) == 4.0
