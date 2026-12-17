"""Layer 3 tests: the deck layout is derived, not written."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bearskin.model import (  # noqa: E402
    BoundingBox,
    DesignLineRef,
    GroupRef,
    Ids,
    LineRef,
    MaterialRef,
    Model,
    Point,
    PointRef,
    RebarLayer,
    Ref,
    ShellCover,
    ShellLayer,
    combination_title,
    design_positions,
    design_section,
    face_positions,
)
from bearskin.modules import BindingsNotGenerated, beam  # noqa: E402
from bearskin.values import Expr, Kw, Q, Str, Var  # noqa: E402


def concrete_model() -> Model:
    model = Model(trace=False)
    c30 = model.concrete("C30", grade="30")
    b500 = model.steel("B500", grade="500B")
    model.section(height=800, width=400, material=c30, rebar=b500)
    return model


# -- block assembly -------------------------------------------------------


def test_blocks_appear_in_canonical_module_order_not_declaration_order():
    model = Model(trace=False)
    model.analyse()  # ASE, declared first
    model.concrete("C30", grade="30")  # AQUA, declared second
    heads = [line.split(" $ ")[0] for line in model.deck().lines() if line.startswith("+PROG")]
    assert heads == ["+PROG AQUA urs:1", "+PROG ASE urs:2"]


def test_an_unknown_module_keeps_its_declared_position_after_the_known_ones():
    model = Model(trace=False)
    model.raw("TALPA", "SYST PROB TH3")
    model.concrete("C30", grade="30")
    heads = [line.split(" $ ")[0] for line in model.deck().lines() if line.startswith("+PROG")]
    assert heads == ["+PROG AQUA urs:1", "+PROG TALPA urs:2"]


def test_each_module_gets_a_default_title():
    model = Model(trace=False)
    model.analyse()
    assert "+PROG ASE urs:1 $ Analysis" in model.deck().lines()
    assert "HEAD Analysis" in model.deck().lines()


def test_a_block_title_can_be_overridden():
    model = Model(trace=False)
    model.block("ASE", "Linear analysis")
    model.analyse()
    assert "HEAD Linear analysis" in model.deck().lines()


# -- section grouping -----------------------------------------------------


def test_a_change_of_group_starts_a_new_section_with_a_blank_line():
    lines = concrete_model().deck().lines()
    body = lines[lines.index("HEAD Cross-Section & Material") + 1 : lines.index("END")]
    assert body == [
        "$ Material",
        'CONC NO 1 TYPE C FCN 30 TITL "C30"',
        'STEE NO 2 TYPE B CLAS 500B TITL "B500"',
        "",
        "$ Cross Section",
        "SREC NO 1 H 800 B 400 MNO 1 MRF 2",
    ]


def test_records_sharing_a_group_stay_in_one_section():
    model = Model(trace=False)
    model.system(Kw("3D"))
    model.control("SOFIMSHC", "MESH", 1)
    model.control("SOFIMSHC", "HMIN", 0.5)
    lines = model.deck().lines()
    assert "" not in lines[lines.index("SYST 3D") : lines.index("END")]


def test_add_without_a_group_makes_each_call_its_own_section():
    model = Model(trace=False)
    model.add("ASE", beam.ctrl("SMOO", Kw("YES")))
    model.add("ASE", beam.ctrl("AXIA", Kw("UNIA")))
    lines = model.deck().lines()
    assert lines[lines.index("CTRL SMOO YES") + 1] == ""


def test_padding_adds_a_blank_line_just_inside_the_block():
    model = Model(trace=False)
    model.block("ASE", pad_top=True, pad_bottom=True)
    model.analyse()
    lines = model.deck().lines()
    assert lines[lines.index("HEAD Analysis") + 1] == ""
    assert lines[lines.index("END") - 1] == ""


def test_a_caption_can_be_suppressed():
    model = Model(trace=False)
    model.concrete("C30", grade="30", caption=None)
    assert "$ Material" not in model.deck().lines()


# -- late edits -----------------------------------------------------------


def test_loads_added_after_declaration_stay_with_their_load_case():
    model = Model(trace=False)
    first = model.load_case("G", "dead")
    second = model.load_case("Q", "live")
    # Add to the first case after the second one was declared.
    first.line_load(1, "PG", 70, start=Point(0), end=Point(5))
    lines = model.deck().lines()
    assert lines.index(
        "   LINE SLN 1 TYPE PG P1 70 X1 0 Y1 0 Z1 0 X2 5 Y2 0 Z2 0"
    ) < lines.index(
        'LC 2 TYPE Q TITL "live"'
    )


def test_a_section_edited_after_declaration_is_emitted_as_edited():
    model = Model(trace=False)
    c30 = model.concrete("C30", grade="30")
    b500 = model.steel("B500", grade="500B")
    section = model.section(height=800, width=400, material=c30, rebar=b500)
    section.height = 900
    assert "SREC NO 1 H 900 B 400 MNO 1 MRF 2" in model.deck().lines()



def test_a_section_names_its_layout_and_shear_deformation():
    model = Model(trace=False)
    c30 = model.concrete("C30", grade="30")
    b500 = model.steel("B500", grade="500B")
    model.section(
        height=800, width=400, material=c30, rebar=b500,
        layout="asymmetric", design_side_bars=True, shear_deformation=False,
    )
    model.section(height=400, width=400, material=c30, layout="corners",
                  shear_deformation=True)
    lines = model.deck().lines()
    assert ("SREC NO 1 H 800 B 400 MNO 1 MRF 2 RTYP 'ASYM:F' "
            "AY 0[o/o] AZ 0[o/o]") in lines
    assert "SREC NO 2 H 400 B 400 MNO 1 RTYP CORN" in lines

# -- references -----------------------------------------------------------


def test_object_numbers_are_allocated_and_referenced_by_handle():
    model = Model(trace=False)
    c30 = model.concrete("C30", grade="30")
    b500 = model.steel("B500", grade="500B")
    section = model.section(height=800, width=400, material=c30, rebar=b500)
    a = model.point(0)
    b = model.point(5)
    line = model.line(a, b, section=section, group=1)
    assert (c30.no, b500.no, section.no, a.no, b.no, line.no) == (1, 2, 1, 1, 2, 1)
    assert "SLN 1 NPA 1 NPE 2 SNO 1 GRP 1" in model.deck().lines()


def test_a_combination_is_titled_only_when_the_script_asks_for_one():
    model = Model(trace=False)
    dead = model.load_case("G", "dead")
    live = model.load_case("Q", "live")
    parts = [(dead, 1.35), (live, 1.5)]
    assert combination_title(parts) == "1.35G(1)+1.5Q(2)"
    model.combination(1001, "fundamental", parts)
    model.combination(1002, "fundamental", parts, title=combination_title(parts))
    lines = model.deck().lines()
    assert "COMB 1001 TYPE (D)" in lines
    assert 'COMB 1002 TYPE (D) TITL "1.35G(1)+1.5Q(2)"' in lines


def test_a_combination_names_its_kind_and_may_leave_it_to_beam():
    model = Model(trace=False)
    model.combination("all", "quasi_permanent")
    model.combination("auto", forces=["My", "Vz"])
    lines = model.deck().lines()
    assert "COMB LC ALL TYPE (P)" in lines
    assert "COMB LC AUTO FORC MYVZ" in lines


def test_a_combination_refuses_arguments_its_shape_cannot_take():
    model = Model(trace=False)
    dead = model.load_case("G", "dead")
    with pytest.raises(ValueError, match="forces="):
        model.combination(1001, "fundamental", forces="all")
    with pytest.raises(ValueError, match="parts="):
        model.combination("auto", parts=[(dead, 1.35)])


def test_the_escape_hatch_lands_in_the_right_block():
    model = Model(trace=False)
    model.concrete("C30", grade="30")
    model.raw("AQUA", "SREC NO 9 H 1 B 1")
    lines = model.deck().lines()
    assert lines.index("SREC NO 9 H 1 B 1") < lines.index("END")


# -- kept from the earlier API -------------------------------------------
# Object-number allocation moved to tests/test_ids.py, which needs no
# bindings and so runs without a SOFiSTiK installation.


def test_design_positions_of_a_single_span():
    lines = [
        line for node in design_positions([0, 5], 0.8, 0.25) for line in node.render(None)
    ]
    assert lines == [
        "   DSLC REF STRT S 0 TYPM SUPP",
        "      DSLC REF STRT S 0.125 TYPM HFAC",
        "      DSLC REF STRT S 0.8 TYPM SHEA",
        "      DSLC REF STRT S 4.2 TYPM SHEA",
        "      DSLC REF STRT S 4.875 TYPM HFAC",
        "   DSLC REF STRT S 5 TYPM SUPP",
    ]


def test_face_positions_walk_each_span_from_face_to_face():
    nodes = face_positions([0.0, 6.0], [0.4, 0.2], 0.5, face="hinged")
    lines = [line for node in nodes for line in node.render(None)]
    assert lines == [
        "   DSLC REF STRT S 0.2 TYPM HFAC  $ support 1, right face",
        "   DSLC REF STRT S 0.7 TYPM SHEA  $ support 1, face plus d",
        "   DSLC REF STRT S 3.0 TYPM SECT  $ midspan 1",
        "   DSLC REF STRT S 5.4 TYPM SHEA  $ support 2, face minus d",
        "   DSLC REF STRT S 5.9 TYPM HFAC  $ support 2, left face",
    ]


def test_face_positions_keep_stored_widths_symbolic():
    nodes = face_positions(
        [0.0, 7.0, 14.0], [Var("rav"), Var("av"), Var("rav")], Var("d"),
        midspan=False,
    )
    stations = [line.split(" S ")[1].split(" TYPM")[0]
                for node in nodes for line in node.render(None)]
    assert stations == [
        "#rav/2", "(#rav/2)+#d",
        "(7.0-(#av/2))-#d", "7.0-(#av/2)", "7.0+(#av/2)", "(7.0+(#av/2))+#d",
        "(14.0-(#rav/2))-#d", "14.0-(#rav/2)",
    ]


def test_face_positions_want_one_width_per_support():
    with pytest.raises(ValueError, match="one width per support"):
        face_positions([0.0, 5.0, 10.0], [0.3, 0.3], 0.5)


def test_a_span_shorter_than_two_section_depths_drops_the_shear_positions():
    lines = [
        line for node in design_positions([0, 1], 0.8, 0.25) for line in node.render(None)
    ]
    assert [line for line in lines if "SHEA" in line] == []


# -- the methods the second reference model asked for ---------------------


def test_store_returns_a_variable_that_can_be_used_in_expressions():
    model = Model(trace=False)
    depth = model.store("d", 0.74, "effective depth")
    model.design_line(1, step=0.25, positions=[design_section(7.0 - depth, "SHEA")])
    lines = model.deck().lines()
    assert "STO#d 0.74  $ effective depth" in lines
    # Python must not fold the arithmetic away.
    assert "   DSLC REF STRT S 7.0-#d TYPM SHEA" in lines


def test_stored_constants_group_together_above_the_design_line():
    model = Model(trace=False)
    model.store("a", 1)
    model.store("b", 2)
    lines = model.deck().lines()
    assert lines[lines.index("STO#a 1") + 1] == "STO#b 2"


def test_echo_and_control_find_the_right_module_binding():
    model = Model(trace=False)
    model.echo("AQUA", Kw("MAT"), Kw("EXTR"))
    model.control("BEAM", "SMOO", Kw("YES"))
    lines = model.deck().lines()
    assert "ECHO MAT EXTR" in lines
    assert "CTRL SMOO YES" in lines


def test_a_module_without_bindings_says_how_to_add_it():
    """Layer 2 is imported when the record is built, so the miss lands here."""
    model = Model(trace=False)
    with pytest.raises(BindingsNotGenerated, match="bearskin.generate"):
        model.echo("TALPA", Kw("FULL"))


def test_a_material_grade_is_bare_whether_given_as_a_number_or_a_string():
    """AQUA declares CONC and STEE by name only, so layer 3 has to say this."""
    model = Model(trace=False)
    model.concrete(grade=25)
    model.steel(grade="500B")
    lines = model.deck().lines()
    assert "CONC NO 1 TYPE C FCN 25" in lines
    assert "STEE NO 2 TYPE B CLAS 500B" in lines


def test_a_grade_can_still_be_forced_back_to_a_quoted_string():
    """The deck that ships with SOFiSTiK quotes both of its grades."""
    model = Model(trace=False)
    model.concrete(grade=Str("30"))
    assert 'CONC NO 1 TYPE C FCN "30"' in model.deck().lines()


def test_stress_strain_stays_with_the_material_above_it():
    model = Model(trace=False)
    concrete = model.concrete(grade=25)
    model.stress_strain(concrete, "ultimate", safety_factor=1.5, extend=False)
    lines = model.deck().lines()
    assert lines[lines.index("CONC NO 1 TYPE C FCN 25") + 1] == (
        "SSLA EPS ULTI SIG 1.5 TYPE LIM"
    )


def test_stress_strain_lands_under_its_material_whatever_came_between():
    """SSLA binds to the record above it, so the deck puts it there."""
    model = Model(trace=False)
    concrete = model.concrete(grade=25)
    steel = model.steel(grade="500B", kind="B")
    model.stress_strain(steel, "ultimate", safety_factor=1.15)
    model.stress_strain(concrete, "ultimate", safety_factor=1.5)
    assert [line for line in model.deck().lines()
            if line.startswith(("CONC", "STEE", "SSLA"))] == [
        "CONC NO 1 TYPE C FCN 25",
        "SSLA EPS ULTI SIG 1.5",
        "STEE NO 2 TYPE B CLAS 500B",
        "SSLA EPS ULTI SIG 1.15",
    ]


def test_a_sub_record_needs_a_parent_this_model_declared():
    model = Model(trace=False)
    with pytest.raises(TypeError, match="binds to a material"):
        model.stress_strain(MaterialRef(1), "ultimate")


def test_the_design_code_is_named_and_written_bare():
    model = Model(trace=False)
    model.code("DIN", "EN199X-200X")
    assert "NORM DC DIN NDC EN199X-200X" in model.deck().lines()


def test_the_serviceability_checks_name_their_creep_and_crack_inputs():
    model = Model(trace=False)
    model.deflection(loading="long_term", age_at_loading=28, age_at_drying=7,
                     duration=3650, temperature=20)
    model.crack_check(width=0.3, tensile_strength=3.0)
    lines = model.deck().lines()
    assert "DEFL BETA 0.5 TEMP 20 T 3650 T0 28 TS 7" in lines
    assert "CRCK WK 0.3 FCTE 3.0" in lines


def test_a_loading_duration_may_also_be_given_as_a_number():
    model = Model(trace=False)
    model.deflection(loading=0.8)
    assert "DEFL BETA 0.8" in model.deck().lines()


def test_superposition_nests_load_cases_under_their_action():
    model = Model(trace=False)
    dead = model.load_case("G", "dead")
    left = model.load_case("Q", "left")
    right = model.load_case("Q", "right")
    model.superposition(101, rule="fundamental", base_case=2100,
                        cases=[dead, left, right])
    lines = model.deck().lines()
    start = lines.index("COMB 101 EXTR DESI BASE 2100")
    assert lines[start + 1 : start + 5] == [" ACT G", "   LC 1", " ACT Q", "   LC 2,3"]


def test_superposition_groups_cases_by_action_in_first_seen_order():
    model = Model(trace=False)
    permanent = model.action("G")
    variable = model.action("Q")
    left = model.load_case(variable, "left")
    dead = model.load_case(permanent, "dead")
    right = model.load_case(variable, "right")
    model.superposition(1, cases=[left, dead, right])
    lines = model.deck().lines()
    start = lines.index("COMB 1")
    assert lines[start + 1 : start + 5] == [" ACT Q", "   LC 1,3", " ACT G", "   LC 2"]


def test_superposition_puts_numbered_cases_first_under_a_shared_action():
    model = Model(trace=False)
    permanent = model.action("G_1")
    earth = model.load_case(permanent, "earth")
    model.superposition(1, actions={"G_1": [5010, 5011]}, cases=[earth])
    lines = model.deck().lines()
    start = lines.index("COMB 1")
    assert lines[start + 1 : start + 3] == [" ACT G_1", "   LC 5010,5011,1"]


def test_superposition_quotes_its_title_and_names_its_result_type():
    model = Model(trace=False)
    model.superposition(
        2, rule="characteristic", result_type="quasi_permanent",
        title="SLS, characteristic",
    )
    assert 'COMB 2 EXTR RARE TYPE PERM TITL "SLS, characteristic"' in (
        model.deck().lines()
    )


def test_superposition_refuses_a_case_it_cannot_place_under_an_action():
    model = Model(trace=False)
    loose = model.load_case(title="base state")
    with pytest.raises(ValueError, match="no action"):
        model.superposition(1, cases=[loose])
    with pytest.raises(TypeError, match="actions="):
        model.superposition(2, cases=[5010])  # type: ignore[list-item]


def test_superposition_includes_its_envelopes_against_its_own_number():
    model = Model(trace=False)
    uls = model.superposition(7, rule="fundamental")
    uls.include(element="design_line", forces=["Vz", "My"]).include(
        extreme="max", element="quad"
    )
    lines = model.deck().lines()
    assert "SUPP 7 EXTR MAMI ETYP DSLN TYPE Vz,My" in lines
    assert "SUPP 7 EXTR MAX ETYP QUAD" in lines


def test_a_design_line_without_positions_writes_only_its_geometry():
    """DECREATOR works from HDIV alone, and adds its own sections at the ends."""
    model = Model(trace=False)
    model.design_line(1, step=0.25)
    lines = model.deck().lines()
    body = lines[lines.index("HEAD Design Elements Definition") + 1 : lines.index("END")]
    assert body == ["DSLN 1 HDIV 0.25", "   DGEO SLN 1"]


def test_the_design_positions_are_written_at_the_call_site_not_derived():
    """supports and depth belong to design_positions, where they are visible."""
    model = Model(trace=False)
    model.design_line(
        1, step=0.25, positions=design_positions([0.0, 5.0], 0.8, 0.25)
    )
    lines = model.deck().lines()
    assert "   DSLC REF STRT S 0.0 TYPM SUPP" in lines
    assert "      DSLC REF STRT S 0.8 TYPM SHEA" in lines


def test_a_design_line_takes_no_geometry_of_its_own():
    """An argument meant for design_positions lands in DSLN, and is refused."""
    model = Model(trace=False)
    with pytest.raises(TypeError, match="DSLN has no parameter 'supports'"):
        model.design_line(1, step=0.25, supports=[0.0, 5.0])


def test_the_system_names_its_type_and_group_divisor():
    model = Model(trace=False)
    model.system("spatial", group_divisor=-1000, gravity="-z")
    assert "SYST 3D GDIV -1000 GDIR NEGZ" in model.deck().lines()


def test_the_system_type_is_still_emitted_positionally():
    """``SYST 3D``, not ``SYST TYPE 3D``. The byte-exact deck depends on it."""
    model = Model(trace=False)
    model.system("plane_frame")
    assert "SYST 2D" in model.deck().lines()


def test_an_analysis_group_names_its_stiffness_factor():
    model = Model(trace=False)
    model.analysis_group(1, stiffness_factor=1e6)
    model.analysis_group(2, use="off")
    lines = model.deck().lines()
    assert "GRP 1 FACS 1000000.0" in lines
    assert "GRP 2 VAL OFF" in lines


def test_an_analysis_group_left_at_its_defaults_writes_only_its_number():
    model = Model(trace=False)
    model.analysis_group(2)
    assert "GRP 2" in model.deck().lines()


def test_design_takes_the_handle_the_design_line_returned():
    """The object number is allocated once and never typed again."""
    model = Model(trace=False)
    line = model.design_line(1, no=99, step=0.25, positions=[])
    model.design(line, title="Beam A-D", level="5.OG")
    assert 'DSLN NO 99 TITL "Beam A-D" LEV "5.OG"' in model.deck().lines()


def test_design_positions_report_labels_the_stations():
    model = Model(trace=False)
    model.design_positions_report(
        (0.0, "A1"), (7.0, "B1"), position="Axis A-C", elevation=20.0
    )
    lines = model.deck().lines()
    assert 'POS TITL "Axis A-C" KOTE 20.0' in lines
    assert '   LPOS X 0.0 TITL "A1"' in lines


# -- structural areas -----------------------------------------------------


def test_an_area_bounded_by_lines_names_them_in_one_list():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    corners = [model.point(x, y) for x, y in [(0, 1), (8, 1), (8, -1), (0, -1)]]
    edges = model.lines(corners, closed=True)
    model.area(
        thickness=200, material=concrete, boundary=edges, quad_reference="above"
    )
    lines = model.deck().lines()
    assert "SAR 1 T 200[mm] MNO 1 QREF ABOV" in lines
    assert "SARB OUT 1,2,3,4" in lines


def test_a_line_takes_a_number_of_elements_or_an_element_size():
    """SDIV is one parameter with two meanings, told apart by its sign."""
    model = Model(trace=False)
    a, b = model.point(0), model.point(4)
    model.line(a, b, divisions=4)
    model.line(a, b, element_size=0.5)
    lines = model.deck().lines()
    assert "SLN 1 NPA 1 NPE 2 SDIV -4" in lines
    assert "SLN 2 NPA 1 NPE 2 SDIV 0.5" in lines


def test_a_chain_of_lines_shares_its_divisions():
    model = Model(trace=False)
    points = [model.point(x) for x in (0, 1, 2)]
    model.lines(points, divisions=2)
    lines = model.deck().lines()
    assert "SLN 1 NPA 1 NPE 2 SDIV -2" in lines
    assert "SLN 2 NPA 2 NPE 3 SDIV -2" in lines


def test_a_line_refuses_both_divisions_and_a_size():
    model = Model(trace=False)
    a, b = model.point(0), model.point(4)
    with pytest.raises(TypeError, match="not both"):
        model.line(a, b, divisions=4, element_size=0.5)
    with pytest.raises(ValueError, match="at least 1"):
        model.line(a, b, divisions=0)
    with pytest.raises(ValueError, match="positive"):
        model.line(a, b, element_size=-0.5)


def test_a_closed_loop_of_lines_runs_back_to_the_first_point():
    model = Model(trace=False)
    corners = [model.point(x, y) for x, y in [(0, 0), (5, 0), (5, 6)]]
    model.lines(corners, closed=True, first=11, caption="Boundary")
    lines = model.deck().lines()
    assert [line for line in lines if line.startswith("SLN")] == [
        "SLN 11 NPA 1 NPE 2",
        "SLN 12 NPA 2 NPE 3",
        "SLN 13 NPA 3 NPE 1",
    ]
    assert lines.count("$ Boundary") == 1


def test_a_chain_of_lines_gives_every_line_the_same_section_and_group():
    model = concrete_model()
    supports = [model.point(x) for x in (0, 5, 12)]
    section = model.section(height=600, width=300, material=MaterialRef(1))
    spans = model.lines(supports, section=section, group=2)
    assert [span.no for span in spans] == [1, 2]
    lines = model.deck().lines()
    assert "SLN 1 NPA 1 NPE 2 SNO 2 GRP 2" in lines
    assert "SLN 2 NPA 2 NPE 3 SNO 2 GRP 2" in lines


@pytest.mark.parametrize("count, closed", [(1, False), (2, True)])
def test_too_few_points_for_a_chain_or_a_loop_are_refused(count, closed):
    model = Model(trace=False)
    points = [model.point(float(x)) for x in range(count)]
    with pytest.raises(ValueError, match="at least"):
        model.lines(points, closed=closed)


def test_an_area_bounded_by_points_names_each_edge_by_its_two_ends():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    corners = [model.point(x, y) for x, y in [(0, 0), (5, 0), (5, 6), (0, 6)]]
    model.area(thickness=220, material=concrete, boundary=corners, group=12)
    lines = model.deck().lines()
    assert "SAR 1 T 220[mm] GRP 12 MNO 1" in lines
    assert "SARB OUT NA 1,2,3,4 NE 2,3,4,1" in lines


def test_an_area_takes_the_handle_the_group_returned():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    group = model.group(11, title="Superstructure")
    corners = [model.point(x, 0) for x in range(4)]
    model.area(thickness=200, material=concrete, boundary=corners, group=group)
    lines = model.deck().lines()
    assert 'GRP 11 TITL "Superstructure"' in lines
    assert "SAR 1 T 200[mm] GRP 11 MNO 1" in lines


def test_a_boundary_of_lines_and_points_together_is_refused():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    a, b = model.point(0.0), model.point(5.0)
    edge = model.line(a, b, group=None)
    model.area(thickness=200, material=concrete, boundary=[a, edge])
    with pytest.raises(ValueError, match="line, point"):
        model.deck().lines()


# -- secondary groups and result sets -------------------------------------


def meshed_model() -> Model:
    model = Model(trace=False)
    model.system("spatial", group_divisor=-1000)
    model.point(0)
    return model


def test_a_secondary_group_restarts_the_database_once():
    model = meshed_model()
    model.secondary_group("AAAA", quads=[1, 2])
    model.secondary_group("BBBB", beams=[3])
    assert model.deck().lines().count("SYST REST") == 1


def test_a_model_without_a_system_writes_no_restart():
    model = Model(trace=False)
    model.secondary_group("AAAA", quads=[1, 2])
    assert "SYST REST" not in model.deck().lines()


def test_a_secondary_group_selects_by_number_group_and_box():
    model = meshed_model()
    model.secondary_group(
        "MIXD",
        title="everything at once",
        quads=[1651, 3113],
        quads_in_group=[12, 14],
        beams_in_group=[3],
        box=BoundingBox(xmin=5, xmax=10),
    )
    lines = model.deck().lines()
    assert 'GRP "MIXD" TITL "everything at once"' in lines
    assert " SBOX A1X 5 B1X 10 OPT AND" in lines
    assert " QUAD 1651,3113" in lines
    assert " QUAD GRP 12,14" in lines
    assert " BEAM GRP 3" in lines


def test_a_secondary_group_that_selects_nothing_is_refused():
    model = meshed_model()
    with pytest.raises(TypeError, match="selects nothing"):
        model.secondary_group("EMPT")


def test_a_result_set_collects_the_values_tracked_after_it_was_declared():
    model = meshed_model()
    tracked = model.result_set("A1", title="RESULT SET AXIS 1")
    tracked.track_node(11, items=["PZ"], ids=["P1"])
    tracked.track_beam(110001, items=["VZ", "MY"], position=0.875)
    lines = model.deck().lines()
    assert 'RSET "A1" TITL "RESULT SET AXIS 1"' in lines
    assert ' RSET "P1" NODE PZ NO 11' in lines
    assert ' RSET "VZ" BEAM VZ NO 110001 X 0.875' in lines
    assert ' RSET "MY" BEAM MY NO 110001 X 0.875' in lines


def test_a_tracked_item_needs_an_id_of_its_own():
    model = meshed_model()
    tracked = model.result_set("A1")
    with pytest.raises(ValueError, match="one id per item"):
        tracked.track_beam(1, items=["VZ", "MY"], ids=["V1"])


# -- actions and surface loads --------------------------------------------


def test_an_action_names_its_factors_in_the_manual_order():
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
    assert (
        'ACT G_1 GAMU 1.35 GAMF 1.0 PSI0 1.0 PSI1 1.0 PSI2 1.0 PART G '
        'SUP PERM TITL "Self weight"'
    ) in model.deck().lines()


def test_an_action_with_nothing_but_its_type_still_works():
    model = Model(trace=False)
    model.action("Q")
    assert "ACT Q" in model.deck().lines()


def loaded_model():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    corners = [model.point(x, y) for x, y in [(0, 0), (8, 0), (8, 2), (0, 2)]]
    area = model.area(thickness=200, material=concrete, boundary=corners, group=3)
    model.action("G")
    return model, area


def test_every_load_method_takes_target_kind_value_and_defaults_to_gravity():
    """One shape for all of them, so one call teaches the rest."""
    model, area = loaded_model()
    line = model.line(model.point(0, 5), model.point(8, 5))
    case = model.load_case("G", "dead load")
    case.line_load(line, value=1)
    case.point_load(line, value=2, at=Point(4))
    case.area_load(area, value=3)
    case.quad_load(group=3, value=4)
    case.quad_patch_load([Point(0), Point(8), Point(8, 2)], value=5)
    case.line_load(line, "PYY", 6)
    loads = [line.split() for line in model.deck().lines()
             if line.startswith("   ") and "TYPE" in line]
    assert [words[words.index("TYPE") + 1] for words in loads] == [
        "PG", "PG", "PG", "PG", "PG", "PYY",
    ]


@pytest.mark.parametrize("method", ["line_load", "point_load", "area_load",
                                    "quad_load", "quad_patch_load"])
def test_a_load_without_a_magnitude_raises(method):
    model, area = loaded_model()
    case = model.load_case("G", "dead load")
    target = {"area_load": area, "quad_patch_load": [Point(0)]}.get(method)
    with pytest.raises(TypeError, match="magnitude"):
        getattr(case, method)(target)


def test_an_area_load_names_the_structural_area_it_covers():
    model, area = loaded_model()
    model.load_case("G", "dead load").area_load(area, kind="PG", value=7.0)
    assert "   AREA SAR 1 TYPE PG P1 7.0" in model.deck().lines()


def test_an_area_load_on_a_named_group_quotes_the_name():
    model, _ = loaded_model()
    model.system("spatial")
    group = model.secondary_group("BXOR", quads_in_group=[3])
    model.load_case("G", "dead load").area_load(group=group, kind="PG", value=10.0)
    assert '   AREA QGRP "BXOR" TYPE PG P1 10.0' in model.deck().lines()


def test_an_area_load_needs_exactly_one_target():
    model, area = loaded_model()
    case = model.load_case("G", "dead load")
    with pytest.raises(TypeError, match="not both"):
        case.area_load(area, group=1, kind="PG", value=1.0)
    with pytest.raises(TypeError, match="not both"):
        case.area_load(kind="PG", value=1.0)


def test_a_quad_load_on_a_group_writes_the_group_literal():
    model, _ = loaded_model()
    model.load_case("G", "temperature").quad_load(group=3, kind="DTZ", value=-15)
    assert "   QUAD GRP 3 TYPE DTZ P -15" in model.deck().lines()


def test_a_quad_patch_load_writes_one_record_per_patch():
    model, _ = loaded_model()
    model.load_case("G", "patch").quad_patch_load(
        [Point(0), Point(8), Point(8, 2), Point(0, 2)], kind="PZ", value=[1, 2, 3, 4]
    )
    patch = next(l for l in model.deck().lines() if l.strip().startswith("AREA"))
    assert patch.strip() == (
        "AREA TYPE PZ P1 1 X1 0 Y1 0 Z1 0 P2 2 X2 8 Y2 0 Z2 0 "
        "P3 3 X3 8 Y3 2 Z3 0 P4 4 X4 0 Y4 2 Z4 0"
    )


def test_one_load_value_covers_every_corner_of_a_patch():
    model, _ = loaded_model()
    model.load_case("G", "patch").quad_patch_load(
        [Point(0), Point(8), Point(8, 2)], kind="PZ", value=5.0
    )
    patch = next(l for l in model.deck().lines() if l.strip().startswith("AREA"))
    assert patch.count("5.0") == 3


def test_a_patch_needs_one_load_value_for_each_corner():
    model, _ = loaded_model()
    case = model.load_case("G", "patch")
    with pytest.raises(ValueError, match="one value per corner"):
        case.quad_patch_load([Point(0), Point(8)], kind="PZ", value=[1.0])


# -- what layer 3 leaves out ----------------------------------------------
#
# Each of these was written into every deck to match one reference file. The
# audit of 2026-09-15 found them; these tests keep them out.


def test_a_line_load_of_one_value_writes_no_second_value():
    model = Model(trace=False)
    case = model.load_case("G", "dead")
    case.line_load(1, "PG", 70, start=Point(0), end=Point(5))
    assert (
        "   LINE SLN 1 TYPE PG P1 70 X1 0 Y1 0 Z1 0 X2 5 Y2 0 Z2 0"
        in model.deck().lines()
    )


def test_a_line_load_writes_the_offsets_of_its_two_points():
    model = Model(trace=False)
    case = model.load_case("G", "dead")
    case.line_load(1, "PG", 70, start=Point(0, z=0.2), end=Point(5, z=0.2))
    assert (
        "   LINE SLN 1 TYPE PG P1 70 X1 0 Y1 0 Z1 0.2 X2 5 Y2 0 Z2 0.2"
        in model.deck().lines()
    )


def test_a_line_load_covers_the_whole_line_without_two_points():
    model = Model(trace=False)
    case = model.load_case("G", "dead")
    case.line_load(1, "PG", 70)
    assert "   LINE SLN 1 TYPE PG P1 70" in model.deck().lines()


def test_a_line_load_takes_two_points_or_none():
    case = Model(trace=False).load_case("G", "dead")
    with pytest.raises(ValueError, match="both start and end"):
        case.line_load(1, "PG", 70, start=Point(0))


def test_a_station_given_as_a_bare_number_is_refused():
    case = Model(trace=False).load_case("G", "dead")
    with pytest.raises(TypeError, match=r"start is a Point"):
        case.line_load(1, "PG", 70, start=0, end=Point(5))
    with pytest.raises(TypeError, match=r"at is a Point"):
        case.point_load(1, "PZZ", 20, at=2)


def test_a_point_load_needs_a_magnitude():
    case = Model(trace=False).load_case("G", "dead")
    with pytest.raises(TypeError, match="magnitude"):
        case.point_load(1, "PZZ", at=Point(2))


def test_a_point_load_without_a_line_is_placed_in_global_coordinates():
    model = Model(trace=False)
    model.load_case("G", "dead").point_load(value=20, at=Point(5.2, z=1.0))
    assert "   POIN TYPE PG P 20 X 5.2 Y 0 Z 1.0" in model.deck().lines()


# -- what kind of object a handle names ------------------------------------


def test_each_handle_says_what_kind_of_object_it_names():
    model = Model(trace=False)
    assert isinstance(model.concrete("C 30/37", grade="30"), MaterialRef)
    assert isinstance(model.point(0), PointRef)
    assert isinstance(model.group(1), GroupRef)
    assert isinstance(model.line(model.point(0), model.point(5)), LineRef)
    assert isinstance(
        model.design_line(1, step=0.25), DesignLineRef
    )


def test_a_handle_is_still_a_ref_and_renders_as_its_number():
    model = Model(trace=False)
    point = model.point(0)
    assert isinstance(point, Ref)
    assert point.render() == "1"
    assert point.kind == "point"


def test_a_model_of_typed_handles_passes_the_pre_flight_check():
    model = Model(trace=False)
    model.system("spatial")
    a, b = model.point(0), model.point(5)
    model.line(a, b, group=model.group(1))
    assert [p for p in model.check() if p.kind == "undefined"] == []


def test_a_structural_point_takes_its_position_as_a_point():
    model = Model(trace=False)
    model.point(Point(5, z=2))
    assert "SPT 1 X 5 Y 0 Z 2" in model.deck().lines()


def test_a_structural_point_takes_a_point_or_coordinates_but_not_both():
    model = Model(trace=False)
    with pytest.raises(TypeError, match="not both"):
        model.point(Point(5), 2)


def test_a_deck_that_wants_a_unit_suffix_asks_for_it():
    model = Model(trace=False)
    case = model.load_case("G", "dead")
    case.line_load(1, "PG", 70, start=Point(Q(0, "m")), end=Point(Q(5, "m")))
    assert (
        "   LINE SLN 1 TYPE PG P1 70 X1 0[m] Y1 0 Z1 0 X2 5[m] Y2 0 Z2 0"
        in model.deck().lines()
    )


def test_a_structural_line_joins_no_element_group_unless_it_is_given():
    model = Model(trace=False)
    a, b = model.point(0), model.point(5)
    model.line(a, b)
    assert "SLN 1 NPA 1 NPE 2" in model.deck().lines()


def test_a_design_line_has_no_type_unless_it_is_given():
    model = Model(trace=False)
    model.design_line(1, step=0.25)
    model.design_line(1, step=0.25, kind="COLU")
    lines = model.deck().lines()
    assert "DSLN 1 HDIV 0.25" in lines
    assert "DSLN 2 HDIV 0.25 TYPE COLU" in lines


def test_an_area_thickness_that_carries_its_own_unit_is_left_alone():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    corners = [model.point(x, y) for x, y in [(0, 0), (8, 0), (8, 2), (0, 2)]]
    model.area(thickness=Q(0.2, "m"), material=concrete, boundary=corners)
    assert "SAR 1 T 0.2[m] MNO 1" in model.deck().lines()


def test_the_position_report_writes_no_heading_it_was_not_given():
    model = Model(trace=False)
    model.design_positions_report((0.0, "A1"), (6.5, "B1"))
    lines = [l for l in model.deck().lines() if "POS" in l]
    assert lines == ['   LPOS X 0.0 TITL "A1"', '   LPOS X 6.5 TITL "B1"']


# -- a support along a structural line --------------------------------------


def _edge() -> tuple[Model, LineRef]:
    model = Model(trace=False)
    return model, model.line(model.point(0), model.point(5))


def test_a_line_support_follows_the_line_it_belongs_to():
    """SLNS is a sub-record: it binds to the SLN above it, like SSLA."""
    model, first = _edge()
    second = model.line(model.point(5, 5), model.point(0, 5))
    # Declared the other way round, and still written under its own line.
    model.line_support(second, fix=["uz"])
    model.line_support(first, direction=(0, 1, 0), axial=1e20)
    assert [line for line in model.deck().lines() if line.startswith("SLN")] == [
        "SLN 1 NPA 1 NPE 2",
        "SLNS CA 1e+20 DRX 0 DRY 1 DRZ 0",
        "SLN 2 NPA 3 NPE 4",
        "SLNS FIX PZ",
    ]


def test_a_line_may_carry_more_than_one_support():
    model, edge = _edge()
    model.line_support(edge, fix="PZ")
    model.line_support(edge, direction=(1, 0, 0), axial=1000, rotational=50)
    assert [line for line in model.deck().lines() if line.startswith("SLNS")] == [
        "SLNS FIX PZ",
        "SLNS CA 1000 CD 50 DRX 1 DRY 0 DRZ 0",
    ]


def test_a_bedding_direction_is_given_once_or_by_name_but_not_both():
    model, edge = _edge()
    with pytest.raises(ValueError):
        model.line_support(edge, towards="POSY", direction=(0, 1, 0), axial=1)


def test_a_bedding_direction_by_name_writes_the_keyword_bare():
    model, edge = _edge()
    model.line_support(edge, towards="LOCZ", axial=1e6, group="AUTO")
    assert [line for line in model.deck().lines() if line.startswith("SLNS")] == [
        "SLNS GRP AUTO CA 1000000.0 KR LOCZ"
    ]


def test_a_line_support_against_a_point_derives_the_reference_type():
    """A ring of springs round a column, all reaching the column head."""
    model = Model(trace=False)
    head = model.point(0, 0, -1)
    ring = model.line(model.point(-1), model.point(1))
    model.line_support(ring, reference=head, axial=1e9, direction=(0, 0, 1))
    assert [line for line in model.deck().lines() if line.startswith("SLNS")] == [
        "SLNS REFT >SPT REF 1 CA 1000000000.0 DRX 0 DRY 0 DRZ 1"
    ]


def test_a_reference_of_the_wrong_kind_raises():
    model, edge = _edge()
    with pytest.raises(TypeError, match="line or point"):
        model.line_support(edge, reference=model.concrete("C30", grade="30"))


# -- couplings and beddings of points and areas -----------------------------


def test_a_point_coupling_follows_the_point_it_belongs_to():
    model = Model(trace=False)
    head = model.point(0, 0, -1)
    centre = model.point(0, 0, 0)
    model.point(1, 0, 0)
    model.point_coupling(centre, "PXPYMZ", to=head, group=71)
    assert [line for line in model.deck().lines() if line.startswith("SPT")] == [
        "SPT 1 X 0 Y 0 Z -1",
        "SPT 2 X 0 Y 0 Z 0",
        "SPTP PXPYMZ REF 1 GRP 71",
        "SPT 3 X 1 Y 0 Z 0",
    ]


def test_an_area_support_follows_the_area_it_belongs_to():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    corners = [model.point(x, y) for x, y in [(0, 0), (5, 0), (5, 4), (0, 4)]]
    footing = model.area(thickness=1000, material=concrete, boundary=corners)
    model.area_support(footing, axial=9e4, lateral=Expr("9e4*0.13"), group=81)
    lines = [line for line in model.deck().lines() if line.startswith("SAR")]
    assert lines[0].startswith("SAR 1 ")
    assert lines[1].startswith("SARB OUT")
    assert lines[2] == "SARS CA 90000.0 CL 9e4*0.13 GRP 81"


def test_an_area_bedded_against_another_names_it_by_its_handle():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    corners = [model.point(x, y) for x, y in [(0, 0), (5, 0), (5, 4), (0, 4)]]
    lower = model.area(thickness=200, material=concrete, boundary=corners)
    upper = model.area(thickness=200, material=concrete, boundary=corners)
    model.area_support(upper, reference=lower, axial=1e4)
    assert [line for line in model.deck().lines() if line.startswith("SARS")] == [
        "SARS REFT >SAR REF 1 CA 10000.0"
    ]


# -- a handle where a handle can be right -----------------------------------


def test_an_area_load_takes_the_area_the_model_handed_out():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    corners = [model.point(x, y) for x, y in [(0, 0), (5, 0), (5, 4), (0, 4)]]
    slab = model.area(thickness=200, material=concrete, boundary=corners)
    case = model.load_case(model.action("G"), "dead")
    case.area_load(slab, kind="PG", value=7.0)
    assert "   AREA SAR 1 TYPE PG P1 7.0" in model.deck().lines()


def test_an_area_load_names_an_area_or_a_group_but_not_both():
    model = Model(trace=False)
    case = model.load_case(title="dead")
    with pytest.raises(TypeError):
        case.area_load(group=1, kind="PG", value=7.0, target=1)


def test_a_superposition_takes_action_handles_as_its_keys():
    model = Model(trace=False)
    permanent = model.action("G")
    variable = model.action("Q")
    model.load_case(permanent, "dead")
    model.load_case(variable, "live")
    model.superposition(101, actions={permanent: 1, variable: 2})
    lines = model.deck().lines()
    start = lines.index("COMB 101")
    assert lines[start:start + 5] == [
        "COMB 101", " ACT G", "   LC 1", " ACT Q", "   LC 2",
    ]

# -- BEMESS ---------------------------------------------------------------


def bemess_lines(model: Model) -> list[str]:
    return [line for line in model.deck().lines()
            if line and not line.startswith(("$", "!", "+", "HEAD", "END"))]


def test_shell_reinforcement_writes_geom_and_dire():
    model = Model(trace=False)
    model.shell_reinforcement(
        top=ShellCover(main=35, transverse=10),
        bottom=ShellCover(main=40, transverse=10),
        directions=(0, 90),
    )
    assert bemess_lines(model) == [
        "GEOM - HA 35 DHA 10 HB 40 DHB 10",
        "DIRE 0 90",
    ]


def test_shell_reinforcement_carries_a_third_layer_per_face():
    model = Model(trace=False)
    model.shell_reinforcement(
        top=ShellCover(main=35, transverse=10, inner=12),
        bottom=ShellCover(main=35, transverse=10, inner=14),
    )
    assert bemess_lines(model) == ["GEOM - HA 35 DHA 10 HB 35 DHB 10 DDHA 12 DDHB 14"]


def test_shell_reinforcement_writes_no_dire_where_no_direction_is_given():
    model = Model(trace=False)
    model.shell_reinforcement(thickness=240)
    assert bemess_lines(model) == ["GEOM 240"]


def test_a_circular_mesh_names_its_centre():
    model = Model(trace=False)
    model.shell_reinforcement(directions=(0, 0), centre=Point(1, 2))
    assert bemess_lines(model) == ["GEOM -", "DIRE 0 0 X 1 Y 2 Z 0"]


def test_a_reinforcement_zone_selects_every_group_by_default():
    model = Model(trace=False)
    model.reinforcement_zone(top=[ShellLayer(diameter=10)])
    assert bemess_lines(model) == ["PARA NOG - DU 10"]


def test_a_reinforcement_zone_numbers_its_second_and_third_layer():
    model = Model(trace=False)
    model.reinforcement_zone(
        groups=3,
        top=[ShellLayer(diameter=16, crack_width=0.3), ShellLayer(diameter=12)],
        bottom=[ShellLayer(diameter=20), ShellLayer(), ShellLayer(minimum_area=4.0)],
    )
    assert bemess_lines(model) == [
        "PARA NOG 3 DU 16 DU2 12 DL 20 WKU 0.3 ASL3 4.0"
    ]


def test_a_reinforcement_zone_takes_a_bounding_box():
    model = Model(trace=False)
    model.reinforcement_zone(
        bounds=BoundingBox(xmin=0.0, xmax=4.0), rotation=30,
        top=[ShellLayer(diameter=10)],
    )
    assert bemess_lines(model) == [
        "PARA NOG - DU 10 XMIN 0.0 XMAX 4.0 ROT 30"
    ]


def test_a_face_holds_at_most_three_layers():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="three layers"):
        model.reinforcement_zone(top=[ShellLayer()] * 4)


def test_the_design_parameters_land_in_a_block_of_their_own():
    """SOFiSTiK refuses GEOM, DIRE and PARA in a block that also designs."""
    model = Model(trace=False)
    model.punching_check(diameter=450)
    model.shell_reinforcement(directions=(0, 0))
    model.reinforcement_zone(top=[ShellLayer(diameter=10)])
    model.shell_design_load_cases(Kw("ULTI"))
    blocks = [line for line in model.deck().lines() if line.startswith("+PROG")]
    assert blocks == [
        "+PROG BEMESS urs:1 $ Design Parameters",
        "+PROG BEMESS urs:2 $ Shell Design",
    ]
    assert bemess_lines(model) == [
        "GEOM -",
        "DIRE 0 0",
        "PARA NOG - DU 10",
        "PUNC D 450",
        "LC ULTI",
    ]


def test_the_design_parameters_follow_the_mesh():
    """A non-linear ASE run reads them as smeared reinforcement, so they
    cannot wait for BEMESS's canonical place after ASE."""
    model = Model(trace=False)
    model.system("spatial")
    model.node(0)
    model.analyse()
    model.reinforcement_zone(top=[ShellLayer(diameter=10)])
    model.shell_design_load_cases(Kw("ULTI"))
    blocks = [line.split(" $ ")[0] for line in model.deck().lines()
              if line.startswith("+PROG")]
    assert blocks == [
        "+PROG SOFIMSHA urs:1",
        "+PROG BEMESS urs:2",
        "+PROG ASE urs:3",
        "+PROG BEMESS urs:4",
    ]


def test_a_punching_check_names_a_position_as_a_point():
    model = Model(trace=False)
    model.punching_check(at=Point(1.5, 2.5), kind="column", diameter=450, width=0)
    assert bemess_lines(model) == ["PUNC TYPE COL X 1.5 Y 2.5 Z 0 D 450 B 0"]


def test_a_punching_check_can_be_switched_off():
    model = Model(trace=False)
    model.punching_check(kind="off")
    assert bemess_lines(model) == ["PUNC TYPE NO"]


def test_a_shell_design_is_limited_to_groups_one_record_each():
    model = Model(trace=False)
    model.shell_design_groups([1, GroupRef(12)])
    assert bemess_lines(model) == ["GRP 1", "GRP 12"]


def test_the_shell_checks_are_bemess_and_not_beam():
    model = Model(trace=False)
    model.shell_stress_check(concrete_ratio=-0.6, steel_ratio=0.8)
    model.shell_crack_check(width=0.3, duration="SHOR")
    model.crack_check(width=0.3)
    lines = model.deck().lines()
    assert "NSTR CHKC -0.6 CHKR 0.8" in lines
    assert "CRAC WK 0.3 BET2 SHOR" in lines
    assert "CRCK WK 0.3" in lines
    assert [line for line in lines if line.startswith("+PROG")] == [
        "+PROG BEAM urs:1 $ Design",
        "+PROG BEMESS urs:2 $ Shell Design",
    ]


# -- fibre concrete ---------------------------------------------------------


def test_the_fibre_strengths_follow_the_thermal_expansion_in_manual_order():
    """aqua_1.pdf 3.14: ... ALFA ... FCTD FEQR FEQT ... GF ... SCM0."""
    model = Model(trace=False)
    model.concrete(
        grade=25, thermal_expansion=1e-5, safety_ultimate=1.5,
        fracture_energy=0.14, post_cracking_strength_l2=0.466,
        post_cracking_strength_l1=0.65, design_tensile_strength=1.564,
    )
    assert (
        "CONC NO 1 TYPE C FCN 25 ALFA 1e-05 FCTD 1.564 FEQR 0.65 FEQT 0.466 "
        "GF 0.14 SCM1 1.5"
    ) in model.deck().lines()


def _curve(points):
    model = Model(trace=False)
    concrete = model.concrete(grade=25)
    model.stress_strain(concrete, "calculation", extend=True, points=points)
    lines = list(model.deck().lines())
    start = lines.index("CONC NO 1 TYPE C FCN 25") + 1
    return lines[start:lines.index("END", start)]


def test_a_hand_built_curve_is_a_header_and_one_record_per_vertex():
    assert _curve([(-3.5, -25.5), (-2, -25.5, "spline"), (0, 0), (0.1, 2.5),
                   (25, 0.8, "polygon")]) == [
        "SSLA EPS CALC TYPE EXT",
        "SSLA EPS -3.5 SIG -25.5",
        "SSLA EPS -2 SIG -25.5 TYPE SPL",
        "SSLA EPS 0 SIG 0",
        "SSLA EPS 0.1 SIG 2.5",
        "SSLA EPS 25 SIG 0.8 TYPE POL",
    ]


def test_a_curve_may_run_from_tension_to_compression():
    """The manual's steel example lists its vertices falling."""
    assert _curve([(10, 500), (0, 0), (-10, -500)])[1:] == [
        "SSLA EPS 10 SIG 500", "SSLA EPS 0 SIG 0", "SSLA EPS -10 SIG -500",
    ]


def test_a_curve_without_its_zero_point_raises():
    with pytest.raises(ValueError, match="zero point"):
        _curve([(-2, -20), (0.1, 2.5)])


def test_a_curve_whose_strains_turn_back_raises():
    with pytest.raises(ValueError, match="one direction"):
        _curve([(-2, -20), (0, 0), (0.1, 2.5), (0.05, 1.0)])


def test_an_unknown_vertex_kind_raises():
    with pytest.raises(ValueError, match="'polygon' or 'spline'"):
        _curve([(0, 0), (1, 2, "smooth")])


def test_a_curve_and_a_bedding_both_stay_under_their_material():
    model = Model(trace=False)
    concrete = model.concrete(grade=25)
    model.steel(grade=500)
    model.stress_strain(concrete, "calculation", points=[(0, 0), (0.1, 2.5)])
    model.bedding(concrete, normal=50000)
    lines = list(model.deck().lines())
    start = lines.index("CONC NO 1 TYPE C FCN 25")
    assert lines[start + 1:start + 5] == [
        "SSLA EPS CALC", "SSLA EPS 0 SIG 0", "SSLA EPS 0.1 SIG 2.5",
        "BMAT 1 C 50000",
    ]


# -- a graded quad mesh -----------------------------------------------------


def test_a_graded_axis_is_uniform_in_its_zone_and_grows_outside():
    from bearskin.model import graded_axis

    xs = graded_axis(4.0, size=0.1, fine=(0.0, 1.0), coarse=0.5, growth=1.3)
    steps = [b - a for a, b in zip(xs, xs[1:])]
    assert xs[0] == 0.0 and xs[-1] == 4.0
    assert all(step == pytest.approx(0.1) for step in steps[:10])
    outside = steps[10:]
    assert all(b >= a - 1e-6 for a, b in zip(outside, outside[1:]))
    assert max(outside) <= 0.5 + 1e-6


def test_a_graded_axis_grows_both_ways_from_an_inner_zone():
    from bearskin.model import graded_axis

    xs = graded_axis(10.0, size=0.25, fine=(4.0, 5.0), coarse=1.0, start=-2.0)
    assert xs[0] == -2.0 and xs[-1] == 8.0
    assert [x for x in xs if 4.0 <= x <= 5.0] == [4.0, 4.25, 4.5, 4.75, 5.0]


def test_a_graded_axis_without_a_zone_is_uniform():
    from bearskin.model import graded_axis

    assert graded_axis(1.0, size=0.3) == [0.0, 0.25, 0.5, 0.75, 1.0]


def test_a_zone_outside_the_axis_raises():
    from bearskin.model import graded_axis

    with pytest.raises(ValueError, match="inside the axis"):
        graded_axis(2.0, size=0.1, fine=(1.0, 3.0))


def test_a_quad_grid_runs_its_corners_so_the_local_axes_are_global():
    from bearskin.model import quad_grid

    grid = quad_grid([0, 1, 3], [0, 2])
    assert grid.cells() == [
        ((0, 0), (0, 1), (1, 1), (1, 0)),
        ((1, 0), (1, 1), (2, 1), (2, 0)),
    ]
    assert grid.centre(grid.cells()[1]) == (2.0, 1.0)
    assert grid.coordinates[2, 1] == (3.0, 2.0, 0.0)


def test_a_quad_grid_axis_must_rise():
    from bearskin.model import quad_grid

    with pytest.raises(ValueError, match="must rise"):
        quad_grid([0, 1, 1], [0, 1])


def test_a_graded_axis_takes_several_zones_and_grows_between_them():
    """Two wheels: each zone uniform, and the gap between them coarsest at
    its middle, growing from both zones."""
    from bearskin.model import graded_axis

    xs = graded_axis(10.0, size=0.25, fine=[(4.0, 5.0), (0.0, 1.0)], coarse=1.0)
    assert [x for x in xs if x <= 1.0] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert [x for x in xs if 4.0 <= x <= 5.0] == [4.0, 4.25, 4.5, 4.75, 5.0]
    gap = [b - a for a, b in zip(xs, xs[1:]) if 1.0 <= a and b <= 4.0]
    assert gap == pytest.approx(gap[::-1])
    assert max(gap) == gap[len(gap) // 2] > 0.25
    assert xs[-1] == 10.0


def test_two_zones_that_touch_are_one():
    from bearskin.model import graded_axis

    assert graded_axis(2.0, size=0.5, fine=[(0, 1), (1, 2)]) == [0.0, 0.5, 1.0, 1.5, 2.0]


def test_zones_that_overlap_raise():
    from bearskin.model import graded_axis

    with pytest.raises(ValueError, match="overlap"):
        graded_axis(4.0, size=0.1, fine=[(0.0, 1.0), (0.5, 2.0)])


# -- a circular load ----------------------------------------------------------


def _circle(**options):
    import re

    from bearskin.model import Point

    model = Model(trace=False)
    case = model.load_case(title="wheel", no=1)
    centre = options.pop("centre", Point(1.0, 2.0))
    case.circular_load(centre, 0.2, "PG", 500.0, **options)
    records = [line.strip() for line in model.deck().lines() if line.strip().startswith("AREA")]
    corners = [
        (float(x), float(y))
        for record in records
        for x, y in re.findall(r"X\d (\S+) Y\d (\S+)", record)
    ]
    return records, corners


def _area(corners):
    return abs(sum(
        x1 * y2 - x2 * y1
        for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1])
    )) / 2


def test_a_circle_is_a_polygon_with_the_circle_s_area():
    import math

    records, corners = _circle()
    assert len(corners) == 16
    assert _area(corners) == pytest.approx(math.pi * 0.2**2, rel=1e-5)
    assert records[0].startswith("AREA TYPE PG P1 500.0 X1 ")
    assert [r.split()[2] for r in records[1:]] == ["CONT", "CONT"]
    assert all("P1" not in r for r in records[1:])


def test_a_sector_starts_at_the_centre():
    import math

    _, corners = _circle(angles=(0, 90), segments=8)
    assert corners[0] == (1.0, 2.0)
    assert len(corners) == 10
    assert _area(corners) == pytest.approx(math.pi * 0.2**2 / 4, rel=1e-5)


def test_every_circle_record_fits_a_cadinp_line():
    from bearskin.model import Point

    records, _ = _circle(segments=60, centre=Point(1.123456, 2.123456, 3.5))
    assert max(len(r) for r in records) < 255
    assert all(" Z1 3.5" in r for r in records)


def test_a_circle_has_at_most_63_corners():
    with pytest.raises(ValueError, match="63"):
        _circle(segments=64)


def test_a_graded_axis_never_exceeds_the_coarse_size():
    """A run that would be stretched past coarse to fit is squeezed instead:
    0.33 m after the zone is four elements of 0.0825 m, not three of 0.11 m."""
    import random

    from bearskin.model import graded_axis

    xs = graded_axis(0.43, size=0.1, fine=(0, 0.1), coarse=0.1)
    assert max(b - a for a, b in zip(xs, xs[1:])) <= 0.1 + 1e-9
    rng = random.Random(1)
    for _ in range(300):
        length = rng.uniform(0.5, 12)
        low = rng.uniform(0, length / 2)
        high = rng.uniform(low + 0.05, length)
        coarse = rng.uniform(0.05, 1.0)
        xs = graded_axis(length, size=0.05, fine=(low, high), coarse=coarse,
                         growth=rng.uniform(1.0, 1.5))
        assert max(b - a for a, b in zip(xs, xs[1:])) <= coarse + 1e-6


def test_long_coordinates_put_fewer_corners_on_a_record():
    """Six corners far from the origin ran to 259 characters, and SOFiSTiK
    refused the line (error 12147). A record now takes what fits."""
    import math

    from bearskin.model import Point

    records, corners = _circle(
        centre=Point(-12345.678912, -98765.432198, -3.25), segments=40
    )
    assert max(len(r) for r in records) <= 250
    assert len(corners) == 40
    assert _area(corners) == pytest.approx(math.pi * 0.2**2, rel=1e-4)


def test_layer_three_passes_quantities_through_without_double_wrapping():
    from bearskin.model import Bar, PerimeterBars, Vertex

    model = Model(trace=False)
    c30 = model.concrete("C30", grade="30")
    b500 = model.steel("B500", grade="500B")
    model.section(
        height=800,
        width=Q(0.4, "m"),
        flange_width=Q(1.2, "m"),
        flange_height=Q(0.2, "m"),
        material=c30,
        rebar=b500,
        bottom=RebarLayer(cover=Q(0.05, "m"), area=Q(943, "mm2"), diameter=Q(0.02, "m")),
    )
    model.polygon_section(
        outline=[
            Vertex(0, 0, radius=Q(0.02, "m"), second_radius=Q(0.01, "m")),
            Vertex(400, 0),
            Vertex(400, 800),
            Vertex(0, 800),
        ],
        material=c30,
        rebar=b500,
        bars=[Bar(50, 50, area=Q(2, "-"), diameter=Q(0.02, "m"))],
        perimeter_bars=PerimeterBars(
            cover=Q(0.04, "m"),
            diameter=Q(0.012, "m"),
            spacing=Q(150, "mm"),
        ),
        max_edge=Q(0.1, "m"),
    )
    model.reinforcement(
        layer=1,
        start=Q(1000, "mm"),
        end=Q(5000, "mm"),
        area=Q(628, "mm2"),
        diameter=Q(0.02, "m"),
        rebar=b500,
    )
    lines = model.deck().lines()
    assert (
        "SREC NO 1 H 800 B 0.4[m] HO 0.2[m] BO 1.2[m] MNO 1 MRF 2 "
        "SU 0.05[m] ASU 943[mm2] DASU 0.02[m]"
    ) in lines
    assert "POLY O SMAX 0.1[m]" in lines
    assert " VERT Y 0[mm] Z 0[mm] R 0.02[m] R2 0.01[m]" in lines
    assert " RF Y 50[mm] Z 50[mm] AS 2[-] D 0.02[m]" in lines
    assert " CURF H 0.04[m] D 0.012[m] A 150[mm]" in lines
    assert "LRF LAY 1 X1 1000[mm] X2 5000[mm] AS 628[mm2] D 0.02[m] MRF 2" in lines
    assert model.check() == []
