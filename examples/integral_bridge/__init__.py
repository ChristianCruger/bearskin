"""A two-span integral road bridge, built as a Python package.

A slab deck cast monolithic with two abutment walls and a row of three
columns, each wall standing on a rectangular footing bedded on soil, each
column fixed at its foot, and an erection sequence cast in two halves. It is
a generic structure: straight and level, with no wing walls and no pier
foundation, and the dimensions are round numbers.

It is the first model here that nothing is compared against, so
``tests/test_integral_bridge.py`` checks what can be checked without a
reference: that SOFiSTiK runs the deck clean, and that every printed load
sum agrees with a hand calculation.

The layout is the one ``examples/quad_bridge/`` set out::

    integral_bridge/
    ├── config.py      # every dimension and load value, in one place
    ├── materials.py   # AQUA: the grades and the column section
    ├── geometry.py    # SOFiMSHC: deck, walls, columns, footings, springs
    ├── loads.py       # SOFiLOAD: the actions and the load cases
    ├── stages.py      # CSM: casting in two halves, then creep
    ├── analysis.py    # ASE and MAXIMA
    └── main.py        # assembles them and builds the deck

Run it::

    python examples/integral_bridge/main.py out.dat
"""
