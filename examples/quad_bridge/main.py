"""Assemble the model from its modules and build one deck.

This file is short on purpose. It creates the ``Model``, titles the two blocks
whose default titles the reference deck does not use, and then calls each
module in turn, passing the handles along. Nothing here knows a dimension, a
material or an object number.

Run it::

    python examples/quad_bridge/main.py out.dat
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))

from bearskin.cli import main  # noqa: E402
from bearskin.model import Model  # noqa: E402

from quad_bridge import config, design, geometry, loads, materials  # noqa: E402


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=config.HEADER, trace=False)
    model.block("MAXIMA", "Design Combination")
    model.block("BEAM", "Beam ULS design")

    grades = materials.build(model)
    shape = geometry.build(model, grades)
    loading = loads.build(model, shape)
    design.build(model, grades, shape, loading)

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
