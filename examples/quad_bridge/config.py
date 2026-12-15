"""Every dimension of the model, in one place.

In a Teddy project these are ``STO#`` constants in a header file, or cells in
a spreadsheet another file reads. Here they are module-level constants, and
every other module imports them from here.
"""

from __future__ import annotations

HEADER = """Design of a T-section built from quad elements.
Rebuilt from decreator.dat/decreator_02_quads_simple.dat, as a Python package."""

#: Span of the beam, in metres.
SPAN = 8.0

#: Half width of the flange, in metres, and depth of the web.
FLANGE_HALF_WIDTH = 1.0
WEB_DEPTH = 1.0

#: Slab thickness of both areas, in millimetres.
THICKNESS = 200

#: Overall depth and web thickness of the design section, in millimetres.
SECTION_HEIGHT = 1200
SECTION_WIDTH = 200

#: Full flange width of the design section, in millimetres.
SECTION_FLANGE_WIDTH = 2000

#: Longest element edge, in metres.
MESH_SIZE = 0.15

#: Spacing of the design positions along the design element, in metres.
DESIGN_STEP = 0.2
