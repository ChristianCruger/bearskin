"""Assemble the bridge from its modules and build one deck.

Run it::

    python examples/integral_bridge/main.py out.dat
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))

from bearskin.cli import main  # noqa: E402
from bearskin.model import Model  # noqa: E402

from integral_bridge import (  # noqa: E402
    analysis,
    config,
    geometry,
    loads,
    materials,
    stages,
)


def build() -> Model:
    """Build the whole model and return it."""
    model = Model(header=config.HEADER)
    grades = materials.build(model)
    shape = geometry.build(model, grades)
    loading = loads.build(model, shape)
    timeline = stages.build(model, shape, loading)
    analysis.build(model, shape, loading, timeline)
    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
