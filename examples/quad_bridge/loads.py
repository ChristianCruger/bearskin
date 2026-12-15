"""SOFiLOAD: the two actions and the two load cases on the flange."""

from __future__ import annotations

from dataclasses import dataclass

from bearskin.model import ActionRef, LoadCase, Model

from .geometry import Geometry


@dataclass(frozen=True)
class Loading:
    """What the rest of the model needs from this one."""

    permanent: ActionRef
    variable: ActionRef
    dead: LoadCase
    live: LoadCase


def build(model: Model, geometry: Geometry) -> Loading:
    """Load the flange, and hand back the actions and the cases."""
    permanent = model.action("G")
    variable = model.action("Q")

    # Both loads sit on the flange, which is the surface a deck is loaded on.
    dead = model.load_case(permanent, "dead load")
    dead.area_load(geometry.flange, kind="gravity", value=7.0)
    live = model.load_case(variable, "varying loads")
    live.area_load(geometry.flange, kind="global_z", value=9.0)

    return Loading(permanent, variable, dead, live)
