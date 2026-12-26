"""Pre-flight validation: what Python can say before SOFiSTiK runs."""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import continuous_beam  # noqa: E402
import wommelsdorf_beam  # noqa: E402
import wommelsdorf_tbeam  # noqa: E402
from bearskin.check import check, report  # noqa: E402
from bearskin.model import Model, Point, RebarLayer, Ref, SectionRef  # noqa: E402
from bearskin.modules import aqua, ase, beam, decreator, sofiload, sofimshc  # noqa: E402
from bearskin.values import Kw, Raw, Var  # noqa: E402


def base_model() -> Model:
    """A whole small model, so a test only has to add the fault it is about."""
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    rebar = model.steel("B500", grade="500B")
    section = model.section(
        height=0.8, width=0.4, material=concrete, rebar=rebar,
        bottom=RebarLayer(cover=0.05),
    )
    start = model.point(0.0)
    end = model.point(10.0)
    model.line(start, end, section=section, group=1)
    return model


# -- the models we already have -------------------------------------------


@pytest.mark.parametrize(
    "example", [continuous_beam, wommelsdorf_beam, wommelsdorf_tbeam]
)
def test_the_reference_models_pass(example):
    problems = check(example.build().deck())
    if example is continuous_beam:
        # Its reference file writes no GDIR and loads along PZZ, so the
        # gravity note is correct there and the bytes forbid the fix.
        problems = [p for p in problems if p.kind != "gravity"]
    assert problems == [], report(problems)


def test_a_model_of_the_layer_three_methods_alone_passes():
    assert base_model().check() == []


# -- unresolved references ------------------------------------------------


def test_a_section_naming_an_undeclared_material_is_reported():
    model = base_model()
    model.add("AQUA", aqua.srec(no=9, h=0.5, b=0.3, mno=7))
    problem = model.check()[0]
    assert problem.kind == "undefined"
    assert problem.module == "AQUA"
    assert "material 7" in problem.message


def test_a_line_naming_an_undeclared_point_is_reported():
    model = base_model()
    model.add("SOFIMSHC", sofimshc.sln(9, npa=1, npe=99, sno=1))
    assert "structural point 99" in model.check()[0].message


def test_a_load_naming_an_undeclared_line_is_reported():
    model = base_model()
    model.add("SOFILOAD", sofiload.line(Kw("SLN"), 42, type=Kw("PG"), p1=10.0))
    assert "structural line 42" in model.check()[0].message


def test_a_load_naming_a_declared_line_is_accepted():
    model = base_model()
    model.add("SOFILOAD", sofiload.line(Kw("SLN"), 1, type=Kw("PG"), p1=10.0))
    assert model.check() == []


def test_an_element_group_is_declared_by_the_lines_that_name_it():
    model = base_model()
    model.analysis_group(1)  # the group the line above was given
    model.analysis_group(7)  # a group no line names
    problems = model.check()
    assert len(problems) == 1
    assert "group 7" in problems[0].message


def test_every_number_of_a_list_is_checked():
    model = base_model()
    dead = model.load_case("G", "dead")
    model.combination(2001, "fundamental", [([dead, 88], 1.35)])
    problems = model.check()
    assert len(problems) == 1
    assert "load case 88" in problems[0].message


def test_a_keyword_where_a_number_could_stand_is_left_to_sofistik():
    model = base_model()
    model.load_case("G", "dead")
    model.analyse()  # LC ALL
    model.add("ASE", ase.lc(Var("case")))
    assert model.check() == []


# -- duplicate object numbers ---------------------------------------------


def test_two_points_with_one_number_are_reported():
    model = base_model()
    model.add("SOFIMSHC", sofimshc.spt(1, x=5.0))
    problem = model.check()[0]
    assert problem.kind == "duplicate"
    assert "structural point 1 is declared twice" in problem.message


def test_materials_share_one_numbering_space():
    model = base_model()  # concrete 1, rebar 2
    model.add("AQUA", aqua.stee(no=1, type=Kw("B")))
    assert "material 1 is declared twice" in model.check()[0].message


def test_a_negative_number_modifies_an_existing_object():
    model = base_model()
    model.add("SOFIMSHC", sofimshc.spt(-1, x=5.0))
    assert model.check() == []


def test_lines_may_share_a_group():
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    rebar = model.steel("B500", grade="500B")
    section = model.section(
        height=0.8, width=0.4, material=concrete, rebar=rebar,
        bottom=RebarLayer(cover=0.05),
    )
    points = [model.point(x) for x in (0.0, 10.0, 20.0)]
    model.line(points[0], points[1], section=section, group=1)
    model.line(points[1], points[2], section=section, group=1)
    assert model.check() == []


# -- enum values ----------------------------------------------------------


def test_an_unknown_keyword_is_reported():
    model = base_model()
    model.add("BEAM", beam.ctrl(Kw("AXIA"), Kw("UNIAX")))
    problem = model.check()[0]
    assert problem.kind == "enum"
    assert "VAL UNIAX is not one of" in problem.message
    assert "UNIA" in problem.message


def test_a_comma_list_of_keywords_is_accepted():
    model = base_model()
    model.add("BEAM", beam.ctrl(Kw("DEFL"), Kw("I,II")))
    assert model.check() == []


def test_a_keyword_with_a_qualifier_after_a_colon_is_accepted():
    model = base_model()
    model.add("AQUA", aqua.srec(no=9, h=0.5, b=0.3, rtyp=Kw("'ASYM:F'")))
    assert model.check() == []


def test_verbatim_text_is_not_checked():
    model = base_model()
    model.add("BEAM", beam.ctrl(Kw("AXIA"), Raw("UNIAX")))
    assert model.check() == []


def test_an_undeclared_command_is_not_checked():
    # AQUA registers CONC by name only, so nothing about it can be validated.
    model = base_model()
    model.add("AQUA", aqua.conc(no=9, type=Kw("NOSUCHTYPE")))
    assert [p for p in model.check() if p.kind == "enum"] == []


# -- what a problem says --------------------------------------------------


def test_a_problem_names_the_python_that_produced_the_block():
    model = Model()  # trace on
    model.add("AQUA", aqua.srec(no=1, h=0.5, b=0.3, mno=7))
    problem = model.check()[0]
    assert problem.source is not None
    assert "test_check.py" in problem.source
    assert problem.source in str(problem)


def test_a_problem_names_the_line_of_its_own_record():
    model = Model()  # trace on
    model.add("AQUA", aqua.srec(no=1, h=0.5, b=0.3, mno=1, mrf=1))
    model.add("AQUA", aqua.srec(no=2, h=0.5, b=0.3, mno=7))
    line = inspect.currentframe().f_lineno - 1  # type: ignore[union-attr]
    [problem] = [p for p in model.check() if "7" in p.message]
    assert problem.source is not None and problem.source.endswith(f":{line}")


def test_report_gives_one_line_for_each_problem():
    model = base_model()
    model.add("SOFIMSHC", sofimshc.sln(9, npa=88, npe=99, sno=1))
    text = report(model.check())
    assert len(text.splitlines()) == 2


def test_an_unknown_module_is_skipped():
    model = base_model()
    model.raw("NOSUCHMODULE", "WHAT EVER 1")
    assert model.check() == []


def test_a_design_line_must_be_defined_before_it_is_designed():
    model = base_model()
    model.add("BEAM", beam.dsln(no=3))
    assert "design line 3" in model.check()[0].message


def test_a_design_line_that_exists_is_accepted():
    model = base_model()
    line = model.design_line(
        1, step=0.25, positions=[decreator.dslc(ref=Kw("STRT"), s=0.0)]
    )
    model.design(line)
    assert model.check() == []


# -- structural areas -----------------------------------------------------


def area_model() -> Model:
    """A slab of one area, bounded by four structural lines."""
    model = Model(trace=False)
    concrete = model.concrete("C30", grade="30")
    corners = [model.point(x, y) for x, y in [(0, 0), (5, 0), (5, 6), (0, 6)]]
    edges = [
        model.line(corners[i], corners[(i + 1) % 4], group=None) for i in range(4)
    ]
    model.area(thickness=200, material=concrete, boundary=edges, group=11)
    return model


def test_a_whole_area_passes():
    assert check(area_model().deck()) == []


def test_an_area_boundary_must_name_lines_that_exist():
    model = area_model()
    model.add("SOFIMSHC", sofimshc.sarb(Kw("OUT"), [9]))
    problems = check(model.deck())
    assert [p.kind for p in problems] == ["undefined"]
    assert "NL names structural line 9" in problems[0].message


def test_an_area_material_must_exist():
    model = area_model()
    model.add("SOFIMSHC", sofimshc.sar(7, t=200, mno=9))
    problems = check(model.deck())
    assert [p.kind for p in problems] == ["undefined"]
    assert "MNO names material 9" in problems[0].message


def test_two_areas_may_not_share_a_number():
    model = area_model()
    model.add("SOFIMSHC", sofimshc.sar(1, t=200))
    problems = check(model.deck())
    assert [p.kind for p in problems] == ["duplicate"]
    assert "structural area 1 is declared twice" in problems[0].message


def test_an_area_brings_its_group_into_being_as_a_line_does():
    """Many areas may share a group, and no record declares one on its own."""
    assert [p for p in check(area_model().deck()) if p.kind == "undefined"] == []


def test_an_area_load_must_name_an_area_that_exists():
    model = area_model()
    model.action("G")
    model.load_case("G", "dead load").area_load(Ref(9, "area"), kind="PG", value=7.0)
    problems = check(model.deck())
    assert [p.kind for p in problems] == ["undefined"]
    assert "NO names structural area 9" in problems[0].message


def test_an_area_load_on_a_named_group_is_not_checked_for_a_number():
    """A secondary group has a name, not a number, so there is nothing to resolve."""
    model = area_model()
    model.system("spatial")
    group = model.secondary_group("BXOR", quads_in_group=[11])
    model.action("G")
    model.load_case("G", "dead load").area_load(group=group, kind="PG", value=7.0)
    assert check(model.deck()) == []


# -- load cases a construction stage brings into being ---------------------


def _staged(steps: int | None = None) -> Model:
    model = Model(trace=False)
    model.action("G_1")
    stages = model.construction_stages()
    stages.stage(10, "G_1", steps=steps)
    return model


def test_a_superposition_may_name_the_cases_a_stage_stores():
    """CSM stores stage n in 4000 + n and 5000 + n, in a deck of its own."""
    model = _staged()
    model.superposition(1, actions={"G_1": [4010, 5010]})
    assert check(model.deck()) == []


def test_a_creep_stage_stores_one_case_per_step():
    model = _staged(steps=3)
    model.superposition(1, actions={"G_1": [5010, 5011, 5012]})
    assert check(model.deck()) == []
    model.superposition(2, actions={"G_1": [5013]})
    [problem] = check(model.deck())
    assert "load case 5013" in problem.message



def test_a_stage_names_the_cases_its_change_is_stored_in():
    model = Model(trace=False)
    model.action("G_1")
    stages = model.construction_stages()
    cast = stages.stage(10, "G_1")
    creep = stages.stage(20, "G_1", steps=3)
    assert cast.difference_cases == [5010]
    assert creep.difference_cases == [5020, 5021, 5022]
    model.superposition(
        1, actions={"G_1": cast.difference_cases + creep.difference_cases}
    )
    assert check(model.deck()) == []

# -- gravity --------------------------------------------------------------


def _loaded(kind: str, gravity: str | None = None) -> Model:
    model = base_model()
    model.system("spatial", gravity=gravity)
    span = model.line(model.point(0.0), model.point(5.0))
    model.action("G")
    model.load_case("G", "dead load").line_load(span, kind, 10.0)
    return model


def test_a_global_load_with_no_gravity_stated_is_reported():
    [problem] = _loaded("PZZ").check()
    assert problem.kind == "gravity"
    assert (problem.module, problem.record) == ("SOFILOAD", "LINE")
    assert "PZZ" in problem.message
    assert "+Z as down" in problem.message


def test_stating_gravity_either_way_settles_it():
    assert _loaded("PZZ", gravity="+z").check() == []
    assert _loaded("PZZ", gravity="-z").check() == []
    assert _loaded("PZZ", gravity="none").check() == []


def test_a_load_along_gravity_needs_no_statement():
    assert _loaded("PG").check() == []
    assert _loaded("PZ").check() == []  # a local axis


def test_one_note_for_the_deck_not_one_for_each_load():
    model = _loaded("PZZ")
    model.load_case("G", "more").line_load(
        model.line(model.point(5.0), model.point(9.0)), "PXX", 1.0
    )
    assert len(model.check()) == 1


def test_an_element_model_states_gravity_in_sofimsha():
    model = Model(trace=False)
    model.system("spatial", gravity="+z")
    model.node(0)
    assert [b.module for b in model.deck().programs] == ["SOFIMSHA"]
    model.action("G")
    model.load_case("G", "dead").point_load(None, "PZZ", 1.0, at=Point(0))
    assert [p for p in model.check() if p.kind == "gravity"] == []


# -- text lengths -----------------------------------------------------------


def test_a_title_longer_than_sofistik_keeps_is_reported():
    model = base_model()
    model.action("G")
    model.load_case("G", "Earth pressure on the abutment, left side")
    [problem] = model.check()
    assert problem.kind == "length"
    assert (problem.module, problem.record) == ("SOFILOAD", "LC")
    assert problem.message == (
        "TITL is 41 characters and SOFiSTiK keeps 32: "
        "'Earth pressure on the abutment, '"
    )


def test_a_title_that_fits_is_accepted():
    model = base_model()
    model.action("G")
    model.load_case("G", "x" * 32)
    assert model.check() == []


def test_the_length_comes_from_the_err_file():
    # Seven XXXX slots after TITL: eight items of four characters.
    assert sofiload._SPEC["LC"].get("TITL").length == 32
    # A parameter last on its line has no slots and so no stated length.
    assert sofimshc._SPEC["SLVL"].get("TITL").length is None


# -- unit checks ------------------------------------------------------------


def test_an_unknown_cadinp_unit_is_reported():
    from bearskin.values import Q

    model = base_model()
    model.add("SOFIMSHC", sofimshc.spt(99, x=Q(1.0, "meter")))
    [problem] = model.check()
    assert problem.kind == "unit"
    assert (problem.module, problem.record) == ("SOFIMSHC", "SPT")
    assert "unknown CADINP unit 'meter'" in problem.message


def test_an_empty_cadinp_unit_is_reported():
    from bearskin.values import Q

    model = base_model()
    model.add("SOFIMSHC", sofimshc.spt(99, x=Q(1.0, "")))
    [problem] = model.check()
    assert problem.kind == "unit"
    assert "unknown CADINP unit ''" in problem.message


@pytest.mark.parametrize("bad_deg", ["deg", "degree"])
def test_degrees_are_rejected_in_ascii_cadinp_with_a_hint(bad_deg):
    from bearskin.values import Q

    model = base_model()
    model.add("SOFIMSHC", sofimshc.sln(99, npa=1, npe=2, drot=Q(45, bad_deg)))
    [problem] = model.check()
    assert problem.kind == "unit"
    assert (problem.module, problem.record) == ("SOFIMSHC", "SLN")
    assert "rad, mrad or gon" in problem.message


def test_valid_angle_units_and_case_insensitive_tokens_are_accepted():
    from bearskin.values import Q

    model = base_model()
    model.add("SOFIMSHC", sofimshc.sln(99, npa=1, npe=2, drot=Q(45, "gon")))
    model.add("ASE", ase.grp(1, gam=Q(25, "KN/M3")))
    model.add("ASE", ase.grp(1, gam=Q(2500, "kg/m3")))
    model.add("ASE", ase.grp(1, gam=Q(150, "lb/ft3")))
    model.add("AQUA", aqua.bmat(mno=1, c=Q(30, "mpa")))
    model.add("AQUA", aqua.srec(no=9, h=Q(0.5, "m"), b=Q(400, "MM")))
    assert model.check() == []


def test_ordinary_force_per_volume_rejects_kg_m3():
    from bearskin.values import Q

    model = base_model()
    model.add("ASE", ase.volu(dpz=Q(2500, "kg/m3")))
    [problem] = model.check()
    assert problem.kind == "unit"
    assert (problem.module, problem.record) == ("ASE", "VOLU")
    assert "DPZ expects kN/m3, got 'kg/m3'" in problem.message


def test_dimension_mismatch_on_implicit_and_explicit_unit_codes():
    from bearskin.values import Q

    model = base_model()
    # Implicit code 1011 (mm) given force
    model.add("AQUA", aqua.srec(no=9, h=Q(50, "kN"), b=400))
    # Implicit code 1091 (kN/m3) given stress
    model.add("ASE", ase.grp(1, gam=Q(10, "MPa")))
    # Implicit code 1020 (cm2) given length
    model.add("AQUA", aqua.srec(no=10, h=800, b=400, aso=Q(10, "m")))
    # Explicit code 0005 (degree) given length
    model.add("SOFIMSHC", sofimshc.sln(99, npa=1, npe=2, drot=Q(45, "m")))
    # Implicit code 1291 (sec or Hz) given length
    model.add("SOFILOAD", sofiload.func(t=Q(5, "m")))
    problems = model.check()
    assert [p.kind for p in problems] == ["unit"] * 5
    assert "H expects mm, got 'kN'" in problems[0].message
    assert "ASO expects cm2, got 'm'" in problems[1].message
    assert "DROT expects degree, got 'm'" in problems[2].message
    assert "T expects sec or Hz, got 'm'" in problems[3].message
    assert "GAM expects kN/m3, got 'MPa'" in problems[4].message


def test_aqua_bar_counts_ratios_and_context_dependent_1029_are_accepted():
    from bearskin.values import Q

    model = base_model()
    model.add("AQUA", aqua.sect(no=9, mno=1, mrf=2))
    model.add("AQUA", aqua.srec(
        no=10, h=800, b=400, mno=1, mrf=2,
        aso=Q(4, "-"), asu=Q(4, "-"), asl=Q(2, "cm2/m2"),
        ay=Q(0, "o/o"), it=Q(100, "%"),
    ))
    model.add("AQUA", aqua.srec(no=11, h=800, b=400, mno=1, asl=Q(0.5, "-")))
    model.add("AQUA", aqua.edgb(
        no=12, h=800, b=400, mno=1, mrf=2,
        aso=Q(4, "-"), asu=Q(4, "-"), asl=Q(0.5, "-"), ay=Q(50, "%"),
    ))
    model.add("AQUA", aqua.scit(
        no=13, d=600, t=50, mno=1, mrf=2,
        a=Q(8, "-"), asa=Q(4, "-"), asi=Q(4, "-"), asl=Q(0.5, "-"), it=Q(50, "%"),
    ))
    model.add("AQUA", aqua.scir(no=14, ra=300, ri=200, mno=1, asa=Q(4, "-"), asi=Q(4, "-")))
    model.add("AQUA", aqua.rf(y=0, z=0, as_=Q(1, "-"), asma=Q(2, "-"), d=20))
    model.add("AQUA", aqua.lrf(
        yb=0, zb=0, ye=100, ze=0,
        a=Q(4, "-"), as_=Q(2.0, "cm2/m"), asma=Q(1.0, "-"),
    ))
    model.add("AQUA", aqua.lrf(yb=0, zb=0, ye=100, ze=0, as_=Q(2.0, "cm2")))
    model.add("AQUA", aqua.crf(y=0, z=0, r=200, a=Q(8, "-"), as_=Q(4, "-")))
    model.add("AQUA", aqua.curf(h=40, a=Q(150, "mm"), as_=Q(4, "-"), asma=Q(2, "-")))
    model.add("AQUA", aqua.cut(no="W1", yb=0, zb=0, ye=0, ze=100, asup=Q(0.2, "-")))
    model.add("AQUA", aqua.sval(a=Q(50, "%"), cm=Q(80, "%")))
    model.add("AQUA", aqua.sv(
        mno=1, levy=Q(0.9, "-"), levz=Q(0.9, "-"),
        nplt=Q(50, "%"), nplc=Q(50, "%"), vypl=Q(50, "%"), vzpl=Q(50, "%"),
        mtpl=Q(50, "%"), mypl=Q(50, "%"), mzpl=Q(50, "%"),
        mbpl=Q(50, "%"), mt2p=Q(50, "%"), cms=Q(50, "%"),
    ))
    model.section(
        height=0.8, width=0.4, material=Ref(1, "material"), rebar=Ref(2, "material"),
        top=RebarLayer(cover=0.05, area=Q(4, "-")),
        bottom=RebarLayer(cover=0.05, area=Q(4, "-")),
    )
    assert model.check() == []


def test_curf_spacing_rejects_bar_count():
    from bearskin.values import Q

    model = base_model()
    model.add("AQUA", aqua.sect(no=9, mno=1, mrf=2))
    model.add("AQUA", aqua.curf(h=40, a=Q(4, "-")))
    [problem] = model.check()
    assert problem.kind == "unit"
    assert (problem.module, problem.record) == ("AQUA", "CURF")
    assert "A expects mm, got '-'" in problem.message


def test_unit_tokens_are_still_checked_on_undeclared_commands():
    from bearskin.values import Q

    model = base_model()
    # AQUA registers CONC by name only, so its parameter dimension is unknown,
    # yet an unknown CADINP unit token is still reported.
    model.add("AQUA", aqua.conc(no=9, fcn=Q(30, "badunit")))
    [problem] = model.check()
    assert problem.kind == "unit"
    assert "unknown CADINP unit 'badunit'" in problem.message


def test_advisories_flag_metre_sized_section_and_unanalysed_loads():
    from bearskin.check import advisories
    from bearskin.values import Q

    model = Model(trace=False)
    c30 = model.concrete("C30", grade="30")
    model.section(height=0.6, width=0.3, material=c30)
    model.section(height=Q(0.6, "m"), width=Q(0.3, "m"), material=c30)
    model.system("spatial", gravity="-z")
    p1, p2 = model.point(0), model.point(6)
    span = model.line(p1, p2)
    # Raw Layer-2 SAR with plain T=0.25 (metres in SOFiSTiK) is valid and not flagged.
    model.add("SOFIMSHC", sofimshc.sar(99, t=0.25))
    lc = model.load_case(model.action("G"), "dead")
    lc.line_load(span, value=10.0)

    notes = advisories(model.deck())
    kinds = [n.kind for n in notes]
    assert kinds.count("magnitude") == 2  # H=0.6 and B=0.3; Q(0.6, "m") and plain SAR T=0.25 are fine
    assert "workflow" in kinds
    assert "Advisories" in model.summary()

    # Adding an analysis clears the workflow advisory.
    model.analyse()
    assert "workflow" not in [n.kind for n in advisories(model.deck())]


def test_typo_hints_in_layer_2_and_settings():
    with pytest.raises(TypeError, match="did you mean"):
        sofimshc.spt(1, x=0, fixx="PPMX")

    model = Model(trace=False)
    with pytest.raises(ValueError, match="did you mean 'uniaxial'"):
        model.beam.control(forces="uniaxal")  # type: ignore[arg-type]


# -- sections layer 3 does not write --------------------------------------


@pytest.mark.parametrize("record", [
    aqua.prof(9, Kw("HEA"), 200), aqua.scit(9, d=600), aqua.sval(9, a=0.1),
    aqua.edgb(9, h=800, b=400), aqua.cabl(9, d=50),
])
def test_every_kind_of_section_can_be_given_to_a_line(record):
    model = base_model()
    model.add("AQUA", record)
    start, end = model.point(20.0), model.point(30.0)
    model.line(start, end, section=SectionRef(9))
    model.lines([start, end], section=9)
    assert model.check() == []


def test_a_profile_inside_a_section_is_not_that_section_again():
    model = base_model()
    model.add("AQUA", aqua.sect(9), aqua.prof(9, Kw("HEA"), 200), aqua.prof(9, Kw("HEA"), 100))
    assert model.check() == []


def test_a_handle_of_another_kind_is_no_section():
    model = base_model()
    steel = model.steel(grade="S355")
    with pytest.raises(TypeError, match="takes a section"):
        model.line(model.point(20.0), model.point(30.0), section=steel)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="takes a section"):
        model.beam_element(  # type: ignore[arg-type]
            model.node(Point(0)), model.node(Point(1)), section=steel)
    with pytest.raises(TypeError, match="takes a section"):
        model.line(model.point(20.0), model.point(30.0),
                   section=model.action("G"))  # type: ignore[arg-type]


@pytest.mark.parametrize("between", [
    [], [aqua.stee(7, Kw("S"), 355)],
])
def test_a_shape_of_a_section_is_no_section(between):
    """SOFiSTiK: "section number 9 is not defined", unless the SECT has ended."""
    model = base_model()
    model.add("AQUA", aqua.sect(8), aqua.prof(7, Kw("HEA"), 100), *between,
              aqua.prof(no=9))
    model.line(model.point(20.0), model.point(30.0), section=9)
    assert [p.kind for p in model.check()] == ([] if between else ["undefined"])


def test_one_record_may_be_a_section_and_a_shape():
    model = base_model()
    profile = aqua.prof(no=9)
    model.add("AQUA", profile, aqua.sect(8), profile)
    model.line(model.point(20.0), model.point(30.0), section=9)
    assert model.check() == []


@pytest.mark.parametrize("material", [
    aqua.timb(7, Kw("GL"), 24), aqua.timb(no=7), aqua.maso(7), aqua.conc(7, Kw("C"), 30),
])
def test_a_material_is_known_by_its_first_value_too(material):
    model = base_model()
    model.add("AQUA", material, aqua.srec(9, h=1, b=1, mno=7))
    assert model.check() == []


@pytest.mark.parametrize(("text", "known"), [
    ("STEE NO 7 TYPE S CLAS 355", True),
    ("ECHO FULL NO; stee 7 S 355", True),
    ("#include materials.dat", True),
    ("ECHO FULL NO", False),
    ("#define SIZE 200", False),
])
def test_a_number_that_raw_text_may_declare_is_left_to_sofistik(text, known):
    model = base_model()
    model.raw("AQUA", text)
    model.add("AQUA", aqua.prof(9, Kw("HEA"), 200, mno=7))
    assert [p.kind for p in model.check()] == ([] if known else ["undefined"])


@pytest.mark.parametrize("arguments", [
    {"type": Kw("REST"), "gdiv": 1000}, {"gdiv": 1000, "type": Kw("REST")},
])
def test_a_restart_may_have_its_supports_already(arguments):
    from bearskin.check import advisories
    from bearskin.emit import Deck
    from bearskin.modules import ase, sofimsha

    deck = Deck()
    deck.block("SOFIMSHA").add(sofimsha.syst(**arguments))
    deck.block("ASE").add(ase.lc(1))
    assert advisories(deck) == []
