"""Rebuild bemess2_punching_check.dat with bearskin.

The shell-design reference model. It ships with SOFiSTiK 2027 as
``bemess.dat/english/bemess2_punching_check.dat``: a 3 m square flat slab on
one central column, loaded along its four edges, and checked for punching
shear to EN 1992-1-1 6.4. It is the German Betonverein example 4, which is why
the concrete carries no unit weight and the longitudinal reinforcement ratio is
fixed at 1.66 %.

It is the first model here that designs a shell rather than a beam, and it
exercises the whole BEMESS facade: ``model.bemess.control`` and ``report`` for
``CTRL`` and ``ECHO``, :meth:`~bearskin.model.Model.shell_reinforcement` for
``GEOM`` and ``DIRE``, :meth:`~bearskin.model.Model.reinforcement_zone` for
``PARA``, :meth:`~bearskin.model.Model.punching_check` for ``PUNC`` and
:meth:`~bearskin.model.Model.shell_design_load_cases` for ``LC``.

**The mesh is not the original's, on purpose.** The reference deck builds its
slab with SOFiMSHA element input -- four corner nodes and one ``QUAD - 101 102
103 104 M 10 N 10`` -- and layer 3 does not write a SOFiMSHA mesh generator.
This rebuild gives the same slab as a structural area and lets SOFiMSHC mesh
it at the same 0.3 m element size. The punching check follows the geometry of
the column and the reaction it carries, not the mesh, so the comparison still
holds. ``tests/test_punching.py`` says what that does and does not prove.

Four other things the original does that this rebuild leaves out, each
deliberate:

* the ``TEMPLATE`` block of stored constants. They are the slab dimensions,
  and here they are Python constants at the top of this file;
* the ``WING`` plot block, which draws three pictures and computes nothing;
* the ``+sys del`` line that cleans the working folder afterwards;
* the second BEMESS block. The original defines the design parameters in one
  run and designs in another, because that is how the SSD task dialogue writes
  them. One block holds both, and :meth:`~bearskin.model.Model.analysis` is
  there if a model ever needs two.

It needs no ``model.add()`` escape into layer 2.

See ``tests/test_punching.py``.

Run it::

    python examples/punching_check.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import Model, ShellCover, ShellLayer

HEADER = """EC2 punching check of a flat slab on one central column.
Rebuilt from bemess.dat/english/bemess2_punching_check.dat."""

#: Side of the square slab, in metres.
SPAN = 3.00

#: Overall slab thickness and effective depth, in millimetres.
THICKNESS = 240
EFFECTIVE_DEPTH = 190

#: Side of the square column, in millimetres.
COLUMN = 450

#: Column load in the ultimate limit state, in kN. The four edge loads add up
#: to it, and the column reaction is what the punching check is made for.
LOAD = 809.0

#: Longitudinal reinforcement ratio the check is made with, in percent. The
#: Betonverein example fixes it rather than letting the design find it.
LONGITUDINAL_RATIO = 1.66

#: Bar diameter of every layer, in millimetres.
BAR = 10

#: Longest element edge, in metres. The original divides each 3 m side into
#: ten, so this matches it.
MESH_SIZE = SPAN / 10


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials --------------------------------------------------------
    # The concrete has no unit weight, so the self weight of the slab over the
    # column does not reduce the 809 kN the check is made for. That is the
    # reference deck's own trick, and its comment says so.
    model.code("DIN", "en199X-200X")
    concrete = model.concrete(grade="C35/45", unit_weight=0, no=1)
    model.steel(grade="S500", no=2)

    # -- the slab ---------------------------------------------------------
    # A girder grid: the slab bends out of its own plane and nothing acts in
    # it. The column is a structural point inside the area, fully fixed, and
    # SOFiMSHC meshes a node onto it.
    # Z points down, so the PZZ edge load pushes the slab down onto the
    # column. The original states no gravity and gets the same by default.
    model.system("girder_grid", group_divisor=1000, gravity="+z")
    model.sofimshc.control(meshing="beams_and_shells", element_size=MESH_SIZE)

    half = SPAN / 2
    corners = [
        model.point(x=-half, y=-half),
        model.point(x=-half, y=half),
        model.point(x=half, y=half),
        model.point(x=half, y=-half),
    ]
    edges = model.lines(corners, closed=True)
    model.point(x=0, y=0, fix="fixed")
    model.area(
        thickness=THICKNESS,
        material=concrete,
        boundary=edges,
        group=0,
    )

    # -- the loading ------------------------------------------------------
    # Each edge carries a quarter of the column load, as a free line load
    # between its two corner points. Four of them add up to LOAD.
    edge_load = LOAD / SPAN / 4
    loading = model.load_case(title="Edge loads", no=901)
    for index, start in enumerate(corners):
        end = corners[(index + 1) % len(corners)]
        loading.line_load(kind="global_z", value=edge_load, start=start, end=end)

    # -- the analysis -----------------------------------------------------
    ultimate = model.analyse_case(9, of=[loading], title="ULS", dlz=0)

    # -- the design -------------------------------------------------------
    # The mesh sits 50 mm below each face, which is the overall thickness less
    # the effective depth. The transverse layer is 0.01 mm inside the main
    # one: the reference deck puts the two courses at the same depth, and 0.01
    # is how it says so without writing a zero.
    cover = ShellCover(main=THICKNESS - EFFECTIVE_DEPTH, transverse=0.01)
    model.bemess.report(punching="extra")
    model.bemess.control(task="ultimate")
    model.shell_reinforcement(top=cover, bottom=cover, directions=(0, 0))
    model.reinforcement_zone(top=[ShellLayer(diameter=BAR)])
    model.punching_check(
        diameter=COLUMN,
        width=COLUMN,
        longitudinal_ratio=LONGITUDINAL_RATIO,
    )
    model.shell_design_load_cases(ultimate)

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
