"""Rebuild aqua33_bridge.dat with bearskin: a section that varies along an axis.

The reference model ships with SOFiSTiK 2027 as
``aqua.dat/english/aqua33_bridge.dat``: a box girder over three spans,
160 m long, whose height, bottom width and deck slope change along the
bridge. One master section is declared with variables, an axis gives each
variable its values along the bridge, and AQUA builds one section per node.

How to read it, in four steps:

1. **Variables.** Each dimension that changes along the bridge is a
   :class:`SectionVariable`, with its value in the master section.
2. **Construction points.** A few named points carry those variables: the
   axis at the top (``OM``), the bottom centre (``UM``), and the top and
   bottom corners of the box. Nothing else in the section uses a variable.
3. **Everything else is measured from those points.** A vertex, a bar, a
   hole or a shear cut gives its millimetres relative to a point, so it
   moves when the point moves. ``towards(p)`` measures along the line to
   ``p``; ``along(p)`` does the same and scales with the section.
4. **The axis.** It gives each variable its values by station. The
   supports sit on it, the beam follows it, and ``Model`` interpolates the
   section at every node after the mesh.

**The original's formulas are tables here.** It gives the bottom width and
the two deck angles as ``GAXV ... TYPE FUNC``, formulas in ``#S_ACT``. This
rebuild works them out in Python at every node and writes them as tables.
AQUA builds a section at each node and nowhere else, so the tables give the
same sections: all 33 agree with the original to the last printed digit.
See :meth:`bearskin.model.Axis.vary`.

Three things the original writes that this rebuild leaves out or changes,
none of which moves a printed number:

* ``CTRL LSUP 1``, which controls boundary elements on supported lines;
  this model has none;
* ``FIX PPMM`` at the first support is ``"fixed"``, ``FIX F``: the same
  six degrees of freedom and warping, which this beam does not have;
* the ``LET#`` variables that only the formulas read.

See ``tests/test_varying_section.py``.

Run it::

    python examples/varying_section.py out.dat
"""

from __future__ import annotations

import math

from bearskin.cli import main
from bearskin.model import (
    Bar,
    Circle,
    CircleBars,
    LineBars,
    Model,
    NonEffective,
    SectionPoint,
    SectionVariable,
    ShearCut,
    Sloped,
    Vertex,
    along,
    mirrored,
    towards,
)
# One end of a bar line, a zone or a cut: At(y, z, from_point, how). Short,
# because the section below names some thirty of them.
from bearskin.model import SectionPosition as At
from bearskin.values import Q

HEADER = """Box girder whose section varies along the bridge axis.
Rebuilt from aqua.dat/english/aqua33_bridge.dat."""

#: The supports, as stations along the axis, in metres.
SUPPORTS = [0.0, 40.0, 120.0, 160.0]

#: The element length, in metres. The variables given as functions are
#: evaluated at every node, so the two must agree.
ELEMENT = 5.0

#: Every node of the beam, as a station.
NODES = [ELEMENT * i for i in range(int(SUPPORTS[-1] / ELEMENT) + 1)]


def incline(station: float) -> float:
    """The deck cross-fall, as a tangent: 0 at the start, 0.02 from 120 m.

    The same linear table the axis gives ``INC``, so the angles below can
    be worked out from it.
    """
    return 0.02 * min(station, 120.0) / 120.0


def bottom_width(station: float) -> float:
    """Half the width of the bottom slab, in millimetres.

    A parabola, narrowest at mid-span, capped at 3.5 m towards the ends.
    """
    return min(3500.0, 2500.0 + (80.0 - station) ** 2 / 1.6)


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=HEADER, trace=False)

    model.code("DIN", "EN199X-200X-bridge")
    model.aqua.report(sections="extra")
    model.concrete(grade="C30/37", no=1)
    model.steel(grade="B500B", no=2)

    # -- 1. the dimensions that change along the bridge ----------------------
    height = SectionVariable("HEIGHT", Q(4.0, "m"), "Total height")
    top = SectionVariable("WIDTHU", Q(3.6, "m"), "Upper half width of box")
    bottom = SectionVariable("WIDTHL", Q(3.5, "m"), "Lower half width of box")
    slope = SectionVariable("INC", 0.0, "Inclination as tangens")
    right = SectionVariable("ALFR", 0.0, "Inclination ID to the right")
    left = SectionVariable("ALFL", math.pi, "Inclination ID to the left")

    # -- 2. the points that carry them ---------------------------------------
    om = SectionPoint("OM", 0, 0)                     # axis, top of the deck
    um = SectionPoint("UM", 0, height)                # bottom centre
    or_ = SectionPoint("OR", top, top * slope)        # top of the right web
    ol = SectionPoint("OL", -top, -top * slope)       # top of the left web
    ur = SectionPoint("UR", bottom, height)           # bottom right corner
    ul = SectionPoint("UL", -bottom, height)          # bottom left corner
    ux = SectionPoint("UX", 0, -220, reference=um)    # top of the bottom slab
    points = [
        om, um, or_, ol, ur, ul, ux,
        # The deck edges, turned with the cross-fall. Nothing else refers
        # to them, so no printed number shows ALFR or ALFL.
        SectionPoint("OXR", 2000, 0, reference=om, direction=right),
        SectionPoint("OXL", 2000, 0, reference=om, direction=left),
    ]

    # -- 3. the section, measured from the points ----------------------------
    outline = [
        Vertex(0, 0, name=10, reference=ur),
        Vertex(900, 0, name=11, reference=or_, direction=along(ur)),
        Vertex(5000, 600, name=12, reference=om, direction=along(or_)),
        Vertex(7000, 400, name=13, reference=om, direction=along(or_)),
        Vertex(7000, 0, name=14, reference=om, direction=along(or_)),
        Vertex(0, 0, name=15, reference=om, direction=towards(or_)),
        Vertex(7000, 0, name=16, reference=om, direction=along(ol)),
        Vertex(7000, -400, name=17, reference=om, direction=along(ol)),
        Vertex(5000, -600, name=18, reference=om, direction=along(ol)),
        Vertex(900, 0, name=19, reference=ol, direction=along(ul)),
        Vertex(0, 0, name=20, reference=ul),
    ]
    v10, v11, v19, v20 = outline[0], outline[1], outline[9], outline[10]

    cell = [
        Vertex(0, 500, name="A0", reference=om),
        Vertex(2750, 500, name="A1R", reference=om, direction=along(or_)),
        Vertex(-750, -500, name="A2R", reference=ur),
        Vertex(750, -500, name="A2L", reference=ul),
        Vertex(2750, -500, name="A1L", reference=om, direction=along(ol)),
    ]
    ducts = [
        Circle(0, -300, 100, name=100, reference=um, radius_point=ux),
        Circle(1000, -300, 100, name=101, reference=um),
        Circle(-1000, -300, 100, name=102, reference=um),
    ]

    # The cantilevers beyond the webs and the deck over the cell carry no
    # bending; they keep the normal force.
    flanges = [
        NonEffective(At(5000, 250, om, along(or_)), At(7500, 250, om, along(or_)),
                     width=1000, ineffective_for=("moment_y", "moment_z"), name="Y+"),
        NonEffective(At(-5000, 250, om, mirrored(ol)), At(-7500, 250, om, mirrored(ol)),
                     width=1000, ineffective_for=("moment_y", "moment_z"), name="Y-"),
        NonEffective(At(-450, 250, om, towards(or_)), At(450, 250, om, towards(or_)),
                     width=550, ineffective_for=["moment_y"], name="MID"),
    ]

    # The top slab's bars run from the top of each web, 100 mm inside it.
    right_web = At(100, -120, or_, towards(om))
    left_web = At(100, 120, ol, towards(om))

    def deck(start: At, end: At, distribution: str, torsion: bool, name: str) -> LineBars:
        """A line of 20 mm bars at 150 mm in layer 2, the top slab's."""
        return LineBars(start, end, diameter=20, spacing=150, area=1.0, layer=2,
                        distribution=distribution, torsion=torsion, name=name)

    line_bars = [
        LineBars(At(-100, -150, v10), At(100, -150, v20), diameter=20,
                 spacing=150, distribution="FULL", area=1.0, layer=1,
                 torsion=True, name="L1"),
        deck(At(4900, 120, om, along(or_)), right_web, "FULL", False, "L2A"),
        deck(right_web, At(550, 120, om, towards(or_)), "ADJE", True, "L2B"),
        deck(At(550, -120, om, towards(ol)), left_web, "ADJA", True, "L2C"),
        deck(left_web, At(4900, -120, om, towards(ol)), "FULL", False, "L2D"),
        LineBars(At(-100, -150, v10), right_web, diameter=14, spacing=150,
                 distribution="EVEN", area=1.0, layer=3, torsion=False, name="L3"),
        LineBars(At(100, -150, v20), left_web, diameter=14, spacing=150,
                 distribution="EVEN", area=1.0, layer=4, torsion=False, name="L4"),
    ]

    # Shear cuts 11 to 13 bend: down through the bottom slab, then across
    # the web, as two segments of one name.
    bent_cuts = []
    for no, y in ((11, 1500), (12, 1000), (13, 0)):
        factor = 0 if no == 13 else None
        bent_cuts += [
            ShearCut(no, start=At(y, 500, um), end=At(y, -1000, um),
                     kind="FLAN", layer=no, vz_factor=factor),
            ShearCut(no, start=At(y, -1000, um), end=At(1000, -1000, ur),
                     kind="WEB", layer=no, vz_factor=factor),
        ]

    box = model.polygon_section(
        points=points,
        layers={n: "minimum" for n in range(5)},
        outline=outline,
        openings=[cell, *ducts],
        non_effective=flanges,
        bars=[
            Bar(-250, -250, area=Q(1, "-"), diameter=28, layer=1, name="P1",
                torsion=True, reference=v10),
            Bar(250, -250, area=Q(1, "-"), diameter=28, layer=1, name="P2",
                torsion=True, reference=v20),
        ],
        line_bars=line_bars,
        circle_bars=[
            CircleBars(y, -300, 120, diameter=12, count=4, area=1.13, layer=0,
                       name=name, reference=um)
            for name, y in (("K0", 0), ("K1", 1000), ("K2", -1000))
        ],
        cuts=[
            ShearCut(1, z="S", kind="WEB", layer=1, vy_factor=0),
            ShearCut(2, start=At(reference=v19), end=At(reference=v11),
                     kind="WEB", layer=2, vy_factor=0),
            ShearCut(3, z=3000, kind="WEB", layer=3, vy_factor=0),
            ShearCut(4, y=1500, kind="FLAN", layer=4),
            ShearCut(5, y=0, kind="FLAN", layer=5, vz_factor=0),
            *bent_cuts,
        ],
        title="Hollow section",
        no=10,
    )

    # -- 4. the axis, and the beam that follows it ---------------------------
    model.system("spatial", gravity="+z", group_divisor=1000)
    axis = model.axis("AXIS")
    for start, end in zip(SUPPORTS, SUPPORTS[1:]):
        axis.straight(end - start)

    # Haunches over the piers: level tangents at mid-span and at the ends.
    axis.vary(height, {
        0.0: Sloped(Q(3.5, "m"), side="after"),
        40.0: Q(6.0, "m"),
        60.0: Sloped(Q(4.5, "m")),
        100.0: Sloped(Q(4.5, "m")),
        120.0: Q(6.0, "m"),
        160.0: Sloped(Q(4.0, "m"), side="before"),
    })
    axis.vary(bottom, {s: Q(bottom_width(s), "mm") for s in NODES})
    axis.vary(slope, {0.0: 0.0, 120.0: 0.02})
    axis.vary(right, {s: math.atan2(incline(s), 1) for s in NODES})
    axis.vary(left, {s: math.pi + math.atan(incline(s)) for s in NODES})

    with model.numbers_from(point=100):
        supports = [
            model.point(axis.at(s), fix="fixed" if s == 0 else "pinned")
            for s in SUPPORTS
        ]
    model.lines(supports, axis=axis, section=box, group=1, first=101,
                title="Centre line")
    model.sofimshc.control(meshing="beams", element_size=ELEMENT)
    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
