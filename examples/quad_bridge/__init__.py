"""A model split across several Python modules, built into one ``.dat``.

This is the same T-beam as ``examples/quad_tbeam.py``, and it writes the same
deck. The point is not the structure; it is the file layout. A Teddy project
of any size is split over dozens of ``.dat`` files held together by
``#include``, global ``let#`` variables and a spreadsheet. **bearskin does not
reproduce that.** Python already has packages, modules and dataclasses, so the
split happens in Python and the deck comes out as one resolved file.

The layout is the one a large model would use, cut down to what this
model needs::

    quad_bridge/
    ├── __init__.py
    ├── config.py      # dimensions, in one place
    ├── materials.py   # AQUA: the grades and the design section
    ├── geometry.py    # SOFiMSHC: points, lines, areas
    ├── loads.py       # SOFiLOAD: the actions and the load cases
    ├── design.py      # ASE, DECREATOR, MAXIMA, BEAM
    └── main.py        # assembles them and builds the deck

Three rules make it work, and they are the whole of the pattern:

* **One ``Model``, passed in.** Each module takes the model as its first
  argument and adds to it. No module builds a deck, and no module is a
  singleton.
* **A module hands back handles, not numbers.** Each ``build`` returns a
  frozen dataclass of the :class:`~bearskin.model.Ref` objects the next module
  needs, so nothing downstream types an object number, and moving a
  declaration from one module to another cannot silently repoint a reference.
* **Block order is still derived.** ``materials.py`` writes AQUA and
  ``design.py`` writes four modules, and the ``+PROG`` blocks still come out in
  canonical order, because ``Model.deck()`` decides that and not the import
  order.

``Model.numbers_from`` is what scales this up: a submodule that owns a part of
a real bridge is given a block of object numbers by the file that calls it,
rather than reserving one for itself.

See ``tests/test_quad_bridge.py``.

Run it::

    python examples/quad_bridge/main.py out.dat
"""
