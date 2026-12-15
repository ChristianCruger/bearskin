"""The curated control and report options of `bearskin.settings`."""

import pytest

from bearskin.model import Model
from bearskin.settings import (
    combination_rule,
    coupling,
    crack_width,
    design_combination,
    element_position,
    element_stiffness,
    element_type,
    extreme_value,
    superposition_rule,
    gravity_direction,
    group_hinges,
    group_selection,
    limit_state,
    load_kind,
    loading_duration,
    punching_type,
    release,
    support,
    reinforcement_layout,
    support_face,
    system_type,
)
from bearskin.values import Kw, Raw, Var


def records(model):
    return [line for line in model.deck().render().splitlines()
            if line.startswith(("CTRL", "ECHO"))]


def test_beam_controls_are_named():
    model = Model(trace=False)
    model.beam.control(moment_smoothing=True, forces="uniaxial")
    assert records(model) == ["CTRL SMOO YES", "CTRL AXIA UNIA"]


def test_a_false_control_is_written_not_dropped():
    model = Model(trace=False)
    model.beam.control(minimum_reinforcement=False)
    assert records(model) == ["CTRL AMIN NO"]


def test_an_unset_control_writes_nothing():
    model = Model(trace=False)
    model.beam.control()
    assert records(model) == []


def test_mesh_controls_encode_words_and_numbers():
    model = Model(trace=False)
    model.sofimshc.control(meshing="beams", element_size=0.5,
                           design_sections=False)
    assert records(model) == ["CTRL MESH 1", "CTRL HMIN 0.5", "CTRL BSEC 0"]


def test_element_shape_is_added_to_the_meshing_value():
    model = Model(trace=False)
    model.sofimshc.control(meshing="beams_and_shells",
                           element_shape="quadrilateral")
    model.sofimshc.control(meshing="beams", element_shape="triangular")
    assert records(model) == ["CTRL MESH 66", "CTRL MESH 33"]


def test_maxima_and_sofiload_reports_are_named():
    model = Model(trace=False)
    model.maxima.report(all="no", tables="yes", load_cases="yes")
    model.sofiload.report(loads="no")
    assert records(model) == [
        "ECHO LOAD NO", "ECHO FULL NO", "ECHO TABS YES", "ECHO LC YES",
    ]


def test_maxima_writes_echo_full_ahead_of_a_named_section():
    model = Model(trace=False)
    model.maxima.report(tables="yes", all="no")
    assert records(model) == ["ECHO FULL NO", "ECHO TABS YES"]


def test_an_element_position_is_a_word():
    assert element_position("centre") == Kw("CENT")
    assert element_position("above") == Kw("ABOV")
    assert element_position("below") == Kw("BELO")
    assert element_position(Kw("ABOV")) == Kw("ABOV")
    with pytest.raises(ValueError, match="element position"):
        element_position("abov")


def test_an_element_stiffness_adds_up_its_actions():
    assert element_stiffness("full") == 7
    assert element_stiffness("none") == 0
    assert element_stiffness(["plate"]) == 1
    assert element_stiffness(["membrane", "plate"]) == 3
    assert element_stiffness(["plate", "membrane", "in_plane_bending"]) == 7
    assert element_stiffness(None) is None


def test_an_element_stiffness_refuses_what_it_cannot_name():
    with pytest.raises(ValueError, match="element action"):
        element_stiffness(["bending"])
    with pytest.raises(ValueError, match="say stiffness='none'"):
        element_stiffness([])
    with pytest.raises(ValueError, match="unknown element stiffness"):
        element_stiffness("plate")


def test_a_punching_type_is_a_word():
    assert punching_type("off") == Kw("NO")
    assert punching_type("column") == Kw("COL")
    assert punching_type("check_only") == Kw("CHEK")
    with pytest.raises(ValueError, match="punching type"):
        punching_type("NO")


def test_element_shape_needs_meshing():
    with pytest.raises(TypeError, match="give meshing too"):
        Model(trace=False).sofimshc.control(element_shape="quadrilateral")


def test_reports_take_a_print_level():
    model = Model(trace=False)
    model.beam.report(all="yes", deflection="full")
    model.aqua.report(materials="extra")
    model.decreator.report(design_lines="full")
    assert records(model) == [
        "ECHO MAT EXTR",
        "ECHO DSLN FULL",
        "ECHO FULL YES",
        "ECHO DEFL FULL",
    ]


def test_the_bemess_design_task_is_a_bare_keyword_not_a_value():
    """``CTRL TYPE`` is positional, so the record carries no value."""
    model = Model(trace=False)
    model.bemess.control(task="ultimate")
    assert records(model) == ["CTRL ULTI"]


def test_bemess_controls_follow_the_manual_order():
    model = Model(trace=False)
    model.bemess.control(maximum_of=[31, 32], distribution=2, task="serviceability")
    assert records(model) == ["CTRL SLS", "CTRL LCR 2", "CTRL LCRI 31,32"]


def test_an_unknown_bemess_design_task_raises():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="design task"):
        model.bemess.control(task="ULTI")


def test_the_bemess_report_writes_full_before_a_named_section():
    """Otherwise ``ECHO FULL NO`` would wipe the section asked for."""
    model = Model(trace=False)
    model.bemess.report(punching="extra", all="no")
    assert records(model) == ["ECHO FULL NO", "ECHO PUNC EXTR"]


def test_order_is_the_declared_order_not_the_call_order():
    """Two models that set the same options must produce the same deck."""
    written = Model(trace=False)
    written.beam.control(forces="biaxial", moment_smoothing=True)
    reversed_ = Model(trace=False)
    reversed_.beam.control(moment_smoothing=True, forces="biaxial")
    assert records(written) == records(reversed_) == [
        "CTRL SMOO YES",
        "CTRL AXIA BIAX",
    ]


def test_a_misspelled_option_is_a_type_error():
    model = Model(trace=False)
    with pytest.raises(TypeError):
        model.beam.control(momentSmoothing=True)


def test_a_misspelled_value_names_the_valid_ones():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="biaxial, uniaxial"):
        model.beam.control(forces="uniax")
    with pytest.raises(ValueError, match="print level"):
        model.beam.report(all="loud")


def test_the_generic_escape_still_works():
    """Anything not curated stays one line away."""
    from bearskin.values import Kw

    model = Model(trace=False)
    model.control("BEAM", Kw("SHRD"), Kw("NO"))
    assert records(model) == ["CTRL SHRD NO"]


# -- the single-keyword encoders ------------------------------------------


def rendered(value):
    return None if value is None else value.render()


def test_system_type_encodes_the_plane_and_spatial_systems():
    assert rendered(system_type("spatial")) == "3D"
    assert rendered(system_type("girder_grid")) == "2DSL"
    assert rendered(system_type("keep")) == "REST"


def test_gravity_direction_encodes_a_sign_and_an_axis():
    assert rendered(gravity_direction("-z")) == "NEGZ"
    assert rendered(gravity_direction("+x")) == "POSX"
    assert rendered(gravity_direction("none")) == "NONE"


def test_group_selection_separates_taking_part_from_being_printed():
    assert rendered(group_selection("on")) == "FULL"
    assert rendered(group_selection("quiet")) == "YES"
    assert rendered(group_selection("off")) == "OFF"
    assert rendered(group_selection("linear")) == "LINE"
    assert rendered(group_selection("linear_quiet")) == "LIN"


def test_limit_state_encodes_the_three_stress_strain_curves():
    assert rendered(limit_state("ultimate")) == "ULTI"
    assert rendered(limit_state("serviceability")) == "SERV"
    assert rendered(limit_state("calculation")) == "CALC"


def test_loading_duration_encodes_to_a_number_and_passes_numbers_through():
    assert loading_duration("long_term") == 0.5
    assert loading_duration("short_term") == 1.0
    assert loading_duration(0.8) == 0.8
    assert loading_duration(None) is None
    with pytest.raises(ValueError, match="loading duration"):
        loading_duration("forever")


def test_an_unset_keyword_stays_none():
    assert system_type(None) is None
    assert gravity_direction(None) is None
    assert group_selection(None) is None
    assert limit_state(None) is None


def test_a_keyword_the_table_does_not_name_still_passes_through():
    """SOFiSTiK's older SYST spellings are reachable without a table entry."""
    assert rendered(system_type(Kw("PSOF"))) == "PSOF"


def test_a_misspelled_keyword_names_the_valid_ones():
    with pytest.raises(ValueError, match="system type"):
        system_type("3D")
    with pytest.raises(ValueError, match="gravity direction"):
        gravity_direction("down")
    with pytest.raises(ValueError, match="group selection"):
        group_selection("yes")


def test_a_superposition_rule_is_named_rather_than_spelled():
    assert rendered(superposition_rule("perm")) == "PERM"
    assert rendered(superposition_rule("perm_individual")) == "PERC"
    assert rendered(superposition_rule("conditional")) == "COND"
    assert rendered(superposition_rule("exclusive")) == "EXCL"
    assert rendered(superposition_rule("exclusive_in_action")) == "EXEX"
    assert rendered(superposition_rule("conditional_signed")) == "UNSI"
    assert rendered(superposition_rule("exclusive_signed")) == "USEX"
    assert rendered(superposition_rule("perm_exclusive")) == "ALEX"
    assert superposition_rule(None) is None
    assert rendered(superposition_rule(Kw("PERM"))) == "PERM"
    with pytest.raises(ValueError, match="superposition rule"):
        superposition_rule("PERM")


def test_a_combination_rule_is_named_after_its_en_1990_equation():
    assert rendered(combination_rule("fundamental")) == "DESI"
    assert rendered(combination_rule("characteristic")) == "RARE"
    assert rendered(combination_rule("quasi_permanent")) == "PERM"
    assert combination_rule(None) is None
    assert rendered(combination_rule(Kw("STAN"))) == "STAN"
    with pytest.raises(ValueError, match="combination rule"):
        combination_rule("desi")


def test_a_design_combination_shares_the_names_of_the_superposition():
    assert rendered(design_combination("fundamental")) == "(D)"
    assert rendered(design_combination("quasi_permanent")) == "(P)"
    assert rendered(design_combination("seismic")) == "(E)"
    assert design_combination(None) is None
    assert rendered(design_combination(Kw("(-)"))) == "(-)"
    with pytest.raises(ValueError, match="design combination"):
        design_combination("(D)")


def test_a_support_face_names_how_the_beam_meets_the_support():
    assert rendered(support_face("clamped")) == "CFAC"
    assert rendered(support_face("indirect")) == "IFAC"
    assert support_face(None) is None
    with pytest.raises(ValueError, match="support face"):
        support_face("CFAC")



def test_a_reinforcement_layout_is_named_rather_than_spelled():
    assert rendered(reinforcement_layout("corners")) == "CORN"
    assert rendered(reinforcement_layout("asymmetric")) == "ASYM"
    assert rendered(
        reinforcement_layout("asymmetric", design_side_bars=True)
    ) == "'ASYM:F'"
    assert reinforcement_layout(None) is None
    assert rendered(reinforcement_layout(Kw("CORN:2"))) == "CORN:2"
    with pytest.raises(ValueError, match="reinforcement layout"):
        reinforcement_layout("ASYM")
    with pytest.raises(ValueError, match="asymmetric"):
        reinforcement_layout("corners", design_side_bars=True)

def test_an_element_type_is_named_rather_than_spelled():
    assert rendered(element_type("design_line")) == "DSLN"
    assert rendered(element_type("quad")) == "QUAD"
    assert rendered(element_type("result_set")) == "RSET"
    assert rendered(element_type("any")) == "AUTO"
    assert element_type(None) is None
    assert rendered(element_type(Kw("QBED"))) == "QBED"
    with pytest.raises(ValueError, match="element type"):
        element_type("DSLN")


def test_an_extreme_value_is_named_rather_than_spelled():
    assert rendered(extreme_value("both")) == "MAMI"
    assert rendered(extreme_value("max")) == "MAX"
    assert rendered(extreme_value("srss_signed")) == "SRSE"
    assert extreme_value(None) is None
    assert rendered(extreme_value(Kw("DESI"))) == "DESI"
    with pytest.raises(ValueError, match="extreme value"):
        extreme_value("MAMI")


# -- supports and releases --------------------------------------------------


def test_a_support_has_two_presets_every_engineer_agrees_on():
    assert rendered(support("fixed")) == "F"
    assert rendered(support("pinned")) == "PP"


def test_a_support_is_the_degrees_of_freedom_it_holds():
    assert rendered(support(["ux", "uz"])) == "PXPZ"
    assert rendered(support(["uy", "uz", "rx"])) == "PYPZMX"
    # Order follows the manual, not the call.
    assert rendered(support(["rz", "uy"])) == "PYMZ"


def test_whole_sets_of_degrees_of_freedom_write_the_short_literals():
    assert rendered(support(["ux", "uy", "uz"])) == "PP"
    assert rendered(support(["ux", "uy", "uz", "rx"])) == "PPMX"
    assert rendered(support(["rx", "ry", "rz", "warping"])) == "MM"
    assert rendered(support(["ux", "uy", "uz", "rx", "ry", "rz", "warping"])) == "F"


def test_a_cadinp_support_literal_is_written_as_given():
    """The byte-exact deck spells XP and PPMX, and must keep doing so."""
    assert rendered(support("XP")) == "XP"
    assert rendered(support("PPMX")) == "PPMX"
    assert rendered(support("pypzmx")) == "pypzmx"
    assert rendered(support("LPZ")) == "LPZ"
    assert rendered(support("PXPY->1")) == "PXPY->1"
    assert rendered(support(Kw("ANYTHING"))) == "ANYTHING"
    assert support(None) is None


@pytest.mark.parametrize("value", ["pined", "PQ", ["ux", "rotation"], []])
def test_a_support_that_means_nothing_raises(value):
    with pytest.raises(ValueError):
        support(value)


def test_a_release_names_the_force_that_vanishes():
    """A free rotation about y is a vanishing moment MY; ux is the normal force."""
    assert rendered(release(["ry"])) == "MY"
    assert rendered(release(["ry", "rz"])) == "MYMZ"
    assert rendered(release(["ux", "rx"])) == "NMT"
    assert rendered(release("MY")) == "MY"
    assert release(111) == 111


@pytest.mark.parametrize("value", ["PX", "hinge", ["ry", "bend"]])
def test_a_release_that_means_nothing_raises(value):
    with pytest.raises(ValueError):
        release(value)


def test_a_point_and_a_line_take_the_named_spellings():
    model = Model(trace=False)
    a = model.point(0, fix="pinned")
    b = model.point(5, fix=["uy", "uz"])
    model.line(a, b, fix=["uz"], release_start=["ry"], release_end=["ry", "rz"])
    lines = model.deck().lines()
    assert "SPT 1 X 0 Y 0 Z 0 FIX PP" in lines
    assert "SPT 2 X 5 Y 0 Z 0 FIX PYPZ" in lines
    assert "SLN 1 NPA 1 NPE 2 FIX PZ FIXA MY FIXE MYMZ" in lines


# -- couplings, load kinds, group hinges, crack widths ----------------------


def test_coupling_presets_and_dof_lists():
    assert rendered(coupling("rigid")) == "KF"
    assert rendered(coupling("pinned")) == "KP"
    assert rendered(coupling(["ux", "uy", "rz"])) == "PXPYMZ"
    assert rendered(coupling(["rz", "uy", "ux"])) == "PXPYMZ"
    assert rendered(coupling(["ux", "uy", "uz"])) == "KP"
    assert rendered(coupling(["ux", "uy", "uz", "rx", "ry", "rz"])) == "KF"
    # In couplings, F is a symmetric rigid coupling and MM excludes MB, so
    # any combination with warping or partial DOFs spells out individual codes.
    assert rendered(
        coupling(["ux", "uy", "uz", "rx", "ry", "rz", "warping"])
    ) == "PXPYPZMXMYMZMB"
    assert rendered(coupling(["rx", "ry", "rz"])) == "MXMYMZ"
    assert rendered(coupling(["rx", "ry", "rz", "warping"])) == "MXMYMZMB"
    assert rendered(coupling(["ux", "rx", "ry", "rz", "warping"])) == "PXMXMYMZMB"
    assert rendered(coupling(["ux", "uy", "uz", "rx"])) == "PXPYPZMX"


def test_coupling_passes_through_raw_cadinp_and_values():
    for raw in (
        "KF", "KP", "PXPYMZ", "KPX0", "KPY0", "KPZ0",
        "KPPX", "KPPY", "KPPZ", "KPR", "KPT", "KMR", "KMT",
        "KL", "KQ", "SYM", "ANTI", "LPYPZ",
    ):
        assert rendered(coupling(raw)) == raw
    assert rendered(coupling(Kw("KPP"))) == "KPP"
    assert rendered(coupling(Raw("PXPY"))) == "PXPY"
    assert rendered(coupling(Var("c"))) == "#c"
    assert coupling(None) is None


@pytest.mark.parametrize("value", ["rigd", "fixed", ["ux", "twist"], []])
def test_coupling_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        coupling(value)


def test_load_kind_maps_readable_names_and_passes_raw_literals():
    assert rendered(load_kind("gravity")) == "PG"
    assert rendered(load_kind("global_x")) == "PXX"
    assert rendered(load_kind("global_y")) == "PYY"
    assert rendered(load_kind("global_z")) == "PZZ"
    assert rendered(load_kind("projected_x")) == "PXP"
    assert rendered(load_kind("projected_y")) == "PYP"
    assert rendered(load_kind("projected_z")) == "PZP"
    assert rendered(load_kind("local_x")) == "PX"
    assert rendered(load_kind("local_y")) == "PY"
    assert rendered(load_kind("local_z")) == "PZ"
    assert rendered(load_kind("global_moment_x")) == "MXX"
    assert rendered(load_kind("global_moment_y")) == "MYY"
    assert rendered(load_kind("global_moment_z")) == "MZZ"
    assert rendered(load_kind("local_moment_x")) == "MX"
    assert rendered(load_kind("local_moment_y")) == "MY"
    assert rendered(load_kind("local_moment_z")) == "MZ"
    assert rendered(load_kind("temperature")) == "DTXY"
    assert rendered(load_kind("temperature", temperature="DT")) == "DT"
    assert rendered(load_kind("temperature_gradient")) == "DTZ"
    # Readable names match case-insensitively.
    assert rendered(load_kind("GRAVITY")) == "PG"
    assert rendered(load_kind("Global_Z")) == "PZZ"
    # Raw 1-4 letter CADINP passthroughs (uppercased).
    for raw, expected in (
        ("PZZ", "PZZ"),
        ("WIND", "WIND"),
        ("pg", "PG"),
        ("pzz", "PZZ"),
        ("pmyi", "PMYI"),
        ("pxyy", "PXYY"),
        ("xxxx", "XXXX"),
        ("temp", "TEMP"),
        ("dt", "DT"),
    ):
        assert rendered(load_kind(raw)) == expected
    assert rendered(load_kind(Kw("SNOW"))) == "SNOW"
    assert load_kind(None) is None


@pytest.mark.parametrize("value", ["", "global_w", "PG1", "gravity_z", "vertical"])
def test_load_kind_rejects_unknown_strings(value):
    with pytest.raises(ValueError, match="unknown load kind"):
        load_kind(value)


def test_load_kind_rejects_non_string():
    with pytest.raises(TypeError, match="load kind"):
        load_kind(123)  # type: ignore[arg-type]


def test_group_hinges_encodes_active_and_fixed():
    assert rendered(group_hinges("active")) == "ACTI"
    assert rendered(group_hinges("fixed")) == "FIX"
    assert rendered(group_hinges(Kw("FIX"))) == "FIX"
    assert group_hinges(None) is None
    with pytest.raises(ValueError, match="group hinges"):
        group_hinges("FIX")


def test_crack_width_encodes_modes_and_numbers():
    assert crack_width(0.3) == 0.3
    assert crack_width(999) == 999
    assert rendered(crack_width("from_zone")) == "PARA"
    assert rendered(crack_width("table")) == "TAB"
    assert rendered(crack_width("PARA")) == "PARA"
    assert rendered(crack_width("TAB")) == "TAB"
    assert rendered(crack_width("WK0")) == "WK0"
    assert rendered(crack_width(Kw("PARA"))) == "PARA"
    assert crack_width(None) is None
    with pytest.raises(ValueError, match="crack width"):
        crack_width("auto")
    with pytest.raises(TypeError, match="crack width"):
        crack_width(True)
    with pytest.raises(TypeError, match="crack width"):
        crack_width([0.3])  # type: ignore[arg-type]

