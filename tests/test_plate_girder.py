"""Welded plate girders: ``Model.plate_girder``, and plates in the viewer."""

from __future__ import annotations

import re
from typing import Any

import pytest

from bearskin.model import MaterialRef, Model, PlateGirder, SectionRef
from bearskin.values import Kw
from bearskin.view import Unresolved, scene, stacked
from conftest import INSTALL

needs_sofistik = pytest.mark.skipif(
    INSTALL is None, reason="no local SOFiSTiK installation"
)

SIZES: dict[str, Any] = {
    "height": 1200, "web": 12, "top_flange": (300, 20), "bottom_flange": (400, 30)}

#: By hand from SIZES, in mm: the area, the centroid below the top, and the
#: inertia about y with the web's own and without that of the flanges, which a
#: thin-walled section leaves out.
AREA = 300 * 20 + 400 * 30 + 1150 * 12
CENTROID = (6000 * 10 + 12000 * 1185 + 13800 * 595) / AREA
INERTIA = (6000 * (CENTROID - 10) ** 2 + 12000 * (1185 - CENTROID) ** 2
           + 13800 * (CENTROID - 595) ** 2 + 12 * 1150**3 / 12)


def _model() -> tuple[Model, MaterialRef]:
    model = Model(trace=False)
    model.code("EN", "199X-200X")
    return model, model.steel(grade="S355")


def _records(model: Model) -> list[str]:
    lines = [" ".join(line.split()) for line in model.deck().render().splitlines()]
    return [line for line in lines if line.startswith(("SECT", "PLAT", "WELD"))]


def test_the_plates_meet_at_their_ends():
    model, steel = _model()
    model.plate_girder(**SIZES, weld=5, material=steel, origin="top", bcy=Kw("c"))
    sect, *rest = _records(model)
    assert sect == "SECT NO 1 MNO 1 BCY c"
    assert rest == [
        "PLAT NO T1 YB -150.0 ZB 10.0 YE 0 ZE 10.0 T 20",
        "PLAT NO T2 YB 0 ZB 10.0 YE 150.0 ZE 10.0 T 20",
        "PLAT NO W YB 0 ZB 20 YE 0 ZE 1170 T 12 FIXB 7.07 FIXE 7.07",
        "PLAT NO B1 YB -200.0 ZB 1185.0 YE 0 ZE 1185.0 T 30",
        "PLAT NO B2 YB 0 ZB 1185.0 YE 200.0 ZE 1185.0 T 30",
        "WELD NO V1 YB 0 ZB 10.0 YE 0 ZE 20 T 10",
        "WELD NO V2 YB 0 ZB 1170 YE 0 ZE 1185.0 T 10",
    ]
    assert model.check() == []


def test_a_full_penetration_weld_is_as_thick_as_the_web():
    model, steel = _model()
    girder = model.plate_girder(height=500, web=10, top_flange=(200, 15), material=steel)
    assert girder.bottom_flange == (200, 15)
    assert girder.centroid == pytest.approx(250)
    records = _records(model)
    assert "FIXB 0 FIXE 0" in records[3]
    assert all(weld.endswith("T 10") for weld in records[-2:])


@pytest.mark.parametrize("wrong, match", [
    ({"web": 0}, "more than 0"),
    ({"weld": 0}, "more than 0"),
    ({"top_flange": (20, 1200)}, "leave no web"),
    ({"origin": "middle"}, "origin is"),
    ({"web": float("inf")}, "more than 0"),
    ({"web": float("nan")}, "more than 0"),
    ({"top_flange": (300, 20, 4)}, "is \\(width, thickness\\)"),
    ({"web": 350}, "narrower than the web"),
    ({"bottom_flange": (10, 30)}, "narrower than the web"),
    ({"top_flange": (24, 20), "weld": 5}, "does not fit"),
    ({"height": 60, "weld": 5}, "meet on a web"),
])
def test_a_wrong_size_raises_and_takes_no_number(wrong, match):
    model, steel = _model()
    with pytest.raises(ValueError, match=match):
        model.plate_girder(**{**SIZES, "material": steel, **wrong})
    assert model.plate_girder(**SIZES, material=steel).no == 1


@pytest.mark.parametrize("origin, top", [
    ("centroid", CENTROID / 1000), ("top", 0), ("bottom", 1.2)],
    ids=["centroid", "top", "bottom"])
def test_a_girder_is_drawn_about_its_origin(origin, top):
    model, steel = _model()
    girder = model.plate_girder(**SIZES, weld=5, material=steel, origin=origin)
    assert isinstance(girder, PlateGirder) and girder.height == 1200
    model.system("spatial", gravity="-z")
    model.line(model.point(0), model.point(5), section=girder)
    drawn = scene(model.deck())
    assert drawn["skipped"] == {}
    outline = drawn["lines"][0]["outline"]
    heights = [z for _, _, z in outline["outer"][0]]
    assert (max(heights), min(heights)) == pytest.approx((top, top - 1.2), abs=1e-5)
    assert outline["areas"][0] == pytest.approx(AREA / 1e6)
    assert len(outline["outer"][0]) == 12


def test_plates_of_other_shapes():
    flange, web = (-50, 50, 0, 10), (-5, 5, 10, 100)
    assert len(stacked([web, flange])) == 8  # a T, in any order
    assert stacked([(-5, 5, 0, 40), (-5, 5, 40, 100)]) == [
        (5, 0), (5, 100), (-5, 100), (-5, 0)]
    with pytest.raises(Unresolved, match="side by side"):
        stacked([flange, (-50, -40, 10, 100), (40, 50, 10, 100)])
    with pytest.raises(Unresolved, match="gap"):
        stacked([flange, (-5, 5, 12, 100)])
    for beside in ((60, 70, 10, 100), (50, 60, 10, 100)):  # apart, and at a corner
        with pytest.raises(Unresolved, match="do not touch"):
            stacked([flange, beside])


@pytest.mark.parametrize("more, said", [
    (lambda aqua: [aqua.plat(no="S", yb=0, zb=100, ye=50, ze=150, t=10)], "at a slope"),
    (lambda aqua: [aqua.plat(no="S", yb=0, zb=100, ye=0, ze=150, t=10, r=40)], "curved"),
    (lambda aqua: [aqua.cs(no=2)], "in stages"),
    (lambda aqua: [aqua.circ(no=1, y=0, z=0, r=10, mno=0)], "beside another shape"),
], ids=["slope", "curve", "stage", "hole"])
def test_plates_that_cannot_be_drawn_are_named(more, said):
    from bearskin.modules import aqua

    model, steel = _model()
    model.add("AQUA", aqua.sect(no=1, mno=steel),
              aqua.plat(no="W", yb=0, zb=0, ye=0, ze=100, t=10), *more(aqua))
    model.system("spatial", gravity="-z")
    model.line(model.point(0), model.point(5), section=SectionRef(1))
    assert said in " ".join(scene(model.deck())["skipped"])


@needs_sofistik
def test_aqua_and_aqb_find_the_girder_as_by_hand(tmp_path):
    from bearskin.cdb import Database

    model, steel = _model()
    # The thin weld is the one AQUA would give up the c/t check of the web for.
    throats = [5, 3, None]
    girders = [model.plate_girder(**SIZES, weld=a, material=steel) for a in throats]
    girders += [model.plate_girder(**SIZES, weld=5, material=steel, origin="top"),
                model.plate_girder(**SIZES, weld=5, material=steel, origin="bottom")]
    model.system("spatial", gravity="-z")
    for k, girder in enumerate(girders, 1):
        model.line(model.point(0, k, fix="fixed"), model.point(5, k), section=girder, no=k)
    forces = "\n".join(f"S NCS {k} NO {k} X 0 VZ 1000 MY 1000" for k in (1, 2, 3))
    model.raw("AQB", f"ECHO FULL EXTR\nECHO STRE ALL\n{forces}\nSTRE E")
    result = model.run(tmp_path / "girder.dat", echo=False, timeout=300)
    assert result.ok, result.summary()
    assert result.messages == []  # 221 is a web not connected, 344 a web not classed

    with Database(tmp_path / "girder.cdb") as db:
        stored = [db.records("CSECT", girder.no)[0] for girder in girders]
    for section in stored:
        assert section["a"] * 1e6 == pytest.approx(AREA)
        assert section["iy"] * 1e12 == pytest.approx(INERTIA, rel=1e-4)
        # The web between the middles of the flanges, less a little.
        assert section["az"] * 1e6 == pytest.approx(12 * 1175, rel=0.05)
    assert [s["zs"] * 1e3 for s in stored] == pytest.approx(
        [0, 0, 0, CENTROID, CENTROID - 1200], abs=0.01)

    printed = (tmp_path / "girder.erg").read_text(encoding="cp1252", errors="replace")
    for name, moment in (("V1", 6000 * (CENTROID - 10)), ("V2", 12000 * (1185 - CENTROID))):
        flow = 1e6 * moment / INERTIA  # N/mm
        stresses = [float(x) for x in re.findall(rf"weld\s+{name}\s+(-?[\d.]+)", printed)]
        assert [abs(x) for x in stresses] == pytest.approx(
            [flow / 10, flow / 6, flow / 12], rel=0.002)
    # Every web is classed, and is class 3 at the least: c/t is 95.
    table = printed[printed.index("Plate Slenderness c/t"):]
    webs = re.findall(r"^\s+W\s.*?(\d+\.\d+)\((\d)\)", table, re.MULTILINE)
    assert [int(level) for _, level in webs] == [3, 3, 3]
