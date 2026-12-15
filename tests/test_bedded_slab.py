"""A slab on the ground: quads, bedding, nodal loads and their envelopes.

The methods a bedded foundation needs and a beam does not -- a plane element
given by its nodes, a bedding attached to the slab's material, a nodal load
that acts a lever arm above the shell, a self weight copied into every
combination, a cumulative BEMESS design, and the envelope of load cases that
were each analysed non-linearly. ``tests/test_bed_uplift.py`` runs them in a
reference model; what is here is each record on its own.

Every test that renders a record needs layer 2; ``conftest`` skips those when
there is no SOFiSTiK installation to generate it from.
"""

from __future__ import annotations

import pytest

from bearskin.check import check
from bearskin.model import Lade, MaterialRef, Model, Mohr, Point
from bearskin.values import Expr, Q, Raw, Var
from conftest import block_body as body


def _square(model: Model) -> list:
    return [
        model.node(0, 0), model.node(1, 0), model.node(1, 1), model.node(0, 1)
    ]


# -- the plane element ------------------------------------------------------


def test_a_quad_names_its_four_nodes_in_order():
    model = Model(trace=False)
    slab = model.concrete(grade=30)
    steel = model.steel(grade="500B")
    corners = _square(model)
    model.quad(corners, material=slab, reinforcement=steel, thickness=600)
    assert body(model, "SOFIMSHA")[-1] == "QUAD 1 1 2 3 4 MNO 1 MRF 2 T 600[mm]"


def test_a_quad_may_be_a_triangle():
    model = Model(trace=False)
    a, b, c, _ = _square(model)
    model.quad([a, b, c])
    assert body(model, "SOFIMSHA")[-1] == "QUAD 1 1 2 3"


def test_a_quad_has_three_or_four_nodes():
    model = Model(trace=False)
    a, b, _, _ = _square(model)
    with pytest.raises(ValueError, match="three or four"):
        model.quad([a, b])


def test_a_thickness_per_corner_is_t1_to_t4():
    model = Model(trace=False)
    model.quad(_square(model), thickness=[500, 500, 600, 600])
    assert body(model, "SOFIMSHA")[-1] == (
        "QUAD 1 1 2 3 4 T1 500[mm] T2 500[mm] T3 600[mm] T4 600[mm]"
    )


def test_a_thickness_in_another_unit_is_written_as_it_says():
    model = Model(trace=False)
    model.quad(_square(model), thickness=Q(0.3, "m"))
    assert body(model, "SOFIMSHA")[-1] == "QUAD 1 1 2 3 4 T 0.3[m]"


def test_one_thickness_per_corner_or_one_for_all():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="one per corner"):
        model.quad(_square(model), thickness=[500, 600])


def test_a_quad_names_the_actions_it_is_stiff_for():
    model = Model(trace=False)
    model.quad(_square(model), stiffness=["plate", "membrane"])
    assert body(model, "SOFIMSHA")[-1] == "QUAD 1 1 2 3 4 NRA 3"


def test_a_quad_of_no_stiffness_and_no_thickness_only_beds():
    """The bedding quad of a solid on the soil: geometry only, NRA 0."""
    model = Model(trace=False)
    soil = model.concrete(grade=30)
    model.quad(_square(model), material=soil, thickness=0, stiffness="none")
    assert body(model, "SOFIMSHA")[-1] == "QUAD 1 1 2 3 4 MNO 1 NRA 0 T 0[mm]"


def test_a_quad_position_is_a_word():
    model = Model(trace=False)
    model.quad(_square(model), position="below")
    assert body(model, "SOFIMSHA")[-1] == "QUAD 1 1 2 3 4 POSI BELO"


def test_quads_are_numbered_apart_from_bricks_and_nodes():
    model = Model(trace=False)
    with model.numbers_from(quad=3001):
        quad = model.quad(_square(model))
    assert int(quad) == 3001


def test_a_quad_on_a_node_nothing_declares_is_reported():
    model = Model(trace=False)
    a, b, c, _ = _square(model)
    model.quad([a, b, c, 99])
    assert [p.message for p in check(model.deck())] == [
        "N4 names node 99, which is never declared"
    ]


# -- the bedding ------------------------------------------------------------


def test_a_bedding_is_written_beside_its_material():
    """BMAT adds to a material that exists, so it goes after its CONC, even
    when a second material came between them in the script."""
    model = Model(trace=False)
    slab = model.concrete("slab", grade=30)
    model.steel("rebar", grade="500B")
    model.bedding(slab, normal=50_000, tangential=20_000,
                  tension_limit=0, friction=0.8)
    lines = body(model, "AQUA")
    conc = next(i for i, line in enumerate(lines) if line.startswith("CONC"))
    assert lines[conc + 1] == "BMAT 1 C 50000 CT 20000 CRAC 0 MUE 0.8"


def test_an_unset_bedding_parameter_is_not_written():
    """AQUA presets the non-linear values only when one is given, so leaving
    CRAC out and writing CRAC 0 are two different AQUA inputs: the second
    also sets YIEL, MUE, COH and DIL to 0. For the tension cut-off of a quad
    bedding they are the same, because ASE presets CRAC 0 there itself."""
    model = Model(trace=False)
    slab = model.concrete(grade=30)
    model.bedding(slab, normal=50_000)
    assert "BMAT 1 C 50000" in body(model, "AQUA")


def test_a_bedding_binds_to_a_material_this_model_declared():
    model = Model(trace=False)
    with pytest.raises(TypeError, match="a bedding binds to a material"):
        model.bedding(7, normal=50_000)  # type: ignore[arg-type]


# -- nodal loads ------------------------------------------------------------


def test_a_force_vector_fills_p1_to_p3():
    model = Model(trace=False)
    node = model.node(0, 0)
    case = model.load_case(title="Reactions")
    case.node_load(node, "PP", [10.0, -2.0, 300.0])
    assert body(model, "SOFILOAD")[-1] == "   NODE 1 TYPE PP P1 10.0 P2 -2.0 P3 300.0"


def test_a_force_above_the_node_carries_its_lever_arm():
    """The forces act E above the shell plane: SOFiSTiK adds the moments."""
    model = Model(trace=False)
    node = model.node(0, 0)
    case = model.load_case(title="Reactions")
    case.node_load(node, "PP", [10.0, 0.0, 300.0],
                   eccentricity=Point(0, 0, -1.2))
    assert body(model, "SOFILOAD")[-1] == (
        "   NODE 1 TYPE PP P1 10.0 P2 0.0 P3 300.0 EXX 0 EYY 0 EZZ -1.2"
    )


def test_an_eccentricity_is_a_point():
    model = Model(trace=False)
    node = model.node(0, 0)
    case = model.load_case(title="Reactions")
    with pytest.raises(TypeError):
        case.node_load(node, "PG", 1.0, eccentricity=1.2)  # type: ignore[arg-type]


def test_a_nodal_load_has_at_most_seven_values():
    model = Model(trace=False)
    node = model.node(0, 0)
    case = model.load_case(title="Reactions")
    with pytest.raises(ValueError, match="one to seven"):
        case.node_load(node, "VV", [0.0] * 8)


# -- copying a load case ----------------------------------------------------


def test_a_case_copies_the_loads_of_another():
    model = Model(trace=False)
    weight = model.load_case(title="Self weight", no=9)
    combination = model.load_case(title="U 1", no=1001)
    combination.copy(weight, factor=1.0)
    assert body(model, "SOFILOAD")[-1] == "   COPY 9 FACT 1.0"


def test_a_copy_of_a_case_nothing_declares_is_reported():
    model = Model(trace=False)
    model.load_case(title="U 1", no=1001).copy(9)
    assert [p.message for p in check(model.deck())] == [
        "NO names load case 9, which is never declared"
    ]


# -- the mesh of an area ----------------------------------------------------


def test_an_area_may_ask_for_a_regular_mesh():
    model = Model(trace=False)
    corners = [model.point(0), model.point(1), model.point(1, 1),
               model.point(0, 1)]
    model.area(boundary=corners, thickness=600, meshing="regular")
    assert body(model, "SOFIMSHC")[-2] == "SAR 1 T 600[mm] MCTL REGM"


def test_an_unknown_meshing_mode_raises():
    model = Model(trace=False)
    corners = [model.point(0), model.point(1), model.point(1, 1)]
    with pytest.raises(ValueError, match="area meshing"):
        model.area(boundary=corners, meshing="structured")  # type: ignore[arg-type]


# -- a cumulative shell design ----------------------------------------------


def test_the_design_controls_are_parameters_of_ctrl_in_the_manual_order():
    model = Model(trace=False)
    model.bemess.control(
        minimum_shear_factor=0.876,
        shear_avoidance_ratio=0.0,
        method="layer",
        distribution=1,
        task="ultimate",
    )
    assert body(model, "BEMESS") == [
        "CTRL ULTI",
        "CTRL LAY 1",
        "CTRL LCR 1",
        "CTRL RO_V 0.0",
        "CTRL MINS 0.876",
    ]


def test_a_serviceability_run_keeps_the_larger_reinforcement():
    model = Model(trace=False)
    model.bemess.control(task="serviceability", storage="maximum",
                         distribution=3)
    assert body(model, "BEMESS") == ["CTRL SLS", "CTRL RMOD SUPE", "CTRL LCR 3"]


def test_each_step_of_a_cumulative_design_is_a_block_of_its_own():
    """LCR 2 starts from LCR 1 in a run of its own, before the run that adds
    the accidental design to it."""
    model = Model(trace=False)
    model.bemess.control(task="ultimate", distribution=1)
    with model.analysis("Start from LCR 1", module="BEMESS"):
        model.bemess.control(distribution=2, maximum_of=1)
    with model.analysis("Accidental on top", module="BEMESS"):
        model.bemess.control(task="accidental", storage="maximum",
                             distribution=2)
    blocks = [line for line in model.deck().lines()
              if line.startswith("+PROG BEMESS")]
    assert len(blocks) == 3
    lines = model.deck().lines()
    assert lines.index("CTRL LCRI 1") < lines.index("CTRL ACCI")


def test_an_unknown_design_method_raises():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="design method"):
        model.bemess.control(method="strut")  # type: ignore[arg-type]


# -- envelopes of non-linear load cases --------------------------------------


def test_a_nonlinear_envelope_lists_its_cases_without_an_action():
    model = Model(trace=False)
    model.nonlinear_envelope(1, cases=[1001, 1002], result_type="fundamental",
                             base_case=11000, title="U envelope")
    assert body(model, "MAXIMA") == [
        'COMB 1 EXTR NONL BASE 11000 TYPE DESI TITL "U envelope"',
        " LC 1001,1002",
    ]


def test_a_nonlinear_envelope_writes_its_shell_bedding_and_node_results():
    model = Model(trace=False)
    uls = model.nonlinear_envelope(1, cases=[1001], result_type="fundamental")
    uls.include(element="quad", forces=["M", "VX", "VY", "N"])
    uls.include(element="bedding", forces=["P", "PTX", "PTY"])
    uls.include(element="node", forces=["UZ"])
    assert body(model, "MAXIMA")[-3:] == [
        "SUPP 1 EXTR MAMI ETYP QUAD TYPE M,VX,VY,N",
        "SUPP 1 EXTR MAMI ETYP QBED TYPE P,PTX,PTY",
        "SUPP 1 EXTR MAMI ETYP NODE TYPE UZ",
    ]


def test_a_nonlinear_envelope_needs_its_cases():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="load cases"):
        model.nonlinear_envelope(1, cases=[], result_type="fundamental")


# -- a material given by its constants, with a law -------------------------


def test_a_material_is_its_elastic_constants():
    model = Model(trace=False)
    model.material("C30 SLS", modulus=33000, poisson=0.2)
    assert body(model, "AQUA") == ['MATE NO 1 E 33000 MUE 0.2 TITL "C30 SLS"']


def test_a_lade_law_is_written_after_its_material():
    model = Model(trace=False)
    solid = model.material(modulus=33000)
    model.concrete(grade=30)
    model.material_law(solid, Lade(eta1=89855e3, exponent=2.0,
                                   tensile_strength=2.028, failure_strain=0.2))
    lines = body(model, "AQUA")
    mate = next(i for i, line in enumerate(lines) if line.startswith("MATE"))
    assert lines[mate + 1] == "NMAT 1 LADE P1 89855000.0 P2 2.0 P3 2028 P6 0.2"


def test_a_law_binds_to_a_material_this_model_declared():
    model = Model(trace=False)
    with pytest.raises(TypeError, match="non-linear material law"):
        model.material_law(MaterialRef(7), Lade(eta1=1, exponent=1,
                                                tensile_strength=1))


def test_a_mohr_law_names_friction_and_cohesion():
    model = Model(trace=False)
    soil = model.material("Soil", modulus=100, poisson=0.2)
    model.material_law(soil, Mohr(friction_angle=35.0, cohesion=Q(5, "kPa"),
                                  dilatancy_angle=5.0))
    assert body(model, "AQUA")[-1] == "NMAT 1 MOHR P1 35.0 P2 5 P4 5.0"


def test_a_law_takes_its_stresses_in_n_per_mm2_as_every_other_stress():
    # AQUA reads a law's P values in kN/m2, and a NMAT parameter carries no
    # unit to convert, so layer 3 converts: 2.028 N/mm2 is P3 2028.
    model = Model(trace=False)
    solid = model.material(modulus=33000)
    model.material_law(solid, Lade(eta1=1, exponent=1, tensile_strength=2.028,
                                   cap=Q(40, "MPa")))
    assert body(model, "AQUA")[-1] == "NMAT 1 LADE P1 1 P2 1 P3 2028 P5 40000"


def test_a_law_stress_in_another_unit_is_converted_and_a_length_refused():
    model = Model(trace=False)
    soil = model.material(modulus=30)
    model.material_law(soil, Mohr(friction_angle=30, cohesion=Q(10, "kN/m2"),
                                  tensile_strength=Q(500, "Pa")))
    assert body(model, "AQUA")[-1] == "NMAT 1 MOHR P1 30 P2 10 P3 0.5"
    with pytest.raises(ValueError, match="is a stress"):
        model.material_law(soil, Mohr(friction_angle=30, cohesion=Q(1, "m")))


@pytest.mark.parametrize(
    "value, written",
    [
        (Q(10, "kpa"), "10"),
        (Q(10_000, "N/m2"), "10"),
        (Q(0.001, "kN/cm2"), "10"),
        (Q(0.1, "bar"), "10"),
        (1 / 3, "333.3333333333333"),
        (Expr("2.028"), "(2.028)*1000"),
        (Var("c"), "#c*1000"),
        (Raw("10"), "10"),
    ],
)
def test_a_law_stress_converts_every_spelling_and_raw_passes(value, written):
    # Units are read without regard to case, as CADINP reads them; the
    # product is decimal, so 1/3 keeps every digit; Raw is the escape hatch
    # and is written in kN/m2 as it stands.
    model = Model(trace=False)
    soil = model.material(modulus=30)
    model.material_law(soil, Mohr(friction_angle=30, cohesion=value))
    assert body(model, "AQUA")[-1] == f"NMAT 1 MOHR P1 30 P2 {written}"


@pytest.mark.parametrize("value", [True, Q(True, "kPa"), "10"])
def test_a_law_stress_that_is_not_a_number_raises(value):
    model = Model(trace=False)
    soil = model.material(modulus=30)
    with pytest.raises(TypeError):
        model.material_law(soil, Mohr(friction_angle=30, cohesion=value))
