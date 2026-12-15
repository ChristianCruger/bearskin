"""Analysis settings beyond a single linear run: ASE.

Two things a bridge model needs and a continuous beam does
not -- a cracked-stiffness run for the restraint load cases, and a linear
buckling analysis of the piers.
"""

from __future__ import annotations

import pytest

from bearskin.model import Model
from bearskin.values import Kw, Var

from conftest import block_body as body


def test_a_group_can_be_softened_for_one_analysis():
    model = Model(trace=False)
    model.group_stiffness_reduction(3, modulus_x=0.40, modulus_y=1.0)
    assert body(model, "ASE") == ["GRP2 3 QEMX 0.4 QEMY 1.0"]


def test_bending_and_membrane_are_qu_m_and_quea():
    """QEMX and QEMY scale the modulus in one direction, membrane and bending
    together (ase_1.pdf 3.12). The names bending and membrane belong to the
    two factors that act on one of them alone."""
    model = Model(trace=False)
    model.group_stiffness_reduction(3, membrane=1.5, bending=2.25)
    assert body(model, "ASE") == ["GRP2 3 QUEA 1.5 QU_M 2.25"]


def test_an_unset_stiffness_factor_is_not_written():
    """None means not set, as everywhere else; 1.0 would be a real value."""
    model = Model(trace=False)
    model.group_stiffness_reduction(3, modulus_x=0.40)
    assert body(model, "ASE") == ["GRP2 3 QEMX 0.4"]


def test_a_group_handle_may_be_passed_instead_of_a_number():
    model = Model(trace=False)
    group = model.group(91, title="Deck")
    model.group_stiffness_reduction(group, modulus_x=0.4)
    assert body(model, "ASE") == ["GRP2 91 QEMX 0.4"]


def test_several_reductions_form_one_section():
    model = Model(trace=False)
    model.group_stiffness_reduction(3, modulus_x=0.4)
    model.group_stiffness_reduction(4, modulus_x=0.6)
    assert body(model, "ASE") == ["GRP2 3 QEMX 0.4", "GRP2 4 QEMX 0.6"]


def test_a_thicker_slab_keeps_the_bedding_of_its_soil():
    """FACB defaults to FACS, so a stiffer slab would stiffen the soil too."""
    model = Model(trace=False)
    model.analysis_group(101, stiffness_factor=2.0, bedding_factor=1.0)
    assert body(model, "ASE") == ["GRP 101 FACS 2.0 FACB 1.0"]


# -- buckling --------------------------------------------------------------


def test_buckling_writes_the_primary_case_then_the_eigenvalue_request():
    model = Model(trace=False)
    model.buckling_analysis(primary_case=1001, modes=10, first_case=1000)
    assert body(model, "ASE") == [
        "SYST PLC 1001 FACV 0.0",
        "EIGE NEIG 10 ETYP BUCK LC 1000 LMIN AUTO",
    ]


def test_buckling_without_a_first_case_lets_ase_choose():
    model = Model(trace=False)
    model.buckling_analysis(primary_case=1001, modes=10)
    assert body(model, "ASE")[1] == "EIGE NEIG 10 ETYP BUCK LMIN AUTO"


def test_the_primary_case_may_be_a_runtime_variable():
    """The bridge deck writes `SYST PLC #PLC`, so a Var has to pass through."""
    model = Model(trace=False)
    model.buckling_analysis(primary_case=Var("PLC"))
    assert body(model, "ASE")[0] == "SYST PLC #PLC FACV 0.0"


def test_the_primary_case_may_be_a_load_case_handle():
    model = Model(trace=False)
    case = model.load_case("G", "Self weight")
    model.buckling_analysis(primary_case=case, modes=4)
    assert body(model, "ASE")[0] == "SYST PLC 1 FACV 0.0"


def test_buckling_the_deformed_system_is_a_factor_not_a_flag():
    model = Model(trace=False)
    model.buckling_analysis(primary_case=1001, axial_factor=1.0)
    assert body(model, "ASE")[0] == "SYST PLC 1001 FACV 1.0"


# -- a second block of one module ------------------------------------------


def _ase_blocks(model) -> list[list[str]]:
    """The records of every `+PROG ASE` block, one list each."""
    out: list[list[str]] = []
    inside = False
    for line in model.deck().lines():
        if line.startswith("+PROG ASE "):
            out.append([])
            inside = True
            continue
        if not inside:
            continue
        if line == "END":
            inside = False
            continue
        if line and not line.startswith(("HEAD", "$")):
            out[-1].append(line)
    return out


def test_an_analysis_opens_a_block_of_its_own():
    """A buckling run reads a load case another run stored, so it is a
    second block: in one block ASE reports the primary case as not stored."""
    model = Model(trace=False)
    model.analyse([1])
    with model.analysis("Buckling Eigenvalues"):
        model.buckling_analysis(primary_case=1, modes=4, first_case=1000)
    assert _ase_blocks(model) == [
        ["LC 1"],
        ["SYST PLC 1 FACV 0.0", "EIGE NEIG 4 ETYP BUCK LC 1000 LMIN AUTO"],
    ]


def test_the_second_block_is_titled_and_numbered_after_the_first():
    model = Model(trace=False)
    model.analyse()
    with model.analysis("Buckling Eigenvalues"):
        model.buckling_analysis(primary_case=1)
    lines = model.deck().lines()
    assert "+PROG ASE urs:1 $ Analysis" in lines
    assert "+PROG ASE urs:2 $ Buckling Eigenvalues" in lines


def test_syst_leads_the_block_and_eige_closes_it():
    """ASE reads SYST before any GRP, so declaration order cannot decide."""
    model = Model(trace=False)
    with model.analysis():
        model.analysis_group(1, stiffness_factor=1.0)
        model.group_stiffness_reduction(1, modulus_x=0.4)
        model.buckling_analysis(primary_case=1, modes=2)
    assert _ase_blocks(model) == [
        [
            "SYST PLC 1 FACV 0.0",
            "GRP 1 FACS 1.0",
            "GRP2 1 QEMX 0.4",
            "EIGE NEIG 2 ETYP BUCK LMIN AUTO",
        ]
    ]


def test_only_the_named_module_is_redirected():
    """A load case declared inside the `with` still lands in SOFILOAD."""
    model = Model(trace=False)
    model.analyse()
    with model.analysis():
        case = model.load_case("G", "Self weight")
        model.buckling_analysis(primary_case=case)
    assert len([line for line in model.deck().lines()
                if line.startswith("+PROG SOFILOAD")]) == 1


def _block(lines: list[str], first: str) -> list[str]:
    """The lines of the block whose +PROG line starts with `first`, after it,
    up to and including its last END."""
    start = next(i for i, line in enumerate(lines) if line.startswith(first))
    stop = next((i for i in range(start + 1, len(lines))
                 if lines[i].startswith(("+PROG", "$ generated"))), len(lines))
    return [line for line in lines[start + 1:stop] if line]


def test_a_chained_analysis_follows_an_end_in_the_block_before_it():
    """One ASE start for many non-linear runs: ASE takes about two seconds
    to start, so a hundred combinations take twice as long as they need."""
    model = Model(trace=False)
    for no in (1001, 1002, 1003):
        with model.analysis(f"Combination {no}", chained=no > 1001):
            model.analysis_system("nonlinear", iterations=300)
            model.analyse_case(no, of=[1])
    lines = model.deck().lines()
    assert [line for line in lines if line.startswith("+PROG")] == [
        "+PROG ASE urs:1 $ Combination 1001"]
    assert _block(lines, "+PROG ASE") == [
        "HEAD Combination 1001",
        "SYST PROB NONL ITER 300", "LC 1001", "  LCC 1",
        "END", "$ Combination 1002",
        "SYST PROB NONL ITER 300", "LC 1002", "  LCC 1",
        "END", "$ Combination 1003",
        "SYST PROB NONL ITER 300", "LC 1003", "  LCC 1",
        "END",
    ]


def test_a_chained_analysis_carries_its_own_trace():
    """A message from the second run must trace to the second run's Python,
    and run._attach_sources takes the nearest trace above the line."""
    model = Model()  # trace on
    with model.analysis("First"):
        model.analyse_case(1001, of=[1])
    with model.analysis("Second", chained=True):
        model.analyse_case(1002, of=[1])
    lines = model.deck().lines()
    traces = [line for line in lines if line.startswith("$ generated by")]
    assert len(traces) == 2 and traces[0] != traces[1]
    end = lines.index("END")
    assert lines[end + 1] == traces[1] and lines[end + 2] == "$ Second"


def test_a_chained_analysis_needs_one_of_its_module_before_it():
    model = Model(trace=False)
    model.load_case(title="Self weight", no=9)
    with model.analysis("Alone", chained=True):
        model.analyse_case(1001, of=[1])
    with pytest.raises(ValueError, match="chained"):
        model.deck()


def test_leaving_the_analysis_puts_later_records_back_in_the_first_block():
    model = Model(trace=False)
    with model.analysis():
        model.buckling_analysis(primary_case=1)
    model.analyse([2])
    assert _ase_blocks(model) == [
        ["LC 2"],
        ["SYST PLC 1 FACV 0.0", "EIGE NEIG 1 ETYP BUCK LMIN AUTO"],
    ]


# -- a load case computed from other load cases -----------------------------


def test_a_computed_case_names_the_cases_it_sums():
    model = Model(trace=False)
    model.analyse_case(1, of=[11, 12], title="Base state")
    assert body(model, "ASE") == ['LC 1 TITL "Base state"', "  LCC 11,12"]


def test_a_computed_case_with_no_parts_writes_no_lcc():
    """Self weight alone is a load case and copies nothing."""
    model = Model(trace=False)
    model.analyse_case(901, dead_load_factor=1, title="cast in one moment")
    assert body(model, "ASE") == ['LC 901 FACD 1 TITL "cast in one moment"']


def test_a_computed_case_renders_as_its_number():
    model = Model(trace=False)
    assert int(model.analyse_case(7, of=[1])) == 7


def test_a_computed_case_is_the_primary_case_of_a_buckling_run():
    model = Model(trace=False)
    base = model.analyse_case(1, of=[11, 12])
    with model.analysis("Buckling"):
        model.buckling_analysis(primary_case=base, modes=5)
    assert "SYST PLC 1 FACV 0.0" in model.deck().lines()


def test_all_groups_is_named_rather_than_spelled():
    model = Model(trace=False)
    model.analysis_group("all", hing=Kw("FIX"))
    assert body(model, "ASE") == ["GRP - HING FIX"]


# -- a non-linear analysis --------------------------------------------------


def test_a_nonlinear_analysis_names_its_problem_and_iterations():
    model = Model(trace=False)
    model.analysis_system("nonlinear", iterations=300)
    assert body(model, "ASE") == ["SYST PROB NONL ITER 300"]


def test_the_iteration_method_and_its_update_are_one_ctrl_iter():
    """Line search is 1 and the tangent update adds 2: CTRL ITER 3 V2 1."""
    model = Model(trace=False)
    model.ase.control(iteration="line_search", tangent_update=True,
                      stiffness_update_every=1)
    assert body(model, "ASE") == ["CTRL ITER 3 V2 1"]


def test_each_silenced_warning_is_a_record_of_its_own():
    model = Model(trace=False)
    model.ase.control(silence_warnings=[193, 302])
    assert body(model, "ASE") == ["CTRL WARN 193", "CTRL WARN 302"]


def test_an_update_interval_without_a_method_is_refused():
    model = Model(trace=False)
    with pytest.raises(TypeError, match="iteration method"):
        model.ase.control(stiffness_update_every=1)


def test_syst_and_ctrl_lead_the_block_whatever_the_declaration_order():
    """ASE reads SYST before any GRP. A loop body that sets the groups first
    must still write them after the system."""
    model = Model(trace=False)
    with model.analysis("Combination 1001"):
        model.analysis_group("all", stiffness_factor=1.0)
        model.group_stiffness_reduction(101, bending=4.0)
        model.analysis_system("nonlinear", iterations=300)
        model.ase.control(iteration="line_search", tangent_update=True,
                          stiffness_update_every=1, silence_warnings=[193])
        model.analyse([1001])
    assert _ase_blocks(model) == [
        [
            "SYST PROB NONL ITER 300",
            "CTRL ITER 3 V2 1",
            "CTRL WARN 193",
            "GRP - FACS 1.0",
            "GRP2 101 QU_M 4.0",
            "LC 1001",
        ]
    ]


def test_one_nonlinear_block_per_combination():
    """A non-linear ASE run takes one load case, so a loop of combinations is
    a loop of analyses, each a block of its own."""
    model = Model(trace=False)
    for case in (1001, 1002):
        with model.analysis(f"Combination {case}"):
            model.analysis_system("nonlinear")
            model.analyse([case])
    assert _ase_blocks(model) == [
        ["SYST PROB NONL", "LC 1001"],
        ["SYST PROB NONL", "LC 1002"],
    ]


def test_each_part_of_a_combination_may_carry_its_own_factor():
    model = Model(trace=False)
    model.analyse_case(1001, of={1: 13.272, 2: -2.344, 9: 1.0})
    assert body(model, "ASE") == [
        "LC 1001",
        "  LCC 1 FACT 13.272",
        "  LCC 2 FACT -2.344",
        "  LCC 9 FACT 1.0",
    ]


def test_factors_in_the_mapping_and_one_factor_are_refused_together():
    model = Model(trace=False)
    with pytest.raises(TypeError, match="not both"):
        model.analyse_case(1001, of={1: 2.0}, factor=1.5)


def test_bending_beside_a_directional_modulus_is_refused():
    """ASE refuses GRP2 QU_M beside QEMX or QEMY, error 666."""
    model = Model(trace=False)
    with pytest.raises(TypeError, match="error 666"):
        model.group_stiffness_reduction(2, bending=0.5, modulus_x=2.0)


def test_a_thickness_ratio_is_positive():
    from bearskin.model import thickness_factors

    with pytest.raises(ValueError, match="positive"):
        thickness_factors(0)


# -- a cracked analysis of solids -------------------------------------------


def test_a_post_iteration_is_one_flag_on_syst():
    model = Model(trace=False)
    model.analysis_system("nonlinear", nonlinear_material=True, tolerance=-2.0,
                          post_iteration=True)
    assert body(model, "ASE") == ["SYST PROB NONL TOL -2.0 NMAT YES POST 1"]


def test_the_solver_is_named_not_numbered():
    model = Model(trace=False)
    model.ase.control(solver="parallel_sparse")
    assert body(model, "ASE") == ["CTRL SOLV 4"]


def test_an_unknown_solver_raises():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="unknown solver"):
        model.ase.control(solver="fast")  # type: ignore[arg-type]


def test_the_tension_stiffening_strength_leaves_the_softening_length_unset():
    """CTRL CONC's first value is the softening length, which a LADE law
    refuses beside its own P6 (ase_1.pdf 3.3.11). So V3 is written alone."""
    model = Model(trace=False)
    model.ase.control(tension_stiffening_strength=2.7)
    assert body(model, "ASE") == ["CTRL CONC V3 2.7"]


def test_the_residuals_may_be_left_out_of_the_report():
    model = Model(trace=False)
    model.ase.report(residuals="no")
    assert body(model, "ASE") == ["ECHO RESI NO"]


# -- a limit load iteration -------------------------------------------------


def test_a_limit_load_iteration_leads_its_block():
    model = Model(trace=False)
    model.analyse_case(101, of=[1])
    model.analysis_system("third_order")
    model.limit_load_iteration(49, accuracy=0.0001, progression=0.5)
    assert body(model, "ASE") == [
        "SYST PROB TH3",
        "ULTI 49 FAKE -0.0001 PRO 0.5",
        "LC 101",
        "  LCC 1",
    ]


def test_an_end_factor_is_written_as_given():
    model = Model(trace=False)
    model.limit_load_iteration(start_factor=0.5, first_step=0.1, end_factor=3)
    assert body(model, "ASE") == ["ULTI FAK1 0.5 FAKE 3 DFAK 0.1"]


def test_fake_is_an_end_factor_or_an_accuracy_not_both():
    model = Model(trace=False)
    with pytest.raises(TypeError, match="not both"):
        model.limit_load_iteration(end_factor=3, accuracy=0.01)


def test_an_accuracy_is_positive():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="positive"):
        model.limit_load_iteration(accuracy=-0.01)


# -- a cracked analysis of quads, and load steps ----------------------------


def test_the_stress_strain_curves_are_named():
    model = Model(trace=False)
    model.material_curves("ultimate_design")
    model.material_curves("serviceability", reinforcement="serviceability_design",
                          beams="K1")
    assert body(model, "ASE") == ["NSTR KSV ULD", "NSTR KMOD K1 KSV SL KSB SLD"]


def test_an_unknown_curve_raises():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="stress-strain curve"):
        model.material_curves("mean")  # type: ignore[arg-type]


def test_nstr_leads_the_block_with_syst():
    model = Model(trace=False)
    model.analyse_case(101, of=[901])
    model.material_curves("ultimate_design")
    model.analysis_system("nonlinear", nonlinear_material=True)
    assert body(model, "ASE") == [
        "NSTR KSV ULD", "SYST PROB NONL NMAT YES", "LC 101", "  LCC 901",
    ]


def test_the_cracked_concrete_options_are_one_ctrl_conc():
    model = Model(trace=False)
    model.ase.control(
        tension_softening_length=0, uniaxial_compression_limit=True,
        tension_stiffening_strength=2.0, plain_concrete_tensile_strength=0.0,
        tension_stiffening="heft_400",
    )
    assert body(model, "ASE") == ["CTRL CONC VAL 0 V2 1 V3 2.0 V4 0.0 V5 400"]


def test_the_layers_of_a_quad_are_ctrl_nlay():
    model = Model(trace=False)
    model.ase.control(layers=12, layer_refinement=-2)
    assert body(model, "ASE") == ["CTRL NLAY 12 V2 -2"]


def test_a_layer_refinement_needs_the_layers():
    model = Model(trace=False)
    with pytest.raises(TypeError, match="give layers"):
        model.ase.control(layer_refinement=1)


def test_a_quad_has_at_least_six_layers():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="at least 6"):
        model.ase.control(layers=4)


def test_a_primary_case_is_a_handle_or_continue():
    model = Model(trace=False)
    base = model.analyse_case(101, of=[901])
    with model.analysis("next"):
        model.analysis_system("nonlinear", primary_case=base)
    with model.analysis("push"):
        model.analysis_system("nonlinear", primary_case="continue")
    lines = model.deck().lines()
    assert "SYST PROB NONL PLC 101" in lines
    assert "SYST PROB NONL PLC CONT" in lines


def test_a_push_over_continues_the_limit_load_by_default():
    model = Model(trace=False)
    model.push_iteration(4, first_step=0.2)
    model.push_iteration(2, continue_from="push")
    model.push_iteration(continue_from=model.analyse_case(509))
    assert body(model, "ASE")[:3] == [
        "PUSH N 4 FDL 0.2 CONT ULTI", "PUSH N 2 CONT PUSH", "PUSH CONT 509",
    ]


def test_a_continued_case_has_no_number_and_no_handle():
    model = Model(trace=False)
    assert model.analyse_case("continue", of=[901], dead_load_factor=1) is None
    assert body(model, "ASE") == ["LC CONT FACD 1", "  LCC 901"]


def _steps(**options):
    model = Model(trace=False)
    load = model.load_case(title="wheel", no=1)
    steps = model.load_steps(
        101, of={load: 2.0}, factors=[0.5, 1.0, 1.5],
        each=lambda: model.material_curves("serviceability"), **options,
    )
    return model, steps


def test_each_load_step_starts_from_the_one_before():
    model, steps = _steps()
    assert [int(step) for step in steps] == [101, 102, 103]
    lines = [line for line in model.deck().lines() if line.startswith(("SYST", "LC", "  LCC", "NSTR"))]
    assert lines[1:] == [
        "SYST PROB NONL NMAT YES", "NSTR KSV SL",
        'LC 101 TITL "Load step 0.5"', "  LCC 1 FACT 1.0",
        "SYST PROB NONL NMAT YES PLC 101", "NSTR KSV SL",
        'LC 102 TITL "Load step 1"', "  LCC 1 FACT 1.0", "  LCC 1 FACT 1.0 PLC YES",
        "SYST PROB NONL NMAT YES PLC 102", "NSTR KSV SL",
        'LC 103 TITL "Load step 1.5"', "  LCC 1 FACT 1.0", "  LCC 1 FACT 2.0 PLC YES",
    ]


def test_a_load_step_at_the_same_factor_only_repeats_the_one_before():
    """No increase, so no LCC that would add a temperature load again."""
    model = Model(trace=False)
    load = model.load_case(title="gradient", no=5)
    model.load_steps(101, of=[load], factors=[1.0, 1.0])
    lcc = [line for line in model.deck().lines() if line.startswith("  LCC")]
    assert lcc == ["  LCC 5 FACT 1.0", "  LCC 5 FACT 1.0 PLC YES"]


def test_load_steps_after_the_first_are_chained():
    model, _ = _steps()
    assert sum(line.startswith("+PROG ASE") for line in model.deck().lines()) == 1
    model, _ = _steps(chained=False)
    assert sum(line.startswith("+PROG ASE") for line in model.deck().lines()) == 3


def test_the_first_load_step_may_start_from_a_given_case():
    model, _ = _steps(primary_case=99)
    assert "SYST PROB NONL NMAT YES PLC 99" in model.deck().lines()


def test_load_steps_need_a_factor_and_a_load():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="factor"):
        model.load_steps(101, of=[1], factors=[])
    with pytest.raises(ValueError, match="load case"):
        model.load_steps(101, of=[], factors=[1.0])


# -- an analysis that reads a design ----------------------------------------


def _modules(model):
    return [line.split()[1] for line in model.deck().lines() if line.startswith("+PROG")]


def test_an_analysis_with_designed_reinforcement_follows_the_design():
    model = Model(trace=False)
    model.analyse_case(901)
    with model.analysis("cracked"):
        model.designed_reinforcement(1, factor=1.1, stored_as=98,
                                     steel_stress_limit=400)
    model.bemess.control(task="ultimate")
    with model.analysis("SLS", module="BEMESS"):
        model.bemess.control(task="serviceability")
    with model.analysis("linear again"):
        model.analyse_case(902)
    assert _modules(model) == ["ASE", "ASE", "BEMESS", "BEMESS", "ASE"]
    assert "REIQ LCR 1 FACT 1.1 LCRS 98 CHKR 400" in model.deck().lines()


def test_two_analyses_that_read_the_design_keep_their_order():
    model = Model(trace=False)
    for title in ("first", "second"):
        with model.analysis(title):
            model.designed_reinforcement(1)
    model.bemess.control(task="ultimate")
    heads = [line for line in model.deck().lines() if line.startswith("HEAD")]
    assert heads[-2:] == ["HEAD first", "HEAD second"]


def test_designed_reinforcement_needs_an_analysis_of_its_own():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="separate analysis"):
        model.designed_reinforcement(1)


def test_designed_reinforcement_needs_a_design():
    model = Model(trace=False)
    with model.analysis("cracked"):
        model.designed_reinforcement(1)
    with pytest.raises(ValueError, match="no BEMESS block"):
        model.deck()


def test_a_held_case_is_copied_with_ulti_off():
    model = Model(trace=False)
    model.analyse_case(101, of=[901], held={5: 1.0})
    model.analyse_case(102, of={901: 0.1}, held=[5, 6])
    assert body(model, "ASE") == [
        "LC 101", "  LCC 901", "  LCC 5 FACT 1.0 ULTI OFF",
        "LC 102", "  LCC 901 FACT 0.1", "  LCC 5,6 ULTI OFF",
    ]


def test_an_analysis_that_starts_from_a_moved_one_moves_with_it():
    """A cracked analysis that reads the design moves after BEMESS; one that
    starts from its result (SYST PLC), or continues it, must move too, or
    ASE reports error 2074, primary load case not stored."""
    model = Model(trace=False)
    model.analyse_case(901)
    with model.analysis("cracked"):
        model.designed_reinforcement(1)
        cracked = model.analyse_case(101, of=[901])
    with model.analysis("from the cracked case"):
        model.analysis_system("nonlinear", primary_case=cracked)
        model.analyse_case(102, of=[901])
    with model.analysis("continued"):
        model.analysis_system("nonlinear", primary_case="continue")
        model.analyse_case("continue", of=[901])
    with model.analysis("independent"):
        model.analyse_case(201, of=[901])
    model.bemess.control(task="ultimate")
    heads = [line for line in model.deck().lines() if line.startswith(("HEAD", "+PROG"))]
    order = [line.split(None, 1)[1] for line in heads if line.startswith("HEAD")]
    assert order == [
        "Analysis", "independent", "Shell Design",
        "cracked", "from the cracked case", "continued",
    ]


def test_load_steps_that_start_from_a_design_reading_case_follow_it():
    """Chained steps move as a whole: the first starts from the moved case,
    and each later one from the step before."""
    model = Model(trace=False)
    model.analyse_case(901)
    model.load_steps(301, of=[901], factors=[0.5, 1.0])
    model.bemess.control(task="ultimate")
    with model.analysis("design read"):
        model.designed_reinforcement(1)
        cracked = model.analyse_case(401, of=[901])
    model.load_steps(501, of=[901], factors=[1.0, 2.0], primary_case=cracked)
    lines = list(model.deck().lines())
    modules = [line.split()[1] for line in lines if line.startswith("+PROG")]
    assert modules == ["ASE", "ASE", "BEMESS", "ASE", "ASE"]
    cases = [line.split()[1] for line in lines if line.startswith("LC ")]
    assert cases == ["901", "301", "302", "401", "501", "502"]
