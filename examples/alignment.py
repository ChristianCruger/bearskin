"""Rebuild Varying_Section.dat with bearskin: a beam on a curved, climbing axis.

The reference model ships with SOFiSTiK 2027 as
``sofimshc.dat/english/bridge_design/Varying_Section.dat``: a two-span
bridge 50 m long on an axis that curves in plan and crests in elevation,
with a section whose height varies along it, standing on two bearings at
each support.

How to read it, in four steps:

1. **The section**, with one variable, its height.
2. **The alignment.** The plan is a straight, a clothoid into a 60 m curve,
   the curve, a clothoid out of it and a straight. The elevation climbs
   from 1 m to a crest of 2 m at station 20, rounded with a 200 m vertical
   curve, and falls to 0 m at the end.
3. **The beam.** A support point at each placement, and two spans that
   follow the axis.
4. **The bearings.** At each placement, two points 2 m either side of the
   axis and 2.5 m below it, measured in the placement's level coordinate
   system, each coupled rigidly to the support point and sprung against the
   ground.

**Three spellings differ from the original, and each was run both ways.**

* The original lets SOFiMSHC make the support points and the spans from
  the placements (``CTRL TOPO GAXP``). Here they are declared, with
  ``axis.at()`` and ``lines(axis=)``.
* The original couples each bearing with ``FIX F->100`` and springs it with
  ``SPTP CZ VAL ... VALQ ...``. Here they are ``point_coupling(..., "rigid")``
  and ``point_spring``: ``SPTP KF REF 100`` and ``SPTS TYPE CZ CP ... CQ``.
* The original's ``CTRL STYP 0`` is ``shear_method="force"``, ``CTRL STYP
  FORC``, which the manual gives as its new name.

All three give the original's 97 rows of beam forces and reactions to the
digit. The original's ``GAX ... TYPE LANE``, ``SECT ... BTYP 'BEAM'`` and
second ``SPT OM`` (a duplicate AQUA warns about) are left out; leaving them
out moves no printed number.

See ``tests/test_alignment.py``.

Run it::

    python examples/alignment.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import (
    Model,
    SectionPoint,
    SectionVariable,
    ShearCut,
    Sloped,
    Vertex,
)
from bearskin.values import Q

HEADER = """A beam on a curved, climbing axis, with a varying section.
Rebuilt from sofimshc.dat/english/bridge_design/Varying_Section.dat."""

#: The supports, by placement name and station in metres.
SUPPORTS = {"AA": 0.0, "BB": 25.0, "CC": 50.0}

#: Half the distance between the two bearings of a support, and how far
#: they sit below the axis, in metres.
BEARING_OFFSET = 2.0
BEARING_DEPTH = 2.5


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=HEADER, trace=False)

    # -- 1. the section ---------------------------------------------------------
    model.code("DIN", "EN199X-200X")
    model.aqua.control(shear_method="force")
    model.concrete(grade="C35/45", no=1)
    model.steel(grade="B500A", no=2)

    height = SectionVariable("HEIGHT", 1000, "Total height")
    om = SectionPoint("OM", 0, 0)
    ol = SectionPoint("OL", 3500, 0)
    ul = SectionPoint("UL", 1500, height)
    ur = SectionPoint("UR", -1500, height)
    or_ = SectionPoint("OR", -3500, 0)
    section = model.polygon_section(
        points=[om, ol, ul, ur, or_],
        outline=[
            Vertex(0, 0, name=11, reference=om),
            Vertex(0, 0, name=12, reference=ol),
            Vertex(0, 200, name=13, reference=ol),
            Vertex(1500, 300, name=14, reference=om),
            Vertex(0, 0, name=15, reference=ul),
            Vertex(0, 0, name=16, reference=ur),
            Vertex(-1500, 300, name=17, reference=om),
            Vertex(0, 200, name=18, reference=or_),
            Vertex(0, 0, name=19, reference=or_),
            Vertex(0, 0, name=20, reference=om),
        ],
        cuts=[ShearCut(1, z="S")],
        title="section",
        no=1,
    )

    # -- 2. the alignment ---------------------------------------------------------
    model.system("spatial", gravity="+z", group_divisor=1000)
    model.sofimshc.report(geometry="full")
    axis = model.axis("A1", start=(-1, 0), title="central axis")
    axis.straight(5)
    axis.transition(15, end_radius=60)
    axis.arc(10, radius=60)
    axis.transition(15, start_radius=60)
    axis.straight(5)

    axis.elevation(0, 1.0)
    axis.elevation(20, 2.0, radius=200)
    axis.elevation(50, 0.0)

    placements = {name: axis.placement(name, s) for name, s in SUPPORTS.items()}

    # Deep over the supports, shallow at the quarter points of each span.
    deep, shallow = Q(2000, "mm"), Q(1200, "mm")
    axis.vary(height, {
        0.0: deep, 2.5: deep,
        10.0: Sloped(shallow, side="before"), 15.0: Sloped(shallow, side="after"),
        22.5: deep, 27.5: deep,
        35.0: Sloped(shallow, side="before"), 40.0: Sloped(shallow, side="after"),
        47.5: deep, 50.0: deep,
    })

    # -- 3. the beam ----------------------------------------------------------------
    supports = {}
    for number, (name, s) in enumerate(SUPPORTS.items(), start=1):
        supports[name] = model.point(axis.at(s), no=100 * number)
    model.lines(list(supports.values()), axis=axis, section=section, group=1)
    model.sofimshc.control(meshing="beams", element_size=2.0)

    # -- 4. the bearings ------------------------------------------------------------
    for name, support in supports.items():
        with model.coordinates(placements[name]):
            for side in (-1, 1):
                bearing = model.point(0, side * BEARING_OFFSET, BEARING_DEPTH,
                                      no=support.no + (1 if side < 0 else 2))
                model.point_coupling(bearing, "rigid", to=support)
                model.point_spring(bearing, axial=1e6, lateral=1e3,
                                   direction="local_z")

    # -- the analysis ---------------------------------------------------------------
    model.analyse_case(1, dead_load_factor=1.0)
    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
