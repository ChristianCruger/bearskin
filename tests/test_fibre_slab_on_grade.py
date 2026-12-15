"""A fibre concrete slab on grade, raised in load steps until it cracks.

``examples/fibre_slab_on_grade.py`` matches no SOFiSTiK deck, so there is no
reference to compare against. The test checks what can be worked out by
hand instead, as ``test_bedded_footing.py`` does:

* **Westergaard.** The linear central deflection of the quarter model is
  within 5 % of 0.125 P / (k L^2), the interior case of an infinite slab
  under a circular load of radius 0.2 L. It is 0.378 mm against 0.369 mm,
  +2.5 %; the slab is finite, and a quarter of the circle is a polygon.
* **Equilibrium.** In the linear case and in every step the bedding pushes
  up with the load the step applies to the quarter. That checks
  ``Database.bedding_pressures`` as well as the model: the sum of the
  element forces it reads is the load to 0.1 %.
* **The steps.** Every step converges. Up to factor 1.0 nothing cracks and
  the deflection is proportional to the load; after it more quads crack in
  every step, and the deflection grows faster than the load. That reads
  ``Database.quad_states``, and shows the steps start from each other: a
  step that started from nothing would crack no more than one-shot.

**What it does not prove.** That the cracked deflections are right. There
is no reference for them, and that is what the study this example stands
for exists to find out. The steps before cracking deflect 6.6 % more than
the linear case, because the serviceability curve has a secant modulus
lower than E_cm; that is the curve's, and it is not checked here.
"""

from __future__ import annotations

import pytest

from bearskin.check import check
from bearskin.run import SofistikNotFound, find_sofistik

import fibre_slab_on_grade as slab  # noqa: E402

try:
    find_sofistik()
    HAS_SOFISTIK = True
except SofistikNotFound:
    HAS_SOFISTIK = False

needs_sofistik = pytest.mark.skipif(
    not HAS_SOFISTIK, reason="no local SOFiSTiK installation"
)


def test_the_slab_is_a_graded_mesh_with_symmetry_supports():
    from bearskin.model import graded_axis

    axis = graded_axis(slab.HALF_SIDE, size=slab.ELEMENT, fine=(0.0, slab.FINE),
                       coarse=slab.COARSE)
    steps = [b - a for a, b in zip(axis, axis[1:])]
    assert steps[:30] == pytest.approx([slab.ELEMENT] * 30)
    assert max(steps) <= slab.COARSE + 1e-9
    lines = list(slab.build().deck().lines())
    assert sum(line.startswith("QUAD ") for line in lines) == len(steps) ** 2
    nodes = [line for line in lines if line.startswith("NODE ")]
    assert sum(" FIX " in line for line in nodes) == 2 * len(axis) - 1


def test_the_bedding_carries_no_tension():
    assert "BMAT 1 C 50000.0 CRAC 0" in slab.build().deck().lines()


def test_the_deck_passes_its_own_checks():
    assert check(slab.build().deck()) == []


@pytest.fixture(scope="module")
def run_(tmp_path_factory):
    from bearskin.cdb import Database
    from bearskin.run import run

    dat = tmp_path_factory.mktemp("slab") / "slab.dat"
    dat.write_bytes(("\r\n".join(slab.build().deck().lines()) + "\r\n").encode("ascii"))
    result = run(dat, echo=False)
    assert result.ok, result.summary()
    with Database(dat.with_suffix(".cdb")) as db:
        linear = (
            db.displacements(1)["uz"].max(),
            -db.bedding_pressures(1)["pre"].sum(),
        )
        steps = slab.results(db, result.unconverged)
        last = slab.FIRST_STEP + len(slab.FACTORS) - 1
        centre = db.quad_states(last).set_index("quad")
        gauss = db.quad_gauss_states(last)
    return linear, steps, centre, gauss


@needs_sofistik
def test_the_linear_slab_deflects_as_westergaard_says(run_):
    (w, bedding), *_ = run_
    assert w == pytest.approx(slab.westergaard(), rel=0.05)
    assert bedding == pytest.approx(slab.LOAD / 4, rel=1e-3)


@needs_sofistik
def test_every_step_is_carried_by_the_bedding(run_):
    _, steps, *_ = run_
    assert steps["converged"].all()
    for factor, bedding in zip(steps["factor"], steps["bedding"]):
        assert bedding == pytest.approx(factor * slab.LOAD / 4, rel=1e-3)


@needs_sofistik
def test_the_slab_cracks_and_softens_after_factor_one(run_):
    _, steps, *_ = run_
    before = steps[steps["factor"] <= 1.0]
    after = steps[steps["factor"] > 1.0]
    assert (before["cracked"] == 0).all()
    per_load = before["w"] / before["factor"]
    assert per_load.max() == pytest.approx(per_load.min(), rel=0.01)
    assert list(after["cracked"]) == sorted(after["cracked"]) and after["cracked"].min() > 0
    assert (after["w"] / after["factor"]).is_monotonic_increasing
    assert after["w"].iloc[-1] / after["factor"].iloc[-1] > 1.2 * per_load.max()


@needs_sofistik
def test_each_gauss_point_belongs_to_the_element_before_it(run_):
    """The strain is linear over a quad, so its centre value is the mean of
    its four Gauss points. That holds to round-off for every element only if
    every Gauss point was given to the right one."""
    *_, centre, gauss = run_
    assert len(gauss) == 4 * len(centre)
    assert sorted(set(gauss["point"])) == [1, 2, 3, 4]
    mean = gauss.groupby("quad")[["esxu", "esyu", "esxo", "esyo"]].mean()
    deviation = (mean - centre[mean.columns]).abs().max().max()
    assert deviation < 1e-8 < centre["esxu"].abs().max()
