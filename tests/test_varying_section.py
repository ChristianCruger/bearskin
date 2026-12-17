"""A section that varies along an axis: results equivalence against AQUA.

``aqua.dat/english/aqua33_bridge.dat`` ships with SOFiSTiK 2027: a box
girder 160 m long whose height, bottom width and deck slope are section
variables, given along an axis. AQUA builds one section per node of the
beam, after the mesh, in a third block (``INTE ALL``). The run takes a few
seconds. Interpolation along an axis needs the CABD licence option
(``aqua_1.pdf`` 3.57).

**What is compared, and why.**

* The 33 interpolated sections, every number ``INTE ALL`` prints for them:
  152 rows. This is the table the whole workflow exists to produce, and it
  is read from ``.lst``, which holds the last block.
* The master section in full, from ``ECHO SECT EXTR`` in the first block:
  static properties, geometry points, polygons, holes, non-effective zones,
  every kind of reinforcement and every shear cut, 187 rows, read from
  ``.erg``. AQUA prints a section's parts in input order, so this also
  checks that ``PolygonSection`` writes them in the original's order.

**Two things the comparison cannot show.**

* ``ALFR`` and ``ALFL`` turn the points ``OXR`` and ``OXL``, and nothing
  in the section refers to either. A rebuild with ``ALFL`` of the wrong
  sign prints the same 152 rows. They are rebuilt, and unchecked.
* The original gives ``WIDTHL``, ``ALFR`` and ``ALFL`` as ``TYPE FUNC``
  formulas; the rebuild gives them as tables at every node. That the two
  are the same was measured, not assumed: the original with only those three
  records replaced by tables prints the same 33 sections to the digit, and
  a table that leaves out the cap on ``WIDTHL`` changes 111 lines.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from bearskin.check import check
from bearskin.model import (
    INTERPOLATION_RUN,
    Circle,
    CircleBars,
    LineBars,
    Model,
    NonEffective,
    SectionPoint,
    SectionPosition,
    SectionVariable,
    ShearCut,
    Sloped,
    Vertex,
    along,
    mirrored,
    scaled,
    towards,
    z_from,
)
from bearskin.values import Formula, Q, Var
from conftest import example_deck
from reference_run import compare_designs

import varying_section  # noqa: E402

ORIGINAL = example_deck("aqua.dat", "english", "aqua33_bridge.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the variable section example",
)


def _box(model: Model, height: SectionVariable):
    top = SectionPoint("OM", 0, 0)
    bottom = SectionPoint("UM", 0, height)
    return model.polygon_section(
        points=[top, bottom],
        outline=[
            Vertex(-500, 0, name=1, reference=top),
            Vertex(500, 0, name=2, reference=top),
            Vertex(500, 0, name=3, reference=bottom),
            Vertex(-500, 0, name=4, reference=bottom),
        ],
        no=10,
    )


def _beam(model: Model, section) -> None:
    axis = model.axis("AX")
    axis.straight(20)
    a, b = model.point(axis.at(0)), model.point(axis.at(20))
    model.line(a, b, axis=axis, section=section)


# -- formulas -------------------------------------------------------------


def test_a_formula_is_quoted_with_a_leading_equals_sign():
    assert Formula("#H+100").render() == "'=#H+100'"


def test_a_section_variable_renders_as_a_delayed_formula():
    assert SectionVariable("HEIGHT", 4.0).render() == "'=#HEIGHT'"


def test_arithmetic_on_a_section_variable_stays_one_formula():
    width = SectionVariable("WIDTHU", Q(3.6, "m"))
    slope = SectionVariable("INC", 0.0)
    assert (width * slope).render() == "'=#WIDTHU*#INC'"
    assert (-width).render() == "'=-#WIDTHU'"
    assert (width + 100).render() == "'=#WIDTHU+100'"
    assert (2 * width - slope).render() == "'=(2*#WIDTHU)-#INC'"


def test_a_formula_remembers_the_variables_it_was_built_from():
    width = SectionVariable("W", 1.0)
    slope = SectionVariable("INC", 0.0)
    assert (width * slope + 1).leaves == (width, slope)


def test_arithmetic_on_a_plain_var_is_still_read_once():
    """Var is LET#/STO#: an Expr, unquoted. Only a section variable delays."""
    assert (Var("d") / 2).render() == "#d/2"


def test_a_section_variable_name_has_at_most_16_characters():
    with pytest.raises(ValueError, match="16"):
        SectionVariable("A" * 17, 1.0)


# -- the section ----------------------------------------------------------


def test_a_section_declares_each_variable_it_uses_once_after_sect():
    model = Model(trace=False)
    height = SectionVariable("H", Q(1.2, "m"), "Total height")
    _box(model, height)
    lines = model.deck().lines()
    sect = next(i for i, line in enumerate(lines) if line.startswith("SECT 10"))
    assert lines[sect + 1] == 'TVAR H 1.2[m] CMNT "Total height"'
    assert sum(line.startswith("TVAR") for line in lines) == 1


def test_a_variable_inside_a_formula_is_declared_too():
    model = Model(trace=False)
    width = SectionVariable("W", Q(3.6, "m"))
    slope = SectionVariable("INC", 0.0)
    model.polygon_section(
        points=[SectionPoint("OR", width, width * slope)],
        outline=[Vertex(0, 0), Vertex(1, 0), Vertex(1, 1)],
    )
    lines = model.deck().lines()
    assert "TVAR W 3.6[m]" in lines
    assert "TVAR INC 0.0" in lines


def test_two_variables_of_one_name_and_two_values_raise():
    model = Model(trace=False)
    section = model.polygon_section(
        points=[SectionPoint("A", SectionVariable("H", 1.0)),
                SectionPoint("B", SectionVariable("H", 2.0))],
        outline=[Vertex(0, 0), Vertex(1, 0), Vertex(1, 1)],
    )
    with pytest.raises(ValueError, match="two section variables"):
        section.variables


def test_a_section_point_has_no_material_and_comes_before_the_polygon():
    model = Model(trace=False)
    _box(model, SectionVariable("H", 1.0))
    lines = model.deck().lines()
    assert " SPT UM 0[mm] '=#H' MNO 0" in lines
    assert lines.index(" SPT UM 0[mm] '=#H' MNO 0") < lines.index("POLY O")


def test_a_vertex_is_measured_from_a_point_by_its_name():
    vertex = Vertex(900, 0, name=11, reference=SectionPoint("OR"),
                    direction=along(SectionPoint("UR")))
    assert vertex.node().render(None)[0] == "VERT NO 11 Y 900[mm] Z 0[mm] REFP OR REFD +UR"
    scaled_one = Vertex(1, 2, reference=SectionPoint("A"),
                        direction=scaled(SectionPoint("B")))
    assert scaled_one.node().render(None)[0].endswith("REFP A REFD *B")


def test_a_polar_direction_may_be_an_angle_variable():
    point = SectionPoint("OXR", 2000, 0, reference=SectionPoint("OM"),
                         direction=SectionVariable("ALFR", 0.0))
    assert point.node().render(None)[0].endswith("REFP OM REFD '=#ALFR'")


def test_each_way_of_using_a_second_point_has_its_prefix():
    """towards, along, scaled, mirrored and z_from: ~ + * - and nothing."""
    second = SectionPoint("PT")
    written = [
        Vertex(0, 0, reference=SectionPoint("P0"), direction=how(second))
        .node().render(None)[0].split()[-1]
        for how in (towards, along, scaled, mirrored, z_from)
    ]
    assert written == ["~PT", "+PT", "*PT", "-PT", "PT"]


def test_a_bare_second_point_must_say_how_it_is_used():
    """A bare REFD point is Cartesian, not polar; the caller picks."""
    vertex = Vertex(0, 0, reference=SectionPoint("A"),
                    direction=SectionPoint("B"))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="towards"):
        vertex.node()


def test_layers_come_before_the_polygon_and_any_bar():
    """AQUA fixes a layer's type at its first bar."""
    from bearskin.model import Bar

    model = Model(trace=False)
    model.polygon_section(
        outline=[Vertex(0, 0), Vertex(1, 0), Vertex(1, 1)],
        layers={2: "optional", 1: "minimum"},
        bars=[Bar(0, 0, layer=1)],
    )
    lines = model.deck().lines()
    assert lines.index(" LAY NO 1 TYPE MIN") < lines.index(" LAY NO 2 TYPE OPT")
    assert lines.index(" LAY NO 2 TYPE OPT") < lines.index("POLY O")


def test_a_layer_type_is_one_of_three_words():
    model = Model(trace=False)
    model.polygon_section(outline=[Vertex(0, 0)], layers={1: "MIN"})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="minimum, optional, sequential"):
        model.deck()


def test_openings_are_polygons_of_no_material_then_circles():
    model = Model(trace=False)
    centre = SectionPoint("C")
    model.polygon_section(
        outline=[Vertex(0, 0), Vertex(1000, 0), Vertex(1000, 1000)],
        points=[centre],
        openings=[
            Circle(0, 0, 50, name=1, reference=centre),
            [Vertex(100, 100), Vertex(200, 100), Vertex(200, 200)],
        ],
    )
    lines = model.deck().lines()
    hole = lines.index("POLY O MNO 0")
    assert lines[hole + 1] == " VERT Y 100[mm] Z 100[mm]"
    assert lines.index(" CIRC 1 Y 0[mm] Z 0[mm] R 50[mm] MNO 0 REFP C") > hole


def test_a_non_effective_zone_names_what_it_does_not_carry():
    zone = NonEffective(
        SectionPosition(5000, 250, SectionPoint("OM"), along(SectionPoint("OR"))),
        SectionPosition(7500, 250),
        width=1000, ineffective_for=("moment_y", "moment_z"), name="Y+",
    )
    assert zone.node().render(None)[0] == (
        'NEFF YZ YMIN 5000[mm] ZMIN 250[mm] REFI OM RFDI +OR '
        'YMAX 7500[mm] ZMAX 250[mm] WIDT 1000[mm] NO "Y+"'
    )
    whole = NonEffective(SectionPosition(0, 0), SectionPosition(1, 1))
    assert whole.node().render(None)[0].startswith("NEFF YMIN")


def test_a_non_effective_zone_refuses_an_unknown_force():
    with pytest.raises(ValueError, match="shear"):
        NonEffective(SectionPosition(0, 0), SectionPosition(1, 1),
                     ineffective_for=["shear"])  # type: ignore[list-item]


def test_bars_along_a_line_take_each_end_from_its_own_point():
    line = LineBars(
        SectionPosition(-100, -150, Vertex(0, 0, name=10)),
        SectionPosition(100, -120, SectionPoint("OR"), towards(SectionPoint("OM"))),
        diameter=20, spacing=150, distribution="FULL", layer=1, torsion=True,
        name="L1",
    )
    assert line.node().render(None)[0] == (
        "LRF L1 YB -100[mm] ZB -150[mm] REFA 10 "
        "YE 100[mm] ZE -120[mm] REFE OR RFDE ~OM "
        "D 20 A 150[mm] DIST FULL LAY 1 TORS ACTI"
    )


def test_a_count_of_bars_is_written_as_a_count():
    ring = CircleBars(0, -300, 120, diameter=12, count=4, name="K0")
    assert ring.node().render(None)[0] == "CRF K0 Y 0[mm] Z -300[mm] R 120[mm] D 12 A 4[-]"
    unnamed = CircleBars(0, -300, 120, count=4).node().render(None)[0]
    assert unnamed == "CRF Y 0[mm] Z -300[mm] R 120[mm] A 4[-]"
    with pytest.raises(TypeError, match="spacing or count"):
        CircleBars(0, 0, 1, spacing=100, count=4).node()


def test_a_bent_shear_cut_is_segments_of_one_name():
    um, ur = SectionPoint("UM"), SectionPoint("UR")
    cuts = [
        ShearCut(11, start=SectionPosition(1500, 500, um),
                 end=SectionPosition(1500, -1000, um), kind="FLAN", layer=11),
        ShearCut(11, start=SectionPosition(1500, -1000, um),
                 end=SectionPosition(1000, -1000, ur), kind="WEB", layer=11),
    ]
    assert [cut.node().render(None)[0] for cut in cuts] == [
        "CUT 11 YB 1500[mm] ZB 500[mm] REFA UM YE 1500[mm] ZE -1000[mm] REFE UM "
        "LAY 11 TYPE FLAN",
        "CUT 11 YB 1500[mm] ZB -1000[mm] REFA UM YE 1000[mm] ZE -1000[mm] REFE UR "
        "LAY 11 TYPE WEB",
    ]


def test_a_cut_between_two_vertices_names_only_the_vertices():
    cut = ShearCut(2, start=SectionPosition(reference=Vertex(0, 0, name=19)),
                   end=SectionPosition(reference=Vertex(0, 0, name=11)),
                   kind="WEB", vy_factor=0)
    assert cut.node().render(None)[0] == "CUT 2 REFA 19 REFE 11 TYPE WEB VYFK 0"


def test_a_cut_is_straight_or_a_segment_not_both():
    with pytest.raises(TypeError, match="start and an end"):
        ShearCut(1, start=SectionPosition(0, 0))
    with pytest.raises(TypeError, match="or start and end"):
        ShearCut(1, y=0, start=SectionPosition(0, 0), end=SectionPosition(1, 1))


def test_a_variable_in_a_bar_line_is_declared_too():
    model = Model(trace=False)
    cover = SectionVariable("CV", 50.0)
    model.polygon_section(
        outline=[Vertex(0, 0), Vertex(1, 0), Vertex(1, 1)],
        line_bars=[LineBars(SectionPosition(cover, 0), SectionPosition(0, cover))],
    )
    assert "TVAR CV 50.0" in model.deck().lines()


def test_a_reference_needs_a_name():
    vertex = Vertex(0, 0, reference=Vertex(1, 1))
    with pytest.raises(ValueError, match="no name"):
        vertex.node()


def test_names_of_section_points_and_vertices_have_at_most_4_characters():
    with pytest.raises(ValueError, match="4 characters"):
        SectionPoint("TOOLONG")
    with pytest.raises(ValueError, match="4 characters"):
        Vertex(0, 0, name="ABCDE")


def test_a_section_aqua_shapes_has_no_height_python_can_know():
    model = Model(trace=False)
    section = _box(model, SectionVariable("H", 1.0))
    with pytest.raises(ValueError, match="cannot know its height"):
        section.height


# -- the axis -------------------------------------------------------------


def test_an_axis_is_a_start_then_its_segments():
    model = Model(trace=False)
    axis = model.axis("AXIS")
    axis.straight(40).straight(80)
    lines = model.deck().lines()
    start = lines.index('GAX "AXIS"')
    assert lines[start + 1 : start + 4] == [
        "     GAXA S 0 X 0 Y 0 SX 1 SY 0",
        "     GAXA L 40",
        "     GAXA L 80",
    ]


def test_an_axis_name_has_at_most_4_characters():
    with pytest.raises(ValueError, match="1 to 4"):
        Model(trace=False).axis("BRIDGE")


def test_a_variable_along_an_axis_is_one_row_per_station_in_order():
    model = Model(trace=False)
    axis = model.axis("AX")
    height = SectionVariable("H", Q(4.0, "m"))
    axis.vary(height, {40.0: Q(6.0, "m"), 0.0: Q(3.5, "m")})
    lines = model.deck().lines()
    assert [line for line in lines if line.startswith("GAXV")] == [
        'GAXV "AX" H 0.0 3.5[m]',
        'GAXV "AX" H 40.0 6.0[m]',
    ]


def test_a_sloped_value_writes_its_slope_and_the_side_it_applies_on():
    model = Model(trace=False)
    axis = model.axis("AX")
    axis.vary(SectionVariable("H", 1.0), {
        0.0: Sloped(3.5, side="after"),
        60.0: Sloped(4.5),
        160.0: Sloped(4.0, slope=-0.1, side="before"),
    })
    rows = [line for line in model.deck().lines() if line.startswith("GAXV")]
    assert rows == [
        'GAXV "AX" H 0.0 3.5 DV 0.0 TYPE D+',
        'GAXV "AX" H 60.0 4.5 DV 0.0 TYPE D*',
        'GAXV "AX" H 160.0 4.0 DV -0.1 TYPE D-',
    ]


def test_a_slope_side_is_one_of_three_words():
    with pytest.raises(ValueError, match="before, after, both"):
        Sloped(1.0, side="behind")  # type: ignore[arg-type]


def test_a_variable_is_varied_once_per_axis():
    axis = Model(trace=False).axis("AX")
    height = SectionVariable("H", 1.0)
    axis.vary(height, {0.0: 1.0})
    with pytest.raises(ValueError, match="already varied"):
        axis.vary(height, {0.0: 2.0})


def test_vary_takes_a_section_variable():
    axis = Model(trace=False).axis("AX")
    with pytest.raises(TypeError, match="SectionVariable"):
        axis.vary("H", {0.0: 1.0})


def test_a_point_on_an_axis_is_placed_by_station():
    model = Model(trace=False)
    axis = model.axis("AXIS")
    model.point(axis.at(40.0), fix="PP", no=101)
    assert 'SPT 101 REF AX NREF "AXIS" SX 40.0 FIX PP' in model.deck().lines()


def test_a_station_and_coordinates_are_not_both_given():
    model = Model(trace=False)
    axis = model.axis("AXIS")
    with pytest.raises(TypeError, match="not both"):
        model.point(axis.at(40.0), 1.0)


# -- the interpolation block ---------------------------------------------


def test_a_line_with_a_section_on_an_axis_derives_the_interpolation():
    model = Model(trace=False)
    _beam(model, _box(model, SectionVariable("H", 1.0)))
    lines = model.deck().lines()
    assert lines.count("INTE ALL") == 1
    programs = [line.split()[1] for line in lines if line.startswith("+PROG")]
    assert programs == ["AQUA", "SOFIMSHC", "AQUA"]


def test_the_interpolation_follows_the_whole_mesh_and_precedes_the_rest():
    model = Model(trace=False)
    section = _box(model, SectionVariable("H", 1.0))
    _beam(model, section)
    model.secondary_group("PRQ1", quads=[1])              # SOFIMSHA
    model.load_case(title="dead")                          # SOFILOAD
    programs = [line.split()[1] for line in model.deck().lines()
                if line.startswith("+PROG")]
    assert programs == ["AQUA", "SOFIMSHC", "SOFIMSHA", "AQUA", "SOFILOAD"]


def test_the_interpolation_comes_before_the_bemess_parameters():
    from bearskin.model import ShellCover

    model = Model(trace=False)
    _beam(model, _box(model, SectionVariable("H", 1.0)))
    model.shell_reinforcement(top=ShellCover(main=50))
    keys = model._block_order(model._placed())
    assert keys.index(("AQUA", INTERPOLATION_RUN)) + 1 == keys.index(
        ("BEMESS", -1)
    )


def test_a_line_on_an_axis_without_a_section_interpolates_nothing():
    model = Model(trace=False)
    axis = model.axis("AX")
    model.line(model.point(axis.at(0)), model.point(axis.at(1)), axis=axis)
    assert "INTE ALL" not in model.deck().lines()


def test_the_interpolation_prints_its_sections():
    """Without ECHO SECT the block prints nothing a reader can check."""
    model = Model(trace=False)
    _beam(model, _box(model, SectionVariable("H", 1.0)))
    lines = model.deck().lines()
    inte = lines.index("INTE ALL")
    assert lines[inte - 1] == "ECHO SECT"


# -- the reference model --------------------------------------------------


def test_the_example_writes_no_escape():
    """Every record of the reference model comes from a layer-3 method."""
    source = Path(varying_section.__file__).read_text(encoding="utf-8")
    for escape in ("model.add(", "model.raw(", "model.control(", "Kw(", "Raw("):
        assert escape not in source


def test_the_functions_are_tables_at_every_node():
    lines = varying_section.build().deck().lines()
    widths = [line for line in lines if line.startswith('GAXV "AXIS" WIDTHL')]
    assert len(widths) == len(varying_section.NODES) == 33
    assert 'GAXV "AXIS" WIDTHL 80.0 2500.0[mm]' in widths
    assert not [line for line in lines if "FUNC" in line or "S_ACT" in line]


def test_the_deck_angles_follow_the_cross_fall():
    assert varying_section.incline(60.0) == pytest.approx(0.01)
    assert varying_section.incline(160.0) == pytest.approx(0.02)
    assert math.atan2(varying_section.incline(0.0), 1) == 0.0


def test_the_deck_passes_its_own_checks():
    assert check(varying_section.build().deck()) == []


@needs_sofistik
def test_the_interpolated_sections_match_the_original(tmp_path):
    compare_designs(
        ORIGINAL,
        varying_section.build().deck(),
        tmp_path,
        heading="INTE ALL",
        values=3,
        min_rows=150,
    )


@needs_sofistik
def test_the_master_section_matches_the_original(tmp_path):
    compare_designs(
        ORIGINAL,
        varying_section.build().deck(),
        tmp_path,
        heading="Cross section No.    10",
        stop="+PROG SOFIMSHC",
        values=2,
        suffix=".erg",
        min_rows=180,
    )


def test_a_shear_cut_factor_still_goes_through_extra():
    record = ShearCut(2, z=-110, extra={"vyfk": 0}).node()
    assert "VYFK 0" in "".join(record.render(None))
