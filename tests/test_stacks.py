"""bearskin.stacks: a stack of solids, integrated through its depth into shell forces.

**What it proves.** The integration, on stacks small enough to work out by
hand: a uniform stress is a membrane force and no moment, a linear one the
exact moment, a parabolic shear the exact shear force -- on uneven layers,
whichever natural direction of the brick is vertical, and on a stack with a
sloping face. Then, against a run of ``examples/brick_cantilever.py``: the
order of the Gauss points in ``CBRIC_STR.SG``, found again by fitting, and
the shell forces of every cell of a cantilever against its statics, for
bricks the deck gave right-handed and left-handed.

**What it does not prove.** That the forces agree with the QUAD forces of
a shell model of the same structure, sign for sign. That is
``tests/test_stack_shell.py``.
"""

from __future__ import annotations

import itertools
import math

import pytest

np = pytest.importorskip("numpy")

from bearskin.stacks import (  # noqa: E402
    FORCES, GAUSS_POINTS, Stacks, envelope, integrate, plot,
)

#: Corners in natural coordinates, in the order CBRIC.NODE stores them.
NATURAL = np.array([
    (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
    (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
], dtype=float)


def column(levels, *, width=1.0, vertical="zeta", slope=0.0):
    """A stack of one brick per layer between the given Z levels, as nodes
    and elements. vertical is the natural direction that runs along Z, and
    corner 5 lies at lower Z than corner 1 when it is zeta, as SOFiSTiK
    stores a brick. slope tilts the highest face: dz = slope * x."""
    nodes, elements = {}, {}
    for k, (z0, z1) in enumerate(zip(levels, levels[1:])):
        corners = []
        for xi, eta, zeta in NATURAL:
            a, b, c = {"zeta": (xi, eta, -zeta), "xi": (eta, zeta, xi), "eta": (zeta, xi, eta)}[vertical]
            x, y = width * (a + 1) / 2, width * (b + 1) / 2
            z = z0 if c < 0 else z1
            if c > 0 and k == len(levels) - 2:
                z += slope * x
            no = len(nodes) + 1
            nodes[no] = (x, y, z)
            corners.append(no)
        elements[k + 1] = tuple(corners)
    _share_nodes(nodes, elements)
    return nodes, elements


def _share_nodes(nodes, elements):
    """Merge coincident nodes, so that two bricks share their common face."""
    first = {}
    for no, xyz in list(nodes.items()):
        first.setdefault(tuple(round(c, 9) for c in xyz), no)
    for e, corners in elements.items():
        elements[e] = tuple(first[tuple(round(c, 9) for c in nodes[n])] for n in corners)


def stresses(nodes, elements, field):
    """The stress field(x, y, z) at the Gauss points of every element."""
    out = {}
    shape = np.prod(1 + NATURAL[None] * GAUSS_POINTS[:, None, :], axis=2) / 8
    for e, corners in elements.items():
        xyz = shape @ np.array([nodes[n] for n in corners])
        out[e] = np.array([field(*p) for p in xyz])
    return out


def stress(sx=0.0, sxy=0.0, sxz=0.0):
    def at(x, y, z):
        value = lambda f: f(z) if callable(f) else f  # noqa: E731
        return (value(sx), 0.0, 0.0, value(sxy), value(sxz), 0.0)
    return at


def forces_of(levels, field, **geometry):
    nodes, elements = column(levels, **geometry)
    (one,) = integrate(nodes, elements, stresses(nodes, elements, field)).forces
    return dict(zip(FORCES, one))


UNEVEN = [0.0, 0.1, 0.3, 0.45, 0.8]


# -- the integral ---------------------------------------------------------------


@pytest.mark.parametrize("vertical", ["zeta", "xi", "eta"])
def test_a_uniform_stress_is_a_membrane_force_without_moment(vertical):
    forces = forces_of(UNEVEN, stress(sx=1000.0, sxy=50.0), vertical=vertical)
    assert forces["nxx"] == pytest.approx(800.0)
    assert forces["nxy"] == pytest.approx(40.0)
    assert forces["mxx"] == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("vertical", ["zeta", "xi", "eta"])
def test_a_linear_stress_gives_the_exact_moment_on_uneven_layers(vertical):
    t, moment = 0.8, 120.0
    field = stress(sx=lambda z: moment * (z - t / 2) / (t**3 / 12))
    forces = forces_of(UNEVEN, field, vertical=vertical)
    assert forces["mxx"] == pytest.approx(moment)   # tension on the +Z face is positive
    assert forces["nxx"] == pytest.approx(0.0, abs=1e-9)


def test_a_parabolic_shear_gives_the_shear_force():
    t, shear = 0.6, 300.0
    field = stress(sxz=lambda z: 1.5 * shear / t * (1 - ((z - t / 2) / (t / 2)) ** 2))
    forces = forces_of(list(np.linspace(0.0, t, 5)), field)
    assert forces["vx"] == pytest.approx(shear)


def test_the_order_of_the_gauss_points_matters_inside_a_layer():
    # One brick through the depth: the whole moment is in its Gauss points,
    # so reading them upside down gives the moment with the wrong sign.
    t = 0.5
    nodes, elements = column([0.0, t])
    gauss = stresses(nodes, elements, stress(sx=lambda z: (z - t / 2) / (t**3 / 12)))
    right = integrate(nodes, elements, gauss).force("mxx")[0]
    flipped = {e: g[[i ^ 1 for i in range(8)]] for e, g in gauss.items()}
    assert right == pytest.approx(1.0)
    assert integrate(nodes, elements, flipped).force("mxx")[0] == pytest.approx(-1.0)


def test_a_sloping_face_gives_the_mean_over_the_cell():
    # The top face rises from 0.4 to 0.6 m across the cell: a uniform stress
    # integrates to the mean thickness, 0.5 m.
    forces = forces_of([0.0, 0.2, 0.4], stress(sx=10.0), slope=0.2)
    assert forces["nxx"] == pytest.approx(5.0)


def test_the_stacks_report_their_geometry():
    nodes, elements = column(UNEVEN, width=2.0)
    stacks = integrate(nodes, elements, stresses(nodes, elements, stress()), case=7)
    assert len(stacks) == 1
    assert stacks.elements == ((1, 2, 3, 4),)
    assert stacks.z_min[0] == 0.0 and stacks.z_max[0] == pytest.approx(0.8)
    assert stacks.thickness[0] == pytest.approx(0.8)
    assert tuple(stacks.centres[0]) == pytest.approx((1.0, 1.0))
    frame = stacks.frame()
    assert list(frame.columns[-8:]) == list(FORCES)
    assert frame.attrs["units"]["mxx"] == "kNm/m"


# -- what is not a stack ---------------------------------------------------------


def test_a_tetrahedron_is_skipped_and_listed():
    nodes, elements = column([0.0, 0.5])
    elements[9] = (1, 2, 3, 0, 5, 5, 5, 5)
    stacks = integrate(nodes, elements, stresses(nodes, {1: elements[1]}, stress()))
    assert stacks.skipped == (9,)


def test_a_leaning_brick_raises():
    nodes, elements = column([0.0, 0.5])
    for n in elements[1][:4]:   # the face at the higher Z
        x, y, z = nodes[n]
        nodes[n] = (x + 0.1, y, z)
    with pytest.raises(ValueError, match="not a vertical prism"):
        integrate(nodes, elements, stresses(nodes, elements, stress()))


def test_two_bricks_in_one_place_raise():
    nodes, elements = column([0.0, 0.5])
    elements[2] = elements[1]
    with pytest.raises(ValueError, match="do not touch"):
        integrate(nodes, elements, stresses(nodes, elements, stress()))


def test_a_plan_grid_that_changes_between_layers_raises():
    # A brick of half the width on top of a whole one: each would be a
    # stack of one layer, and each shell force half the truth.
    nodes, elements = column([0.0, 0.5])
    upper_nodes, upper = column([0.5, 1.0], width=0.5)
    for no, xyz in upper_nodes.items():
        nodes[100 + no] = xyz
    elements[2] = tuple(100 + n for n in upper[1])
    _share_nodes(nodes, elements)
    with pytest.raises(ValueError, match="overlap in plan"):
        integrate(nodes, elements, stresses(nodes, elements, stress()))


def test_cells_offset_by_half_a_cell_raise():
    # Each centre lies on the other's edge, not inside it, so a test of the
    # centres alone lets the two through as stacks of half the depth.
    nodes, elements = column([0.0, 0.5])
    upper_nodes, upper = column([0.5, 1.0])
    for no, (x, y, z) in upper_nodes.items():
        nodes[100 + no] = (x + 0.5, y, z)
    elements[2] = tuple(100 + n for n in upper[1])
    _share_nodes(nodes, elements)
    with pytest.raises(ValueError, match="overlap in plan"):
        integrate(nodes, elements, stresses(nodes, elements, stress()))


def test_faces_with_the_same_mean_and_different_slopes_raise():
    # The lower brick's top face falls along x and the upper brick's bottom
    # face rises: the means agree, and the two leave a wedge between them.
    nodes, elements = column([0.0, 0.5])
    upper_nodes, upper = column([0.5, 1.0])
    for no, xyz in upper_nodes.items():
        nodes[100 + no] = xyz
    elements[2] = tuple(100 + n for n in upper[1])
    for e, sign in ((1, 1.0), (2, -1.0)):
        for n in elements[e]:
            x, y, z = nodes[n]
            if z == 0.5:
                nodes[n] = (x, y, 0.5 + sign * 0.1 * (x - 0.5))
    with pytest.raises(ValueError, match="do not touch"):
        integrate(nodes, elements, stresses(nodes, elements, stress(sx=1.0)))


def test_cells_side_by_side_are_two_stacks():
    nodes, elements = column(UNEVEN)
    for e, corners in list(elements.items()):
        moved = []
        for n in corners:
            x, y, z = nodes[n]
            nodes[1000 + n] = (x + 1.0, y, z)
            moved.append(1000 + n)
        elements[100 + e] = tuple(moved)
    _share_nodes(nodes, elements)
    stacks = integrate(nodes, elements, stresses(nodes, elements, stress(sx=1.0)))
    assert len(stacks) == 2
    assert stacks.force("nxx") == pytest.approx([0.8, 0.8])


def test_an_envelope_needs_one_mesh():
    nodes, elements = column(UNEVEN)
    a = integrate(nodes, elements, stresses(nodes, elements, stress(sx=1.0)))
    b = integrate(nodes, elements, stresses(nodes, elements, stress(sx=-2.0)))
    high, low = envelope([a, b])
    assert high[0, 0] == pytest.approx(0.8) and low[0, 0] == pytest.approx(-1.6)
    other = Stacks(a.centres, a.outlines, a.z_min, a.z_max, ((9,),), a.forces)
    with pytest.raises(ValueError):
        envelope([a, other])


def test_stacks_draw_and_refuse_a_force_they_do_not_have():
    pytest.importorskip("matplotlib")
    import matplotlib

    matplotlib.use("Agg")
    nodes, elements = column(UNEVEN)
    stacks = integrate(nodes, elements, stresses(nodes, elements, stress(sx=1.0)))
    ax = plot(stacks, "nxx")
    assert "nxx" in ax.get_title()
    with pytest.raises(ValueError):
        plot(stacks, "nzz")


# -- against a run --------------------------------------------------------------


@pytest.fixture(scope="module")
def cantilever(tmp_path_factory):
    from bearskin.run import find_sofistik, run

    try:
        find_sofistik()
    except Exception:
        pytest.skip("no local SOFiSTiK installation")
    import brick_cantilever as example

    dat = tmp_path_factory.mktemp("stacks") / "cantilever.dat"
    example.build().deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return example, result.cdb


@pytest.mark.slow
@pytest.mark.parametrize("group", ["RIGHT_HANDED", "LEFT_HANDED"])
def test_the_gauss_points_are_in_the_order_that_fits_the_nodal_stresses(cantilever, group):
    # Each of the 48 ways to lay the eight values on the eight points,
    # against the nodal stresses interpolated to the same points. The one
    # GAUSS_POINTS gives fits best, whichever way round the deck gave the
    # corners, because the database stores both slabs turned the same way.
    from bearskin.cdb import Database

    example, cdb = cantilever
    keys = ("sigx", "sigy", "sigz", "tvxy", "tvxz", "tvyz")
    number = getattr(example, group)
    with Database(cdb) as db:
        bricks = [b for b in db.records("CBRIC", 0) if b["nr"] // 10000 == number]
        gauss = {r["nr"]: [[p[k] for k in keys] for p in r["sg"]]
                 for r in db.records("CBRIC_STR", example.CASE)}
        sums: dict[int, list] = {}
        for r in db.records("CBRIC_NST", example.CASE):
            if r["nr"]:
                sums.setdefault(r["nr"], []).append([r[k] for k in keys])
    nodal = {n: np.mean(v, axis=0) for n, v in sums.items()}

    def misfit(points):
        shape = np.prod(1 + NATURAL[None] * points[:, None, :], axis=2) / 8
        return sum(
            float(((np.array(gauss[b["nr"]]) - shape @ np.array([nodal[n] for n in b["node"]])) ** 2).sum())
            for b in bricks
        )

    g = 1 / math.sqrt(3)
    orders = []
    for axes in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            points = np.zeros((8, 3))
            for i in range(8):
                for bit, axis, sign in zip((i & 1, i >> 1 & 1, i >> 2 & 1), axes, signs):
                    points[i, axis] = sign * (g if bit else -g)
            orders.append(points)
    best = min(orders, key=misfit)
    assert np.allclose(best, GAUSS_POINTS)


@pytest.mark.slow
def test_every_cell_of_the_cantilever_carries_its_statics(cantilever):
    # Fixed at x = 0, P down at the free end: mxx = -P (L - x) / B, hogging,
    # vx = P / B, and nothing else. The Gauss-point integral keeps
    # equilibrium cell by cell, at the fixed end as well.
    from bearskin.cdb import Database
    from bearskin.stacks import read

    example, cdb = cantilever
    with Database(cdb) as db:
        stacks = read(db, example.CASE)
    m, n, k = example.DIVISIONS
    assert len(stacks) == 2 * m * n
    assert all(len(e) == k for e in stacks.elements)
    assert stacks.thickness == pytest.approx(example.THICKNESS)
    x = stacks.centres[:, 0]
    load = example.LOAD / example.WIDTH
    assert stacks.force("mxx") == pytest.approx(-load * (example.LENGTH - x), rel=1e-4)
    assert stacks.force("vx") == pytest.approx(np.full(len(stacks), load), rel=1e-4)
    # Across the width, beam theory gives nothing. The clamp holds the
    # Poisson contraction, so the first cell carries myy = -49 kNm/m, about
    # nu mxx; past it the plate's own transverse bending stays under 1 %.
    # vy is not zero cell by cell: the end load is shared equally between
    # the end nodes, which is not evenly across the width, and vy spreads
    # it, as much as 16 kN/m. It is antisymmetric, so it sums to nothing.
    away = stacks.within(x=(example.LENGTH / m, example.LENGTH))
    assert away.force("myy") == pytest.approx(0.0, abs=1e-2 * load)
    assert float(stacks.force("vy").sum()) == pytest.approx(0.0, abs=1e-6 * load)
    # The two slabs are one result, whichever way their corners were given.
    right = stacks.within(y=(example.RIGHT_HANDED_Y, example.RIGHT_HANDED_Y + example.WIDTH))
    left = stacks.within(y=(example.LEFT_HANDED_Y, example.LEFT_HANDED_Y + example.WIDTH))
    assert right.forces == pytest.approx(left.forces, abs=1e-6 * load)


@pytest.mark.slow
def test_a_stack_refuses_a_handle_that_is_not_a_load_case(cantilever):
    from bearskin.cdb import Database
    from bearskin.model import Model
    from bearskin.stacks import read

    example, cdb = cantilever
    point = Model().point(x=0)
    with Database(cdb) as db, pytest.raises(TypeError):
        read(db, point)


@pytest.fixture(scope="module")
def volume_beam(tmp_path_factory):
    from bearskin.run import find_sofistik, run

    try:
        find_sofistik()
    except Exception:
        pytest.skip("no local SOFiSTiK installation")
    import volume_beam as example

    dat = tmp_path_factory.mktemp("stacks_beam") / "volume_beam.dat"
    example.build().deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return example, result.cdb


@pytest.mark.slow
def test_a_beam_of_bricks_stored_on_their_side_carries_its_statics(volume_beam):
    # The hexahedral beam of volume_beam.py is stored with corner 1 to 5
    # across the beam, so its vertical is xi, not zeta. Its tetrahedral twin
    # is skipped. Summed across the width, each row of cells carries the
    # beam's shear, and its moment averaged over the row's length.
    from bearskin.cdb import Database
    from bearskin.stacks import read

    example, cdb = volume_beam
    with Database(cdb) as db:
        stacks = read(db, 1)
    assert len(stacks) == example.DIVISIONS[0] * example.DIVISIONS[1]
    assert stacks.skipped
    q = example.LOAD * example.WIDTH * example.DEPTH
    span = example.SPAN
    xs = sorted(set(np.round(stacks.centres[:, 0], 6)))
    step = xs[1] - xs[0]
    for x in xs:
        row = stacks.within(x=(x - step / 4, x + step / 4))
        width = np.ptp(row.outlines[:, :, 1], axis=1)
        a, b = x - step / 2, x + step / 2
        moment = q / 2 * (span * (b * b - a * a) / 2 - (b**3 - a**3) / 3) / step
        assert float(row.force("mxx") @ width) == pytest.approx(moment, abs=2e-4 * q * span**2 / 8)
        assert float(row.force("vx") @ width) == pytest.approx(q * (span / 2 - x), abs=1e-4 * q * span)


# -- the forces of a shell model at the stacks ---------------------------------


class _ShellDatabase:
    """The three keys shell_forces reads, for one quad on the unit cell."""

    def __init__(self, axes):
        self.axes = axes

    def records(self, name, key):
        if name == "CNODE":
            return [{"nr": n, "xyz": xyz} for n, xyz in
                    {1: (0, 0, 0.4), 2: (0, 1, 0.4), 3: (1, 1, 0.4), 4: (1, 0, 0.4)}.items()]
        if name == "CQUAD":
            return [{"nr": 7, "node": [1, 2, 3, 4], "t": self.axes}]
        forces = dict(zip(("nx", "ny", "nxy", "mxx", "myy", "mxy", "vx", "vy"), range(1, 9)))
        return [{"nr": 7, **forces}]


def test_the_shell_forces_are_read_at_the_centre_of_each_stack():
    from bearskin.stacks import shell_forces

    nodes, elements = column(UNEVEN)
    one = integrate(nodes, elements, stresses(nodes, elements, stress()))
    for e, corners in list(elements.items()):
        moved = []
        for n in corners:
            x, y, z = nodes[n]
            nodes[1000 + n] = (x + 5.0, y, z)
            moved.append(1000 + n)
        elements[e] = tuple(moved)
    elsewhere = integrate(nodes, {e: c for e, c in elements.items()},
                          stresses(nodes, elements, stress()))
    forces = shell_forces(_ShellDatabase(np.eye(3).tolist()), 1, one)
    assert forces[0] == pytest.approx(list(range(1, 9)))
    assert np.isnan(shell_forces(_ShellDatabase(np.eye(3).tolist()), 1, elsewhere)).all()


def test_a_quad_in_other_axes_is_refused():
    from bearskin.stacks import shell_forces

    nodes, elements = column(UNEVEN)
    stacks = integrate(nodes, elements, stresses(nodes, elements, stress()))
    turned = np.diag([1.0, -1.0, -1.0]).tolist()
    with pytest.raises(ValueError, match="local axes"):
        shell_forces(_ShellDatabase(turned), 1, stacks)
