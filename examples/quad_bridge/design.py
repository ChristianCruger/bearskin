"""ASE, DECREATOR, MAXIMA and BEAM: analyse, integrate, envelope, design.

Four SOFiSTiK modules in one Python module, because they are one step of the
work: turning the meshed shells back into a beam and designing it. The
``+PROG`` blocks still come out in canonical order, because
:meth:`bearskin.model.Model.deck` decides that and not this file.
"""

from __future__ import annotations

from bearskin.model import IntegrationBox, Model, design_section

from . import config
from .geometry import Geometry
from .loads import Loading
from .materials import Materials


def build(
    model: Model,
    materials: Materials,
    geometry: Geometry,
    loading: Loading,
) -> None:
    """Analyse the model and design the beam the shells add up to."""
    model.analyse()

    # One design element along the bottom edge of the web. An empty
    # IntegrationBox is a bare DSEL BOX: every element of the model is
    # integrated into it, which is right because the model holds one beam.
    model.decreator.report(design_lines="full", forces="full")
    design_line = model.design_line(
        geometry.soffit,
        section=materials.section,
        step=config.DESIGN_STEP,
        positions=[design_section(kind="SECT", ref="MID")],
        integration=IntegrationBox(),
        caption=None,
    )
    model.design_load_cases()

    model.maxima.report(all="full")
    envelope = model.superposition(
        101, rule="fundamental", base_case=2100,
        cases=[loading.dead, loading.live],
    )
    envelope.include(element="design_line", forces=["Vz", "My"])

    model.beam.report(all="extra", serviceability="no")
    model.design(design_line)
    model.design_positions_report(
        (0.0, "A1"), (config.SPAN, "B1"), position="Axis a-c", place="5",
    )
    model.combination("all", "fundamental")
