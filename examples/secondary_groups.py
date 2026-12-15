"""Rebuild sekundaere_gruppen_01.dat with bearskin.

The secondary-group reference model. It ships with SOFiSTiK 2027 as
``sofimsha.dat/deutsch/sekundaere_gruppen_01.dat``: a flat slab of four
structural areas on three beam lines, meshed by SOFiMSHC, then cut into named
selections by SOFiMSHA.

It is **hand-written**, and it exercises:

* structural areas whose boundary is given as point pairs
  (``SARB OUT NA .. NE ..``) rather than as structural lines;
* secondary groups by bounding box (``SBOX``) and by primary group number;
* surface loads on a named group (``AREA QGRP 'GSEL'``) and line loads on a
  named beam group (``LINE BGRP 'BXAN'``);
* an analysis restricted to one secondary group.

Four things the original does that this rebuild leaves out, each deliberate:

* the three ``GAX`` geometry axes, which nothing in the deck refers to;
* the secondary groups selected by element property and by number pattern, and
  the two-record union form of ``SBOX``. Layer 3 covers three selections, and
  the rest stay in layer 2. See :meth:`bearskin.model.Model.secondary_group`;
* the load cases on those groups, which nothing analyses;
* the second SOFiMSHA block, which changes the thickness of the ``GSEL`` quads
  with ``QUAD PROP`` and ``MOD``. ``Model`` builds one block per module, and
  modifying element properties is not part of layer 3 yet. It cannot move the
  number the test compares; ``tests/test_secondary_groups.py`` says why.

It needs no ``model.add()`` escape into layer 2.

See ``tests/test_secondary_groups.py``.

Run it::

    python examples/secondary_groups.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import BoundingBox, Model
from bearskin.values import Kw

HEADER = """Definition and use of secondary groups.
Rebuilt from sofimsha.dat/deutsch/sekundaere_gruppen_01.dat."""

#: The nine structural points, on a 10 m by 12 m grid, in metres.
GRID_X = [0.0, 5.0, 10.0]
GRID_Y = [0.0, 6.0, 12.0]

#: Slab thickness of each of the four areas, in millimetres, and the material
#: number the area is meshed with. The two thicknesses are what the property
#: selection below picks on.
PANELS = [
    (200, 0),
    (220, 0),
    (200, 1),
    (220, 1),
]


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=HEADER, trace=False)

    # -- materials and sections ------------------------------------------
    model.code("DIN", "EN199X-200X")
    concretes = [model.concrete(grade=grade, kind="C") for grade in (25, 30, 35)]
    sections = [
        model.section(height=300, width=width, material=concrete)
        for width, concrete in zip((100, 150, 200), concretes)
    ]

    # -- system ----------------------------------------------------------
    # Z points down. The original states no gravity and gets the same by
    # default. Every load here is PG, which follows gravity whichever way.
    model.system("spatial", group_divisor=-1000, gravity="+z")
    model.sofimshc.control(meshing="beams", element_size=0.5)
    model.control("SOFIMSHC", Kw("OPTI"), 0)

    points = [
        model.point(x, y)
        for y in GRID_Y
        for x in GRID_X
    ]

    # The three transverse lines carry the supports and no elements; the three
    # longitudinal lines carry the beams, one group each.
    for row in range(3):
        model.line(
            points[3 * row], points[3 * row + 2],
            fix="pinned", group=None, caption="Support lines",
        )
    for column in range(3):
        model.line(
            points[column], points[6 + column],
            section=sections[column], group=column + 1, caption="Beam lines",
        )

    # Four slab panels, each bounded by the four points of one grid cell. The
    # boundary is a closed loop of points, so bearskin writes the NA/NE pairs.
    for index, (thickness, material) in enumerate(PANELS):
        cell_x, cell_y = index % 2, index // 2
        corner = 3 * cell_y + cell_x
        model.area(
            thickness=thickness,
            material=concretes[material],
            boundary=[
                points[corner],
                points[corner + 1],
                points[corner + 4],
                points[corner + 3],
            ],
            group=11 + index,
        )

    # -- secondary groups ------------------------------------------------
    # Each of these cuts across the mesh in a different way. bearskin writes
    # the SYST REST that re-opens the SOFiMSHC database by itself.
    boxed = model.secondary_group(
        "BXAN",
        title="SBOX selection AND",
        box=BoundingBox(xmin=5.0, xmax=10.0, ymin=5.0, ymax=10.0),
    )
    selected = model.secondary_group(
        "GSEL",
        title="Quads in Group 12 and 14",
        quads_in_group=[12, 14],
    )

    # -- loads -----------------------------------------------------------
    permanent = model.action("G")
    dead = model.load_case(permanent, "area and line loads on BXAN")
    dead.area_load(group=boxed, kind="gravity", value=10.0)
    dead.line_load(group=boxed, value=10.0)

    selected_load = model.load_case(permanent, "area loads on GSEL")
    selected_load.area_load(group=selected, kind="gravity", value=10.0)

    # -- analysis --------------------------------------------------------
    model.analysis_group(selected)
    model.analyse(selected_load)

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
