"""AQUA: the design code, the two grades and the column section."""

from __future__ import annotations

from dataclasses import dataclass

from bearskin.model import MaterialRef, Model, Section

from . import config


@dataclass(frozen=True)
class Materials:
    """What the rest of the model needs from this one."""

    concrete: MaterialRef
    rebar: MaterialRef
    column: Section


def build(model: Model) -> Materials:
    """Declare the code, the grades and the column section."""
    model.code("EN", "199X-200X-BRIDGE")
    concrete = model.concrete("Structural concrete", grade="C45/55")
    rebar = model.steel("Reinforcement", grade="B500B")

    # Convert the plan dimensions from metres to section dimensions in mm.
    column = model.section(
        height=config.COLUMN_DEPTH * 1000,
        width=config.COLUMN_WIDTH * 1000,
        material=concrete,
    )
    return Materials(concrete, rebar, column)
