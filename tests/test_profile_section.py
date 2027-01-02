"""Rolled steel sections by their designation: ``Model.profile_section``."""

from __future__ import annotations

from typing import Any

import pytest

from bearskin.model import MaterialRef, Model, SectionRef, Vertex
from bearskin.profiles import _CHANNELS, _I_SHAPES
from bearskin.values import Kw, Raw
from bearskin.view import scene
from conftest import INSTALL

needs_sofistik = pytest.mark.skipif(
    INSTALL is None, reason="no local SOFiSTiK installation"
)


def _model() -> tuple[Model, MaterialRef]:
    model = Model(trace=False)
    model.code("EN", "199X-200X")
    return model, model.steel(grade="S355")


def _record(profile: str, **options: Any) -> str:
    model, steel = _model()
    model.profile_section(profile, material=steel, **options)
    [line] = [line for line in model.deck().render().splitlines() if line.lstrip().startswith("PROF")]
    return " ".join(line.split())


@pytest.mark.parametrize("profile, written", [
    ("HEA 200", "TYPE HEA Z1 200"),
    ("HEA200", "TYPE HEA Z1 200"),
    (" ipe 300 ", "TYPE ipe Z1 300"),
    ("HE 300 M", "TYPE HE Z1 300 Z2 M"),
    ("L 100x50x8", "TYPE L Z1 100 Z2 50 Z3 8"),
    ("L 100 X 50 X 8", "TYPE L Z1 100 Z2 50 Z3 8"),
    ("CHS 323.9×10", "TYPE CHS Z1 323.9 Z2 10"),
    ("C_us 12x30", "TYPE C_us Z1 12 Z2 30"),
])
def test_a_designation_is_written_as_type_and_identifiers(profile, written):
    assert _record(profile) == f"PROF NO 1 {written} MNO 1 REF C"


@pytest.mark.parametrize("profile", [
    "", "HEA", "200", "HEA two", "RHS 1x2x3x4", "CHS 323,9x10", "AZ 28-700", "HEA 200 $",
    "HEA 200 x", "L 100 x 50 x", "L 100x50X",
])
def test_a_designation_that_is_not_one_raises_and_takes_no_number(profile):
    model, steel = _model()
    with pytest.raises(ValueError, match="as 'HEA 200'"):
        model.profile_section(profile, material=steel)
    assert model.profile_section("HEA 200", material=steel).no == 1


def test_an_unknown_origin_takes_no_number():
    model, steel = _model()
    with pytest.raises(ValueError):
        model.profile_section("HEA 200", material=steel, origin="middle")
    assert model.profile_section("HEA 200", material=steel).no == 1


def test_the_origin_is_named():
    assert _record("HEA 200", origin="top").endswith("REF Z-")
    assert _record("HEA 200", origin="bottom").endswith("REF Z+")
    assert _record("UPE 200", origin="shear_center").endswith("REF SC")
    assert _record("UPE 200", origin=Kw("Y-Z-")).endswith("REF Y-Z-")
    assert _record("UPE 200", origin=None).endswith("MNO 1")
    with pytest.raises(ValueError, match="profile origin"):
        _record("HEA 200", origin="middle")


def test_lines_and_beam_elements_take_the_handle():
    model, steel = _model()
    hea = model.profile_section("HE 300 M", material=steel)
    model.system("spatial", gravity="-z")
    model.line(model.point(0, fix="fixed"), model.point(5), section=hea)
    with model.element_group(2):
        model.beam_element(model.node(0, 9, 0, fix="fixed"), model.node(5, 9, 0), section=hea)
    assert model.check() == []


def test_a_height_is_known_for_the_common_shapes():
    model, steel = _model()
    heights = {"HEA 200": 190, "HE 300 M": 340, "L 100x50x8": 100, "RHS 200x100x10": 200}
    for profile, height in heights.items():
        assert model.profile_section(profile, material=steel).height == height
    with pytest.raises(ValueError, match="does not know the height"):
        model.profile_section("UB 305x165x40", material=steel).height
    same: list[dict[str, Any]] = [
        {"dtyp": "T"}, {"dtyp": "s"}, {"DTYP": Kw("t")}, {"alph": 0}, {"VD": None}]
    for extra in same:
        assert model.profile_section("HEA 200", material=steel, **extra).height == 190
    others: list[dict[str, Any]] = [
        {"vd": 300}, {"VD": 300}, {"alph": 90}, {"ALPH": 90}, {"sym": "Y-Y"},
        {"SYM": "Y-Y"}, {"dtyp": "TP"}, {"DTYP": "TP"}, {"refd": "A"}]
    for changed in others:
        with pytest.raises(ValueError, match="does not know the height"):
            model.profile_section("HEA 200", material=steel, **changed).height


def _drawn(model: Model) -> dict[str, Any]:
    return scene(model.deck())


def test_a_line_is_drawn_with_its_profile():
    model, steel = _model()
    hea = model.profile_section("HEA 200", material=steel, origin="top")
    tube = model.profile_section("CHS 1500x30", material=steel)
    model.system("spatial", gravity="-z")
    a, b, c = model.point(0, fix="fixed"), model.point(5), model.point(9)
    model.line(a, b, section=hea)
    model.line(b, c, section=tube)
    drawn = _drawn(model)
    assert drawn["skipped"] == {}
    first, second = (line["outline"] for line in drawn["lines"])
    heights = [point[2] for point in first["outer"][0]]
    assert (min(heights), max(heights)) == pytest.approx((-0.19, 0))
    assert second["areas"][0] == pytest.approx(0.1385, abs=1e-4)
    assert len(second["holes"][0]) == 1


def test_a_profile_that_cannot_be_drawn_is_named():
    model, steel = _model()
    sections = [
        model.profile_section("UB 305x165x40", material=steel),
        model.profile_section("HEA 200", material=steel, alph=90),
        model.profile_section("UPE 200", material=steel, origin="shear_center"),
        model.profile_section("CHS 1500x30", material=steel, mati=steel),
    ]
    model.system("spatial", gravity="-z")
    for k, section in enumerate(sections):
        model.line(model.point(0, k), model.point(5, k), section=section)
    said = " ".join(_drawn(model)["skipped"])
    for name in ("the dimensions of UB 305 165 40", "HEA 200 turned", "UPE 200 with REF SC",
                 "CHS 1500 30 turned, moved, filled"):
        assert name in said


def test_a_profile_beside_a_polygon_is_not_drawn_as_the_polygon_alone():
    from bearskin.modules import aqua

    model, steel = _model()
    section = model.polygon_section(outline=SQUARE, material=steel)
    model.add("AQUA", aqua.prof(no=7, type=Kw("HEA"), z1=200))
    model.system("spatial", gravity="-z")
    model.line(model.point(0), model.point(5), section=section)
    assert "a PROF beside another shape" in " ".join(_drawn(model)["skipped"])


def test_a_profile_in_a_section_follows_its_stage_and_its_number():
    from bearskin.modules import aqua
    from bearskin.view import _walk

    ipe = {"type": Kw("IPE"), "z1": 300}
    model, _ = _model()
    model.add("AQUA", aqua.sect(no=2), aqua.cs(no=7), aqua.prof(no=2, **ipe))
    # A number the viewer cannot read: the profile is still that section's.
    model.add("AQUA", aqua.sect(no=Raw("#N")), aqua.prof(no=4, **ipe))
    sections = _walk(model.deck()).sections
    assert {no: [stage for stage, _ in parts] for no, parts in sections.items()} == {2: [7]}


@pytest.mark.parametrize("record", ["mate", "maso", "sval", "edgb", "scir"])
def test_a_profile_after_a_record_that_ends_the_section_is_its_own(record):
    from bearskin.modules import aqua
    from bearskin.view import _walk

    model, steel = _model()
    model.profile_section("HEA 200", material=steel)
    model.add("AQUA", getattr(aqua, record)(9))
    model.add("AQUA", aqua.prof(no=3, type=Kw("IPE"), z1=300))
    assert set(_walk(model.deck()).sections) == {1, 3}


def test_a_profile_after_a_stage_record_numbers_a_shape():
    from bearskin.modules import aqua

    model, _ = _model()
    model.add("AQUA", aqua.sect(no=1), aqua.cs(no=2), aqua.prof(no=3, type=Kw("IPE"), z1=300))
    model.system("spatial", gravity="-z")
    model.line(model.point(0), model.point(5), section=SectionRef(3))
    assert "section 3" in " ".join(str(problem) for problem in model.check())


SQUARE = [Vertex(0, 0), Vertex(100, 0), Vertex(100, 100), Vertex(0, 100)]

#: Every size bearskin.profiles has a table for, and some it works out.
KNOWN = [f"{kind} {size:g}" for kind, rows in {**_I_SHAPES, **_CHANNELS}.items()
         for size in rows] + [
    "HE 300 M", "L 100x10", "L 100x50x8", "L 200x20", "RHS 200x100x10", "RHS 100x10",
    "RHSC 200x100x5", "RHSC 200x100x8", "RHSC 200x200x12", "CHS 323.9x10",
    "CHSC 323.9x10", "CHS 1500x30", "BAR 30", "BARQ 50", "BARF 100x10",
]


def _properties(ring: list[tuple[float, float]]) -> list[float]:
    """Area, its first moments, and the second about the y and z axes."""
    out = [0.0] * 5
    for (a, b), (c, d) in zip(ring, ring[1:] + ring[:1]):
        cross = a * d - c * b
        for i, term in enumerate((1 / 2, (a + c) / 6, (b + d) / 6,
                                  (b * b + b * d + d * d) / 12, (a * a + a * c + c * c) / 12)):
            out[i] += cross * term
    return out if out[0] > 0 else [-x for x in out]


@needs_sofistik
@pytest.mark.parametrize("origin", ["centroid", "top", "bottom", None])
def test_every_outline_is_the_shape_aqua_has(tmp_path, origin):
    from bearskin.cdb import Database
    from bearskin.view import _walk

    # The whole table once; the other origins only for one of each kind.
    profiles = KNOWN if origin == "centroid" else [
        "HEA 200", "UPE 200", "L 100x50x8", "RHS 200x100x10", "BARF 100x10"]
    model, steel = _model()
    for profile in profiles:
        model.profile_section(profile, material=steel, origin=origin)
    deck = model.deck()
    sections = _walk(deck).sections
    result = model.run(tmp_path / "shapes.dat", echo=False, timeout=300)
    wrong = []
    with Database(tmp_path / "shapes.cdb") as db:
        for no, profile in enumerate(profiles, 1):
            [(_, shape)] = sections[no]
            outline = shape.at()
            total = _properties(outline.outer)
            for hole in outline.holes:
                total = [x - y for x, y in zip(total, _properties(hole))]
            area, sy, sz, iy, iz = total
            stored = db.records("CSECT", no)[0]
            y, z = sy / area, sz / area
            # The radii of an angle are not drawn.
            rel = 0.03 if profile.startswith("L ") else 0.005
            ok = (
                area == pytest.approx(stored["a"] * 1e6, rel=rel)
                and iy - area * z * z == pytest.approx(stored["iy"] * 1e12, rel=rel)
                and iz - area * y * y == pytest.approx(stored["iz"] * 1e12, rel=rel)
                and (y, z) == pytest.approx((stored["ys"] * 1e3, stored["zs"] * 1e3), abs=0.5)
            )
            if not ok:
                wrong.append((profile, area / stored["a"] / 1e6,
                              (iy - area * z * z) / stored["iy"] / 1e12,
                              (iz - area * y * y) / stored["iz"] / 1e12,
                              y - stored["ys"] * 1e3, z - stored["zs"] * 1e3))
    assert not wrong, wrong
    assert result.ok, result.summary()


@needs_sofistik
def test_a_profile_after_a_polygon_section_is_a_section_of_its_own(tmp_path):
    """A bare PROF would join the SECT above it, and the run would succeed."""
    from bearskin.cdb import Database

    model, steel = _model()
    square = model.polygon_section(outline=SQUARE, material=steel)
    hea = model.profile_section("HEA 200", material=steel)
    ipe = model.profile_section("IPE 300", material=steel)
    assert model.run(tmp_path / "two.dat", echo=False, timeout=120).ok
    with Database(tmp_path / "two.cdb") as db:
        areas = [db.records("CSECT", s.no)[0]["a"] * 1e4 for s in (square, hea, ipe)]
    assert areas == pytest.approx([100, 53.83, 53.81], rel=0.005)


#: Area in cm2, strong axis inertia in cm4 and height in mm. The shapes as
#: EN 10365 and EN 10056-1 tabulate them; the tubes are closed forms.
TABLE = [
    ("HEA 200", 53.83, 3692, 190),
    ("IPE 300", 53.81, 8356, 300),
    ("HE 300 M", 303.1, 59200, 340),
    ("UPE 200", 29.0, 1909, 200),
    ("L 100x10", 19.15, 176.7, 100),
    ("CHS 1500x30", 1385.4, 3743800, 1500),
]


@needs_sofistik
def test_aqua_finds_each_shape_and_centres_it(tmp_path):
    from bearskin.cdb import Database

    model, steel = _model()
    for profile, *_ in TABLE:
        model.profile_section(profile, material=steel)
    hung = [model.profile_section(p, material=steel, origin="top")
            for p, *_ in TABLE[:3]]
    result = model.run(tmp_path / "shapes.dat", echo=False, timeout=120)
    assert result.ok, result.summary()
    with Database(tmp_path / "shapes.cdb") as db:
        for no, (profile, area, inertia, _) in enumerate(TABLE, 1):
            stored = db.records("CSECT", no)[0]
            assert stored["a"] * 1e4 == pytest.approx(area, rel=0.005), profile
            assert stored["iy"] * 1e8 == pytest.approx(inertia, rel=0.005), profile
            assert (stored["ys"], stored["zs"]) == pytest.approx((0, 0), abs=1e-4), profile
        for section, (profile, *_, height) in zip(hung, TABLE):
            # z points down, so a shape hung by its top has its centroid below.
            assert db.records("CSECT", section.no)[0]["zs"] == pytest.approx(
                height / 2000, abs=1e-4), profile
