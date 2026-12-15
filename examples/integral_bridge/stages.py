"""CSM: the bridge is cast in two halves, then finished, then left to creep.

The first half is the first abutment, the columns and the deck up to the
construction joint a fifth of the way into the second span; the second half
is the rest. Between the casts the concrete is given time to creep and
shrink, and after the superimposed dead load a last stage runs to the end of
the design life.

**The column links enter with the slab their ring lies in**, not with the
column: the head links with the first cast of the deck. Activated with the
column instead, the links and the column's end node enter the same stage,
and an earlier version of this model, with the column feet hung off a
footing the same way, reported a rigid body mode there. And the deck joint
is not on the column axis: a ring that crosses it leaves half its nodes in
a cast that does not exist yet, held by nothing but the link springs.

CSM computes each stage and stores what the stage changed in load case 5000
plus the stage number, typed with the stage's action. A creep stage of
several steps stores one case per step, numbered on from there. That
numbering is CSM's, not this model's, so ``Stage.difference_cases`` knows it
and this file does not.
"""

from __future__ import annotations

from dataclasses import dataclass

from bearskin.model import Model, Stage

from .geometry import Geometry
from .loads import Loading

#: Relative humidity and ambient temperature for every creep step.
HUMIDITY = 70
TEMPERATURE = 10

#: Days of creep between one cast and the next.
INTERVAL = 15

#: The last creep step: to the end of a hundred-year design life, in steps.
DESIGN_LIFE = 365 * 100
LIFE_STEPS = 10


@dataclass(frozen=True)
class Timeline:
    """What the rest of the model needs from this one."""

    casts: list[Stage]
    early_creep: list[Stage]
    finishes: list[Stage]
    late_creep: Stage


def build(model: Model, geometry: Geometry, loading: Loading) -> Timeline:
    """Declare the erection sequence, and hand back the stages."""
    groups = geometry.groups
    actions = loading.actions
    stages = model.construction_stages(dead_load="AUTO")

    casts: list[Stage] = []
    early_creep: list[Stage] = []

    def cast(no: int, title: str) -> Stage:
        stage = stages.stage(no, actions.self_weight, title=title)
        casts.append(stage)
        early_creep.append(stages.stage(
            no + 2, actions.creep_early, days=INTERVAL, humidity=HUMIDITY,
            temperature=TEMPERATURE, steps=1, title=f"Creep, {INTERVAL} days",
        ))
        return stage

    # Soil springs and column links are springs too, and CSM creeps every
    # spring of a group unless told otherwise: creep_factor=0 says they do not.
    first = cast(10, "First footing")
    first.activate_groups([groups.footings[0]])
    first.activate_groups([groups.springs[0]], creep_factor=0)
    cast(14, "Abutment 1, columns").activate_groups([
        groups.walls[0], *groups.columns,
    ])
    deck = cast(18, "Deck, first cast")
    deck.activate_groups([groups.deck[0]])
    deck.activate_groups([*groups.links], creep_factor=0)
    second = cast(22, "Second footing")
    second.activate_groups([groups.footings[1]])
    second.activate_groups([groups.springs[1]], creep_factor=0)
    cast(26, "Abutment 2").activate_groups([groups.walls[1]])
    cast(30, "Deck, second cast").activate_groups([groups.deck[1]])

    finishes = []
    for no, case in ((38, loading.edge_beams), (40, loading.fill),
                     (42, loading.pavement), (44, loading.railing)):
        stage = stages.stage(no, actions.superimposed, title=case.title)
        stage.activate_loads(case, factor=1.0)
        finishes.append(stage)

    late_creep = stages.stage(
        50, actions.creep_late, days=DESIGN_LIFE, humidity=HUMIDITY,
        temperature=TEMPERATURE, steps=LIFE_STEPS, title="Creep, design life",
    )
    return Timeline(casts, early_creep, finishes, late_creep)
