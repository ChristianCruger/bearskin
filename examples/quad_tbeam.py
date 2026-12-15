"""Rebuild decreator_02_quads_simple.dat with bearskin.

The quad-to-beam reference model. It ships with SOFiSTiK 2027 as
``decreator.dat/decreator_02_quads_simple.dat``: a T-beam built from shell
elements, not beam elements, and designed as a beam anyway.

It is the shortest deck that runs the whole chain, and it is the acceptance
gate for WP2, WP4 and WP5 of the first-release plan:

* two structural areas, the flange and the web, bounded by structural lines;
* surface loads on one of them, in two load cases;
* a linear analysis;
* a design element along the bottom edge of the web, which integrates the
  shell forces of everything inside its box back into beam forces;
* a MAXIMA envelope over that design element;
* a BEAM design of the enveloped forces.

The T-section at ``SREC`` is never meshed. It exists so that the design
element knows what it is designing: the flange width and the web thickness
that the shear and bending design need.

See ``tests/test_quad_tbeam.py``.

Run it::

    python examples/quad_tbeam.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import IntegrationBox, Model, design_section

HEADER = """Design of a T-section built from quad elements.
Rebuilt from decreator.dat/decreator_02_quads_simple.dat."""

#: Span of the beam, in metres.
SPAN = 8.0

#: Half width of the flange, in metres, and depth of the web.
FLANGE_HALF_WIDTH = 1.0
WEB_DEPTH = 1.0

#: Slab thickness of both areas, in millimetres.
THICKNESS = 200

#: Spacing of the design positions along the design element, in metres.
DESIGN_STEP = 0.2


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=HEADER, trace=False)
    model.block("MAXIMA", "Design Combination")
    model.block("BEAM", "Beam ULS design")

    # -- materials and the design section --------------------------------
    model.code("DIN", "en199x-200x")
    concrete = model.concrete(grade="C30/37")
    rebar = model.steel(grade="B500A")
    section = model.section(
        height=1200, width=200,
        flange_height=THICKNESS, flange_width=2000,
        material=concrete, rebar=rebar,
        zm=-400,
    )

    # -- system ----------------------------------------------------------
    # Z points down, so the live load PZZ acts downwards. The original states
    # no gravity and gets the same by default.
    model.system("spatial", group_divisor=1000, gravity="+z")
    model.sofimshc.control(meshing="beams", element_size=0.15)

    flange = [
        model.point(x, y)
        for x, y in [(0, FLANGE_HALF_WIDTH), (SPAN, FLANGE_HALF_WIDTH),
                     (SPAN, -FLANGE_HALF_WIDTH), (0, -FLANGE_HALF_WIDTH)]
    ]
    # Pinned at one end; at the other free to slide along the beam and to
    # rotate about the two axes a simply supported beam bends about.
    web = [
        model.point(0, 0, 0, fix="pinned", no=11),
        model.point(SPAN, 0, 0, fix=["uy", "uz", "rx"], no=12),
        model.point(SPAN, 0, WEB_DEPTH, no=13),
        model.point(0, 0, WEB_DEPTH, no=14),
    ]

    flange_edges = model.lines(flange, closed=True, caption="Flange boundary")
    web_edges = model.lines(web, closed=True, first=11, caption="Web boundary")

    # The flange sits above its own surface, so the shells hang below the
    # plane the points define and meet the web.
    flange_area = model.area(
        thickness=THICKNESS, material=concrete, boundary=flange_edges,
        quad_reference="above",
    )
    model.area(thickness=THICKNESS, material=concrete, boundary=web_edges)

    # -- loads -----------------------------------------------------------
    # Both loads sit on the flange, which is the surface a deck is loaded on.
    permanent = model.action("G")
    variable = model.action("Q")
    dead = model.load_case(permanent, "dead load")
    dead.area_load(flange_area, kind="gravity", value=7.0)
    live = model.load_case(variable, "varying loads")
    live.area_load(flange_area, kind="global_z", value=9.0)

    # -- analysis --------------------------------------------------------
    model.analyse()

    # -- the design element ----------------------------------------------
    # One design element along the bottom edge of the web. An empty
    # IntegrationBox is a bare DSEL BOX: every element of the model is
    # integrated into it, which is right because the model holds one beam.
    model.decreator.report(design_lines="full", forces="full")
    design_line = model.design_line(
        web_edges[0],
        section=section,
        step=DESIGN_STEP,
        positions=[design_section(kind="SECT", ref="MID")],
        integration=IntegrationBox(),
        caption=None,
    )
    model.design_load_cases()

    # -- superposition ---------------------------------------------------
    model.maxima.report(all="full")
    envelope = model.superposition(
        101, rule="fundamental", base_case=2100, cases=[dead, live]
    )
    envelope.include(element="design_line", forces=["Vz", "My"])

    # -- design ----------------------------------------------------------
    model.beam.report(all="extra", serviceability="no")
    model.design(design_line)
    model.design_positions_report(
        (0.0, "A1"), (SPAN, "B1"), position="Axis a-c", place="5",
    )
    model.combination("all", "fundamental")

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
