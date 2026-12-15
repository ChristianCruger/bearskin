"""The curve of a duct, against the one TENDON stores in the database.

The numbers in the first half were read off a SOFiSTiK 2027 run; the second
half makes that run again, on a machine that has it, and compares every
curve and every frame with what ``bearskin.view`` draws.
"""

from __future__ import annotations

import bisect
import math

import pytest

from bearskin.duct import Curve, Fix, Reference, Unplaced, polygon, spline
from bearskin.model import DuctCorner, DuctPoint, Model, Point
from bearskin.view import scene
from conftest import INSTALL
from reference_run import build_and_run

needs_sofistik = pytest.mark.skipif(
    INSTALL is None, reason="no local SOFiSTiK installation"
)


# -- one curve ------------------------------------------------------------


def test_two_points_are_a_straight_line():
    curve = Curve([Fix(0, 0.4), Fix(40, 0.9)])
    assert curve.at(10) == pytest.approx(0.525)


def test_a_free_slope_is_the_weighted_mean_of_the_chords():
    """Not the C2 spline, which is 58 mm off here."""
    curve = Curve([Fix(0, 0.4), Fix(8, 1.2), Fix(20, 0.2), Fix(32, 1.1), Fix(40, 0.4)])
    around = (curve.at(20.001) - curve.at(19.999)) / 0.002
    assert around == pytest.approx((0.9 - 1.0) / 24, abs=1e-5)
    around = (curve.at(8.001) - curve.at(7.999)) / 0.002
    assert around == pytest.approx((0.1 * 12 - 1 / 12 * 8) / 20, abs=1e-5)


def test_a_free_end_has_no_curvature():
    curve = Curve([Fix(0, 0.4), Fix(8.56, 1.22, slope=0), Fix(21.4, 0.16, slope=0)])
    assert curve.at(0.4756) == pytest.approx(0.4683, abs=2e-4)  # SOFiSTiK


def test_between_two_points_a_free_end_takes_the_slope_of_the_chord():
    curve = Curve([Fix(0, 0.4, slope=0.02), Fix(40, 0.4)])
    assert [curve.at(s) for s in (10, 20, 30)] == pytest.approx([0.5125, 0.5, 0.4375])  # SOFiSTiK


def test_a_radius_is_an_arc_level_with_the_chords():
    curve = Curve([Fix(0, 0.4), Fix(8, 1.2), Fix(20, 0.2, radius=8), Fix(34, 1.1), Fix(40, 0.4)])
    # SOFiSTiK's knots are where the arc begins and ends.
    assert curve.stations[2] == pytest.approx(19.4114, abs=5e-4)
    assert curve.stations[6] == pytest.approx(20.5890, abs=5e-4)


def test_a_straight_keeps_the_slope_of_its_point():
    curve = Curve([Fix(0, 0.4), Fix(8, 1.2, straight_before=1, straight_after=2), Fix(20, 0.2)])
    rise = [curve.at(s + 0.5) - curve.at(s) for s in (7, 7.5, 8, 9, 9.5)]
    assert rise == pytest.approx([rise[0]] * 5)


def test_points_out_of_order_are_refused():
    with pytest.raises(Unplaced, match="in order"):
        Curve([Fix(0, 0), Fix(5, 1), Fix(4, 1)])


def test_straights_that_overlap_are_refused():
    with pytest.raises(Unplaced, match="overlap"):
        Curve([Fix(0, 0, straight_after=4), Fix(5, 1, straight_before=4)])


def test_straights_that_touch_but_do_not_meet_are_refused():
    with pytest.raises(Unplaced, match="overlap"):
        Curve([Fix(0, 0, slope=0, straight_after=5), Fix(5, 1)])
    met = Curve([Fix(0, 0, slope=0.1, straight_after=2), Fix(4, 0.4, slope=0.1, straight_before=2)])
    assert met.at(2) == pytest.approx(0.2)


def test_a_coordinate_given_at_one_point_alone_is_not_there():
    assert Curve([Fix(0, 0.4, slope=0.1)]).at(0) == 0


def test_past_its_last_point_a_curve_keeps_its_value():
    curve = Curve([Fix(5, 0.4), Fix(20, 0.3)])
    assert curve.at(0) == 0.4 and curve.at(40) == 0.3


def test_a_radius_on_a_straight_line_rounds_nothing():
    curve = Curve([Fix(0, 0.1), Fix(5, 0.2, radius=8, radius_length=2), Fix(10, 0.3)])
    assert [curve.at(s) for s in (4, 5, 6)] == pytest.approx([0.18, 0.2, 0.22])


# -- the frame ------------------------------------------------------------


@pytest.mark.parametrize("end, down, expected", [
    ((10, 0, 0), 1, (0, 0.3, 0.5)),
    ((-10, 0, 0), 1, (0, -0.3, 0.5)),
    ((0, 10, 0), 1, (-0.3, 0, 0.5)),
    ((8, 0, 6), 1, (-0.3, 0.3, 0.4)),
    ((0, 0, -10), 1, (-0.5, -0.3, 0)),
    ((0, 0, 10), 1, (-0.5, 0.3, 0)),
    ((10, 0, 0), -1, (0, -0.3, -0.5)),
    ((8, 0, 6), -1, (0.3, -0.3, -0.4)),
    ((0, 0, -10), -1, (0.5, 0.3, 0)),
])
def test_y_is_level_and_z_is_down(end, down, expected):
    """0.3 m in y and 0.5 m in z, where SOFiSTiK put them."""
    assert Reference([(0, 0, 0), end], down).place(0, 0.3, 0.5) == pytest.approx(expected)


def test_a_duct_follows_a_curved_axis_and_a_polygon_does_not():
    quarter = [(10 * math.sin(a), 10 - 10 * math.cos(a), 0.0)
               for a in (math.pi / 2 * i / 100 for i in range(101))]
    axis = Reference(quarter)
    z = [Fix(0, 0.5), Fix(axis.length, 0.5)]
    middle = spline(axis, [], z).path(0, axis.length)
    assert all(math.hypot(x, y - 10) == pytest.approx(10, abs=2e-3) for x, y, _ in middle)
    assert all(z == pytest.approx(0.5) for *_, z in middle)
    ends = polygon(axis, [(0, 0, 0.5), (axis.length, 0, 0.5)]).path(0, axis.length)
    assert ends == [pytest.approx((0, 0, 0.5)), pytest.approx((10, 10, 0.5), abs=1e-6)]


def test_a_corner_of_the_axis_turns_the_frame_at_once():
    axis = Reference([(0, 0, 0), (10, 0, 0), (10, 10, 0)])
    assert axis.place(9.9, 1, 0) == pytest.approx((9.9, 1, 0))
    assert axis.place(10.1, 1, 0) == pytest.approx((9, 0.1, 0))


def test_an_axis_of_no_length_is_refused():
    with pytest.raises(Unplaced):
        Reference([(1, 1, 1), (1, 1, 1)])


# -- against SOFiSTiK -----------------------------------------------------


def _at(knots: list[float], control: list[list[float]], x: float) -> list[float]:
    """A point of a cubic B-spline, by de Boor's algorithm."""
    i = min(max(bisect.bisect_right(knots, x) - 1, 3), len(control) - 1)
    points = [list(control[j]) for j in range(i - 3, i + 1)]
    for r in range(1, 4):
        for j in range(3, r - 1, -1):
            low, high = knots[j + i - 3], knots[j + 1 + i - r]
            t = 0.0 if high == low else (x - low) / (high - low)
            points[j] = [(1 - t) * a + t * b for a, b in zip(points[j - 1], points[j])]
    return points[3]


def stored(cdb) -> "dict[int, list[list[float]]]":
    """The curve of every duct in a database, as points along it."""
    from bearskin.cdb import Database

    out = {}
    with Database(cdb) as db:
        for no in db.keys(41):
            geometry = db.records("CTENDSPLI", no)[0]["igref"]
            control = [row["xyz"] for row in db.records("CGAXD_CPT", geometry)]
            knots = [s for row in db.records("CGAXD_NKN", geometry) for s in row["s"]]
            knots = knots[:len(control) + 2]
            knots = [knots[0], *knots, knots[-1]]
            out[no] = [_at(knots, control, knots[0] + (knots[-1] - knots[0]) * i / 200)
                       for i in range(201)]
    return out


def off(point: list[float], path: list[list[float]]) -> float:
    """How far a point lies from a path."""
    best = math.inf
    for a, b in zip(path, path[1:]):
        ab = [q - p for p, q in zip(a, b)]
        t = sum((x - p) * d for x, p, d in zip(point, a, ab)) / sum(d * d for d in ab)
        foot = [p + d * min(max(t, 0), 1) for p, d in zip(a, ab)]
        best = min(best, math.dist(point, foot))
    return best


def _model(gravity: str) -> Model:
    model = Model(trace=False)
    model.code("DIN", "EN199X-200X")
    model.system("spatial", gravity=gravity, group_divisor=1000)
    model.sofimshc.control(meshing="beams", element_size=1.0)
    return model


def _section(model: Model):
    return model.section(
        height=3000, width=6000, material=model.concrete(grade="C40/50"),
        rebar=model.steel(grade="B500B"),
    )


def _system(model: Model):
    return model.prestressing_system(
        model.steel(grade="Y1860A"), area=2850, reference_force=3848, minimum_radius=6.5,
        friction=0.21, wobble=0.005, slip=3, duct_diameter=97,
    )


P = DuctPoint
SHAPES = [
    [P(0, y=0, z=.4), P(8, z=1.2), P(20, z=.2), P(32, z=1.1), P(40, y=0, z=.4)],
    [P(0, y=0, z=.4, slope_z=.05), P(8, z=1.2), P(20, z=.2, slope_z=0), P(27, z=.7),
     P(32, z=1.1), P(40, y=0, z=.4)],
    [P(0, y=.5, z=.4), P(8, z=1.2), P(20, y=-.5, z=.2, slope_z=0), P(34, y=.1, z=1.1),
     P(40, y=0, z=.4)],
    [P(0, y=0, z=.4), P(8, z=1.2), P(20, z=.2, slope_z=0, radius_z=8), P(34, z=1.1),
     P(40, y=0, z=.4)],
    [P(0, y=0, z=.4), P(8, z=1.2), P(20, z=.2, radius_z=8, radius_length=2), P(34, z=1.1),
     P(40, y=0, z=.4)],
    [P(0, y=0, z=.4), P(8, z=1.2, straight_before=1, straight_after=2), P(20, z=.2),
     P(34, z=1.1), P(40, y=0, z=.4)],
    [P(0, y=0, z=.4, anchor="jacking"), P(8, z=1.2), P(20, z=.2), P(40, y=0, z=.4, anchor="dead")],
    [P(0, y=0, z=1.), P(18, z=.2, radius_z=10), P(40, y=0, z=1.4)],
    [P(0, y=0, z=.2), P(18, z=1.2, radius_z=10, slope_z=0), P(40, y=0, z=.4)],
    [P(2, y=0, z=.2), P(18, z=.6), P(36, z=.2, y=0)],
    [DuctCorner(0, z=.2), DuctCorner(16, z=1, radius=10), DuctCorner(30, y=.5, z=.8),
     DuctCorner(40, z=.4)],
    [P(0, z=.4), P(10, y=.2, z=1), P(30, y=.4, z=1), P(40, z=.4)],
    [P(0, y=0, z=.4), P(20, z=.3), P(40, y=0)],
    [P(0, y=.1, z=.4, slope_z=.02), P(40, z=.4)],
    [P(0, y=0, z=.4), P(20, z=.4, radius_z=8, radius_length=2), P(40, y=0, z=.4)],
    [P(0, y=0, z=.4), P(40, y=0, z=.8, slope_z=.02)],
    [P(0, y=0, z=.4), P(20, z=.3, slope_z=0), P(40, y=0, z=.6)],
]


@needs_sofistik
def test_the_curves_are_those_tendon_stores(tmp_path):
    model = _model("+z")
    beam = model.line(
        model.point(0, fix=["ux", "uy", "uz", "rx", "rz"]), model.point(40, fix=["uy", "uz"]),
        section=_section(model), group=1,
    )
    axis = model.tendon_axis(beam)
    system = _system(model)
    for shape in SHAPES:
        model.duct(axis, system, shape)
    drawn = {duct["no"]: duct["path"] for duct in scene(model.deck())["ducts"]}
    build_and_run(model.deck(), tmp_path / "curves.dat")
    curves = stored(tmp_path / "curves.cdb")
    assert set(curves) == set(drawn) == set(range(1, len(SHAPES) + 1))
    for no, curve in curves.items():
        # An arc and the spline beside it differ by millimetres, and a corner
        # by the block that rounds it, which is not drawn.
        allowed = 0.008 if no in (4, 5, 8, 9, 11) else 0.002
        assert max(off(point, drawn[no]) for point in curve) < allowed, f"shape {no}"
        # The ends too, and the right way round: the jacks stand there.
        assert math.dist(drawn[no][0], curve[0]) < allowed, f"shape {no}"
        assert math.dist(drawn[no][-1], curve[-1]) < allowed, f"shape {no}"


@needs_sofistik
@pytest.mark.parametrize("gravity", ["+z", "-z"])
def test_the_frames_are_those_tendon_uses(tmp_path, gravity):
    model = _model(gravity)
    section, system = _section(model), _system(model)

    def duct(along, length: float) -> None:
        axis = model.tendon_axis(along)
        model.duct(axis, system, [P(0, y=.3, z=.5), P(length, y=.3, z=.5)])

    def line(a: Point, b: Point, **extra):
        ends = [model.point(p.x, p.y, p.z) for p in (a, b)]
        return model.line(*ends, section=section, group=1, **extra)

    duct(line(Point(10, 0), Point(0, 0)), 10)
    duct(line(Point(0, 20), Point(0, 30)), 10)
    duct(line(Point(0, 40), Point(8, 40, 6)), 10)
    duct(line(Point(0, 60), Point(0, 60, -10)), 10)
    duct(line(Point(0, 70), Point(0, 70, 10)), 10)
    curve = model.axis("CRV", start=(0, 100))
    curve.straight(5).arc(20, radius=15)
    ends = model.point(curve.at(0)), model.point(curve.at(25))
    duct(model.line(*ends, axis=curve, section=section, group=1), 25)

    drawn = {found["no"]: found["path"] for found in scene(model.deck())["ducts"]}
    build_and_run(model.deck(), tmp_path / "frames.dat")
    curves = stored(tmp_path / "frames.cdb")
    assert set(curves) == set(drawn) == set(range(1, 7))
    for no, found in curves.items():
        assert max(off(point, drawn[no]) for point in found) < 0.006, f"duct {no}"
        assert math.dist(drawn[no][0], found[0]) < 0.006, f"duct {no}"
        assert math.dist(drawn[no][-1], found[-1]) < 0.006, f"duct {no}"
