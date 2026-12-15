"""Rebuild aqua1_polygon.dat with bearskin.

The polygonal-section reference model. It ships with SOFiSTiK 2027 as
``aqua.dat/english/aqua1_polygon.dat``: one L-shaped column section, given
twice, reinforced two different ways.

It is **hand-written**, it runs AQUA and nothing else, and it exercises:

* a cross section built from its outline (``SECT``, ``POLY``, ``VERT``)
  rather than from a height and a width;
* single longitudinal bars at named positions (``RF``);
* perimetric reinforcement spread round the outline instead (``CURF``);
* shear cuts through the web and the flange (``CUT``), including one placed
  at the centre of gravity with the keyword ``S``.

Two things the original does that this rebuild leaves out:

* the ``RESULTS`` block, which only draws pictures;
* ``LAY NO 0 TYPE MIN`` before each polygon. The manual (``aqua_1.pdf``
  3.51) says ``MIN`` is already the default for layer 0, so the record
  changes nothing.

See ``tests/test_polygon_section.py``.

Run it::

    python examples/polygon_section.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import Bar, Model, PerimeterBars, ShearCut, Vertex
from bearskin.values import Q

HEADER = """Polygonal reinforced concrete cross section.
Rebuilt from aqua.dat/english/aqua1_polygon.dat."""

#: The outline of the column, in millimetres, as (y, z) corners in order.
OUTLINE = [(0, 0), (-400, 0), (-550, -315), (-750, -315), (-750, -630), (0, -630)]

#: Single bars: number, y, z. All are 28 mm, one bar each, in layer 0.
BARS = [
    (101, -105, -77),
    (102, -320, -77),
    (103, -673, -392),
    (104, -673, -525),
    (105, -105, -525),
]

#: Shear cuts: number, the ordinate and which axis it is on, layer, type, and
#: any extra parameters. Cut 3 sits at the centre of gravity, written ``S``.
CUTS = [
    ShearCut(1, z=-310, layer=1, kind="WEB"),
    ShearCut(2, z=-110, layer=2, kind="WEB", vy_factor=0),
    ShearCut(3, y="S", layer=3, kind="FLAN"),
    ShearCut(4, y=-550, layer=4, kind="FLAN"),
]


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=HEADER, trace=False)
    model.block("AQUA", "Polygonal Reinforced Concrete Cross Section")

    model.code("DIN", "EN199X-200X")
    model.aqua.report(sections="extra", reference_points="full")

    concrete = model.concrete(grade="C20/25", no=10)
    rebar = model.steel(grade="B500B", no=11)

    outline = [Vertex(y, z, name=index) for index, (y, z) in enumerate(OUTLINE, 1)]

    # Section 1: every bar named, one at a time.
    model.polygon_section(
        outline=outline,
        material=concrete,
        rebar=rebar,
        bars=[
            Bar(y, z, area=Q(1, "-"), diameter=28, layer=0, name=name)
            for name, y, z in BARS
        ],
        cuts=CUTS,
        title="Polygonal Column Section 1",
    )

    # Section 2: the same shape, with the bars spread round the perimeter.
    model.polygon_section(
        outline=outline,
        material=concrete,
        rebar=rebar,
        perimeter_bars=PerimeterBars(cover=29, diameter=12, torsion=True),
        cuts=CUTS,
        max_edge=0,
        title="Polygonal Column Section 2",
    )

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
