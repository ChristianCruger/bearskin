"""bearskin.stacks against a shell model: all eight forces, sign for sign.

**What it proves.** That the forces :func:`bearskin.stacks.read` integrates
from a stack of solids are those a SOFiSTiK QUAD with the global axes
reports for the same slab: the same names, the same signs, and values
within a few per cent. ``examples/stack_shell.py`` builds two cantilever
slabs, one along x and one along y, as solids and as shells, under bending,
twisting and an in-plane load, so that each of the eight forces is carried
somewhere. Each force is compared where a case loads it, in the cells more
than one cell from the clamp and the loaded end. The shell's own ``mxx``
in bending is checked against the statics as well, so a sign the two
models share by mistake would still show.

**What it does not prove.** That the two agree at a clamp or under a
concentrated load, where a solid and a shell are different structures. Nor
the transverse shear of the twisting case: at a free edge a shell carries
torsion as edge shear, and the solid does not, so ``vx`` and ``vy`` differ
there by 5 % and are left out.

**Bounds.** Measured in a run: the largest difference over the compared
cells, as a share of the largest value, is 0.3 % for the moments in
bending, 3 % for its shear, 1 % for ``mxy`` and under 1 % for the
membrane forces. Each bound is about twice that.
"""

from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")


@pytest.fixture(scope="module")
def models(tmp_path_factory):
    from bearskin.run import find_sofistik, run

    try:
        find_sofistik()
    except Exception:
        pytest.skip("no local SOFiSTiK installation")
    import stack_shell as example

    folder = tmp_path_factory.mktemp("stack_shell")
    results = []
    for name, build in (("solid", example.build), ("shell", example.build_shell)):
        dat = folder / f"{name}.dat"
        build().deck().write(dat)
        result = run(dat, echo=False, timeout=600)
        assert result.ok, result.summary()
        results.append(result.cdb)
    return example, *results


def _compare(models, case):
    from bearskin.cdb import Database
    from bearskin.stacks import read, shell_forces

    example, solid, shell = models
    with Database(solid) as db:
        stacks = read(db, case)
    with Database(shell) as db:
        shells = shell_forces(db, case, stacks)
    assert not np.isnan(shells).any(), "every stack has a quad at its centre"
    inner = example.interior(stacks.centres)
    return example, stacks, stacks.forces[inner], shells[inner]


#: Per case, the forces it loads and the bound on the largest difference,
#: as a share of the largest value.
CHECKED = {
    1: {"mxx": 0.01, "myy": 0.01, "vx": 0.06, "vy": 0.06},
    2: {"mxy": 0.02},
    3: {"nxx": 0.015, "nyy": 0.015, "nxy": 0.015},
}


@pytest.mark.slow
@pytest.mark.parametrize("case", sorted(CHECKED))
def test_the_stacks_carry_what_the_shells_carry(models, case):
    from bearskin.stacks import FORCES

    _, _, solid, shell = _compare(models, case)
    for name, bound in CHECKED[case].items():
        k = FORCES.index(name)
        largest = np.abs(solid[:, k]).max()
        assert largest > 1.0, f"case {case} does not load {name}"
        assert np.abs(solid[:, k] - shell[:, k]).max() <= bound * largest, name
        # Sign for sign, in every cell that carries something.
        carried = np.abs(solid[:, k]) > 0.1 * largest
        assert (np.sign(solid[carried, k]) == np.sign(shell[carried, k])).all(), name


@pytest.mark.slow
def test_the_shell_model_hogs_as_the_statics_say(models):
    # The comparison above would pass if both were wrong the same way. The
    # cantilever along x hogs, mxx = -P (L - x) / B, in the shell as well.
    from bearskin.stacks import FORCES

    example, stacks, _, shell = _compare(models, 1)
    inner = example.interior(stacks.centres)
    centres = stacks.centres[inner]
    along_x = centres[:, 1] < example.ALONG_Y[1]
    x = centres[along_x, 0]
    expected = -example.BEND * (example.LENGTH - x) / example.WIDTH
    mxx = shell[along_x, FORCES.index("mxx")]
    # Per cell, not per row: the shell has 4 cells across, each near the mean.
    assert mxx == pytest.approx(expected, rel=0.03)
