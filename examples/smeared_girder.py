"""Rebuild bric_smeared_cracked_girder.dat with bearskin.

A two-span reinforced concrete girder built of solid elements, analysed with
the concrete cracking and its reinforcement smeared through the solids. It
ships with SOFiSTiK 2027 as ``ase.dat/english/bric/bric_smeared_cracked_girder.dat``.
The girder is 0.80 m square and 20.60 m long, on three supports 10 m apart,
and carries 50 kN/m along its top face as well as its own weight.

Three things make it the first model here that cracks in three dimensions:

* **a non-linear material law.** The solids are not ``CONC``: they are a
  :meth:`~bearskin.model.Model.material` with the elastic constants of a
  C30 at serviceability, and a :class:`~bearskin.model.Lade` law that gives
  it a tensile strength of 2.03 N/mm2 and a softening branch after it;
* **reinforcement that is not elements.** BEMESS's ``PARA`` gives every group
  of solids an area of steel per square metre in each of the three global
  directions: the longitudinal bars, the transverse bars and the stirrups.
  ASE reads it in the non-linear run, and the cracked solids carry their
  tension in it. Nothing designs it; the areas come from the drawing;
* **two analyses of one load.** A linear run first, then a non-linear one
  with ``SYST NMAT YES``, both of the same load case copied with ``LCC``.

The cross section is three bands each way -- a 0.14 m edge, a 0.52 m core,
a 0.14 m edge -- so the solids fall into nine groups per zone along the
girder, and each zone has its own reinforcement. The groups are numbered as
the original numbers them, because the reinforcement table names them:
group 48 is the middle of the bottom layer in the span.

The mesh is the original's coarse one, given element by element: 1152 solids
on a lattice of 33 x 7 x 7 nodes. Set ``FINE`` for the original's fine one. Two skins of 1 mm quads with no stiffness
lie over the top and down one side; the load goes on the top one.

Things the original writes and this rebuild leaves out, each deliberate:

* ``SREC`` and three ``SCIT`` cross sections, which no element uses, and the
  ``STEE`` they name;
* ``ACT G`` and ``ACT Q``, which no load case belongs to;
* the German group titles, which are English here;
* the ``<TEXT>`` block, the commented-out ``WING`` plot and the ``+sys``
  clean-up at the end.

``tests/test_smeared_girder.py`` shows that none of them changes a result.

**The cracked run ends in warning 191, and the original's does not.** Its
post-iteration reaches the 2 kN tolerance in step 56, at 1.967 kN;
in this rebuild, numbered differently, the residual stays above it for 90
steps. The order of the equations decides that, not the model: every
displacement still agrees to 0.01 mm. The test says how that was shown.

It needs no ``model.add()`` escape into layer 2.

Run it::

    python examples/smeared_girder.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import (
    ElementGroup,
    Lade,
    Model,
    NodeRef,
    Point,
    ShellLayer,
)

HEADER = """Two-span girder of solids, cracked, with smeared reinforcement.
Rebuilt from ase.dat/english/bric/bric_smeared_cracked_girder.dat."""

#: The original's switch between its coarse mesh and its fine one.
FINE = False

#: The cross section, in metres, as bands across y and down z. Z points
#: down, so z = 0 is the top face. Each band is (start, end, divisions on
#: the coarse mesh, divisions on the fine one).
EDGE = 0.14
WIDTH = 0.80
BANDS = [(0.0, EDGE, 1, 2), (EDGE, WIDTH - EDGE, 4, 8), (WIDTH - EDGE, WIDTH, 1, 2)]

#: The zones along the girder: where each starts and ends, its divisions
#: on the two meshes, and the first group number of its nine.
END_DIAPHRAGM, END_SUPPORT, END_SHEAR, SPAN, MID_SHEAR = 10, 20, 30, 40, 50
SEGMENTS = [
    (0.00, 0.10, 1, 1, END_DIAPHRAGM),
    (0.10, 0.30, 1, 1, END_SUPPORT),
    (0.30, 2.30, 4, 4, END_SHEAR),
    (2.30, 8.30, 6, 12, SPAN),
    (8.30, 10.30, 4, 8, MID_SHEAR),
    (10.30, 12.30, 4, 8, MID_SHEAR),
    (12.30, 18.30, 6, 12, SPAN),
    (18.30, 20.30, 4, 4, END_SHEAR),
    (20.30, 20.50, 1, 1, END_SUPPORT),
    (20.50, 20.60, 1, 1, END_DIAPHRAGM),
]
TITLES = {
    END_DIAPHRAGM: "End diaphragm",
    END_SUPPORT: "End, over the support",
    END_SHEAR: "Shear zone, end support",
    SPAN: "Span",
    MID_SHEAR: "Shear zone, middle support",
}

#: The supports, at x. Each holds the bottom of the girder vertically at the
#: four nodes the original typed -- the edges of the three bands -- and not at
#: the nodes its mesh generator put between them. The first also holds the
#: girder along and across, and the last across.
SUPPORTS = [0.30, 10.30, 20.30]
HELD_AT_Y = [0.0, EDGE, WIDTH - EDGE, WIDTH]

#: 50 kN/m along the girder, spread over the top face.
LINE_LOAD = 50.0

#: The concrete of the solids: C30 at serviceability, with the mean
#: strength and the lower tensile fractile the original's title names.
CONCRETE = "LADE C30 SLS fcm 38 fctk 2.03"
LAW = Lade(
    eta1=89855e3, exponent=2.0, tensile_strength=2.028, eta2=50,
    failure_strain=0.2,
)

#: The smeared reinforcement, in cm2 per m2 of cross section, of the bars
#: along x, across y and the stirrups along z. A band of 0.14 m holding
#: seven bars of 28 mm across the 0.80 m width is 402.2 cm2/m2; stirrups of
#: 20 mm at 150 mm are 148.5. The original works each out in a comment.
#: Each zone gives its top, middle-edge, core and bottom groups.
STIRRUPS_CLOSE, STIRRUPS_WIDE, SIDE_BARS, NOMINAL = 148.5, 74.3, 18.7, 10
REINFORCEMENT = {
    END_DIAPHRAGM: {
        "top": (196.2, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
        "edge": (STIRRUPS_CLOSE, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
        "core": (STIRRUPS_CLOSE, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
        "bottom": (402.2, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
    },
    END_SUPPORT: {
        "top": (196.2, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
        "edge": (STIRRUPS_WIDE, NOMINAL, STIRRUPS_WIDE),
        "core": (0, 0, 0),
        "bottom": (402.2, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
    },
    END_SHEAR: {
        "top": (196.2, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
        "edge": (SIDE_BARS, NOMINAL, STIRRUPS_WIDE),
        "core": (0, 0, 0),
        "bottom": (402.2, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
    },
    SPAN: {
        "top": (STIRRUPS_WIDE, STIRRUPS_WIDE, STIRRUPS_WIDE),
        "edge": (SIDE_BARS, NOMINAL, STIRRUPS_WIDE),
        "core": (0, 0, 0),
        "bottom": (402.2, STIRRUPS_WIDE, STIRRUPS_WIDE),
    },
    MID_SHEAR: {
        "top": (659.7, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
        "edge": (SIDE_BARS, NOMINAL, STIRRUPS_WIDE),
        "core": (0, 0, 0),
        "bottom": (402.2, STIRRUPS_CLOSE, STIRRUPS_CLOSE),
    },
}
#: Bar diameters, in mm: 28 for the main bars, 20 for everything else.
MAIN_BAR, BAR = 28, 20

Index = tuple[int, int, int]


def _stations(segments: list[tuple[float, float, int]]) -> list[float]:
    """The coordinates of the node planes, from (start, end, divisions)."""
    out = [segments[0][0]]
    for start, end, divisions in segments:
        out += [round(start + (end - start) * i / divisions, 9)
                for i in range(1, divisions + 1)]
    return out


def _band_of(cell: int, divisions: list[int]) -> int:
    """Which segment the cell numbered ``cell`` lies in."""
    for band, count in enumerate(divisions):
        if cell < count:
            return band
        cell -= count
    raise IndexError(cell)


def _layers(bars: tuple[float, float, float], main: int) -> list[ShellLayer]:
    along, across, stirrups = bars
    return [
        ShellLayer(diameter=main, minimum_area=along),
        ShellLayer(diameter=BAR, minimum_area=across),
        ShellLayer(diameter=BAR, minimum_area=stirrups),
    ]


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials --------------------------------------------------------
    model.code("NF", "en199X-200X")
    model.aqua.report(materials="full", sections="full")
    # The skins are CONC; the solids are the elastic constants and a law.
    skin = model.concrete(grade="C30/37")
    concrete = model.material(CONCRETE, modulus=33000, poisson=0.2)
    model.material_law(concrete, LAW)

    # -- the lattice ------------------------------------------------------
    model.block("SOFIMSHA", "Bric")
    model.element_system("spatial", group_divisor=10000, gravity="+z")

    along = [(start, end, fine if FINE else coarse)
             for start, end, coarse, fine, _ in SEGMENTS]
    bands = [(start, end, fine if FINE else coarse)
             for start, end, coarse, fine in BANDS]
    xs, across = _stations(along), _stations(bands)
    along_divisions = [divisions for _, _, divisions in along]
    band_divisions = [divisions for _, _, divisions in bands]

    def fixity(x: float, y: float, z: float) -> list[str] | None:
        if z != WIDTH or x not in SUPPORTS or y not in HELD_AT_Y:
            return None
        if y == WIDTH and x == SUPPORTS[0]:
            return ["ux", "uy", "uz"]
        if y == WIDTH and x == SUPPORTS[-1]:
            return ["uy", "uz"]
        return ["uz"]

    nodes: dict[Index, NodeRef] = {}
    for i, x in enumerate(xs):
        for k, z in enumerate(across):
            for j, y in enumerate(across):
                nodes[i, j, k] = model.node(x, y, z, fix=fixity(x, y, z))

    # -- the solids, nine groups per zone ---------------------------------
    # The corners go as the original's BRIC does: across, along, back, then
    # the same four a layer down.
    def corners(i: int, j: int, k: int) -> list[NodeRef]:
        face = [(i, j, k), (i, j + 1, k), (i + 1, j + 1, k), (i + 1, j, k)]
        return [nodes[a, b, c] for a, b, c in face] + [
            nodes[a, b, c + 1] for a, b, c in face
        ]

    cells: dict[int, list[Index]] = {}
    for i in range(len(xs) - 1):
        zone = SEGMENTS[_band_of(i, along_divisions)][4]
        for k in range(len(across) - 1):
            for j in range(len(across) - 1):
                layer = _band_of(k, band_divisions)
                column = _band_of(j, band_divisions)
                cells.setdefault(zone + 3 * layer + column + 1, []).append((i, j, k))

    groups: dict[int, ElementGroup] = {}
    for number in sorted(cells):
        groups[number] = model.element_group(
            number, title=TITLES[number // 10 * 10], caption=None
        )
        for cell in cells[number]:
            model.brick(corners(*cell), material=concrete, caption=None)

    # -- the skins --------------------------------------------------------
    # 1 mm, no stiffness: one over the top face, to carry the load, and one
    # down the side at y = 0.80, as the original has it.
    top_skin = model.element_group(98, title="Top skin", caption=None)
    for i in range(len(xs) - 1):
        for j in range(len(across) - 1):
            model.quad(corners(i, j, 0)[:4], material=skin, thickness=1,
                       stiffness="none", caption=None)
    model.element_group(99, title="Side skin", caption=None)
    side = len(across) - 1
    for i in range(len(xs) - 1):
        for k in range(len(across) - 1):
            model.quad(
                [nodes[i, side, k], nodes[i + 1, side, k],
                 nodes[i + 1, side, k + 1], nodes[i, side, k + 1]],
                material=skin, thickness=1, stiffness="none", caption=None,
            )

    # -- the load ---------------------------------------------------------
    load = model.load_case(title="Line load on the top", no=901)
    load.quad_load(group=top_skin, value=LINE_LOAD / WIDTH)

    # -- a linear analysis ------------------------------------------------
    model.ase.control(solver="parallel_sparse")
    model.analyse_case(101, of=[load], title="Linear", dead_load_factor=1.0)

    # -- the smeared reinforcement ----------------------------------------
    # The three bar directions are the global axes.
    model.volume_reinforcement(directions=(0, 0))
    model.reinforcement_zone(top=_layers((NOMINAL, NOMINAL, NOMINAL), BAR))
    for zone, bars in REINFORCEMENT.items():
        g = [groups[zone + n] for n in range(1, 10)]
        model.reinforcement_zone(groups=g[0:3], top=_layers(bars["top"], MAIN_BAR))
        if bars["edge"] == bars["core"]:
            model.reinforcement_zone(groups=g[3:6], top=_layers(bars["edge"], BAR))
        else:
            model.reinforcement_zone(groups=g[3], top=_layers(bars["edge"], BAR))
            model.reinforcement_zone(groups=g[4], top=_layers(bars["core"], BAR))
            model.reinforcement_zone(groups=g[5], top=_layers(bars["edge"], BAR))
        model.reinforcement_zone(groups=g[6:9], top=_layers(bars["bottom"], MAIN_BAR))

    # -- the same load, cracked -------------------------------------------
    with model.analysis("Cracked, smeared reinforcement"):
        model.ase.report(residuals="no")
        model.ase.control(tension_stiffening_strength=2.7)
        model.analysis_system(
            "nonlinear", nonlinear_material=True, tolerance=-2.0,
            post_iteration=True,
        )
        model.analyse_case(501, of=[load], title="Cracked",
                           dead_load_factor=1.0)

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
