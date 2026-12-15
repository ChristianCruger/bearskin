"""ASE and MAXIMA: the analyses outside the erection sequence, and envelopes.

The stage analyses are CSM's, which computes them in the deck it writes and
the ``+apply`` directive runs. What is left for ASE is every load that is not
part of the erection sequence.

A restraint effect -- temperature here -- is proportional to stiffness, and
a cracked deck is softer than its gross section. So the temperature cases
are computed in a second analysis, with the bending stiffness of every shell
reduced, and nothing else sees the reduction.

MAXIMA then envelopes three combinations of EN 1990: the fundamental one for
the ultimate limit state, and the characteristic and quasi-permanent ones for
serviceability. The permanent actions come from the stages, as the load
cases CSM stored for them, and the variable actions from the two analyses
here. The factors are the ones each action was declared with.
"""

from __future__ import annotations

from bearskin.model import LoadCase, Model, Stage

from . import config
from .geometry import Geometry
from .loads import Loading
from .stages import Timeline

#: The self weight case computed without the erection sequence.
CAST_IN_ONE = 100

#: Where each combination stores its results: MAXIMA numbers the envelope
#: load cases from here. Clear of the load cases and of CSM's 4000 to 7999.
ULTIMATE_BASE = 10000
CHARACTERISTIC_BASE = 11000
QUASI_PERMANENT_BASE = 12000

#: Shell results worth enveloping: the bending and membrane forces a slab is
#: designed for, and the shear.
SHELL_FORCES = ["MXX", "MYY", "MXY", "VX", "VY", "NXX", "NYY", "NXY"]
BEAM_FORCES = ["N", "VY", "VZ", "MT", "MY", "MZ"]


def build(
    model: Model, geometry: Geometry, loading: Loading, timeline: Timeline
) -> None:
    """Analyse the remaining load cases, and envelope every combination."""
    model.analyse(loading.linear)
    # The self weight of the whole bridge as if it were cast in one. It is
    # in no combination; it is the check that the concrete the stages add up
    # to is the concrete the geometry describes, and the comparison that
    # shows what building in stages changed.
    model.analyse_case(
        CAST_IN_ONE, dead_load_factor=1, title="Self weight, cast in one"
    )
    with model.analysis("Restraint, cracked stiffness"):
        for group in geometry.groups.concrete:
            model.group_stiffness_reduction(
                group, modulus_x=config.CRACKED_STIFFNESS
            )
        model.analyse(loading.temperature)

    # Stages and load cases both know their action; superposition expands each
    # stage to the difference load cases CSM stores for it.
    # Stage numbers go up in twos, so only the last stage may take more than
    # two creep steps without its cases running into the next stage's.
    cases: list[LoadCase | Stage] = [
        *timeline.casts, *timeline.early_creep, *timeline.finishes,
        timeline.late_creep,
        *loading.earth, *loading.surcharge, *loading.temperature,
        *loading.wind, *loading.traffic,
    ]

    model.block("MAXIMA", "Envelopes")
    ultimate = model.superposition(
        1, rule="fundamental", base_case=ULTIMATE_BASE,
        title="ULS, fundamental", cases=cases,
    )
    ultimate.include(element="quad", forces=SHELL_FORCES)
    ultimate.include(element="beam", forces=BEAM_FORCES)

    for no, rule, base_case, title in (
        (2, "characteristic", CHARACTERISTIC_BASE, "SLS, characteristic"),
        (3, "quasi_permanent", QUASI_PERMANENT_BASE, "SLS, quasi-permanent"),
    ):
        model.superposition(
            no, rule=rule, base_case=base_case, title=title, cases=cases,
        ).include(element="quad", forces=SHELL_FORCES)
