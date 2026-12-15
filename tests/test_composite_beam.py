"""The staged-section reference model: one beam, two concretes.

``csm.dat/english/csm3_composite_beam.dat`` ships with SOFiSTiK 2027: precast
post-tensioned girders, a deck cast on them, and one beam element for both.

**What it proves.** Three tables AQB prints for the middle of the first girder:
the stresses of every construction stage, and those of the combinations
CSM designs, at the top and bottom of the girder and of the slab. All
of them agree with the original to the last digit, which takes the partial
sections, the drying of each edge, the tendons, the wet concrete and the creep
of both concretes all being right.

**Two lines of the original are changed first, and one thing in ours.** The
original gives its long beams two sections between their ends, which SOFiMSHC
has no word for; they are taken out, and ours is built with the one element
that leaves. And its check print is moved to the same beam as its stage report.
That is a coarse mesh: creep has too few points along the beam, and the moment
it redistributes is wrong by some 200 kNm. The example itself meshes finer, and
``test_the_finer_mesh_...`` holds it to the original as it ships.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bearskin.check import check
from bearskin.model import (
    Bar,
    Model,
    SectionPart,
    SectionPoint,
    ShearCut,
    StressPoint,
    Vertex,
    along,
)
from bearskin.printout import NUMBER, read
from bearskin.run import run
from conftest import block_body, example_deck
from reference_run import build_and_run, compare_rows

import composite_beam  # noqa: E402

ORIGINAL = example_deck("csm.dat", "english", "csm3_composite_beam.dat")

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the CSM composite example",
)

#: AQB's stress table, and the picture input that follows it.
HEADING = "Normal Stresses    [MPa]"
STOP = "<PICT>"


def tables(listing: Path) -> list[list[tuple[str, ...]]]:
    """Every stress table of a run: numbers only, one list per table."""
    parts = read(listing.with_suffix(".erg")).split(HEADING)[1:]
    return [
        [tuple(found) for line in part.split(STOP)[0].splitlines()
         if len(found := NUMBER.findall(line)) == 8]
        for part in parts
    ]


def run_original(path: Path, edit=lambda text: text) -> Path:
    assert ORIGINAL is not None
    text = ORIGINAL.read_text("latin-1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(edit(text), "latin-1")
    result = run(path, echo=False, timeout=900)
    assert result.ok, result.summary()
    return path


# -- a section in parts ---------------------------------------------------

WEB = [Vertex(-150, 0), Vertex(150, 0), Vertex(150, 800), Vertex(-150, 800)]
FLANGE = [Vertex(-600, -200), Vertex(600, -200), Vertex(600, 0), Vertex(-600, 0)]


def test_a_part_is_written_under_its_stage():
    model = Model(trace=False)
    web, flange = model.concrete(grade="C40/50"), model.concrete(grade="C30/37")
    steel, slab_steel = model.steel(grade="B500B"), model.steel(grade="B500B")
    section = model.polygon_section(
        outline=WEB,
        material=web,
        rebar=steel,
        stress_points=[StressPoint("BOT1", 0, 800)],
        bars=[Bar(0, 750, diameter=20)],
        later_parts=[
            SectionPart(40, FLANGE, flange, slab_steel, title="Flange",
                        stress_points=[StressPoint("TOP4", 0, -200)],
                        bars=[Bar(0, -150, diameter=16)]),
        ],
    )
    body = block_body(model, "AQUA")
    lines = body[body.index("SECT 1 MNO 1 MRF 3"):]
    heads = [line for line in lines if not line.startswith(" VERT")]
    assert [line for line in heads if line] == [
        "SECT 1 MNO 1 MRF 3",
        "CS 1",
        "POLY O",
        " SPT BOT1 0[mm] 800[mm] MNO 1",
        " RF Y 0[mm] Z 750[mm] D 20",
        'CS 40 TITL "Flange"',
        "POLY O MNO 2",
        " SPT TOP4 0[mm] -200[mm] MNO 2",
        " RF Y 0[mm] Z -150[mm] MRF 4 D 16",
    ]
    assert section.height == pytest.approx(1000)


def test_a_section_of_one_part_has_no_stage():
    model = Model(trace=False)
    model.polygon_section(outline=WEB, material=model.concrete(grade="C40/50"))
    assert not [line for line in block_body(model, "AQUA") if line.startswith("CS ")]


def test_a_part_takes_the_handle_of_a_stage():
    model = Model(trace=False)
    hardened = model.construction_stages().stage(30, "B")
    model.polygon_section(
        outline=WEB, material=model.concrete(grade="C40/50"),
        later_parts=[SectionPart(hardened, FLANGE)],
    )
    body = block_body(model, "AQUA")
    assert "CS 30" in body
    # The same concrete, so the polygon takes the section's own.
    assert body.count("POLY O") == 2


@pytest.mark.parametrize("numbers", [[1], [0], [40, 20]])
def test_parts_come_after_the_first_stage_and_in_order(numbers):
    model = Model(trace=False)
    with pytest.raises(ValueError, match="ascending"):
        model.polygon_section(
            outline=WEB, later_parts=[SectionPart(no, FLANGE) for no in numbers]
        )


def test_two_parts_may_share_a_stage():
    model = Model(trace=False)
    model.polygon_section(
        outline=WEB,
        later_parts=[SectionPart(40, FLANGE, title="Wings"), SectionPart(40, FLANGE)],
    )
    body = block_body(model, "AQUA")
    assert [line for line in body if line.startswith("CS ")] == [
        "CS 1", 'CS 40 TITL "Wings"']
    assert body.count("POLY O") == 3
    with pytest.raises(ValueError, match="names the stage"):
        model.polygon_section(
            outline=WEB,
            later_parts=[SectionPart(40, FLANGE), SectionPart(40, FLANGE, title="B")],
        )


def test_a_part_gives_its_materials_to_its_layers_and_cuts():
    model = Model(trace=False)
    web, flange = model.concrete(grade="C40/50"), model.concrete(grade="C30/37")
    steel, slab_steel = model.steel(grade="B500B"), model.steel(grade="B500B")
    model.polygon_section(
        outline=WEB, material=web, rebar=steel,
        layers={1: "optional"}, cuts=[ShearCut(1, z=400)],
        later_parts=[SectionPart(
            40, FLANGE, flange, slab_steel, layers={3: "optional"},
            cuts=[ShearCut(2, z=-100), ShearCut(3, z=-50, extra={"mno": web})],
        )],
    )
    body = block_body(model, "AQUA")
    assert [line for line in body if line.startswith((" LAY", " CUT"))] == [
        " LAY NO 1 TYPE OPT",
        " CUT 1 ZB 400[mm]",
        " LAY NO 3 TYPE OPT MRF 4",
        " CUT 2 ZB -100[mm] MNO 2 MRF 4",
        " CUT 3 ZB -50[mm] MNO 1 MRF 4",
    ]


def test_one_air_contact_does_not_carry_over_to_the_next_vertex():
    """AQUA keeps EXP until the next, so a vertex without one must write its own."""
    model = Model(trace=False)
    model.polygon_section(
        outline=[Vertex(-150, 0, air_contact=0.1), *WEB[1:]],
        openings=[[Vertex(0, 100), Vertex(50, 100), Vertex(0, 200)]],
        later_parts=[SectionPart(20, FLANGE)],
    )
    written = [line.split("EXP ")[1] for line in block_body(model, "AQUA")
               if line.startswith(" VERT")]
    assert written == ["0.1"] + ["1.0"] * 3 + ["0.0"] * 3 + ["1.0"] * 4


@pytest.mark.parametrize("value", [-0.5, 1.1, 50])
def test_air_contact_is_a_fraction(value):
    with pytest.raises(ValueError, match="0 to 1"):
        Vertex(0, 0, air_contact=value)


@pytest.mark.parametrize("name", ["", "T 1"])
def test_a_point_needs_a_name_in_one_word(name):
    with pytest.raises(ValueError, match="without spaces"):
        StressPoint(name)


def test_a_part_may_only_add_bars():
    model = Model(trace=False)
    model.polygon_section(
        outline=WEB, material=model.concrete(grade="C40/50"),
        later_parts=[SectionPart(20, bars=[Bar(0, 60, diameter=16)])],
    )
    body = block_body(model, "AQUA")
    assert body[body.index("CS 20") + 1] == " RF Y 0[mm] Z 60[mm] D 16"


def test_the_air_contact_of_an_edge_goes_on_its_first_vertex():
    vertex = Vertex(0, 0, reference=SectionPoint("A"),
                    direction=along(SectionPoint("B")), air_contact=0.2)
    assert vertex.node().render(None) == ["VERT Y 0[mm] Z 0[mm] EXP 0.2 REFP A REFD +B"]


def test_an_analysis_at_a_stage_takes_that_stage_s_groups():
    model = Model(trace=False)
    opened = model.construction_stages().stage(55, "C_1")
    model.analyse_at_stage(opened)
    model.analyse_at_stage(60)
    lines = [line for line in block_body(model, "ASE") if line.startswith("GRP")]
    assert lines == ['GRP "CSM" CS 55', 'GRP "CSM" CS 60']


# -- the example ----------------------------------------------------------


def test_the_deck_passes_its_own_checks():
    assert check(composite_beam.build().deck()) == []


def test_the_slab_s_weight_comes_before_its_stiffness():
    lines = composite_beam.build().deck().lines()
    assert 'CS 40 TITL "In-situ deck"' in lines
    assert "GRP NO - ICS1 10 SITU 20 T0 3 TS 1 PHIF 1" in lines


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_stresses_match_the_original(tmp_path):
    def coarse(text: str) -> str:
        assert text.count("SELE BEAM 10004") == 1
        text = text.replace("SELE BEAM 10004", "SELE BEAM 10005")
        kept = [line for line in text.splitlines() if "BSEC" not in line]
        return "\n".join(kept) + "\n"

    theirs = tables(run_original(tmp_path / "theirs" / "original.dat", coarse))
    ours = tables(build_and_run(
        composite_beam.build(elements=1).deck(), tmp_path / "ours" / "bearskin.dat"
    ))
    assert len(theirs) == len(ours) == 3
    for mine, reference in zip(ours, theirs):
        compare_rows(mine, reference, heading=HEADING, min_rows=10)


@needs_sofistik
def test_the_finer_mesh_agrees_with_the_original_as_it_ships(tmp_path):
    """Within 0.03 N/mm2 in the concrete, at every stage."""
    def stages_only(text: str) -> str:
        return text.split("+PROG ASE URS:8")[0]

    theirs = tables(run_original(tmp_path / "theirs" / "original.dat", stages_only))[0]
    ours = tables(build_and_run(
        composite_beam.build().deck(), tmp_path / "ours" / "bearskin.dat"
    ))[0]
    assert len(ours) == len(theirs) == 25
    for mine, reference in zip(ours, theirs):
        # N, My, Mz, then the four stress points and the tendon.
        for a, b in zip(mine[3:7], reference[3:7]):
            assert float(a) == pytest.approx(float(b), abs=0.03)
