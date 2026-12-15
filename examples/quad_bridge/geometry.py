"""SOFiMSHC: the points, the lines and the two structural areas."""

from __future__ import annotations

from dataclasses import dataclass

from bearskin.model import Area, LineRef, Model

from . import config
from .materials import Materials


@dataclass(frozen=True)
class Geometry:
    """What the rest of the model needs from this one."""

    flange: Area
    web: Area
    #: The bottom edge of the web. The design element runs along it.
    soffit: LineRef


def build(model: Model, materials: Materials) -> Geometry:
    """Mesh the T-beam as two structural areas, and hand back the handles."""
    # Z points down, so the live load PZZ acts downwards. The original states
    # no gravity and gets the same by default.
    model.system("spatial", group_divisor=1000, gravity="+z")
    model.sofimshc.control(meshing="beams", element_size=config.MESH_SIZE)

    half = config.FLANGE_HALF_WIDTH
    flange_corners = [
        model.point(x, y)
        for x, y in [(0, half), (config.SPAN, half),
                     (config.SPAN, -half), (0, -half)]
    ]
    web_corners = [
        model.point(0, 0, 0, fix="pinned", no=11),
        model.point(config.SPAN, 0, 0, fix=["uy", "uz", "rx"], no=12),
        model.point(config.SPAN, 0, config.WEB_DEPTH, no=13),
        model.point(0, 0, config.WEB_DEPTH, no=14),
    ]

    flange_edges = model.lines(
        flange_corners, closed=True, caption="Flange boundary"
    )
    web_edges = model.lines(
        web_corners, closed=True, first=11, caption="Web boundary"
    )

    # The flange sits above its own surface, so the shells hang below the
    # plane the points define and meet the web.
    flange = model.area(
        thickness=config.THICKNESS, material=materials.concrete,
        boundary=flange_edges, quad_reference="above",
    )
    web = model.area(
        thickness=config.THICKNESS, material=materials.concrete,
        boundary=web_edges,
    )
    return Geometry(flange, web, web_edges[0])
