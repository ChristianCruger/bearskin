"""The cross sections the viewer draws, against what SOFiSTiK stores.

A section turned or moved the wrong way looks plausible, so the local axes
and the point on the beam's axis are compared with the database: ``m_t`` and
``m_np`` of each beam, and the centroid AQUA works out for each section.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from bearskin.model import Model, PolygonSection, SectionPart, Vertex
from bearskin.outline import FILLET_PIECES, Shape, Spot
from bearskin.values import Kw, Q, Raw
from bearskin.view import SECTION_ORIGINS, scene
from conftest import INSTALL
from reference_run import build_and_run

needs_sofistik = pytest.mark.skipif(
    INSTALL is None, reason="no local SOFiSTiK installation"
)

#: Lopsided both ways, and off its origin.
OUTLINE = [(100, 0), (1000, 0), (1000, 600), (300, 600)]
DIRECTIONS = [(5, 0, 0), (-5, 0, 0), (0, 5, 0), (0, -5, 0), (0, 0, 5), (0, 0, -5), (4, 0, 3)]


def _model() -> tuple[Model, PolygonSection]:
    model = Model(trace=False)
    model.code("DIN", "EN199X-200X")
    section = model.polygon_section(
        material=model.concrete(grade="C40/50"), rebar=model.steel(grade="B500B"),
        outline=[Vertex(y, z) for y, z in OUTLINE],
    )
    return model, section


def _lines(gravity: str, kind: str = "spatial", extras=()) -> Model:
    model, section = _model()
    model.system(kind, gravity=gravity, group_divisor=1000)
    model.sofimshc.control(meshing="beams", element_size=9.0)
    flat: list[tuple[tuple[int, int, int], dict[str, Any]]] = [
        (d, {}) for d in DIRECTIONS if kind == "spatial" or not d[2]
    ]
    for k, (d, extra) in enumerate([*flat, *extras]):
        y = 30 * k
        model.line(model.point(0, y, 0, fix="fixed"), model.point(d[0], y + d[1], d[2]),
                   section=section, group=1, divisions=1, no=k + 1, **extra)
    return model


def _beams(gravity: str, extras=()) -> Model:
    model, section = _model()
    model.element_system("spatial", group_divisor=1000, gravity=gravity)
    with model.element_group(1, title="Beams"):
        for k, (d, extra) in enumerate([*((d, {}) for d in DIRECTIONS), *extras], 1):
            a = model.node(0, 30 * k, 0, fix="fixed", no=2 * k - 1)
            b = model.node(d[0], 30 * k + d[1], d[2], no=2 * k)
            model.beam_element(a, b, section=section.ref, no=k, **extra)
    return model


LINE_EXTRAS = [
    ((5, 0, 0), {"drot": 30}),
    ((5, 0, 0), {"drx": 0, "dry": 1, "drz": 1}),
    ((0, 0, 5), {"kr": Kw("POSY")}),
    ((5, 0, 0), {"kr": Kw("NEGY"), "drot": 10}),
    ((5, 0, 0), {"styp": Kw("N")}),
    ((5, 0, 0), {"eza": 1, "eze": 1, "eya": 0.5, "eye": 0.5}),
]
BEAM_EXTRAS = [
    ((5, 0, 0), {"np": -1}),
    ((5, 0, 0), {"drot": 30}),
    ((5, 0, 0), {"dry": 1, "drz": 1}),
    ((5, 0, 0), {"kr": Kw("LOCZ"), "dry": 1}),
    ((0, 0, 5), {"kr": Kw("POSY")}),
    ((5, 0, 0), {"za": 1, "ze": 1}),
]


@needs_sofistik
@pytest.mark.parametrize("model", [
    pytest.param(lambda: _lines("+z", extras=LINE_EXTRAS), id="line+z"),
    pytest.param(lambda: _lines("-z", extras=LINE_EXTRAS), id="line-z"),
    pytest.param(lambda: _lines("+x"), id="line+x"),
    pytest.param(lambda: _lines("-y"), id="line-y"),
    pytest.param(lambda: _lines("+y", "plane_frame"), id="frame+y"),
    pytest.param(lambda: _lines("-y", "plane_frame"), id="frame-y"),
    pytest.param(lambda: _lines("+z", "girder_grid"), id="grid"),
    pytest.param(lambda: _beams("+z", BEAM_EXTRAS), id="beam+z"),
    pytest.param(lambda: _beams("-z", BEAM_EXTRAS), id="beam-z"),
    pytest.param(lambda: _beams("+x"), id="beam+x"),
    pytest.param(lambda: _beams("-y"), id="beam-y"),
])
def test_a_section_is_drawn_where_sofistik_has_it(tmp_path, model):
    from bearskin.cdb import Database

    deck = model().deck()
    drawn = scene(deck)
    assert drawn["skipped"] == {}
    members = drawn["lines"] or drawn["beams"]
    ends = {p["no"]: (p["x"], p["y"], p["z"]) for p in drawn["points"] + drawn["nodes"]}
    build_and_run(deck, tmp_path / "sections.dat")
    with Database(tmp_path / "sections.cdb") as db:
        stored = db.records("CBEAM")
        [whole] = [db.records("CSECT", no)[0] for no in db.keys(9)]
    assert len(stored) == len(members) >= 4
    for member, beam in zip(members, sorted(stored, key=lambda row: row["nr"])):
        _, y, z = beam["t"]
        # A beam of NP -1 has the origin of the section on its axis.
        cy, cz = (0, 0) if beam["np"] == -1 else (whole["ys"], whole["zs"])
        shift = [sum(e * beam["t"][k][c] for k, e in enumerate(beam["ex"][0])) for c in range(3)]
        for end, ring in zip((ends[member["a"]], ends[member["b"]]), member["outline"]["outer"]):
            expected = [[o + s + (py / 1000 - cy) * v + (pz / 1000 - cz) * w
                         for o, s, v, w in zip(end, shift, y, z)] for py, pz in OUTLINE]
            for a, b in zip(ring, expected):
                assert a == pytest.approx(b, abs=2e-3), f"beam {beam['nr']}"


@needs_sofistik
def test_an_srec_has_the_area_and_the_origin_aqua_gives_it(tmp_path):
    """The centroid AQUA stores is measured from the section's origin."""
    from bearskin.cdb import Database
    from bearskin.view import _walk

    model = Model(trace=False)
    model.code("DIN", "EN199X-200X")
    concrete, steel = model.concrete(grade="C40/50"), model.steel(grade="B500B")
    tee = dict(height=1100, width=500, flange_height=350, flange_width=2450)
    for ref in ["C", "S", *SECTION_ORIGINS]:
        model.section(**tee, material=concrete, rebar=steel, ref=Kw(ref))
    for more in (
        tee, {**tee, "ym": 100, "zm": 200}, {"height": 600, "width": 400},
        {"height": 300, "width": None}, {"height": 300, "width": None, "flange_width": 2450},
        {**tee, "width": 2450, "flange_width": 500}, {"height": -600, "width": -400},
        {"height": 600, "width": 400, "ref": Kw("Y+Z-")},
    ):
        model.section(**more, material=concrete, rebar=steel)
    deck = model.deck()
    sections = _walk(deck).sections
    build_and_run(deck, tmp_path / "srec.dat")
    with Database(tmp_path / "srec.cdb") as db:
        stored = {no: db.records("CSECT", no)[0] for no in db.keys(9) if db.records("CSECT", no)}
    assert set(stored) == set(sections)
    for no, row in stored.items():
        outline = sections[no][0][1].at()
        assert outline.area / 1e6 == pytest.approx(row["a"], rel=1e-4), no
        assert outline.centroid == pytest.approx(
            (row["ys"] * 1000, row["zs"] * 1000), abs=0.1), no


# -- without SOFiSTiK ---------------------------------------------------------


def test_a_tee_given_as_elements_is_drawn():
    import creep_two_span

    drawn = scene(creep_two_span.build().deck())
    assert drawn["skipped"] == {}
    assert all("outline" in beam for beam in drawn["beams"])
    outline = drawn["beams"][0]["outline"]
    assert outline["areas"] == [1.2325, 1.2325] and outline["stations"] == [0.0, 2.5]
    ys, zs = zip(*((p[1], p[2]) for p in outline["outer"][0]))
    assert max(ys) - min(ys) == pytest.approx(2.45)
    assert (min(zs), max(zs)) == pytest.approx((-0.3423, 0.7577), abs=1e-3)


def test_a_part_of_a_section_is_there_from_its_stage():
    model = Model(trace=False)
    concrete = model.concrete(grade="C40/50")
    slab = [Vertex(y, z) for y, z in [(-1000, -200), (1000, -200), (1000, 0), (-1000, 0)]]
    section = model.polygon_section(
        material=concrete, outline=[Vertex(y, z) for y, z in OUTLINE],
        later_parts=[SectionPart(stage=3, outline=slab)],
    )
    model.system("spatial", gravity="+z")
    model.line(model.point(0), model.point(5), section=section)
    outline = scene(model.deck())["lines"][0]["outline"]
    assert outline["stage"] == 1 and [part["stage"] for part in outline["later"]] == [3]
    assert outline["later"][0]["areas"] == [0.4, 0.4]


def test_a_section_the_viewer_cannot_place_is_counted_once():
    model, section = _model()
    model.system("spatial", gravity="+z")
    for y in (0, 10):
        model.line(model.point(0, y), model.point(5, y), section=section, kr=Kw("PT"))
    drawn = scene(model.deck())
    assert not any("outline" in line for line in drawn["lines"])
    assert drawn["skipped"] == {"section 1 outline: KR PT": 1}


def test_a_section_no_record_gives_is_counted():
    model = Model(trace=False)
    model.element_system("spatial", gravity="+z")
    model.beam_element(model.node(0, no=1), model.node(5, no=2), section=7)
    drawn = scene(model.deck())
    assert list(drawn["skipped"]) == ["section 7 outline: no record the viewer reads gives it"]


def test_a_fillet_is_on_the_inside_of_its_corner():
    square = Shape(outer=[Spot(0, 0, radius=100.0), Spot(1000, 0), Spot(1000, 1000, radius=-100.0),
                          Spot(0, 1000)])
    outline = square.at()
    assert len(outline.outer) == FILLET_PIECES + 1 + 1 + 2 + 1
    for y, z in outline.outer[:FILLET_PIECES + 1]:
        assert math.dist((y, z), (100, 100)) == pytest.approx(100)
    # A chord polygon is a little inside its arc.
    assert outline.area == pytest.approx(1e6 - (1 - math.pi / 4) * 1e4 - 5e3, rel=1e-4)


def test_the_centroid_leaves_the_holes_out():
    shape = Shape(outer=[Spot(0, 0), Spot(400, 0), Spot(400, 200), Spot(0, 200)],
                  holes=[[Spot(0, 0), Spot(0, 200), Spot(200, 200), Spot(200, 0)]])
    assert shape.at().centroid == pytest.approx((300, 100))


def test_an_srec_with_a_formula_origin_is_counted():
    model = Model(trace=False)
    concrete = model.concrete(grade="C40/50")
    section = model.section(height=600, width=400, material=concrete, zm=Raw("=#H/4"))
    model.system("spatial", gravity="+z")
    model.line(model.point(0), model.point(5), section=section)
    drawn = scene(model.deck())
    assert not any("outline" in line for line in drawn["lines"])
    assert drawn["skipped"] == {"section 1 outline: ZM is a formula": 1}


def test_another_section_record_ends_the_previous_sect():
    from bearskin.emit import Record

    model, section = _model()
    model.add("aqua", Record("TUBE", [("NO", 2), ("D", 500), ("T", 20)]))
    model.add("aqua", Record("CS", [("NO", 2), ("ATIL", 10)]))
    model.system("spatial", gravity="+z")
    model.line(model.point(0), model.point(5), section=section)
    drawn = scene(model.deck())
    assert drawn["skipped"] == {}
    assert "outline" in drawn["lines"][0]


def test_drot_with_degree_unit_matches_bare_degrees():
    model, section = _model()
    model.system("spatial", gravity="+z")
    model.line(model.point(0, 0), model.point(5, 0), section=section, drot=30)
    model.line(model.point(0, 10), model.point(5, 10), section=section, drot=Q(30, "deg"))
    drawn = scene(model.deck())
    assert drawn["skipped"] == {}
    a, b = (line["outline"]["outer"][0] for line in drawn["lines"])
    for p, q in zip(a, b):
        assert [p[0], p[1] + 10, p[2]] == pytest.approx(q)


def test_ctrl_loca_zero_and_other_module_do_not_hide_outlines():
    from bearskin.emit import Record

    model, section = _model()
    model.system("spatial", gravity="+z")
    model.add("sofimshc", Record("CTRL", [("OPT", Kw("LOCA")), ("VAL", 0)]))
    model.add("sofimsha", Record("CTRL", [("OPT", Kw("LOCA")), ("VAL", 1)]))
    model.line(model.point(0), model.point(5), section=section)
    drawn = scene(model.deck())
    assert drawn["skipped"] == {}
    assert "outline" in drawn["lines"][0]
