"""SOFiLOAD: the actions, and a load case for each thing that loads the bridge.

The actions carry the partial factors and combination coefficients of
EN 1990 Annex A2, written out rather than left to the INI file, because a
bridge model is read by a checker who wants to see them.

Traffic is Load Model 1's uniform part only, placed span by span. The tandem
systems, braking and the load groups need SOFiLOAD's ``LANE`` and ``TRAI``,
which layer 3 does not write yet (``ROADMAP.md`` item 21).
"""

from __future__ import annotations

from dataclasses import dataclass

from bearskin.model import ActionRef, LoadCase, Model, Point

from . import config
from .geometry import Geometry


@dataclass(frozen=True)
class Actions:
    self_weight: ActionRef
    superimposed: ActionRef
    creep_early: ActionRef
    creep_late: ActionRef
    earth: ActionRef
    surcharge: ActionRef
    temperature: ActionRef
    wind: ActionRef
    traffic: ActionRef


@dataclass(frozen=True)
class Loading:
    """What the rest of the model needs from this one."""

    actions: Actions
    #: The superimposed dead loads. They belong to no action: the stage that
    #: applies them gives them their type, as G_2.
    edge_beams: LoadCase
    fill: LoadCase
    pavement: LoadCase
    railing: LoadCase
    #: Everything the ordinary linear analysis computes.
    earth: list[LoadCase]
    surcharge: list[LoadCase]
    wind: list[LoadCase]
    traffic: list[LoadCase]
    #: The restraint cases, which a cracked-stiffness analysis computes.
    temperature: list[LoadCase]

    @property
    def linear(self) -> list[LoadCase]:
        return [*self.earth, *self.surcharge, *self.wind, *self.traffic]


def build(model: Model, geometry: Geometry) -> Loading:
    """Declare the actions and the load cases, and hand back the handles."""
    actions = _actions(model)
    groups = geometry.groups
    half = config.WIDTH / 2

    # -- superimposed dead load -------------------------------------------
    # Numbered from 101, clear of the stage load cases CSM writes itself.
    with model.numbers_from(load_case=101):
        edge_beams = model.load_case(title="Edge beams")
        for edge in (*geometry.left_edge, *geometry.right_edge):
            edge_beams.line_load(edge, "gravity", config.EDGE_BEAM)

        fill = model.load_case(title="Soil fill over the heels")
        fill_depth = config.ROAD_LEVEL - config.FOOTING_THICKNESS / 2000
        for area in geometry.heels:
            fill.area_load(area, kind="gravity", value=config.SOIL_WEIGHT * fill_depth)

        pavement = model.load_case(title="Pavement")
        for group in groups.deck:
            pavement.surface_pressure(
                config.PAVEMENT_WEIGHT * config.PAVEMENT_THICKNESS, group=group
            )

        railing = model.load_case(title="Railing")
        for edge in (*geometry.left_edge, *geometry.right_edge):
            railing.line_load(edge, "gravity", config.RAILING)

    # -- earth pressure at rest -------------------------------------------
    # A triangle: nothing at the road surface, k0 * gamma * depth below it.
    # QUAD gives the value at one reference point and its gradient in z, so
    # the load is the line p = gradient * (z - road level), in global x
    # towards the span. One case per abutment, both permanent.
    gradient = config.K0 * config.SOIL_WEIGHT
    earth = []
    surcharge = []
    for index, towards_span in enumerate((1.0, -1.0)):
        case = model.load_case(
            actions.earth, f"Earth pressure, abutment {index + 1}"
        )
        case.quad_load(
            kind="global_x",
            value=0,
            group=groups.walls[index],
            reference=Point(0, 0, config.ROAD_LEVEL),
            gradient=(0, 0, -towards_span * gradient),
        )
        earth.append(case)

        case = model.load_case(
            actions.surcharge, f"Traffic surcharge, abutment {index + 1}"
        )
        case.quad_load(
            kind="global_x",
            value=towards_span * config.K0 * config.SURCHARGE,
            group=groups.walls[index],
        )
        surcharge.append(case)

    # -- temperature ------------------------------------------------------
    temperature = []
    for title, change in (("Uniform contraction", config.CONTRACTION),
                          ("Uniform expansion", config.EXPANSION)):
        case = model.load_case(actions.temperature, title)
        for group in groups.concrete:
            case.uniform_temperature(change, group=group)
        temperature.append(case)
    for title, difference in (("Deck top warmer", config.GRADIENT_WARM),
                              ("Deck top cooler", config.GRADIENT_COOL)):
        case = model.load_case(actions.temperature, title)
        for group in groups.deck:
            case.temperature_gradient(difference, group=group)
        temperature.append(case)

    # -- wind -------------------------------------------------------------
    wind = []
    for title, edges, sign in (("Wind towards +y", geometry.left_edge, 1.0),
                               ("Wind towards -y", geometry.right_edge, -1.0)):
        case = model.load_case(actions.wind, title)
        for edge in edges:
            case.line_load(edge, "global_y", sign * config.WIND)
        wind.append(case)

    # -- traffic ----------------------------------------------------------
    # Load Model 1, uniform part: the first lane at the +y edge, the rest of
    # the carriageway at the lower value, one span at a time. "gravity" acts
    # along gravity; "global_z" would be global +z, which is up here.
    lane = half - config.LANE_WIDTH
    top = config.DECK_LEVEL
    traffic = []
    start = 0.0
    for index, span in enumerate(config.SPANS):
        end = start + span
        case = model.load_case(
            actions.traffic, f"LM1 uniform load, span {index + 1}"
        )
        case.quad_patch_load(
            [Point(start, lane, top), Point(end, lane, top),
             Point(end, half, top), Point(start, half, top)],
            kind="gravity", value=config.LANE_UDL,
        )
        case.quad_patch_load(
            [Point(start, -half, top), Point(end, -half, top),
             Point(end, lane, top), Point(start, lane, top)],
            kind="gravity", value=config.REMAINING_UDL,
        )
        traffic.append(case)
        start = end

    return Loading(
        actions, edge_beams, fill, pavement, railing,
        earth, surcharge, wind, traffic, temperature,
    )


def _actions(model: Model) -> Actions:
    """The actions, with the factors of EN 1990 Annex A2 written out."""
    def permanent(kind: str, title: str, partial: float = 1.35) -> ActionRef:
        return model.action(
            kind, partial_uls=partial, partial_fav=1.0, part="G",
            superposition="perm", title=title,
        )

    def variable(
        kind: str, title: str, partial: float, psi: tuple[float, float, float],
        rule: str = "exclusive",
    ) -> ActionRef:
        psi0, psi1, psi2 = psi
        return model.action(
            kind, partial_uls=partial, partial_fav=0, psi0=psi0, psi1=psi1,
            psi2=psi2, part="Q", superposition=rule, title=title,
        )

    return Actions(
        self_weight=permanent("G_1", "Self weight"),
        superimposed=permanent("G_2", "Superimposed dead load"),
        # Creep and shrinkage are imposed deformations, taken at 1.0 either
        # way.
        creep_early=permanent("C_1", "Creep, construction", partial=1.0),
        creep_late=permanent("C_2", "Creep, service", partial=1.0),
        earth=permanent("R", "Earth pressure at rest"),
        surcharge=variable("RQ", "Traffic surcharge", 1.35, (0.75, 0.75, 0.0)),
        temperature=variable("T", "Temperature", 1.5, (0.6, 0.6, 0.5)),
        wind=variable("W", "Wind", 1.5, (0.6, 0.2, 0.0)),
        traffic=variable("Q", "Traffic, LM1 uniform", 1.35, (0.4, 0.4, 0.0),
                         rule="conditional"),
    )
