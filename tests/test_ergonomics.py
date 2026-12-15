"""Layer-3 ergonomics pass 2 (#1, #2, #6, #12) unit tests."""

from __future__ import annotations

import array

import pytest

from bearskin.check import check
from bearskin.model import Model, Point
from bearskin.values import Kw, Var


def test_load_methods_accept_readable_load_kinds() -> None:
    model = Model(trace=False)
    corners = [Point(0, 0, 0), Point(4, 0, 0), Point(4, 4, 0), Point(0, 4, 0)]
    a, b, c, d = (model.point(p) for p in corners)
    lines = model.lines([a, b, c, d], closed=True)
    slab = model.area(boundary=lines, thickness=200)
    node = model.node(Point(1, 1, 0))

    case = model.load_case(title="Readable loads")
    case.line_load(lines[0], value=10.0)
    case.line_load(lines[1], "global_y", 5.0)
    case.point_load(a, "global_z", 12.0)
    case.node_load(node, "global_moment_x", 3.0)
    case.area_load(slab, "projected_z", 2.0)
    case.quad_load(group=1, kind="local_z", value=4.0)
    case.quad_patch_load(corners, "global_x", 1.5)
    case.circular_load(Point(2, 2), 0.5, "gravity", 8.0, segments=4)
    case.brick_load(group=2, kind="global_x", value=6.0)

    rendered = model.deck().lines()
    assert "   LINE SLN 1 TYPE PG P1 10.0" in rendered
    assert "   LINE SLN 2 TYPE PYY P1 5.0" in rendered
    assert "   POIN REF SLN NO 1 TYPE PZZ P 12.0" in rendered
    assert "   NODE 1 TYPE MXX P1 3.0" in rendered
    assert "   AREA SAR 1 TYPE PZP P1 2.0" in rendered
    assert "   QUAD GRP 1 TYPE PZ P 4.0" in rendered
    assert any(line.startswith("   AREA TYPE PXX P1 1.5") for line in rendered)
    assert any(line.startswith("   AREA TYPE PG P1 8.0") for line in rendered)
    assert "   BRIC GRP 2 TYPE PXX P 6.0" in rendered


def test_temperature_loads_emit_command_appropriate_type_and_pass_check() -> None:
    model = Model(trace=False)
    model.system("spatial", gravity="-z")
    corners = [Point(0, 0, 0), Point(4, 0, 0), Point(4, 4, 0), Point(0, 4, 0)]
    pts = [model.point(p) for p in corners]
    lines = model.lines(pts, closed=True)
    slab = model.area(boundary=lines, thickness=200)
    grp = model.group(10, title="Deck")

    case = model.load_case(title="Temperature")
    case.uniform_temperature(25.0, group=grp)
    case.uniform_temperature(-15.0, elements=1001)
    case.temperature_gradient(10.0, group=grp)
    case.temperature_gradient(-5.0, elements=1001)
    case.area_load(slab, "temperature", 20.0)
    case.line_load(lines[0], "temperature", 30.0)
    case.brick_load(group=grp, kind="temperature", value=12.0)

    deck = model.deck()
    rendered = deck.lines()
    assert "   QUAD GRP 10 TYPE DTXY P 25.0" in rendered
    assert "   QUAD 1001 TYPE DTXY P -15.0" in rendered
    assert "   QUAD GRP 10 TYPE DTZ P 10.0" in rendered
    assert "   QUAD 1001 TYPE DTZ P -5.0" in rendered
    assert "   AREA SAR 1 TYPE DTXY P1 20.0" in rendered
    assert "   LINE SLN 1 TYPE DT P1 30.0" in rendered
    assert "   BRIC GRP 10 TYPE DT P 12.0" in rendered
    assert check(deck) == []


def test_node_load_force_and_moment_vectors() -> None:
    model = Model(trace=False)
    n1 = model.node(Point(0, 0, 0))
    n2 = model.node(Point(1, 0, 0))
    n3 = model.node(Point(2, 0, 0))
    n4 = model.node(Point(3, 0, 0))

    case = model.load_case(title="Vectors")
    case.node_load(n1, force=(1.0, 2.0, 3.0))
    case.node_load(n2, moment=(4.0, 5.0, 6.0))
    case.node_load(n3, force=(1.0, 0.0, 2.0), moment=(0.0, 3.0, 0.0))
    # Non-Sequence iterables (like numpy arrays, array.array, or generators) work too.
    case.node_load(n4, force=array.array("d", [7.0, 8.0, 9.0]))

    rendered = model.deck().lines()
    assert "   NODE 1 TYPE PP P1 1.0 P2 2.0 P3 3.0" in rendered
    assert "   NODE 2 TYPE MM P1 4.0 P2 5.0 P3 6.0" in rendered
    assert "   NODE 3 TYPE VV P1 1.0 P2 0.0 P3 2.0 P4 0.0 P5 3.0 P6 0.0" in rendered
    assert "   NODE 4 TYPE PP P1 7.0 P2 8.0 P3 9.0" in rendered


def test_node_load_vector_validation() -> None:
    model = Model(trace=False)
    n = model.node(Point(0, 0, 0))
    case = model.load_case(title="Bad vectors")

    with pytest.raises(TypeError, match="give force/moment"):
        case.node_load(n, "global_z", force=(0, 0, 1))
    with pytest.raises(TypeError, match="give force/moment"):
        case.node_load(n, value=10.0, force=(0, 0, 1))
    with pytest.raises(ValueError, match="three components"):
        case.node_load(n, force=(1.0, 2.0))
    with pytest.raises(ValueError, match="three components"):
        case.node_load(n, moment="123")  # type: ignore[arg-type]


def test_quad_and_brick_load_spatial_variation() -> None:
    model = Model(trace=False)
    case = model.load_case(title="Earth pressure")
    case.quad_load(
        group=1,
        kind="global_x",
        value=0,
        reference=Point(0, 0, 5.0),
        gradient=(0, 0.0, -9.5),
    )
    case.brick_load(
        group=2,
        kind="global_z",
        value=10.0,
        reference=Point(1, 2, 3),
        gradient=(None, Var("gy"), 0),
    )

    rendered = model.deck().lines()
    assert "   QUAD GRP 1 TYPE PXX P 0 X 0 Y 0 Z 5.0 DPZ -9.5" in rendered
    assert "   BRIC GRP 2 TYPE PZZ P 10.0 X 1 Y 2 Z 3 DPY #gy" in rendered


def test_spatial_variation_conflicts_and_validation() -> None:
    model = Model(trace=False)
    case = model.load_case(title="Bad gradient")

    with pytest.raises(TypeError, match="reference, or x/y/z"):
        case.quad_load(group=1, value=0, reference=Point(0, 0, 1), z=1)
    with pytest.raises(TypeError, match="gradient, or dpx/dpy/dpz"):
        case.quad_load(group=1, value=0, gradient=(0, 0, -5), dpz=-5)
    with pytest.raises(ValueError, match="three components"):
        case.brick_load(group=1, value=0, gradient=(0, -5))


def test_point_coupling_accepts_presets_dofs_and_raw_literals() -> None:
    model = Model(trace=False)
    master = model.point(0, 0, 0)
    p1 = model.point(1, 0, 0)
    p2 = model.point(2, 0, 0)
    p3 = model.point(3, 0, 0)
    p4 = model.point(4, 0, 0)

    model.point_coupling(p1, "rigid", to=master)
    model.point_coupling(p2, "pinned", to=master)
    model.point_coupling(p3, ["ux", "uy", "rz"], to=master, group=5)
    model.point_coupling(p4, "PXPYMZ", to=master)

    rendered = model.deck().lines()
    assert "SPTP KF REF 1" in rendered
    assert "SPTP KP REF 1" in rendered
    assert "SPTP PXPYMZ REF 1 GRP 5" in rendered
    assert "SPTP PXPYMZ REF 1" in rendered


def test_superposition_accepts_stage_handles_alongside_load_cases() -> None:
    model = Model(trace=False)
    g1 = model.action("G_1", title="Self weight")
    c1 = model.action("C_1", title="Creep")
    q1 = model.action("Q_1", title="Live")

    stages = model.construction_stages()
    s1 = stages.stage(10, g1, title="Cast deck")
    s2 = stages.stage(20, c1, days=100, steps=2, title="Creep")
    live = model.load_case(q1, "Traffic", no=101)
    live.point_load(model.point(0, 0, 0), "gravity", 50.0)

    model.superposition(
        1,
        rule="fundamental",
        base_case=10000,
        title="ULS",
        actions={g1: [5005]},
        cases=(s1, s2, live),
    )

    rendered = "\n".join(model.deck().lines())
    # Numbered action cases merge ahead of stage difference cases for g1.
    assert " ACT G_1\n   LC 5005,5010" in rendered
    # Multi-step creep stage expands all of its difference cases.
    assert " ACT C_1\n   LC 5020,5021" in rendered
    assert " ACT Q_1\n   LC 101" in rendered


def test_superposition_rejects_stage_without_action_and_invalid_items() -> None:
    model = Model(trace=False)
    g1 = model.action("G_1", title="Dead")
    valid = model.load_case(g1, "Dead", no=1)
    valid.point_load(model.point(0, 0, 0), "gravity", 10.0)
    stages = model.construction_stages()
    orphan = stages.stage(10, None, title="No action")  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="belongs to no action"):
        model.superposition(1, rule="fundamental", cases=[orphan])
    with pytest.raises(TypeError, match="LoadCase or Stage"):
        model.superposition(1, rule="fundamental", cases=[101])  # type: ignore[list-item]
    # Failed superposition calls must not burn ID 1.
    comb = model.superposition(1, rule="fundamental", cases=[valid])
    assert comb.ref.no == 1


def test_stage_activate_groups_creep_factor() -> None:
    model = Model(trace=False)
    grp = model.group(10, title="Footing")
    stages = model.construction_stages()
    s1 = stages.stage(10, "G_1", title="Cast")
    s1.activate_groups(grp, creep_factor=0)

    rendered = model.deck().lines()
    assert "GRP NO 10 ICS1 10 PHIF 0" in rendered

    with pytest.raises(TypeError, match="creep_factor or phif"):
        s1.activate_groups(grp, creep_factor=0, phif=0)


def test_area_reinforcement_parameter() -> None:
    model = Model(trace=False)
    concrete = model.concrete(grade=30)
    steel = model.steel(grade="500B", kind="B")
    pts = [model.point(0, 0), model.point(1, 0), model.point(1, 1), model.point(0, 1)]
    model.area(
        boundary=model.lines(pts, closed=True),
        thickness=200,
        material=concrete,
        reinforcement=steel,
    )

    rendered = model.deck().lines()
    assert any(
        line.startswith("SAR 1") and "MNO 1" in line and "MRF 2" in line
        for line in rendered
    )

    with pytest.raises(TypeError, match="reinforcement or mrf"):
        model.area(
            boundary=pts,
            thickness=200,
            material=concrete,
            reinforcement=steel,
            mrf=steel,
        )


def test_shell_design_factor_and_crack_width_modes() -> None:
    model = Model(trace=False)
    lc = model.load_case(title="Load", no=10)
    lc.point_load(model.point(0, 0), "gravity", 10.0)
    model.shell_design_load_cases(lc, factor=1.5)
    model.shell_crack_check(width="from_zone", bottom_width="table")

    rendered = model.deck().lines()
    assert "LC 10 FACT 1.5" in rendered
    assert "CRAC WK PARA WKB TAB" in rendered

    with pytest.raises(TypeError, match="factor or fact"):
        model.shell_design_load_cases(lc, factor=1.5, fact=1.5)


def test_analysis_group_hinges() -> None:
    model = Model(trace=False)
    grp = model.group(2, title="Beams")
    model.analysis_group(grp, hinges="fixed")
    model.analysis_group(grp, hinges="active")

    rendered = model.deck().lines()
    assert "GRP 2 HING FIX" in rendered
    assert "GRP 2 HING ACTI" in rendered

    with pytest.raises(TypeError, match="hinges or hing"):
        model.analysis_group(grp, hinges="fixed", hing=Kw("FIX"))


# -- 23.5: a grade is written as an engineer names it -------------------------


def _materials(model: Model) -> list[str]:
    return [line for line in model.deck().lines() if line.startswith(("CONC", "STEE"))]


def test_a_concrete_strength_class_names_its_type_and_cylinder_strength():
    # FCN is always f_ck (aqua_1.pdf 3.14.1), so the class is split.
    model = Model(trace=False)
    model.concrete(grade="C30/37")
    model.concrete(grade="LC25/28")
    model.concrete(grade="C 45/55")
    model.concrete(grade=30)
    model.concrete(grade="30")
    assert _materials(model) == [
        "CONC NO 1 TYPE C FCN 30",
        "CONC NO 2 TYPE LC FCN 25",
        "CONC NO 3 TYPE C FCN 45",
        "CONC NO 4 TYPE C FCN 30",
        "CONC NO 5 TYPE C FCN 30",
    ]


@pytest.mark.parametrize(
    "grade, kind, message",
    [
        ("C30/35", None, "not a strength class"),
        ("C30/37", "LC", "but kind is"),
        ("B25", None, "cylinder strength"),
    ],
)
def test_a_concrete_class_that_cannot_be_right_raises(grade, kind, message):
    with pytest.raises(ValueError, match=message):
        Model(trace=False).concrete(grade=grade, kind=kind)


def test_a_steel_designation_names_its_type_and_class():
    model = Model(trace=False)
    model.steel(grade="B500B")
    model.steel(grade="S355")
    model.steel(grade="Y1860")
    model.steel(grade="500B")
    model.steel(grade=355, kind="S")
    model.steel(grade=Kw("500a"), kind="B")
    assert _materials(model) == [
        "STEE NO 1 TYPE B CLAS 500B",
        "STEE NO 2 TYPE S CLAS 355",
        "STEE NO 3 TYPE Y CLAS 1860",
        "STEE NO 4 TYPE B CLAS 500B",
        "STEE NO 5 TYPE S CLAS 355",
        "STEE NO 6 TYPE B CLAS 500a",
    ]
    with pytest.raises(ValueError, match="but kind is"):
        model.steel(grade="S355", kind="B")


@pytest.mark.parametrize(
    "grade, kind, expected",
    [
        ("c30/37", None, "CONC NO 1 TYPE C FCN 30"),
        ("C30/37", "c", "CONC NO 1 TYPE C FCN 30"),
        ("C30", None, "CONC NO 1 TYPE C FCN 30"),
        (" 30 ", None, "CONC NO 1 TYPE C FCN 30"),
        ("12.5", None, "CONC NO 1 TYPE C FCN 12.5"),
        (Kw("C30/37"), None, "CONC NO 1 TYPE C FCN C30/37"),
    ],
)
def test_a_concrete_grade_is_read_without_regard_to_case_or_spaces(grade, kind, expected):
    model = Model(trace=False)
    model.concrete(grade=grade, kind=kind)
    assert _materials(model) == [expected]


@pytest.mark.parametrize("grade", ["30/37", "30 MPa", ""])
def test_a_concrete_grade_cadinp_would_misread_raises(grade):
    # FCN 30/37 is an expression CADINP evaluates: 0.81 N/mm2.
    with pytest.raises(ValueError, match="cylinder strength"):
        Model(trace=False).concrete(grade=grade)


@pytest.mark.parametrize(
    "grade, kind, expected",
    [
        ("s355", None, "STEE NO 1 TYPE S CLAS 355"),
        ("S 355", "s", "STEE NO 1 TYPE S CLAS 355"),
        ("S355N", None, "STEE NO 1 TYPE S CLAS 355N"),
        ("YC1770", None, "STEE NO 1 TYPE YC CLAS 1770"),
        ("AW6061", None, "STEE NO 1 TYPE AW CLAS 6061"),
    ],
)
def test_a_steel_designation_is_read_without_regard_to_case(grade, kind, expected):
    model = Model(trace=False)
    model.steel(grade=grade, kind=kind)
    assert _materials(model) == [expected]


@pytest.mark.parametrize("grade", ["S355 JR", "", "500 B"])
def test_a_steel_class_is_one_keyword(grade):
    with pytest.raises(ValueError, match="steel class"):
        Model(trace=False).steel(grade=grade)
