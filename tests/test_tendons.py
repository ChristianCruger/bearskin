"""Prestressing: TENDON, and the design of the stages it leads to.

Two things are checked by running SOFiSTiK. The forces along a tendon are
compared with the hand calculation in the TENDON manual (``tendon_1.pdf``
chapter 4): a tendon that is an arc of 60 degrees and 20 m radius, with a
friction and a wobble that make its force fall to half, and a wedge slip of
4 mm. And ``examples/post_tensioned_bridge.py`` runs from its mesh to its
design without an error.
"""

from __future__ import annotations

import math

import pytest

from bearskin.check import check
from bearskin.model import (
    DuctCorner,
    DuctPoint,
    ForceFactors,
    JackSteps,
    ManualStressing,
    Model,
    NodeRef,
    Point,
    StressLimits,
)
from bearskin.values import Kw, Q
from conftest import INSTALL, block_body
from reference_run import build_and_run

import post_tensioned_bridge  # noqa: E402

needs_sofistik = pytest.mark.skipif(
    INSTALL is None, reason="no local SOFiSTiK installation"
)


def system_of(model: Model, **changed):
    strand = model.steel(grade="Y1860A")
    values = dict(
        area=2850, reference_force=3848, minimum_radius=6.5, friction=0.21,
        wobble=0.005, slip=3, duct_diameter=97,
    )
    return model.prestressing_system(strand, **{**values, **changed})


def straight(model: Model):
    """A duct, with everything it needs, in the fewest words."""
    system = system_of(model)
    axis = model.tendon_axis([Point(0), Point(10)])
    return model.duct(axis, system, [DuctPoint(0, z=0.1), DuctPoint(10, z=0.1)])


def body(model: Model) -> list[str]:
    return block_body(model, "TENDON")


def records(model: Model, *names: str) -> list[str]:
    return [line.strip() for line in body(model)
            if line.strip().split()[0] in names]


# -- the prestressing system ----------------------------------------------


def test_a_system_carries_its_units():
    model = Model(trace=False)
    system_of(model, strands=19, eccentricity=4, title="BBR 19")
    assert body(model) == [
        "SYSP NOPS 1 MAT 1 ZV 3848[kN] AZ 2850[mm2] LITZ 19 MINR 6.5 "
        'BETA 0.005[1/m] MUE 0.21 ECC 4[mm] SP 3[mm] DO 97[mm] TITL "BBR 19"'
    ]


def test_a_wobble_in_degrees_is_refused():
    """0.3 degrees per metre read as radians is sixty times too much."""
    with pytest.raises(ValueError, match="radians"):
        system_of(Model(trace=False), wobble=0.3)
    system_of(Model(trace=False), wobble=math.radians(0.3))


# -- the reference axis ---------------------------------------------------


def test_an_axis_along_structural_lines_is_one_record_each():
    model = Model(trace=False)
    ends = [model.point(x) for x in (0, 10, 20)]
    model.tendon_axis(model.lines(ends), title="Beam")
    assert records(model, "AXES") == [
        'AXES NOH 1 TYPE SLN VAL1 1 KIND BEAM TITL "Beam"',
        "AXES NOH 1 TYPE SLN VAL1 2 KIND BEAM",
    ]


def test_an_axis_takes_nodes_an_axis_or_points():
    model = Model(trace=False)
    model.tendon_axis([NodeRef(101), NodeRef(121)])
    model.tendon_axis(model.axis("AX"), elements="both")
    model.tendon_axis([Point(0, 1), Point(20, 1)], elements="shells", station=5)
    assert records(model, "AXES") == [
        "AXES NOH 1 TYPE AUTO VAL1 101 VAL2 121 KIND BEAM",
        'AXES NOH 2 TYPE REFX VAL1 "AX" KIND AUTO',
        "AXES NOH 3 TYPE POLY VAL1 0 VAL2 1 VAL3 0 KIND QUAD S 5",
        "AXES NOH 3 TYPE POLY VAL1 20 VAL2 1 VAL3 0 KIND QUAD",
    ]


def test_an_axis_along_lines_cannot_prestress_shells():
    model = Model(trace=False)
    line = model.line(model.point(0), model.point(10))
    with pytest.raises(ValueError, match="for shells"):
        model.tendon_axis(line, elements="shells")


@pytest.mark.parametrize("along", [[], [Point(0)], [NodeRef(1)],
                                   [NodeRef(1), Point(1)]])
def test_an_axis_along_nothing_in_particular_is_refused(along):
    with pytest.raises(TypeError, match="a tendon axis runs along"):
        Model(trace=False).tendon_axis(along)


@pytest.mark.parametrize("cantilevers, numbers", [
    ((False, False), "1,2,-3"),
    ((True, False), "0,1,-2"),
    ((False, True), "1,2,3"),
    ((True, True), "0,1,2,3"),
])
def test_spans_count_from_the_first_support(cantilevers, numbers):
    model = Model(trace=False)
    axis = model.tendon_axis([Point(0), Point(20)])
    stations = [0, 8, 16, 20][:numbers.count(",") + 1]
    axis.spans(stations, start_cantilever=cantilevers[0],
               end_cantilever=cantilevers[1])
    at = ",".join(str(s) for s in stations)
    assert records(model, "TOPP") == [f"TOPP NOH 1 KIND REFX S {at} SP {numbers}"]


def test_spans_may_be_divided_at_nodes():
    model = Model(trace=False)
    axis = model.tendon_axis([NodeRef(1), NodeRef(9)])
    axis.spans([NodeRef(1), NodeRef(9)])
    assert records(model, "TOPP") == ["TOPP NOH 1 KIND NODE S 1,9 SP 1,-2"]


def test_a_structural_point_is_no_station():
    """Its number would be written as metres: a 40 m bridge of 2 m."""
    model = Model(trace=False)
    points = [model.point(x) for x in (0, 20, 40)]
    axis = model.tendon_axis(model.lines(points))
    with pytest.raises(TypeError, match="a support is a station"):
        axis.spans(points)  # type: ignore[arg-type]


def test_an_axis_takes_parameters_layer_3_has_no_name_for():
    model = Model(trace=False)
    model.tendon_axis(model.axis("AX"), val2="SEC")
    assert records(model, "AXES") == [
        'AXES NOH 1 TYPE REFX VAL1 "AX" KIND BEAM VAL2 "SEC"']


# -- the duct -------------------------------------------------------------


def test_a_draped_duct_is_its_points():
    model = Model(trace=False)
    system = system_of(model)
    axis = model.tendon_axis([Point(0), Point(20)]).spans([0, 20])
    model.duct(axis, system, [
        DuctPoint(1, y=0, z=0.4, anchor="dead"),
        DuctPoint(1.5, z=0.9, slope_z=0, radius_z=9, radius_length=1.2),
        DuctPoint(2, z=0.1, section_point="TOP", anchor="jacking"),
    ], stations="spans", title="Web")
    assert records(model, "TGEO", "PTUV") == [
        'TGEO NOG 1 NOH 1 NOPS 1 TITL "Web"',
        "PTUV TYPE SPAN S 1 U 0 V 0.4 KIND FIX",
        "PTUV TYPE SPAN S 1.5 V 0.9 DVS 0 RV 9 RL 1.2",
        'PTUV TYPE SPAN S 2 CSP "TOP" V 0.1 KIND PRES',
    ]


def test_a_polygonal_duct_is_its_corners():
    model = Model(trace=False)
    axis = model.tendon_axis([Point(0), Point(20)])
    model.duct(axis, system_of(model), [
        DuctCorner(0, z=-0.5), DuctCorner(10, z=0.5, radius=5), DuctCorner(20, z=-0.5),
    ])
    assert records(model, "PTSV") == [
        "PTSV TYPE REFX S 0 U 0 V -0.5",
        "PTSV TYPE REFX S 10 U 0 V 0.5 R 5",
        "PTSV TYPE REFX S 20 U 0 V -0.5",
    ]


def test_a_duct_cannot_mix_points_and_corners():
    model = Model(trace=False)
    axis = model.tendon_axis([Point(0), Point(20)])
    with pytest.raises(TypeError, match="a duct is all"):
        model.duct(axis, system_of(model), [DuctPoint(0), DuctCorner(1)])


def test_a_duct_may_run_through_some_groups_only():
    """GRP holds for every later duct, so the next one has to be let loose."""
    model = Model(trace=False)
    axis = model.tendon_axis([Point(0), Point(20)])
    model.duct(axis, system_of(model), model.axis("DU"), groups=[1, 2])
    assert records(model, "GRP", "TGEO") == [
        "GRP NO 1 CMD ON",
        "GRP NO 2 CMD ON",
        'TGEO NOG 1 NOH 1 NOPS 1 XREF "DU"',
        "GRP NO ALL CMD ON",
    ]


def test_the_groups_of_a_duct_are_any_sequence_but_an_empty_one():
    model = Model(trace=False)
    axis = model.tendon_axis([Point(0), Point(20)])
    system = system_of(model)
    with pytest.raises(ValueError, match="groups is empty"):
        model.duct(axis, system, model.axis("DU"), groups=[])
    model.duct(axis, system, model.axis("DV"), groups=range(1, 3))
    assert records(model, "GRP")[:2] == ["GRP NO 1 CMD ON", "GRP NO 2 CMD ON"]


def test_a_duct_in_spans_wants_an_axis_with_spans():
    model = Model(trace=False)
    axis = model.tendon_axis([Point(0), Point(20)])
    model.duct(axis, system_of(model), [DuctPoint(1), DuctPoint(2)], stations="spans")
    with pytest.raises(ValueError, match="counts in spans"):
        model.deck()
    axis.spans([0, 20])
    model.deck()


# -- the tendon and its stressing -----------------------------------------


def test_a_tendon_writes_its_stages_and_stressing_every_time():
    """TENDON keeps both for the tendons after it, so none may rely on it."""
    model = Model(trace=False)
    duct = straight(model)
    model.tendon(duct, StressLimits("start"), count=4, load_case=7, installed=11)
    model.tendon(duct, StressLimits("end"), installed=21, grouted=30, removed=40,
                 start=2, end=8)
    assert records(model, "CS", "PSIG", "TEND") == [
        "CS ICS1 11 ICS2 12",
        "PSIG KIND LE ANWS TS",
        "TEND NOT 1 NOG 1 NTEN 4 LC 7",
        "CS ICS1 21 ICS2 30 ICS3 40",
        "PSIG KIND RI ANWS TS",
        "TEND NOT 2 NOG 1 NTEN 1 TYPE REFX FROM 2 TO 8",
    ]


@pytest.mark.parametrize("grouted, keyword", [
    ("pretensioned", "INST"), ("unbonded", "NONE")
])
def test_a_tendon_need_not_be_grouted(grouted, keyword):
    model = Model(trace=False)
    model.tendon(straight(model), StressLimits("start"), grouted=grouted)
    assert records(model, "CS") == [f"CS ICS1 1 ICS2 {keyword}"]


def test_a_misspelt_way_to_grout_is_refused():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="did you mean 'unbonded'"):
        model.tendon(straight(model), StressLimits("start"), grouted="unbounded")


def test_a_tendon_takes_the_stage_it_is_stressed_in():
    model = Model(trace=False)
    stressed = model.construction_stages().stage(11, "P")
    model.tendon(straight(model), StressLimits("start"), installed=stressed)
    assert records(model, "CS") == ["CS ICS1 11 ICS2 12"]


@pytest.mark.parametrize("stressing, expected", [
    (StressLimits("end_then_start", ("stress", "release", "restress", "slip"),
                  jacking=(0.8, 0.9), transfer=1220, overstress_reserve=1.5),
     ["PSIG KIND RILE ANWS TRWS KAPA 1.5 K1 0.8 K2 0.9 K3 1220"]),
    (StressLimits("start_then_end", second_sequence=("stress",),
                  optimise_reserve=True),
     ["PSIG KIND LERI ANWS TS KAPL OPT", "PSIG KIND LERI ANWS T"]),
    (ForceFactors("start", transfer=1.0, jacking=1.1),
     ["PFAC KIND LE ANWS TS FAC 1.0 FACA 1.1"]),
    (ManualStressing(start=JackSteps(1000, slip=4)),
     ["PDEF KIND LE STL 1000 SLL -4"]),
    (ManualStressing(end=JackSteps(Q(8, "cm"), slip=Q(4, "mm"))),
     ["PDEF KIND RI STR -80 SLR -4"]),
    (ManualStressing(start=JackSteps(Q(1, "MN"))), ["PDEF KIND LE STL 1000"]),
    (StressLimits("start", transfer=Q(1.2, "GPa")),
     ["PSIG KIND LE ANWS TS K3 1200.0"]),
    (ManualStressing(JackSteps(2000), JackSteps(1900), end_first=True),
     ["PDEF KIND RILE STR 1900 STL 2000"]),
])
def test_the_ways_to_stress(stressing, expected):
    model = Model(trace=False)
    model.tendon(straight(model), stressing)
    assert records(model, "PSIG", "PFAC", "PDEF") == expected


@pytest.mark.parametrize("stressing, message", [
    (StressLimits("start", transfer=0.75), "as a pair"),
    (StressLimits("start", ("slip", "stress")), "in that order"),
    (StressLimits("start", second_sequence=("stress",)), "both ends"),
    (StressLimits("left"), "jacking side"),  # type: ignore[arg-type]
    (ManualStressing(), "its start, its end"),
    (ManualStressing(start=JackSteps(1.0)), "too low for a force"),
    (ManualStressing(start=JackSteps(Q(8, "s"))), "in one of"),
    (ManualStressing(start=JackSteps(Q(0, "mm"))), "no step"),
    (ManualStressing(start=JackSteps(None, slip=4)), "stresses nothing"),
    (ManualStressing(start=JackSteps(1000), end_first=True), "both ends"),
    (StressLimits("start", transfer=Q(8, "kN")), "in one of"),
])
def test_a_stressing_that_says_nothing_sensible_is_refused(stressing, message):
    model = Model(trace=False)
    duct = straight(model)
    with pytest.raises(ValueError, match=message):
        model.tendon(duct, stressing)


# -- the deck -------------------------------------------------------------


def test_the_block_is_between_the_loads_and_the_stages():
    """TENDON adds to a load case SOFiLOAD declared, and CSM reads it."""
    order = [line.split()[1] for line in post_tensioned_bridge.build().deck().lines()
             if line.startswith("+PROG")]
    assert order == ["AQUA", "SOFIMSHC", "SOFILOAD", "TENDON", "CSM", "ASE",
                     "CSM", "CSM", "CSM"]


def test_the_example_passes_its_own_checks():
    assert check(post_tensioned_bridge.build().deck()) == []


def test_the_check_knows_tendon_numbers():
    model = Model(trace=False)
    model.raw("TENDON", "$")
    model.tendon(straight(model), StressLimits("start"))
    from bearskin.modules import tendon

    model.add("TENDON", tendon.tend(not_=1, nog=9))
    messages = " ".join(problem.message for problem in check(model.deck()))
    assert "tendon 1 is declared twice" in messages
    assert "NOG names duct 9, which is never declared" in messages


# -- the staged design ----------------------------------------------------


def test_the_design_runs_follow_the_analysis():
    lines = [line for line in post_tensioned_bridge.build().deck().lines() if line]
    applied = [line.split()[1] for line in lines if line.startswith("+apply")]
    assert applied == ['"$(NAME)_csm.dat"', '"$(NAME)_maxi.dat"',
                       '"$(NAME)_ulti.dat"', '"$(NAME)_sig.dat"']
    assert lines.index("DESI MAX") > lines.index("LC 1,3,4,5")


def designs(model: Model) -> list[str]:
    model.analyse()
    return [line for line in model.deck().lines()
            if line.startswith(("ACT", "DESI", "GRPD", "CTRL FILE"))]


def test_a_superposition_names_its_variable_actions():
    model = Model(trace=False)
    model.stage_superposition({"L": ["serviceability", "ultimate"],
                               "ZF": "serviceability"})
    assert designs(model) == [
        "ACT L FOR SLS,ULS", "ACT ZF FOR SLS", "DESI MAX", 'CTRL FILE "maxi"',
    ]


def test_a_stage_design_may_hold_several_checks():
    model = Model(trace=False)
    model.stage_design("minimum_reinforcement", "crack_width", crack_width=0.2,
                       groups=[1, 2])
    assert designs(model) == [
        "DESI MREI", "DESI CRAC PAR1 0.2", "GRPD 1,2", 'CTRL FILE "mrei"',
    ]


def test_a_crack_width_is_written_in_bare_millimetres():
    """PAR1 has no unit, and 0.2[mm] there makes a limit of nothing."""
    model = Model(trace=False)
    model.stage_design("crack_width", crack_width=Q(0.2, "mm"))
    assert "DESI CRAC PAR1 0.2" in designs(model)
    with pytest.raises(ValueError, match="give one of them"):
        model.stage_design("crack_width", crack_width=0.2, par1=0.3)


def test_the_stage_runs_take_a_keyword_as_it_is():
    model = Model(trace=False)
    model.stage_superposition({"L": Kw("CODE")})
    model.stage_design(Kw("CHEK"))
    assert designs(model) == ["ACT L FOR CODE", "DESI MAX", 'CTRL FILE "maxi"',
                              "DESI CHEK", 'CTRL FILE "chek"']


def test_a_stage_run_about_nothing_is_refused():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="no design state"):
        model.stage_superposition({"L": []})
    with pytest.raises(ValueError, match="groups is empty"):
        model.stage_design("ultimate", groups=[])


def test_a_stage_design_wants_a_check():
    with pytest.raises(ValueError, match="at least one check"):
        Model(trace=False).stage_design()
    with pytest.raises(ValueError, match="stage check"):
        Model(trace=False).stage_design("bending")  # type: ignore[arg-type]


# -- against the hand calculation -----------------------------------------


def arc() -> Model:
    """The verification of the manual, laid in plan rather than in elevation."""
    model = Model(trace=False)
    model.code("DIN", "EN199X-200X")
    concrete = model.concrete(grade="C40/50")
    rebar = model.steel(grade="B500B")
    strand = model.steel(grade="Y1570C", modulus=205000)
    section = model.section(height=3000, width=6000, material=concrete, rebar=rebar)
    model.system("spatial", gravity="+z")
    model.sofimshc.control(meshing="beams", element_size=4)
    beam = model.line(
        model.point(0, fix=["ux", "uy", "uz", "rx", "rz"]),
        model.point(20, fix=["uz"]),
        section=section,
    )
    # Sixty degrees at 20 m: it leaves the beam at thirty and meets its end.
    curve = model.axis("ARC", direction=(math.cos(math.pi / 6), math.sin(math.pi / 6)))
    curve.arc(20 * math.pi / 3, radius=20)
    system = model.prestressing_system(
        strand, area=1000, reference_force=1000, minimum_radius=8,
        friction=0.6, wobble=0.005, slip=4, duct_diameter=150,
    )
    duct = model.duct(model.tendon_axis(beam), system, curve)
    model.tendon(duct, ManualStressing(start=JackSteps(1000, slip=4)), load_case=11)
    return model


def printed(report: str, label: str) -> list[float]:
    """The numbers of the first line that starts with label."""
    for line in report.splitlines():
        text = line.strip()
        if text.startswith(label):
            found = []
            for word in text[len(label):].split():
                try:
                    found.append(float(word))
                except ValueError:
                    pass
            return found
    raise AssertionError(f"the report has no line {label!r}")


@needs_sofistik
def test_the_losses_are_those_of_the_hand_calculation(tmp_path):
    listing = build_and_run(arc().deck(), tmp_path / "arc.dat")
    report = listing.with_suffix(".erg").read_text(encoding="utf-8", errors="replace")
    # Force at the jack, after slip, as it stays, and at the dead anchor.
    expected = 1000 * math.exp(-0.033 * 20 * math.pi / 3)
    assert expected == pytest.approx(500.9994, abs=1e-3)  # as the manual has it
    forces = printed(report, "Force [kN]")
    assert forces == pytest.approx([1000, 698.0897, 698.0897, expected], rel=2e-3)
    stressed, slip = printed(report, "Elongation [mm]")[:2]
    assert stressed == pytest.approx(73.76, abs=0.2)
    assert slip == pytest.approx(-4)


@needs_sofistik
def test_the_example_runs_from_mesh_to_design(tmp_path):
    build_and_run(post_tensioned_bridge.build().deck(), tmp_path / "bridge.dat")
    assert (tmp_path / "bridge_ulti.dat").is_file()
    from bearskin.cdb import Database

    with Database(tmp_path / "bridge.cdb") as db:
        cases = db.load_cases().set_index("case")
        # The stages bring the prestress; loaded as traffic it would be twice.
        assert cases.loc[1, "action"] == ""
        assert cases.loc[3, "action"] == "L"
        mine = db.beam_forces(1)
        staged = db.beam_forces(5011)
    assert staged["n"].min() < -13000  # four tendons of about 3500 kN
    assert staged["n"].tolist() == pytest.approx(mine["n"].tolist(), rel=1e-4)
    # It lifts the spans and presses down over the pier.
    assert staged["my"].min() < -10000
    assert staged["my"].max() > 10000
