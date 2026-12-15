"""Rebuild decreator_06_volume_elements.dat with bearskin.

Two simply supported beams of solid elements, side by side, each turned into
a design element by DECREATOR and designed by AQB. It ships with SOFiSTiK 2027
as ``decreator.dat/decreator_06_volume_elements.dat``. Both beams are 8 m
long, 1.0 m wide and 1.6 m deep, carry 5 kN/m3 through their whole volume,
and are held along the mid-height line of each end face: pinned at x = 0,
vertically at x = 8.

The two beams differ only in how they are meshed, which is the point of the
example:

* **Beam 10** is tetrahedra. Here it is a structural volume -- eight
  structural areas closing round it, ``SVO`` and ``SVOB`` -- that SOFiMSHC
  meshes at 0.2 m.
* **Beam 20** is hexahedra, 6 x 67 x 6 of them, given element by element with
  :func:`~bearskin.model.brick_grid` and :meth:`~bearskin.model.Model.brick`.
  SOFiMSHA adds them to the mesh SOFiMSHC built, and ``Model`` writes the
  ``SYST REST`` that keeps that mesh.

A solid has no structural line along its axis, so each design element runs
along a :class:`~bearskin.model.StraightLine` between two points instead.
DECREATOR integrates the stresses of the solids over each cross section into
beam forces, from the Gauss points, and AQB designs the sections.

**Beam 10 is not the original's mesh, on purpose.** The reference deck builds
its tetrahedra in SOFiMSHA: six helper surfaces triangulated with ``UMSH TYPE
TRI``, then ``UMSH TYPE TET`` over them, every surface named by the numbers of
its corner nodes. The manual offers the SOFiMSHC structural volume for the
same job, and that is the form layer 3 writes. A free tetrahedral mesh is not
symmetric, and its integrated forces carry noise -- the original prints an
axial force of -3.16 kN at the support of a beam that carries none -- so the
two meshes give different noise. ``tests/test_volume_beam.py`` compares beam
20 with the original and beam 10 with the statics, and says why.

**Beam 20 is the original's mesh.** Same corners, same divisions, so its
forces and its design agree with the original to the printed digit.

Three things the original does that this rebuild leaves out, each deliberate:

* ``ECHO SPLT FULL``, which draws the section of every design section and
  computes nothing;
* ``UNIT 5`` and ``UNIT 0``, which change the units of the printout only;
* the ``LET#`` constants, which are Python constants here.

It needs no ``model.add()`` escape into layer 2.

Run it::

    python examples/volume_beam.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import (
    BoundingBox,
    IntegrationBox,
    Model,
    Point,
    StraightLine,
    brick_grid,
    design_section,
)
from bearskin.settings import Support

HEADER = """Two beams of solid elements, integrated into design elements.
Rebuilt from decreator.dat/decreator_06_volume_elements.dat."""

#: Each beam, in metres. Z points down, so the top face is at z = 0 and the
#: soffit at z = -1.6.
SPAN = 8.0
WIDTH = 1.0
DEPTH = 1.6

#: Where the second beam starts, along global y.
OFFSET = 5.0

#: The volume load, in kN/m3, along global +z: down.
LOAD = 5.0

#: Longest element edge of the tetrahedral mesh, in metres.
MESH_SIZE = 0.2

#: Hexahedra of the second beam: through the depth, along the span, across.
DIVISIONS = (6, 67, 6)

#: Spacing of DECREATOR's design sections along each beam, in metres.
STEP = 0.5

#: The second beam's nodes are numbered from here, clear of the mesh
#: SOFiMSHC numbers from 1.
BRICK_NODES = 100001


def _tetrahedral_beam(model: Model, concrete) -> None:
    """Beam 10: a structural volume SOFiMSHC meshes with tetrahedra."""
    mid = -DEPTH / 2

    def corner(x: float, y: float, z: float):
        return model.point(x=x, y=y, z=z)

    # The two end faces are cut at mid-height, because the support runs
    # along that line and a structural line must bound an area to carry it.
    ends = {}
    for x in (0.0, SPAN):
        ends[x] = {
            (y, z): corner(x, y, z) for y in (0.0, WIDTH) for z in (0.0, mid, -DEPTH)
        }
    a, b = ends[0.0], ends[SPAN]

    # Two areas that meet share the structural line between them, or the
    # surfaces do not close into one shell. So an edge is made once, the
    # first time an area asks for it, and found again after that.
    lines: dict = {}

    def edge(p, q, fix=None):
        key = frozenset((p.no, q.no))
        if key not in lines:
            lines[key] = model.line(p, q, fix=fix)
        return lines[key]

    areas = []
    for e, fix in ((a, "pinned"), (b, ["uz"])):
        edge(e[0.0, mid], e[WIDTH, mid], fix=fix)
        for upper, lower in ((0.0, mid), (mid, -DEPTH)):
            areas.append(model.area(boundary=[
                edge(e[0.0, upper], e[WIDTH, upper]),
                edge(e[WIDTH, upper], e[WIDTH, lower]),
                edge(e[WIDTH, lower], e[0.0, lower]),
                edge(e[0.0, lower], e[0.0, upper]),
            ]))

    # The long faces. Each side has the end faces' two half-height edges at
    # its ends, so it is bounded by six lines.
    for y in (0.0, WIDTH):
        areas.append(model.area(boundary=[
            edge(a[y, 0.0], b[y, 0.0]),
            edge(b[y, 0.0], b[y, mid]),
            edge(b[y, mid], b[y, -DEPTH]),
            edge(b[y, -DEPTH], a[y, -DEPTH]),
            edge(a[y, -DEPTH], a[y, mid]),
            edge(a[y, mid], a[y, 0.0]),
        ]))
    for z in (0.0, -DEPTH):
        areas.append(model.area(boundary=[
            edge(a[0.0, z], b[0.0, z]),
            edge(b[0.0, z], b[WIDTH, z]),
            edge(b[WIDTH, z], a[WIDTH, z]),
            edge(a[WIDTH, z], a[0.0, z]),
        ]))

    model.volume(boundary=areas, material=concrete, group=1)


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials --------------------------------------------------------
    model.code("din", "en199x-200x")
    concrete = model.concrete(grade="C30/37", no=1)
    steel = model.steel(grade="B500A", no=2)
    section = model.section(height=1600, width=1000, material=concrete, rebar=steel)

    # -- beam 10, of tetrahedra -------------------------------------------
    # Z points down, as the original says with GDIR POSZ.
    model.system("spatial", group_divisor=100000, gravity="+z")
    model.sofimshc.control(meshing="beams_shells_and_volumes", element_size=MESH_SIZE)
    _tetrahedral_beam(model, concrete)

    # -- beam 20, of hexahedra --------------------------------------------
    # The corners in the order BRIC reads them, as the original gives them:
    # down the near end, along the near side, back up, then the same four on
    # the far side. So the first division is through the depth, the second
    # along the span and the third across.
    model.block("SOFIMSHA", "Solid elements")
    near = [Point(0, OFFSET), Point(0, OFFSET, -DEPTH),
            Point(SPAN, OFFSET, -DEPTH), Point(SPAN, OFFSET)]
    far = [Point(p.x, OFFSET + WIDTH, p.z) for p in near]
    grid = brick_grid(near + far, DIVISIONS)

    # Held along the mid-height line of each end face, as beam 10 is.
    def held(xyz: tuple[float, float, float]) -> Support | None:
        x, _, z = xyz
        if z != -DEPTH / 2:
            return None
        return {0.0: "pinned", SPAN: ["uz"]}.get(x)

    with model.numbers_from(node=BRICK_NODES):
        nodes = {
            at: model.node(point, fix=held(grid.coordinates[at]))
            for at, point in grid.points.items()
        }
    hexahedra = model.element_group(2)
    for cell in grid.cells():
        model.brick([nodes[at] for at in cell], material=concrete)

    # -- the loading ------------------------------------------------------
    variable = model.action("Q")
    loading = model.load_case(variable, "", no=1)
    loading.brick_load(group=[1, hexahedra], kind="global_z", value=LOAD)

    # -- the analysis -----------------------------------------------------
    model.analyse()

    # -- the design elements ----------------------------------------------
    # Each runs along the mid-height of its beam, with its local z down. The
    # tetrahedral one integrates what lies within 1 m of its axis; the
    # hexahedral one takes every element of its group.
    model.decreator.report(design_lines="yes", forces="yes")
    model.decreator.control(gauss_points=True)
    middle = [design_section(0.0, ref="MID")]
    axis = -DEPTH / 2
    tetrahedra = model.design_line(
        StraightLine(Point(0, WIDTH / 2, axis), Point(SPAN, WIDTH / 2, axis), (0, 0, 1)),
        step=STEP,
        section=section,
        positions=middle,
        integration=IntegrationBox(BoundingBox(ymin=-1, ymax=1, zmin=-1, zmax=1)),
        no=10,
    )
    y = OFFSET + WIDTH / 2
    bricks = model.design_line(
        StraightLine(Point(0, y, axis), Point(SPAN, y, axis), (0, 0, 1)),
        step=STEP,
        section=section,
        positions=middle,
        integration=IntegrationBox(groups=[hexahedra]),
        no=20,
    )
    model.design_load_cases()

    # -- the design -------------------------------------------------------
    model.section_design([tetrahedra, bricks], cases=loading)

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
