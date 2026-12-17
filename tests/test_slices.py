"""bearskin.slices: a plane through a mesh of solids, and the stresses on it.

**What it proves.** The geometry and the integration, on meshes small
enough to work out by hand: the polygon a plane leaves in a hexahedron and
in a tetrahedron, the stress transformation into the plane's axes, and
section forces that are exact for a field linear on each polygon. Then,
against a run, the hexahedral beam of ``examples/volume_beam.py``: the
section forces of a slice agree with the statics of a simply supported beam
and with the forces DECREATOR integrates from the same solids.

**What it does not prove.** That a slice drawn by :func:`plot` looks right.
The drawing is checked by eye; the test only checks that one is made.
"""

from __future__ import annotations

import math

import pytest

np = pytest.importorskip("numpy")

from bearskin.slices import FIELDS, Plane, cut, plot  # noqa: E402

#: A unit cube, corners round the base and then round the top.
CUBE = {
    1: (0, 0, 0), 2: (1, 0, 0), 3: (1, 1, 0), 4: (0, 1, 0),
    5: (0, 0, 1), 6: (1, 0, 1), 7: (1, 1, 1), 8: (0, 1, 1),
}
HEXAHEDRON = {1: (1, 2, 3, 4, 5, 6, 7, 8)}


def _field(name: str, polygon, row: int = 0) -> float:
    return float(polygon.values[row, FIELDS.index(name)])


# -- the plane ------------------------------------------------------------------


def test_the_axes_are_right_handed_and_up_is_drawn_upwards():
    u, v, n = Plane((0, 0, 0), (1, 0, 0), up=(0, 0, -1)).basis()
    assert np.allclose(n, (1, 0, 0))
    assert np.allclose(v, (0, 0, -1))
    assert np.allclose(np.cross(u, v), n)


def test_up_is_projected_into_an_oblique_plane():
    u, v, n = Plane((0, 0, 0), (1, 0, 1), up=(0, 0, 1)).basis()
    assert abs(float(v @ n)) < 1e-12
    assert float(v[2]) > 0


@pytest.mark.parametrize("given", [{}, {"x": 1.0, "y": 2.0}])
def test_a_plane_at_takes_exactly_one_coordinate(given):
    with pytest.raises(TypeError):
        Plane.at(**given)


def test_up_along_the_normal_cannot_be_drawn():
    with pytest.raises(ValueError):
        Plane.at(z=0.5, up=(0, 0, 1)).basis()


# -- the polygons ---------------------------------------------------------------


def test_a_cube_cut_through_its_middle_leaves_a_unit_square():
    one = (1.0, 2.0, 3.0, 0.0, 0.0, 0.0)
    cut_ = cut(Plane.at(x=0.5), CUBE, HEXAHEDRON, {n: one for n in CUBE})
    (square,) = cut_.polygons
    assert square.area == pytest.approx(1.0)
    assert len(square.uv) == 4
    # Normal x, up z: u is +y, v is z.
    assert _field("s_nn", square) == pytest.approx(1.0)
    assert _field("s_uu", square) == pytest.approx(2.0)
    assert _field("s_vv", square) == pytest.approx(3.0)


def test_an_oblique_cut_through_a_cube_is_a_hexagon():
    # The plane normal to the body diagonal, through the centre.
    cut_ = cut(Plane((0.5, 0.5, 0.5), (1, 1, 1)), CUBE, HEXAHEDRON, {n: [0] * 6 for n in CUBE})
    (hexagon,) = cut_.polygons
    assert len(hexagon.uv) == 6
    # A regular hexagon of side sqrt(2)/2.
    assert hexagon.area == pytest.approx(3 * math.sqrt(3) / 2 * 0.5)


def test_a_tetrahedron_stored_in_eight_slots_is_cut_as_four_corners():
    nodes = {1: (0, 0, 0), 2: (1, 0, 0), 3: (0, 1, 0), 4: (0, 0, 1)}
    cut_ = cut(Plane.at(x=0.5), nodes, {7: (1, 2, 3, 4)}, {n: [0] * 6 for n in nodes})
    (triangle,) = cut_.polygons
    assert triangle.element == 7
    assert triangle.area == pytest.approx(0.125)


def test_a_plane_on_a_layer_of_nodes_takes_each_face_once():
    # Two cubes stacked along x; the plane x = 1 is the face between them.
    nodes = {**CUBE, **{n + 8: (x + 1, y, z) for n, (x, y, z) in CUBE.items()}}
    elements = {1: (1, 2, 3, 4, 5, 6, 7, 8), 2: (9, 10, 11, 12, 13, 14, 15, 16)}
    stresses = {n: [0] * 6 for n in nodes}
    between = cut(Plane.at(x=1.0), nodes, elements, stresses)
    assert [p.element for p in between.polygons] == [1]
    assert between.area == pytest.approx(1.0)
    # The front face has nothing behind it; turned round, it has.
    assert len(cut(Plane.at(x=0.0), nodes, elements, stresses)) == 0
    assert len(cut(Plane((0, 0, 0), (-1, 0, 0)), nodes, elements, stresses)) == 1


def test_an_element_without_stresses_is_left_out():
    cut_ = cut(Plane.at(x=0.5), CUBE, HEXAHEDRON, {}, at="elements")
    assert len(cut_) == 0


def test_pure_shear_has_principal_stresses_at_forty_five_degrees():
    shear = (0.0, 0.0, 0.0, 0.0, 0.0, 5.0)  # tvyz
    (square,) = cut(Plane.at(x=0.5), CUBE, HEXAHEDRON, {1: shear}, at="elements").polygons
    assert _field("s_1", square) == pytest.approx(5.0)
    assert _field("s_2", square) == pytest.approx(-5.0)
    assert abs(_field("angle", square)) == pytest.approx(45.0)


# -- the section forces ---------------------------------------------------------


def _bar(layers: int, stress) -> tuple[dict, dict, dict]:
    """A bar 1 m long along x, 1 m wide in y, 2 m deep in z, of stacked cubes."""
    nodes, elements = {}, {}
    for k in range(2 * layers + 1):
        z = k / layers
        for j, (x, y) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
            nodes[4 * k + j + 1] = (x, y, z)
    for k in range(2 * layers):
        base = 4 * k
        elements[k + 1] = tuple(range(base + 1, base + 9))
    return nodes, elements, {n: stress(*xyz) for n, xyz in nodes.items()}


def test_a_linear_field_integrates_to_the_exact_bending_moment():
    # sigx = z - 1 about the mid-depth: M = integral of (z - 1)^2 dA = 2/3,
    # whatever the number of layers, because the field is linear in each.
    nodes, elements, stresses = _bar(3, lambda x, y, z: (z - 1, 0, 0, 0, 0, 0))
    r = cut(Plane.at(x=0.5), nodes, elements, stresses).resultant()
    assert r.area == pytest.approx(2.0)
    assert r.n == pytest.approx(0.0, abs=1e-12)
    # u = +y and v = z: the moment about u is the integral of v * s_nn.
    assert r.mu == pytest.approx(2 / 3)
    assert r.about == pytest.approx((0.5, 1.0))
    assert np.allclose(r.moment(), (0, 2 / 3, 0))


def test_the_same_field_at_the_element_centres_loses_one_over_n_squared():
    # A constant per layer is the midpoint rule: M = 2/3 (1 - 1/(2n)^2)
    # for 2n layers. The run below shows the same in a beam.
    layers = 3
    nodes, elements, _ = _bar(layers, lambda x, y, z: (0,) * 6)
    centres = {e: ((k - layers + 0.5) / layers, 0, 0, 0, 0, 0) for k, e in enumerate(elements)}
    r = cut(Plane.at(x=0.5), nodes, elements, centres, at="elements").resultant()
    assert r.mu == pytest.approx(2 / 3 * (1 - 1 / (2 * layers) ** 2))


def test_a_shear_stress_integrates_to_a_shear_force_and_no_torsion():
    nodes, elements, stresses = _bar(2, lambda x, y, z: (0, 0, 0, 0, 3.0, 0))  # tvxz
    r = cut(Plane.at(x=0.5), nodes, elements, stresses).resultant()
    assert r.vv == pytest.approx(6.0)
    assert r.mt == pytest.approx(0.0, abs=1e-12)
    assert np.allclose(r.force(), (0, 0, 6.0))


def test_a_window_takes_one_part_of_a_cut():
    nodes, elements, stresses = _bar(2, lambda x, y, z: (1, 0, 0, 0, 0, 0))
    upper = cut(Plane.at(x=0.5), nodes, elements, stresses).within(v=(1.0, 2.0))
    assert upper.area == pytest.approx(1.0)
    assert upper.resultant().n == pytest.approx(1.0)


def test_a_slice_draws_and_reports_a_frame():
    pytest.importorskip("matplotlib")
    pytest.importorskip("pandas")
    import matplotlib

    matplotlib.use("Agg")
    nodes, elements, stresses = _bar(2, lambda x, y, z: (z - 1, 0, 0, 0, 0.2, 0))
    slice_ = cut(Plane.at(x=0.5), nodes, elements, stresses)
    ax = plot(slice_, "s_1")
    assert ax.get_title().startswith("cut through (0.5 0 0)")
    frame = slice_.frame()
    assert list(frame.element) == [1, 2, 3, 4]
    assert frame.attrs["units"]["s_nn"] == "kN/m2"
    with pytest.raises(ValueError):
        plot(slice_, "angle")


# -- against a run --------------------------------------------------------------


@pytest.fixture(scope="module")
def volume_beam(tmp_path_factory):
    from bearskin.run import find_sofistik, run

    try:
        find_sofistik()
    except Exception:
        pytest.skip("no local SOFiSTiK installation")
    pytest.importorskip("pandas")
    import volume_beam as example

    dat = tmp_path_factory.mktemp("slices") / "volume_beam.dat"
    example.build().deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return example, result.cdb


#: Where the hexahedral beam is, across the plane: u = -y for a cut at an x
#: drawn with z down.
HEXAHEDRA = (-6.01, -4.99)


@pytest.mark.slow
@pytest.mark.parametrize("x", [1.0, 2.0, 4.0])
def test_a_slice_of_the_beam_carries_the_statics(volume_beam, x):
    # Simply supported, q = 5 kN/m3 x 1.6 m2 = 8 kN/m: V = q(L/2 - x) and
    # M = q x (L - x) / 2. The nodal stresses are smoothed, so equilibrium
    # holds only as closely as the smoothing allows: 0.2 % here.
    from bearskin.cdb import Database
    from bearskin.slices import read

    example, cdb = volume_beam
    q = example.LOAD * example.WIDTH * example.DEPTH
    span = example.SPAN
    with Database(cdb) as db:
        part = read(db, 1, Plane.at(x=x, up=(0, 0, -1))).within(u=HEXAHEDRA)
    r = part.resultant()
    assert r.area == pytest.approx(example.WIDTH * example.DEPTH)
    assert r.n == pytest.approx(0.0, abs=0.01)
    # A sagging moment, seen from +x with z down: tension at low v, so
    # negative about u; the shear on the part behind acts upwards, -v.
    assert -r.mu == pytest.approx(q * x * (span - x) / 2, rel=2e-3)
    assert -r.vv == pytest.approx(q * (span / 2 - x), rel=2e-3, abs=0.01)


@pytest.mark.slow
def test_the_element_stresses_give_what_decreator_integrates(volume_beam):
    # DECREATOR integrates the same solids. Its shear agrees with a slice of
    # the element-centre stresses to the digit it stores. Its moment comes
    # from the Gauss points and the slice's from one value per layer, which
    # is the midpoint rule: qL2/8 (1 - 1/6^2) for the six layers, the same
    # loss as test_the_same_field_at_the_element_centres_loses_one_over_n_squared.
    from bearskin.cdb import Database
    from bearskin.slices import read

    example, cdb = volume_beam
    layers = example.DIVISIONS[2]
    with Database(cdb) as db:
        forces = db.design_forces(1, at=20)
        part = read(db, 1, Plane.at(x=2.0, up=(0, 0, -1)), at="elements").within(u=HEXAHEDRA)
        middle = read(db, 1, Plane.at(x=4.0, up=(0, 0, -1)), at="elements").within(u=HEXAHEDRA)
    at_two = forces[forces.x == 2.0].iloc[0]
    assert -part.resultant().vv == pytest.approx(at_two.vz, rel=1e-4)
    q = example.LOAD * example.WIDTH * example.DEPTH
    assert -middle.resultant().mu == pytest.approx(
        q * example.SPAN**2 / 8 * (1 - 1 / layers**2), rel=1e-3
    )


@pytest.mark.slow
def test_the_database_names_the_solids_and_their_stresses(volume_beam):
    from bearskin.cdb import Database

    example, cdb = volume_beam
    with Database(cdb) as db:
        bricks = db.bricks()
        nodal = db.nodal_stresses(1)
        centres = db.brick_stresses(1)
    # A tetrahedron is stored in eight slots, with a zero and repeats.
    assert set(bricks.nodes.map(len)) == {4, 8}
    hexahedra = math.prod(example.DIVISIONS)
    assert (bricks.nodes.map(len) == 8).sum() == hexahedra
    assert len(centres) == len(bricks)
    assert (nodal.node > 0).all()
    assert nodal.attrs["units"]["sigx"] == "kN/m2"


@pytest.fixture(scope="module")
def block(tmp_path_factory):
    from bearskin.run import find_sofistik, run

    try:
        find_sofistik()
    except Exception:
        pytest.skip("no local SOFiSTiK installation")
    import brick_compression as example

    dat = tmp_path_factory.mktemp("slices_block") / "block.dat"
    example.build().deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return example, result.cdb


@pytest.mark.slow
def test_element_stresses_keep_equilibrium_next_to_a_nodal_load(block):
    # The patch: twelve nodes of 330 kN on the face x = 1, in four rows at
    # z = -0.05 ... -0.20. A cut inside the bottom layer carries all twelve,
    # and a cut between the rows at -0.10 and -0.15 carries the six below it.
    from bearskin.cdb import Database
    from bearskin.slices import read

    example, cdb = block
    patch = 12 * example.NODE_LOAD
    with Database(cdb) as db:
        def shear(z: float, at: str) -> float:
            return read(db, 2, Plane.at(z=z), at=at).resultant().vu  # type: ignore[arg-type]

        assert shear(-0.025, "elements") == pytest.approx(-patch, rel=1e-4)
        assert shear(-0.125, "elements") == pytest.approx(-patch / 2, rel=1e-4)
        assert shear(-0.125, "nodes") == pytest.approx(-patch / 2, rel=1e-4)
        # The nodes at z = -0.05 hold the mean of the shear above and below
        # them, so halfway down the bottom layer the nodal field reads the
        # mean of 12 and (12 + 9) / 2 rows' worth: 3712.5 kN of 3960.
        assert shear(-0.025, "nodes") == pytest.approx(-patch * (1 + 21 / 24) / 2, rel=1e-4)


# -- strains --------------------------------------------------------------------


def _strain(name: str, polygon) -> float:
    from bearskin.slices import STRAIN_FIELDS

    return float(polygon.values[0, STRAIN_FIELDS.index(name)])


def test_a_shear_strain_is_an_engineering_strain_in_and_out():
    # A stretch along x alone, seen in axes turned 45 degrees about z: half
    # of it along each axis, and an engineering shear strain of all of it,
    # because the tensor component is half of that.
    stretch = (1e-3, 0, 0, 0, 0, 0)
    turned = Plane((0.5, 0.5, 0.5), (0, 0, 1), up=(1, 1, 0))
    (square,) = cut(turned, CUBE, HEXAHEDRON, {1: stretch}, at="elements", quantity="strain").polygons
    assert _strain("e_uu", square) == pytest.approx(0.5e-3)
    assert _strain("e_vv", square) == pytest.approx(0.5e-3)
    assert abs(_strain("g_uv", square)) == pytest.approx(1e-3)
    assert _strain("e_1", square) == pytest.approx(1e-3)
    assert _strain("e_2", square) == pytest.approx(0.0, abs=1e-15)


def test_a_pure_shear_strain_has_principal_strains_of_half_of_it():
    gamma = (0, 0, 0, 0, 0, 2e-3)  # gyz
    (square,) = cut(
        Plane.at(x=0.5), CUBE, HEXAHEDRON, {1: gamma}, at="elements", quantity="strain"
    ).polygons
    assert _strain("g_uv", square) == pytest.approx(2e-3)
    assert _strain("e_1", square) == pytest.approx(1e-3)
    assert _strain("e_2", square) == pytest.approx(-1e-3)
    assert square.mean()[6] == pytest.approx(1e-3)


def test_a_slice_of_strains_has_no_section_forces_and_draws_in_per_mille():
    pytest.importorskip("matplotlib")
    import matplotlib

    matplotlib.use("Agg")
    slice_ = cut(
        Plane.at(x=0.5), CUBE, HEXAHEDRON, {1: (1e-3, 0, 0, 0, 0, 0)},
        at="elements", quantity="strain",
    )
    with pytest.raises(TypeError):
        slice_.resultant()
    with pytest.raises(ValueError):
        plot(slice_, "s_nn")
    ax = plot(slice_, "e_nn")
    assert ax.figure.axes[-1].get_ylabel() == "ε_nn [‰]"


@pytest.mark.slow
def test_the_strains_of_a_run_are_the_stresses_over_the_moduli(block):
    # One cut, read twice from the element centres: as stresses and as
    # strains. tau / gamma is the shear modulus of C 40 in every polygon,
    # E / (2 (1 + nu)) with E = 35220 N/mm2 and nu = 0.2, which is what
    # says the stored shear strain is an engineering strain.
    from bearskin.cdb import Database
    from bearskin.slices import read, read_strains

    plane = Plane.at(z=-0.125)
    with Database(block[1]) as db:
        stresses = read(db, 2, plane, at="elements").frame()
        strains = read_strains(db, 2, plane).frame()
    assert list(stresses.element) == list(strains.element)
    assert strains.attrs["units"]["g_nu"] == "-"
    shear_modulus = 35220e3 / (2 * 1.2)  # kN/m2
    for tau, gamma in ((stresses.t_nu, strains.g_nu), (stresses.t_uv, strains.g_uv)):
        loaded = gamma.abs() > 1e-6
        assert loaded.sum() > 20
        assert (tau[loaded] / gamma[loaded]).to_numpy() == pytest.approx(shear_modulus, rel=1e-4)


# -- invariance (review of PR 7) ------------------------------------------------


@pytest.mark.parametrize("up", [(0, 0, 1), (0, 0, -1), (0, 1, 0), (0, -1, 0), (0, 1, 1)])
def test_the_section_forces_do_not_depend_on_how_the_cut_is_drawn(up):
    # sigx = y z on a unit square: N = 1/4 exactly, the mean of the corners.
    # A fan from the first vertex picked a diagonal by the drawing, and gave
    # 1/3 drawn with z up and 1/6 drawn with y up.
    stresses = {n: (y * z, 0, 0, 0, 0, 0) for n, (x, y, z) in CUBE.items()}
    r = cut(Plane((0.5, 0, 0), (1, 0, 0), up), CUBE, HEXAHEDRON, stresses).resultant()
    assert r.n == pytest.approx(0.25)
    # The force and the moment as global vectors are the same however the
    # plane is drawn: compare each drawing with the upright one.
    upright = cut(Plane.at(x=0.5), CUBE, HEXAHEDRON, stresses).resultant()
    assert np.allclose(r.moment(), upright.moment())
    assert np.allclose(r.force(), upright.force())


def test_a_principal_value_is_drawn_from_the_interpolated_tensor():
    # tvyz = y - 1/2: every corner has a principal stress of 1/2, and there
    # is no stress at all along y = 1/2. Interpolating the corners' s_1
    # drew 1/2 everywhere.
    from bearskin.slices import _drawn

    stresses = {n: (0, 0, 0, 0, 0, y - 0.5) for n, (x, y, z) in CUBE.items()}
    slice_ = cut(Plane.at(x=0.5), CUBE, HEXAHEDRON, stresses)  # u = +y
    points, _, values = _drawn(slice_, FIELDS.index("s_1"))
    middle = np.isclose(points[:, 0], 0.5)
    assert middle.any()
    assert np.allclose(values[middle], 0.0)
    assert np.allclose(values, np.abs(points[:, 0] - 0.5))


@pytest.mark.slow
def test_a_slice_refuses_a_handle_that_is_not_a_load_case(block):
    from bearskin.cdb import Database
    from bearskin.model import PointRef
    from bearskin.slices import read, read_strains

    with Database(block[1]) as db:
        for reader in (read, read_strains):
            with pytest.raises(TypeError):
                reader(db, PointRef(2), Plane.at(z=-0.125))
        with pytest.raises(TypeError):
            db.brick_stresses(PointRef(2))
