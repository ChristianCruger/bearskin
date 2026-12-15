"""The fibre concrete reference model: a strip cracked with and without fibres.

``ase.dat/english/nonlinear_quad/steel_fibre_concrete.dat`` ships with
SOFiSTiK 2027: 11 quads, a C 25 with the post-cracking strengths of the
DAfStb guideline for steel fibre concrete, and three non-linear ASE runs
with ``NSTR KSV ULD``. The last one redefines the concrete without fibres
and switches off the tensile strength of the plain concrete with
``CTRL CONC V4 0.0``. ``examples/steel_fibre_concrete.py`` rebuilds it as
two models, ``build()`` and ``build(fibres=False)``.

**What it proves.** All three decks are run, and the displacements of every
node in the three non-linear cases -- 101 and 109 with fibres, 209 without
-- are read from the databases and compared to 0.001 mm. Each run must be
clean. The comparison is sharp for the three features the model exists
for, each measured by a run of the rebuild without it:

* without ``FCTD``, ``FEQR`` and ``FEQT`` the strip fails at the full load:
  case 101 does not converge and ASE stops with errors 350 to 353;
* without ``NSTR KSV ULD`` case 109 deflects 17.92 mm instead of 25.49 mm,
  because ASE then takes the serviceability curve. A bare ``NSTR`` and
  ``NSTR KSV SL`` give the same 17.92 mm;
* without ``CTRL CONC V4 0.0`` case 209 deflects 27.10 mm instead of
  27.57 mm, because the plain concrete keeps its f_ctk.

The original states its result in a comment at its end, written in 2005:
25.2 mm with fibres and 31.2 mm without, at 0.9 times the load. SOFiSTiK
2027 computes 25.49 mm and 27.57 mm from the same deck, so the comment is
not a reference any more. The test checks instead what the comparison rests
on, in the original's own database: case 109 deflects more than three times
the linear 0.9 x 6.75 mm, so the strip has cracked, and case 209 deflects
more than 5 % further than 109, so the fibres act.

**What it does not prove.** The steel stresses and the concrete tensile
stresses the original's comment lists are not compared, only the
displacements they produce.
"""

from __future__ import annotations

import functools
import shutil

import pytest

from bearskin.check import check
from conftest import example_deck

import steel_fibre_concrete  # noqa: E402

ORIGINAL = example_deck(
    "ase.dat", "english", "nonlinear_quad", "steel_fibre_concrete.dat"
)

needs_sofistik = pytest.mark.skipif(
    ORIGINAL is None,
    reason="no local SOFiSTiK installation with the steel fibre concrete example",
)

#: The non-linear cases, and which of the two rebuilds computes each.
CASES = {101: True, 109: True, 209: False}

#: Two runs of the same mesh agree to well under the printed 0.01 mm. The
#: databases hold metres.
TOLERANCE = 1e-6


@functools.cache
def _lines(fibres: bool) -> tuple[str, ...]:
    return tuple(steel_fibre_concrete.build(fibres).deck().lines())


def _analyses(fibres: bool) -> list[list[str]]:
    """The records of each ASE block, in order, less captions and blanks."""
    blocks: list[list[str]] = []
    inside = False
    for line in _lines(fibres):
        if line.startswith("+PROG "):
            inside = line.startswith("+PROG ASE ")
            if inside:
                blocks.append([])
        elif inside and line and line != "END" and not line.startswith(("$", "HEAD")):
            blocks[-1].append(line)
    return blocks


# -- the deck itself ------------------------------------------------------


def test_the_concrete_carries_the_fibre_strengths():
    assert "CONC NO 1 TYPE C FCN 25 FCTD 1.564 FEQR 0.65 FEQT 0.466" in _lines(True)
    assert "CONC NO 1 TYPE C FCN 25" in _lines(False)


def test_every_nonlinear_run_uses_the_design_curves():
    linear, *nonlinear = _analyses(True)
    assert linear == ['LC 901 TITL "GZT_linear"']
    assert [body[:2] for body in nonlinear] == [
        ["SYST PROB NONL NMAT YES", "NSTR KSV ULD"]
    ] * 2
    assert [body[2:] for body in nonlinear] == [
        ['LC 101 TITL "GZT_NONL"', "  LCC 901"],
        ['LC 109 TITL "GZT_NONL"', "  LCC 901 FACT 0.9"],
    ]


def test_the_plain_concrete_carries_no_tension_without_fibres():
    assert _analyses(False)[1] == [
        "CTRL CONC V4 0.0", "SYST PROB NONL ITER 50 NMAT YES", "NSTR KSV ULD",
        'LC 209 TITL "GZT_NONL"', "  LCC 901 FACT 0.9",
    ]


def test_the_strip_is_11_quads_on_24_nodes():
    lines = _lines(True)
    assert sum(line.startswith("QUAD ") for line in lines) == 11
    assert sum(line.startswith("NODE ") for line in lines) == 24


def test_both_decks_pass_their_own_checks():
    assert check(steel_fibre_concrete.build().deck()) == []
    assert check(steel_fibre_concrete.build(False).deck()) == []


# -- equivalence ----------------------------------------------------------


@needs_sofistik
def test_the_strip_deflects_as_the_original(tmp_path):
    from bearskin.cdb import Database
    from bearskin.run import run

    decks = {}
    for name, fibres in (("fibres", True), ("plain", False)):
        dat = tmp_path / name / f"{name}.dat"
        dat.parent.mkdir(parents=True)
        dat.write_bytes(("\r\n".join(_lines(fibres)) + "\r\n").encode("ascii"))
        decks[name] = dat
    assert ORIGINAL is not None
    theirs = tmp_path / "theirs" / ORIGINAL.name
    theirs.parent.mkdir(parents=True)
    shutil.copy(ORIGINAL, theirs)
    decks["theirs"] = theirs

    for name, dat in decks.items():
        result = run(dat, echo=False)
        assert result.ok, f"{name} did not run clean:\n{result.summary()}"

    def uz(dat, case):
        with Database(dat.with_suffix(".cdb")) as db:
            frame = db.displacements(case)
        return dict(zip(frame["node"], frame["uz"]))

    for case, fibres in CASES.items():
        reference = uz(decks["theirs"], case)
        mine = uz(decks["fibres" if fibres else "plain"], case)
        assert len(reference) == 24
        assert mine.keys() == reference.keys()
        for node, value in reference.items():
            assert mine[node] == pytest.approx(value, abs=TOLERANCE), (case, node)

    # What the comparison rests on, from the original's database, in mm at
    # mid-span: the strip cracks, and the fibres carry part of the tension.
    linear = max(uz(decks["theirs"], 901).values()) * 1000
    fibre = max(uz(decks["theirs"], 109).values()) * 1000
    plain = max(uz(decks["theirs"], 209).values()) * 1000
    assert fibre > 3 * 0.9 * linear
    assert plain > 1.05 * fibre


# -- load steps and a push-over on the same strip ---------------------------


def _stepped() -> object:
    """The fibre strip, raised in four load steps and then pushed past its
    limit load. Cases 301 to 304 are the steps, 501 on the limit load
    iteration, and the push-over numbers on from its last case."""
    model = steel_fibre_concrete.build()
    model.load_steps(301, of=[901], factors=[0.1, 0.2, 0.45, 0.9],
                     each=lambda: model.material_curves("ultimate_design"))
    with model.analysis("Limit load"):
        model.limit_load_iteration(8, start_factor=0.5, first_step=0.2)
        model.analysis_system("nonlinear", nonlinear_material=True)
        model.material_curves("ultimate_design")
        model.analyse_case(501, of=[901])
    with model.analysis("Push over"):
        model.push_iteration(4, first_step=0.2)
        model.analysis_system("nonlinear", nonlinear_material=True,
                              primary_case="continue")
        model.material_curves("ultimate_design")
        model.analyse_case("continue", of=[901])
    return model


@pytest.fixture(scope="module")
def stepped(tmp_path_factory):
    from bearskin.cdb import Database
    from bearskin.run import run

    dat = tmp_path_factory.mktemp("stepped") / "stepped.dat"
    dat.write_bytes(("\r\n".join(_stepped().deck().lines()) + "\r\n").encode("ascii"))
    result = run(dat, echo=False)
    assert result.ok, result.summary()
    with Database(dat.with_suffix(".cdb")) as db:
        cases = db.load_cases()
        factors = dict(zip(cases["case"], cases["factor"]))
        deflection = {
            int(case): db.displacements(int(case))["uz"].max() * 1000
            for case in factors
            if len(db.displacements(int(case)))
        }
    return factors, deflection, result


@needs_sofistik
def test_each_load_step_carries_the_whole_load(stepped):
    """A step started from the one before (SYST PLC) carries its factor times
    the load, not the increase over the step before. Step 0.9 lands within
    1 % of case 109, the same factor in one step: 25.38 mm and 25.49 mm, the
    difference being the path. Steps that each added their increase would
    reach about 41 mm."""
    _, deflection, _ = stepped
    assert deflection[304] == pytest.approx(deflection[109], rel=0.01)
    assert deflection[301] < deflection[302] < deflection[303] < deflection[304]


@needs_sofistik
def test_a_push_over_goes_on_past_the_limit_load(stepped):
    """The limit load iteration stops at a factor just under 1, and the
    push-over that continues it raises the deflection while the load factor
    falls: the strip is past its peak. ASE says so in warning 627, that a
    push step need not carry its factor."""
    factors, deflection, result = stepped
    push = sorted(case for case in factors if 500 < case < 900)[-4:]
    assert len(push) == 4
    assert [factors[case] for case in push] == sorted(
        (factors[case] for case in push), reverse=True
    )
    assert factors[push[-1]] < 0.5 * max(factors[case] for case in factors if case > 500)
    assert [deflection[case] for case in push] == sorted(deflection[case] for case in push)
    assert 627 in {message.number for message in result.messages}


@needs_sofistik
def test_a_held_load_is_not_raised_by_the_limit_load_iteration(tmp_path):
    """LCC ULTI OFF: half the load held, a tenth raised. The strip fails at
    about 1.03 times the load either way, so the raised tenth reaches a
    factor of about (1.03 - 0.5) / 0.1 = 5.3; raised with the held half, it
    would stop at 1.03 / 0.6 = 1.7. Run: 1.0346, and 5.365, which is the
    whole load at 1.0365, 0.2 % from the plain limit."""
    from bearskin.cdb import Database
    from bearskin.run import run

    model = steel_fibre_concrete.build()
    for no, of, held, start in ((501, [901], None, 0.5),
                                (601, {901: 0.1}, {901: 0.5}, 1.0)):
        with model.analysis(f"Limit load {no}"):
            model.limit_load_iteration(30, start_factor=start, first_step=start,
                                       accuracy=0.002)
            model.analysis_system("nonlinear", nonlinear_material=True)
            model.material_curves("ultimate_design")
            model.analyse_case(no, of=of, held=held)
    dat = tmp_path / "held.dat"
    dat.write_bytes(("\r\n".join(model.deck().lines()) + "\r\n").encode("ascii"))
    result = run(dat, echo=False)
    assert result.ok, result.summary()
    with Database(dat.with_suffix(".cdb")) as db:
        cases = db.load_cases()
    plain = cases[(cases.case > 500) & (cases.case < 600)].factor.max()
    raised = cases[(cases.case > 600) & (cases.case < 700)].factor.max()
    assert 0.5 + 0.1 * raised == pytest.approx(plain, rel=0.01)


@needs_sofistik
def test_a_temperature_load_is_not_applied_again_in_each_step(tmp_path):
    """A temperature gradient is in the stresses of the primary case already.
    Copied in full into every step (LCC PLC NEW) it acted again: held at one
    factor, the strip deflected 0.90, 1.81 and 2.79 mm. load_steps repeats
    the step before with PLC YES and adds only the increase, so the steps
    stay at the one-shot 0.90 mm, and a step from 0.5 to 1.0 reaches it."""
    from bearskin.cdb import Database
    from bearskin.run import run
    from bearskin.values import Kw

    model = steel_fibre_concrete.build()
    gradient = model.load_case(title="gradient", no=5)
    gradient.quad_load(group=1, kind=Kw("DTZ"), value=10.0)

    def curves() -> None:
        model.material_curves("ultimate_design")

    model.load_steps(301, of=[gradient], factors=[1, 1, 1], each=curves)
    model.load_steps(311, of=[gradient], factors=[0.5, 1.0], each=curves)
    with model.analysis("One step"):
        model.analysis_system("nonlinear", nonlinear_material=True)
        curves()
        model.analyse_case(321, of=[gradient])
    dat = tmp_path / "gradient.dat"
    dat.write_bytes(("\r\n".join(model.deck().lines()) + "\r\n").encode("ascii"))
    result = run(dat, echo=False)
    assert result.ok, result.summary()
    with Database(dat.with_suffix(".cdb")) as db:
        w = {case: db.displacements(case)["uz"].max() for case in (301, 302, 303, 311, 312, 321)}
    for case in (301, 302, 303, 312):
        assert w[case] == pytest.approx(w[321], rel=0.01), case
    assert w[311] == pytest.approx(w[321] / 2, rel=0.01)
