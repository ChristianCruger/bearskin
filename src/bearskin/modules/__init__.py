"""Layer 2: 1:1 CADINP bindings, generated from your SOFiSTiK installation.

**The generated files are not distributed.** SOFiSTiK's command syntax — every
command, parameter name and enum value — lives in the ``.err`` files of a
licensed installation. Extracting it into this package and shipping that would
redistribute SOFiSTiK's data, so instead each user generates the bindings from
their own copy::

    python -m bearskin.generate

Anyone who can use bearskin has SOFiSTiK installed by definition, so nothing is
lost, and the bindings then match the version actually being run rather than
whichever version the maintainer happened to have.

Import a module the usual way once they are generated::

    from bearskin.modules import aqua, sofimshc
"""

from __future__ import annotations

import importlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "generated.txt"

HOW_TO_GENERATE = (
    "Generate them from your SOFiSTiK installation:\n"
    "    python -m bearskin.generate\n"
    "or, if it is installed somewhere unusual:\n"
    '    python -m bearskin.generate --install "C:\\path\\to\\SOFiSTiK 2027"'
)


class BindingsNotGenerated(ModuleNotFoundError):
    """Raised when a layer-2 module is imported before it has been generated."""


def available() -> list[str]:
    """The SOFiSTiK modules that have been generated here."""
    return sorted(
        path.stem
        for path in HERE.glob("*.py")
        if path.stem != "__init__" and not path.stem.startswith("_")
    )


def is_generated() -> bool:
    """True once :mod:`bearskin.generate` has been run at least once."""
    return bool(available())


def __getattr__(name: str):
    """Import a generated module, or explain how to generate it."""
    if name.startswith("_"):
        raise AttributeError(name)
    try:
        return importlib.import_module(f".{name}", __name__)
    except ModuleNotFoundError as exc:
        if getattr(exc, "name", "") != f"{__name__}.{name}":
            raise
        have = available()
        detail = (
            f"bindings for {name.upper()} have not been generated."
            if have
            else "no bindings have been generated yet."
        )
        if have:
            detail += f" Generated so far: {', '.join(have)}."
        raise BindingsNotGenerated(f"{detail}\n{HOW_TO_GENERATE}") from None


def __dir__() -> list[str]:
    return sorted({*available(), "available", "is_generated"})
