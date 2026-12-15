"""A precast T-girder with a deck cast on it: one beam, two concretes, in stages.

Rebuilt from ``csm.dat/english/csm3_composite_beam.dat``. Two precast,
post-tensioned girders of 24.5 m are set on temporary supports, a deck slab is
cast on them, and the joint between them over the pier makes one continuous
beam.

The point of it is the section. The girder and the slab are **one beam
element**, whose section gains the slab as a :class:`SectionPart` when the
slab hardens:

* from stage 10 the section is the girder alone, and carries its own weight
  and the prestress;
* at stage 20 the slab is wet. ``in_situ=poured`` puts its weight on the
  girder, and it carries nothing;
* at stage 40 it has hardened. Everything from there acts on the composite
  section, and creep and shrinkage shift stress between the two concretes.

The stress points ``TOP1`` and ``BOT4`` are the two sides of the joint: the
same place, in the girder and in the slab.

Three things differ from the original. The mesh comes from structural lines
(SOFiMSHC) and not from elements; its unused actions are left out; and the symmetric outlines
are mirrored in Python. The stresses of every stage agree; see
``tests/test_composite_beam.py``.

Run it::

    python examples/composite_beam.py out.dat
"""

from __future__ import annotations

import math

from bearskin.cli import main
from bearskin.model import (
    Bar,
    DuctPoint,
    Model,
    SectionPart,
    ShearCut,
    StressLimits,
    StressPoint,
    Vertex,
)
from bearskin.values import Q

HEADER = "Two-span beam of precast girders with an in-situ deck"

#: Length of each girder, and the gap from its end to the line of the
#: support: at the abutment, and to the middle of the pier. In metres.
GIRDER = 24.5
END_GAP = 0.3
PIER_GAP = 0.4

#: The structural points of a girder, from its end: the second and the last
#: but one are on the temporary supports.
POINTS = [0, 0.15, 0.30, GIRDER / 2, GIRDER - 0.30, GIRDER - 0.15, GIRDER]

#: Beam elements in each half of a girder. The creep curvature of a section is
#: computed at the ends of an element, and one element is too few to follow it:
#: with one, the creep moment in the middle of the span is wrong by 200 kNm.
ELEMENTS = 8

#: The depth of the girder and of the slab, and half their width, in mm.
DEPTH = 1050
SLAB = 200
HALF_WIDTH = 1125


def mirrored(half: list[tuple[float, float, float]]) -> list[Vertex]:
    """The whole outline, from the (y, z, air contact) of half its corners."""
    # The air contact belongs to the edge after a corner. Round the other side
    # that edge is the one before it, so a corner takes its neighbour's value.
    other = [
        Vertex(-y, z, air_contact=air)
        for (_, _, air), (y, z, _) in zip(half, half[1:]) if y
    ]
    return [*(Vertex(y, z, air_contact=air) for y, z, air in half),
            *reversed(other)]


def across(half_width: float, z: float, *, area: float, diameter: int,
           layer: int, torsion: bool, count: int = 2) -> list[Bar]:
    """Bars in one row, symmetric about the web."""
    step = 2 * half_width / (count - 1)
    return [
        Bar(half_width - index * step, z, area=Q(area, "cm2"),
            diameter=diameter, layer=layer, torsion=torsion)
        for index in range(count)
    ]


def build(elements: int = ELEMENTS) -> Model:
    """Build the model, with that many elements in each half of a girder."""
    model = Model(header=HEADER)

    # -- materials ----------------------------------------------------------
    model.code("DIN", "en199X-200X-BRIDGE", category="B")
    precast = model.concrete(grade="C40/50", title="Precast girder")
    rebar = model.steel(grade="S500")
    # A steel of its own: AQUA warns of one that lies in two concretes.
    slab_rebar = model.steel(grade="S500")
    in_situ = model.concrete(grade="C30/37", title="In-situ deck")
    strand = model.steel(grade="Y1860A", title="Strand")

    # -- the sequence -------------------------------------------------------
    stages = model.construction_stages(dead_load="AUTO")
    made = stages.stage(10, "G_1", title="Girder, in the factory")
    stressed = stages.stage(11, "P", title="Prestress, in the factory")
    stages.stage(15, "C_1", days=40, title="Creep, in the factory")
    poured = stages.stage(20, "G_1", title="Wet concrete of the deck")
    hardened = stages.stage(40, "B", title="Deck hardens")
    moved = stages.stage(48, "B", title="To the final supports")
    finished = stages.stage(50, "G_2", title="Surfacing and caps")
    opened = stages.stage(55, "C_1", days=100, title="Creep until opening")
    stages.stage(65, "C_2", days=365 * 100, steps=3, title="Creep, design life")

    # -- the section --------------------------------------------------------
    section = model.polygon_section(
        title="Girder and deck",
        material=precast,
        rebar=rebar,
        outline=mirrored([
            # The deck is cast on the top, so it hardly dries.
            (0, 0, 0.1),
            (HALF_WIDTH, 0, 1.0),
            (HALF_WIDTH, 110, 1.0),
            (300, 150, 1.0),
            (275, DEPTH, 1.0),
        ]),
        stress_points=[StressPoint("TOP1", 0, 0), StressPoint("BOT1", 0, DEPTH)],
        layers={0: "minimum", 1: "optional", 2: "optional"},
        bars=[
            *across(250, 80, area=4, diameter=12, layer=0, torsion=True),
            *across(210, DEPTH - 110, area=4, diameter=12, layer=0, torsion=True),
            *across(800, 60, area=4, diameter=16, layer=2, torsion=False, count=5),
            *across(230, DEPTH - 60, area=4, diameter=16, layer=1, torsion=False,
                    count=5),
        ],
        cuts=[
            ShearCut(1, z=210, layer=0, extra={"mno": precast, "mrf": rebar}),
            ShearCut(2, z=350, layer=0, extra={"mno": precast, "mrf": rebar}),
        ],
        later_parts=[
            SectionPart(
                hardened,
                title="In-situ deck",
                material=in_situ,
                rebar=slab_rebar,
                outline=mirrored([
                    # Asphalt seals the top, and the girder is under it.
                    (0, -SLAB, 0.4),
                    (HALF_WIDTH, -SLAB, 1.0),
                    (HALF_WIDTH, 0, 0.2),
                    (0, 0, 0.2),
                ]),
                stress_points=[StressPoint("TOP4", 0, -SLAB), StressPoint("BOT4", 0, 0)],
                bars=across(800, -140, area=4, diameter=16, layer=3, torsion=False,
                            count=5),
            ),
        ],
    )

    # -- geometry -----------------------------------------------------------
    # The beam's axis is the top of the girder, the origin of
    # the section, so it stays put when the centroid moves.
    model.system("spatial", gravity="+z", group_divisor=1000)
    model.sofimshc.control(meshing="beams", element_size=GIRDER)
    girders = model.group(10, title="Girders and deck")
    joints = model.group(40, title="End pieces and pier joint")
    temporary = model.group(91, title="Temporary supports")
    final = model.group(92, title="Final supports")

    starts = (END_GAP, END_GAP + GIRDER + 2 * PIER_GAP)
    held = [(starts[0], 0), (starts[1], GIRDER)]
    chains = []
    for start in starts:
        chains.append([
            # Each girder is held against twist at the end at the abutment.
            model.point(round(start + along, 3),
                        fix=["rx"] if (start, along) in held else None)
            for along in POINTS
        ])
    left, right = chains
    abutment = model.point(0)
    pier = model.point(END_GAP + GIRDER + PIER_GAP)
    far_abutment = model.point(2 * (END_GAP + GIRDER + PIER_GAP))

    spans = [
        [
            model.line(a, b, section=section, group=girders,
                       divisions=elements if position in (2, 3) else 1)
            for position, (a, b) in enumerate(zip(chain, chain[1:]))
        ]
        for chain in chains
    ]
    
    pieces = []
    for piece in ([abutment, left[0]], [left[-1], pier, right[0]],
                  [right[-1], far_abutment]):
        pieces += model.lines(piece, section=section, group=joints, divisions=1)

    for points, group in (
        ([left[1], left[-2], right[1], right[-2]], temporary),
        ([abutment, pier, far_abutment], final),
    ):
        for point in points:
            model.point_spring(point, axial=1e7, lateral=1, direction=(0, 0, 1),
                               group=group)

    # -- actions and loads --------------------------------------------------
    for permanent in ("G_1", "G_2", "P", "C"):
        model.action(permanent)
    traffic = model.action("Q", partial_uls=1.5, partial_fav=0, psi0=0.7,
                           psi1=0.7, psi2=0.6, title="Traffic")
    surfacing = model.load_case(title="Surfacing and caps")
    crowd = model.load_case(traffic, "Traffic")
    prestress = model.load_case(title="Prestress")
    for lines in (*spans, pieces):
        surfacing.line_load(lines, kind="global_z", value=20.0)
        crowd.line_load(lines, kind="global_z", value=30.0)

    # -- prestressing -------------------------------------------------------
    # One tendon stands for the two that lie side by side in each girder.
    system = model.prestressing_system(
        strand,
        area=2 * 1800,
        strands=12,
        reference_force=2 * 2430,
        minimum_radius=6.5,
        friction=0.20,
        wobble=math.radians(0.3),
        slip=3,
        eccentricity=4,
        duct_diameter=1.41 * 82,
        title="2 x 12 strands",
    )
    for lines, low in zip(spans, (1.45, 1.55)):
        axis = model.tendon_axis(lines, title="Girder")
        axis.spans([0, GIRDER])
        duct = model.duct(axis, system, [
            DuctPoint(1.0, y=0, z=0.40),
            DuctPoint(low, z=0.92, slope_z=0),
            DuctPoint(2.0, y=0, z=0.40),
        ], stations="spans", title="Web")
        model.tendon(
            duct,
            StressLimits("end", transfer=1280),
            installed=stressed,
            load_case=prestress,
        )

    # -- the life of each group ---------------------------------------------
    stages.groups("-", first_stage=made, in_situ=poured, age=3, shrinkage_from=1,
                  creep_factor=1)
    stages.groups(joints, first_stage=hardened, age=7, shrinkage_from=1)
    stages.groups(temporary, first_stage=made, until=moved.no - 1)
    stages.groups(final, first_stage=moved)
    finished.activate_loads(surfacing)
    # The first element after the middle of the first girder.
    printed = 10003 + elements
    stages.output_beam(printed, x=Q(0, "m"))

    # -- analysis and design ------------------------------------------------
    model.analyse_at_stage(opened)
    model.analyse(crowd)
    model.stage_superposition({traffic: ["serviceability", "ultimate"]})
    model.stage_check_print(printed, x=Q(0, "m"))
    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
