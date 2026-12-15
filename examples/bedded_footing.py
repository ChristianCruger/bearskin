"""A footing on compression-only bedding, analysed one combination at a time.

No SOFiSTiK example deck does this, so there is nothing to compare it with,
and ``tests/test_bedded_footing.py`` checks it the way the integral bridge
is checked: a clean run, and the load sums ASE prints against a hand
calculation from the constants below.

It is the workflow of a parametric foundation study, in miniature. A slab
4 m by 3 m and 0.5 m thick sits on a bedding that carries no tension and
whose shear is limited by friction. A wall above it delivers unit loads to
the nodes along its axis, a lever arm above the shell plane. Each combination is a
weighted sum of the unit loads, and each is analysed non-linearly in an ASE
run of its own, because a non-linear result is not a sum of parts. MAXIMA
then picks the governing combination result by result, and BEMESS designs
the slab in three cumulative steps: ultimate, then the serviceability check
on top of it.

Half the slab is stiffer than the other -- a zone analysed as a thicker slab,
with the bedding under it left as it is -- which is ``GRP FACS`` and
``FACB`` with three ``GRP2`` factors, from
:func:`~bearskin.model.thickness_factors`. ``GRP FACS`` with ``QU_M`` alone
gets the bending right and the transverse shear wrong.

There are two builds. :func:`build` gives the slab as elements, node by node,
which is what a model needs to load a node by number: the ``NODE ... EZZ``
loads and a combination that copies the self weight in with ``COPY``.
:func:`build_meshed` gives the same slab as a structural area that SOFiMSHC
meshes regularly, with ``MCTL REGM``, and the same unit loads as point loads.

Run it::

    python examples/bedded_footing.py out.dat
"""

from __future__ import annotations

from typing import Callable

from bearskin.cli import main
from bearskin.model import Model, Point, ShellCover, ShellLayer, thickness_factors

HEADER = """A footing on compression-only bedding with friction.
One non-linear analysis per combination, enveloped and designed."""

#: The slab, in metres. Nodes on a 0.5 m grid at z = 0, Z down.
LENGTH = 4.0
WIDTH = 3.0
STEP = 0.5
THICKNESS = 500  # mm

#: The concrete's unit weight, kN/m3, and so the self weight per m2.
UNIT_WEIGHT = 25.0
SELF_WEIGHT = UNIT_WEIGHT * THICKNESS / 1000

#: The bedding: kN/m3, no tension, and a friction coefficient.
BEDDING = 50_000
BEDDING_SHEAR = 20_000
FRICTION = 0.6

#: The stiffer half, x >= 2 m, behaves as a slab RATIO times as thick:
#: membrane and shear grow with the ratio, bending with its cube. Its quads
#: keep THICKNESS, so a design of them designs that section.
RATIO = 1.5

#: The wall: its axis runs across the slab at mid-length, and its unit
#: loads are spread over the nodes on that axis between WALL_ENDS. The
#: totals are in kN; the lever arm is how far above the shell plane the
#: wall delivers them, in metres. A load on a single node would ask BEMESS
#: to design a point under 1500 kN and a moment.
WALL_X = LENGTH / 2
WALL_ENDS = (0.5, 2.5)
LEVER_ARM = 2.0
AXIAL = 1000.0
SHEAR = 500.0

#: The combinations built from the unit loads in ASE: number -> factors on
#: (axial, shear). The self weight goes in with factor 1. In 1001 the
#: resultant lies 1.0 m off centre, outside the middle third of the 4 m
#: slab, so the slab lifts off; its 750 kN of shear stays below friction,
#: 0.6 x 1500 kN.
COMBINATIONS = {1001: (1.35, 1.5), 1002: (1.0, 0.0)}

#: A combination declared in SOFiLOAD directly, as a foundation's reactions
#: are: its own nodal force (x, y, z), plus the self weight copied in.
DIRECT = 1003
DIRECT_FORCE = (-80.0, 0.0, 900.0)

#: Which combinations are designed at which limit state.
ULTIMATE = [1001, DIRECT]
SERVICEABILITY = [1002]


def _materials(model: Model):
    model.code("DIN", "en199X-200X")
    concrete = model.concrete("Slab", grade="C30/37", unit_weight=UNIT_WEIGHT, no=1)
    model.bedding(concrete, normal=BEDDING, tangential=BEDDING_SHEAR,
                  tension_limit=0, friction=FRICTION)
    steel = model.steel("Rebar", grade="B500B", no=9)
    return concrete, steel


def _analyses(model: Model, stiff, cases: dict) -> None:
    """One non-linear run per combination, each in a block of its own."""
    for no, case in cases.items():
        with model.analysis(f"Combination {no}"):
            model.analysis_system("nonlinear", iterations=300)
            # Line search with the tangent stiffness rebuilt every step, so
            # the contact state of the bedding is always the current one.
            # Warning 193, energy convergence at the edge of the contact zone,
            # is not a failure; 191, no equilibrium, stays on.
            model.ase.control(iteration="line_search", tangent_update=True,
                              stiffness_update_every=1, silence_warnings=[193])
            model.analysis_group("all", stiffness_factor=1.0, bedding_factor=1.0)
            thicker = thickness_factors(RATIO)
            model.analysis_group(stiff, stiffness_factor=thicker.stiffness,
                                 bedding_factor=1.0)
            model.group_stiffness_reduction(
                stiff, membrane=thicker.membrane, modulus_x=thicker.modulus,
                modulus_y=thicker.modulus,
            )
            case()


def _envelopes(model: Model) -> None:
    uls = model.nonlinear_envelope(1, cases=ULTIMATE, result_type="fundamental",
                                   base_case=11000, title="ULS envelope")
    sls = model.nonlinear_envelope(2, cases=SERVICEABILITY,
                                   result_type="quasi_permanent",
                                   base_case=13000, title="SLS envelope")
    for envelope in (uls, sls):
        envelope.include(element="quad", forces=["M", "VX", "VY", "N"])
        envelope.include(element="bedding", forces=["P", "PTX", "PTY"])
        envelope.include(element="node", forces=["UZ"])


def _design(model: Model) -> None:
    cover = ShellCover(main=50)
    model.shell_reinforcement(top=cover, bottom=cover, directions=(90, 90))
    model.reinforcement_zone(top=[ShellLayer(diameter=16)],
                             bottom=[ShellLayer(diameter=16)])

    model.bemess.control(task="ultimate", method="layer", distribution=1,
                         shear_avoidance_ratio=0.0, minimum_shear_factor=0.876)
    model.shell_design_load_cases(ULTIMATE)
    with model.analysis("Start from the ULS design", module="BEMESS"):
        model.bemess.control(distribution=2, maximum_of=1)
    with model.analysis("SLS crack width on top of ULS", module="BEMESS"):
        model.bemess.control(task="serviceability", storage="maximum",
                             method="layer", distribution=2)
        model.shell_crack_check(width=0.4)
        model.shell_design_load_cases(SERVICEABILITY)


def build() -> Model:
    """The slab given as elements: SOFiMSHA nodes and quads."""
    model = Model(header=HEADER)
    concrete, steel = _materials(model)

    model.block("SOFIMSHA", "Slab")
    model.element_system("spatial", group_divisor=1000, gravity="+z")
    columns, rows = round(LENGTH / STEP), round(WIDTH / STEP)
    nodes = {
        (i, j): model.node(i * STEP, j * STEP)
        for j in range(rows + 1)
        for i in range(columns + 1)
    }
    groups = {}
    for no, title, side in ((1, "Plain", range(columns // 2)),
                            (2, "Stiff", range(columns // 2, columns))):
        with model.element_group(no, title=title) as group:
            groups[no] = group
            for j in range(rows):
                for i in side:
                    # Local z points down, into the soil.
                    model.quad([nodes[i, j + 1], nodes[i + 1, j + 1],
                                nodes[i + 1, j], nodes[i, j]],
                               material=concrete, reinforcement=steel,
                               thickness=THICKNESS)
    wall = [nodes[i, j] for (i, j) in nodes
            if i * STEP == WALL_X and WALL_ENDS[0] <= j * STEP <= WALL_ENDS[1]]
    share = 1 / len(wall)
    above = Point(0, 0, -LEVER_ARM)

    weight = model.load_case(title="Self weight", no=9)
    for group in groups.values():
        weight.area_load(group=group, value=SELF_WEIGHT)
    axial = model.load_case(title="Unit axial", no=1)
    axial.node_load(wall, force=(0.0, 0.0, AXIAL * share), eccentricity=above)
    shear = model.load_case(title="Unit shear", no=2)
    shear.node_load(wall, force=(SHEAR * share, 0.0, 0.0), eccentricity=above)
    direct = model.load_case(title="Direct combination", no=DIRECT)
    direct.copy(weight, factor=1.0)
    direct.node_load(wall, force=[f * share for f in DIRECT_FORCE],
                     eccentricity=above)

    def combination(no: int, axial_factor: float, shear_factor: float):
        return lambda: model.analyse_case(
            no, of={axial: axial_factor, shear: shear_factor, weight: 1.0})

    cases: dict[int, Callable[[], object]] = {
        no: combination(no, *factors) for no, factors in COMBINATIONS.items()
    }
    cases[DIRECT] = lambda: model.analyse([direct])
    _analyses(model, groups[2], cases)
    _envelopes(model)
    _design(model)
    return model


def build_meshed() -> Model:
    """The same slab as one structural area, meshed regularly by SOFiMSHC."""
    model = Model(header=HEADER)
    concrete, steel = _materials(model)

    model.system("spatial", group_divisor=1000, gravity="+z")
    model.sofimshc.control(meshing="beams_and_shells", element_size=STEP)
    corners = [model.point(0, 0), model.point(LENGTH, 0),
               model.point(LENGTH, WIDTH), model.point(0, WIDTH)]
    slab = model.area(boundary=model.lines(corners, closed=True),
                      thickness=THICKNESS, material=concrete,
                      reinforcement=steel, group=1, meshing="regular")

    weight = model.load_case(title="Self weight", no=9)
    weight.area_load(slab, value=SELF_WEIGHT)
    axial = model.load_case(title="Unit axial", no=1)
    axial.point_load(None, "global_z", AXIAL, at=Point(WALL_X, WIDTH / 2))

    with model.analysis("Combination 1002"):
        model.analysis_system("nonlinear", iterations=300)
        model.analyse_case(1002, of={axial: 1.0, weight: 1.0})
    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
