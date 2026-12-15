"""AQUA: the two grades and the section the design element is designed as."""

from __future__ import annotations

from dataclasses import dataclass

from bearskin.model import MaterialRef, Model, Section

from . import config


@dataclass(frozen=True)
class Materials:
    """What the rest of the model needs from this one."""

    concrete: MaterialRef
    rebar: MaterialRef
    section: Section


def build(model: Model) -> Materials:
    """Declare the grades and the design section, and hand back the handles."""
    model.code("DIN", "en199x-200x")
    concrete = model.concrete(grade="C30/37")
    rebar = model.steel(grade="B500A")

    # The T-section is never meshed. It exists so that the design element
    # knows what it is designing: the flange width and the web thickness the
    # shear and bending design need. zm is the offset of the ordinates, and
    # goes through **extra because nothing else has needed a name for it.
    section = model.section(
        height=config.SECTION_HEIGHT,
        width=config.SECTION_WIDTH,
        flange_height=config.THICKNESS,
        flange_width=config.SECTION_FLANGE_WIDTH,
        material=concrete,
        rebar=rebar,
        zm=-400,
    )
    return Materials(concrete, rebar, section)
