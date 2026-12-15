"""Every dimension and load value of the bridge, in one place.

Coordinates are global and in metres: x runs along the bridge from the first
abutment, y across it with the deck centred on y = 0, and z upwards from the
mid-plane of the footings. Every structural area is modelled at its
mid-plane, so the deck sits at z = ``DECK_LEVEL`` and the footings at z = 0.
Thicknesses are in millimetres, because that is what ``Model.area`` takes.
"""

from __future__ import annotations

HEADER = "Two-span integral road bridge: slab deck, abutment walls, three columns."

# -- the deck --------------------------------------------------------------

#: Span lengths between the abutment walls and the column axis.
SPANS = (12.5, 12.5)

#: Width of the deck; it runs from -WIDTH/2 to +WIDTH/2 across.
WIDTH = 11.0

#: Height of the deck mid-plane above the footing mid-plane.
DECK_LEVEL = 7.5

DECK_THICKNESS = 800

#: The deck is cast in two parts. The joint is not over the columns but a
#: fifth of the way into the second span, near where the permanent moment
#: changes sign, so that the first cast carries the whole pier head.
JOINT = SPANS[0] + 0.2 * SPANS[1]

# -- the substructure ------------------------------------------------------

WALL_THICKNESS = 600
FOOTING_THICKNESS = 1000

#: Abutment footing: how far it reaches in front of the wall (into the span)
#: and behind it (under the fill), and how far past the deck on each side.
TOE = 2.0
HEEL = 1.0
FOOTING_OVERHANG = 1.0

#: The three columns stand on the axis between the spans, at these offsets
#: across the deck. Each is fixed at its foot, at z = 0: the pier foundation
#: is not modelled.
COLUMNS = (-3.0, 0.0, 3.0)

#: Rectangular column dimensions in metres, along and across the bridge.
COLUMN_DEPTH = 0.8
COLUMN_WIDTH = 1.2

# -- soil and couplings ----------------------------------------------------

#: Vertical bedding modulus under the abutment footings, in kN/m3, and the fraction
#: of it that acts horizontally.
BEDDING = 9e4
LATERAL_BEDDING_RATIO = 0.13

#: Stiffness of the springs that hang the deck off the column heads, in kN/m3. Stiff enough to be rigid, soft enough to condition.
LINK_STIFFNESS = 1e9

# -- mesh -------------------------------------------------------------------

ELEMENT_SIZE = 0.7

# -- loads -------------------------------------------------------------------

#: Unit weights, in kN/m3.
SOIL_WEIGHT = 20.0
PAVEMENT_WEIGHT = 23.0

PAVEMENT_THICKNESS = 0.10

#: Line loads along each deck edge, in kN/m.
EDGE_BEAM = 7.5
RAILING = 1.0

#: At-rest earth pressure coefficient.
K0 = 0.5

#: Level of the road surface, which is the top of the fill behind the walls.
ROAD_LEVEL = DECK_LEVEL + DECK_THICKNESS / 2000 + PAVEMENT_THICKNESS

#: Traffic surcharge on the fill behind an abutment, in kN/m2.
SURCHARGE = 10.0

#: Uniform temperature change of the whole structure, in degrees.
CONTRACTION = -25.0
EXPANSION = 20.0

#: Temperature difference through the deck, top face warmer and cooler.
GRADIENT_WARM = 15.0
GRADIENT_COOL = -8.0

#: Bending stiffness factor for the restraint cases: a cracked section.
CRACKED_STIFFNESS = 0.5

#: Transverse wind on the deck, as a line load on the windward edge, in kN/m.
WIND = 3.5

#: Load Model 1 uniform loads, in kN/m2: the first notional lane, which is
#: 3 m wide at the +y edge, and everything else.
LANE_WIDTH = 3.0
LANE_UDL = 9.0
REMAINING_UDL = 2.5
