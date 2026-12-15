"""An alignment in plan and elevation: results equivalence against SOFiSTiK.

``sofimshc.dat/english/bridge_design/Varying_Section.dat`` ships with
SOFiSTiK 2027: a two-span beam on an axis that runs straight, through a
clothoid into a 60 m curve and out again, and climbs to a crest rounded by
a 200 m vertical curve. Its section height varies along the axis, and each
support stands on two sprung bearings placed from a placement.

**What is compared, and why.**

* Every number ASE prints for the dead load case: the load sum, the beam
  forces of all 26 elements and the reaction, 97 rows. On a curved,
  climbing axis these depend on all of the geometry. A curve turned left
  instead of right changes 94 of the rows; a crest without its vertical
  curve changes all 97.
* The plan and elevation tables SOFiMSHC prints for the axis, 19 rows:
  every tangent point, segment, radius and clothoid parameter.
* The master section's static properties, which ``CTRL STYP`` decides.

**Three spellings differ from the original, and each was measured.** The
original makes its support points and spans from the placements (``CTRL
TOPO GAXP``), couples its bearings with ``FIX F->100`` and springs them with
``SPTP CZ VAL ... VALQ ...``. The rebuild declares the points and lines,
and writes ``SPTP KF REF 100`` and ``SPTS TYPE CZ CP ... CQ``. The original
rewritten each way, one change at a time, prints the same 97 rows.
"""

from __future__ import annotations

import pytest

from bearskin.check import check
from bearskin.model import Model, Placement
from conftest import example_deck
from reference_run import compare_designs

import alignment  # noqa: E402

ORIGINAL = example_deck(
    "sofimshc.dat", "english", "bridge_design", "Varying_Section.dat"
)

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the varying section example",
)


def _records(model: Model, name: str) -> list[str]:
    return [line.strip() for line in model.deck().lines()
            if line.strip().startswith(name + " ")]


# -- the plan -------------------------------------------------------------


def test_the_plan_is_segment_after_segment():
    model = Model(trace=False)
    axis = model.axis("A1", start=(-1, 0))
    axis.straight(5).transition(15, end_radius=60).arc(10, radius=60)
    axis.transition(15, start_radius=60).straight(5)
    assert _records(model, "GAXA") == [
        "GAXA S 0 X -1 Y 0 SX 1 SY 0",
        "GAXA L 5",
        "GAXA L 15 RA 0.0 RE 60",
        "GAXA L 10 R 60",
        "GAXA L 15 RA 60 RE 0.0",
        "GAXA L 5",
    ]


def test_a_straight_end_is_left_out_not_zero():
    """CADINP's radius 0 is a straight; a caller writing 0 means something else."""
    axis = Model(trace=False).axis("A1")
    with pytest.raises(ValueError, match="no curve"):
        axis.arc(10, radius=0)
    with pytest.raises(ValueError, match="no curve"):
        axis.transition(10, start_radius=0, end_radius=60)
    with pytest.raises(ValueError, match="two straights"):
        axis.transition(10)


def test_a_segment_has_a_length():
    axis = Model(trace=False).axis("A1")
    with pytest.raises(ValueError, match="positive length"):
        axis.arc(0, radius=60)


# -- the elevation --------------------------------------------------------


def test_the_elevation_is_heights_by_station_with_their_curves():
    model = Model(trace=False)
    axis = model.axis("A1")
    axis.elevation(0, 1.0).elevation(20, 2.0, radius=200).elevation(50, 0.0)
    assert _records(model, "GAXH") == [
        "GAXH S 0 H 1.0", "GAXH S 20 H 2.0 R 200", "GAXH S 50 H 0.0",
    ]


def test_an_axis_writes_plan_elevation_placements_then_variables():
    """The order of the original, and of the manual's list of records."""
    from bearskin.model import SectionVariable

    model = Model(trace=False)
    axis = model.axis("A1")
    axis.vary(SectionVariable("H", 1.0), {0.0: 1.0})
    axis.placement("AA", 0.0)
    axis.elevation(0, 1.0)
    axis.straight(10)
    names = [line.split()[0] for line in model.deck().lines()
             if line.strip().startswith("GAX")]
    assert names == ["GAX", "GAXA", "GAXA", "GAXH", "GAXP", "GAXV"]


# -- placements and coordinates -------------------------------------------


def test_a_placement_names_a_station():
    model = Model(trace=False)
    pier = model.axis("A1").placement("BB", 25.0)
    assert isinstance(pier, Placement) and pier.station == 25.0
    assert _records(model, "GAXP") == ['GAXP "A1" S 25.0 IDP BB']
    with pytest.raises(ValueError, match="1 to 4"):
        model.axis("A2").placement("PIER1", 0.0)


def test_coordinates_are_a_mode_the_block_closes():
    model = Model(trace=False)
    pier = model.axis("A1").placement("BB", 25.0)
    with model.coordinates(pier):
        model.point(0, -2.0, 2.5, no=201)
    model.point(1, 0, 0, no=1)
    lines = [line for line in model.deck().lines() if line.strip()]
    start = lines.index('COOR GAXP ID "A1" IDP BB')
    assert lines.index("SPT 201 X 0 Y -2.0 Z 2.5") > start
    assert lines.index("COOR WRLD") > lines.index("SPT 201 X 0 Y -2.0 Z 2.5")
    assert lines.index("SPT 1 X 1 Y 0 Z 0") > lines.index("COOR WRLD")


# -- bearings -------------------------------------------------------------


def test_a_point_spring_follows_its_point():
    model = Model(trace=False)
    bearing = model.point(0, 0, 0, no=101)
    model.point(5, 0, 0, no=102)
    model.point_spring(bearing, axial=1e6, lateral=1e3, direction="local_z")
    lines = model.deck().lines()
    assert lines[lines.index("SPT 101 X 0 Y 0 Z 0") + 1] == (
        "SPTS TYPE CZ CP 1000000.0 CQ 1000.0"
    )


def test_a_point_spring_direction_is_a_word_or_a_vector():
    model = Model(trace=False)
    a, b = model.point(0, 0, 0), model.point(1, 0, 0)
    model.point_spring(a, axial=1.0, direction="global_x")
    model.point_spring(b, axial=1.0, direction=(1, 0, 1), to=a)
    assert _records(model, "SPTS") == [
        "SPTS TYPE CXX CP 1.0",
        "SPTS REF 1 DX 1 DY 0 DZ 1 TYPE C CP 1.0",
    ]
    with pytest.raises(ValueError, match="spring direction"):
        model.point_spring(a, axial=1.0, direction="z")  # type: ignore[arg-type]


def test_the_shear_method_is_a_word():
    model = Model(trace=False)
    model.aqua.control(shear_method="force")
    assert "CTRL STYP FORC" in model.deck().lines()
    with pytest.raises(ValueError, match="shear method"):
        model.aqua.control(shear_method="FORC")  # type: ignore[arg-type]


# -- the reference model --------------------------------------------------


def test_every_bearing_is_coupled_and_sprung():
    lines = alignment.build().deck().lines()
    assert sum(line == "SPTS TYPE CZ CP 1000000.0 CQ 1000.0" for line in lines) == 6
    assert lines.count("SPTP KF REF 200") == 2
    assert lines.count("COOR WRLD") == 3


def test_the_example_writes_no_escape():
    from pathlib import Path

    source = Path(alignment.__file__).read_text(encoding="utf-8")
    for escape in ("model.add(", "model.raw(", "model.control(", "Kw(", "Raw("):
        assert escape not in source


def test_the_deck_passes_its_own_checks():
    assert check(alignment.build().deck()) == []


@needs_sofistik
def test_the_beam_forces_match_the_original(tmp_path):
    compare_designs(
        ORIGINAL, alignment.build().deck(), tmp_path,
        heading="Sum of Loadings", values=3, min_rows=95,
    )


@needs_sofistik
def test_the_alignment_matches_the_original(tmp_path):
    compare_designs(
        ORIGINAL, alignment.build().deck(), tmp_path,
        heading="Plan view", stop="Placements", values=2, suffix=".erg",
        min_rows=19,
    )


@needs_sofistik
def test_the_section_matches_the_original(tmp_path):
    compare_designs(
        ORIGINAL, alignment.build().deck(), tmp_path,
        heading="Static properties of cross section", stop="+PROG SOFIMSHC",
        values=2, suffix=".erg", min_rows=2,
    )


# -- the geometry, worked out in Python (bearskin.alignment) -----------------


def _reference_alignment():
    from bearskin.alignment import Alignment, Height, Segment

    return Alignment(
        start=(-1, 0), heading=0.0, down=1,
        segments=[Segment(5), Segment(15, None, 60), Segment(10, 60, 60),
                  Segment(15, 60, None), Segment(5)],
        heights=[Height(0, 1.0), Height(20, 2.0, 200), Height(50, 0.0)],
    )


def test_the_plan_reaches_the_printed_tangent_points():
    """SOFiMSHC prints the segment starts: SC (18.977, 0.624), CS (28.749,
    2.690), ST (42.697, 8.181) and the end (47.269, 10.204)."""
    axis = _reference_alignment()
    for station, x, y in ((20, 18.977, 0.624), (30, 28.749, 2.690),
                          (45, 42.697, 8.181), (50, 47.269, 10.204)):
        at = axis.plan(station)
        assert (at[0], at[1]) == pytest.approx((x, y), abs=5e-4)


def test_the_elevation_rounds_its_crest_where_printed():
    """TC at 8.333 m, height 1.417; CT at 31.667 m, height 1.222."""
    axis = _reference_alignment()
    assert axis.height(8.333) == pytest.approx(1.417, abs=5e-4)
    assert axis.height(31.667) == pytest.approx(1.222, abs=5e-4)
    assert axis.grade(0.0) == pytest.approx(0.05)


def test_a_radius_turns_right_against_gravity():
    """Run with both gravities: +60 turns to +Y with Z down, to -Y with Z up."""
    from bearskin.alignment import Alignment, Segment

    down = Alignment(segments=[Segment(20, 60, 60)], down=1)
    up = Alignment(segments=[Segment(20, 60, 60)], down=-1)
    assert down.plan(20)[1] > 0 > up.plan(20)[1]
    assert down.point(0)[2] == 0 and Alignment(down=-1).height(0) == 0


def test_a_station_off_the_axis_raises():
    with pytest.raises(ValueError, match="off the axis"):
        _reference_alignment().plan(51)


@needs_sofistik
def test_every_stored_node_lies_where_python_puts_it(tmp_path):
    """All 33 nodes: on the axis by station, and the bearings in their
    placement frames, to 0.01 mm."""
    import math

    from bearskin.cdb import Database
    from reference_run import build_and_run

    listing = build_and_run(alignment.build().deck(), tmp_path / "alignment.dat")
    with Database(listing.with_suffix(".cdb")) as db:
        nodes = db.nodes().set_index("node")
    axis = _reference_alignment()
    expected = {100: axis.point(0), 200: axis.point(25), 300: axis.point(50)}
    for base, station in ((100, 0), (200, 25), (300, 50)):
        frame = axis.level_frame(station)
        expected[base + 1] = axis.local(frame, (0, -2.0, 2.5))
        expected[base + 2] = axis.local(frame, (0, 2.0, 2.5))
    for k in range(12):
        expected[1000 + k] = axis.point(25 * (k + 1) / 13)
        expected[1012 + k] = axis.point(25 + 25 * (k + 1) / 13)
    assert set(expected) == set(nodes.index)
    for no, at in expected.items():
        stored = nodes.loc[no]
        assert math.dist(at, (stored.x, stored.y, stored.z)) < 1e-5, no


def test_a_vertical_curve_on_a_straight_grade_is_the_grade():
    """Three heights in line give the curve no length; SOFiSTiK accepts it."""
    from bearskin.alignment import Alignment, Height, Segment

    axis = Alignment(start=(0, 0), heading=0.0, down=1, segments=[Segment(20)],
                     heights=[Height(0, 0.0), Height(10, 1.0, 200), Height(20, 2.0)])
    assert axis.height(10) == pytest.approx(1.0)
    assert axis.height(15) == pytest.approx(1.5)
