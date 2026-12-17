"""Search and inspect bearskin's API without hunting across source files.

Works for both humans in a terminal and AI agents discovering what Layer 3,
:mod:`bearskin.settings`, :mod:`bearskin.cdb` and (when generated) Layer 2
support::

    python -m bearskin.lookup                     # grouped overview of Layer 3
    python -m bearskin.lookup punching            # search across all layers
    python -m bearskin.lookup -s Model.area       # full signature + docstring
    python -m bearskin.lookup -s beam.control     # curated BEAM CTRL options
    python -m bearskin.lookup -s sofimshc.sln     # Layer-2 params, units, enums
    python -m bearskin.lookup --layer cadinp sln  # search Layer 2 only
"""

from __future__ import annotations

import argparse
import importlib
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import cdb, printout, settings
from .model import (
    Area,
    Axis,
    ConstructionStages,
    ElementGroup,
    LoadCase,
    Model,
    NodeGrid,
    Sketch,
    Superposition,
    TendonAxis,
    __all__ as MODEL_EXPORTS,
)
from .model.analysis import Analysis
from .model.core import ModelCore
from .model.design import Design
from .model.elements import Elements
from .model.loads import Loads
from .model.materials import Materials
from .model.shells import ShellDesign
from .model.stages import Stages
from .model.structure import Structure
from .model.tendons import Tendons
from .modules import BindingsNotGenerated

__all__ = [
    "Entry",
    "describe",
    "entries",
    "main",
    "overview",
    "search",
]

LAYERS = ("model", "settings", "results", "cadinp")

_LAYER_PRIORITY = {"model": 0, "settings": 1, "results": 2, "cadinp": 3}

#: Domain sections for :func:`overview`, in workflow order.
_MODEL_GROUPS: tuple[tuple[str, type], ...] = (
    ("Core & deck", ModelCore),
    ("Materials & sections (AQUA)", Materials),
    ("Structural geometry (SOFiMSHC)", Structure),
    ("Direct FE elements (SOFiMSHA)", Elements),
    ("Actions & loads (SOFiLOAD)", Loads),
    ("Prestressing (TENDON)", Tendons),
    ("Construction stages (CSM)", Stages),
    ("Analysis (ASE)", Analysis),
    ("Design & superposition (DECREATOR / MAXIMA / BEAM / AQB)", Design),
    ("Shell design & punching (BEMESS)", ShellDesign),
)

_HANDLE_CLASSES: tuple[type, ...] = (
    LoadCase,
    Area,
    Axis,
    ElementGroup,
    NodeGrid,
    Sketch,
    ConstructionStages,
    Superposition,
    TendonAxis,
)

_SETTINGS_FACADES: tuple[tuple[str, type], ...] = (
    ("model.aqua", settings.AquaSettings),
    ("model.sofimshc", settings.MeshSettings),
    ("model.sofiload", settings.LoadSettings),
    ("model.decreator", settings.DesignElementSettings),
    ("model.maxima", settings.SuperpositionSettings),
    ("model.beam", settings.BeamSettings),
    ("model.bemess", settings.ShellDesignSettings),
    ("model.ase", settings.AnalysisSettings),
)


@dataclass(frozen=True)
class Entry:
    """One discoverable symbol in bearskin."""

    layer: str
    name: str
    signature: str
    summary: str
    doc: str

    def one_line(self) -> str:
        tail = f" -- {self.summary}" if self.summary else ""
        return f"[{self.layer}] {self.name}{self.signature}{tail}"

    def full(self) -> str:
        header = f"[{self.layer}] {self.name}{self.signature}"
        if not self.doc:
            return header
        return f"{header}\n\n{self.doc}"


def _clean_doc(obj: Any) -> tuple[str, str]:
    doc = inspect.getdoc(obj) or ""
    if not doc:
        return "", ""
    first = doc.splitlines()[0].strip()
    return first, doc


#: Internal emitter hooks on handle classes that are not user modeling API.
_INTERNAL_HANDLE_METHODS = frozenset({"render", "nodes"})


class _BareAnnotation:
    """Wrapper whose ``repr`` prints a stringified annotation without quotes."""

    def __init__(self, text: str) -> None:
        self._text = text

    def __repr__(self) -> str:
        return self._text


def _clean_annotation(ann: Any) -> Any:
    if ann is inspect.Parameter.empty or not isinstance(ann, str):
        return ann
    text = ann.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1]
    return _BareAnnotation(text)


def _signature(obj: Any, *, drop_self: bool = False) -> str:
    try:
        sig = inspect.signature(obj)
    except (TypeError, ValueError):
        return ""
    params = list(sig.parameters.values())
    if drop_self and params and params[0].name in ("self", "cls"):
        params = params[1:]
    cleaned = [
        p.replace(annotation=_clean_annotation(p.annotation)) for p in params
    ]
    return str(
        sig.replace(
            parameters=cleaned,
            return_annotation=_clean_annotation(sig.return_annotation),
        )
    )


def _collect_model() -> list[Entry]:
    import bearskin.model as model_mod

    out: list[Entry] = []
    seen: set[str] = set()

    for _, cls in _MODEL_GROUPS:
        for name, member in cls.__dict__.items():
            if name.startswith("_") or not callable(member):
                continue
            key = f"Model.{name}"
            if key in seen:
                continue
            seen.add(key)
            summary, doc = _clean_doc(member)
            out.append(
                Entry("model", key, _signature(member, drop_self=True), summary, doc)
            )

    for cls in _HANDLE_CLASSES:
        for name, member in cls.__dict__.items():
            if (
                name.startswith("_")
                or name in _INTERNAL_HANDLE_METHODS
                or not callable(member)
            ):
                continue
            key = f"{cls.__name__}.{name}"
            if key in seen:
                continue
            seen.add(key)
            summary, doc = _clean_doc(member)
            out.append(
                Entry("model", key, _signature(member, drop_self=True), summary, doc)
            )

    # Top-level helper functions exported from bearskin.model (design_positions,
    # face_positions, brick_grid, quad_grid, at_point, ...).
    for name in MODEL_EXPORTS:
        if name.startswith("_"):
            continue
        obj = getattr(model_mod, name, None)
        if inspect.isfunction(obj):
            summary, doc = _clean_doc(obj)
            out.append(Entry("model", name, _signature(obj), summary, doc))

    return out


def _collect_settings() -> list[Entry]:
    out: list[Entry] = []
    for prefix, cls in _SETTINGS_FACADES:
        for name, member in cls.__dict__.items():
            if name.startswith("_") or not callable(member):
                continue
            summary, doc = _clean_doc(member)
            out.append(
                Entry(
                    "settings",
                    f"{prefix}.{name}",
                    _signature(member, drop_self=True),
                    summary,
                    doc,
                )
            )
    for name, member in inspect.getmembers(settings, inspect.isfunction):
        if name.startswith("_"):
            continue
        summary, doc = _clean_doc(member)
        out.append(
            Entry("settings", f"settings.{name}", _signature(member), summary, doc)
        )
    return out


def _collect_results() -> list[Entry]:
    out: list[Entry] = []
    for name, member in cdb.Database.__dict__.items():
        if name.startswith("_") or not callable(member):
            continue
        summary, doc = _clean_doc(member)
        out.append(
            Entry(
                "results",
                f"Database.{name}",
                _signature(member, drop_self=True),
                summary,
                doc,
            )
        )
    for name, member in inspect.getmembers(printout, inspect.isfunction):
        if name.startswith("_"):
            continue
        summary, doc = _clean_doc(member)
        out.append(
            Entry("results", f"printout.{name}", _signature(member), summary, doc)
        )
    return out


def _generated_module_names() -> list[str]:
    mod_dir = Path(__file__).resolve().parent / "modules"
    if not mod_dir.is_dir():
        return []
    return sorted(
        p.stem for p in mod_dir.glob("*.py") if p.stem != "__init__"
    )


def _collect_cadinp() -> list[Entry]:
    out: list[Entry] = []
    for mod_name in _generated_module_names():
        try:
            mod = importlib.import_module(f".modules.{mod_name}", __package__)
        except (ImportError, BindingsNotGenerated):
            continue
        spec_map = getattr(mod, "_SPEC", {})
        for func_name in getattr(mod, "__all__", ()):
            func = getattr(mod, func_name, None)
            if func is None:
                continue
            summary, doc = _clean_doc(func)
            # Build a compact signature showing parameter names from _SPEC.
            cmd_name = func_name.upper().rstrip("_")
            cmd_spec = spec_map.get(cmd_name)
            if cmd_spec is not None and cmd_spec.params:
                names = [p.py for p in cmd_spec.params]
                if len(names) > 8:
                    sig = "(" + ", ".join(names[:8]) + f", ... +{len(names) - 8})"
                else:
                    sig = "(" + ", ".join(names) + ")"
            else:
                sig = "(**params)"
            out.append(Entry("cadinp", f"{mod_name}.{func_name}", sig, summary, doc))
    return out


def entries(*, layer: str | None = None, include_cadinp: bool = True) -> list[Entry]:
    """Return every indexed symbol, optionally restricted to one ``layer``."""
    if layer is not None and layer not in LAYERS:
        raise ValueError(
            f"unknown layer {layer!r}; use one of {', '.join(LAYERS)}"
        )
    out: list[Entry] = []
    if layer in (None, "model"):
        out.extend(_collect_model())
    if layer in (None, "settings"):
        out.extend(_collect_settings())
    if layer in (None, "results"):
        out.extend(_collect_results())
    if layer == "cadinp" or (layer is None and include_cadinp):
        out.extend(_collect_cadinp())
    return out


def search(
    query: str,
    *,
    layer: str | None = None,
    limit: int = 20,
) -> list[Entry]:
    """Find bearskin symbols matching every whitespace-separated term in ``query``.

    Matches against symbol names, signatures and docstrings (case-insensitive).
    Exact and name matches rank ahead of docstring-only matches, and Layer-3
    symbols rank ahead of raw Layer-2 CADINP records.
    """
    terms = [t.lower() for t in query.split() if t.strip()]
    if not terms:
        return entries(layer=layer)[:limit]

    scored: list[tuple[tuple[int, int, str], Entry]] = []
    for item in entries(layer=layer):
        name_low = item.name.lower()
        sig_low = item.signature.lower()
        doc_low = item.doc.lower()
        haystack = f"{name_low} {sig_low} {doc_low}"
        if not all(term in haystack for term in terms):
            continue
        short_name = name_low.split(".")[-1]
        if len(terms) == 1 and (short_name == terms[0] or name_low == terms[0]):
            match_rank = 0
        elif all(term in name_low for term in terms):
            match_rank = 1
        elif all(term in f"{name_low} {sig_low}" for term in terms):
            match_rank = 2
        else:
            match_rank = 3
        scored.append(
            ((match_rank, _LAYER_PRIORITY.get(item.layer, 9), item.name), item)
        )

    scored.sort(key=lambda pair: pair[0])
    return [item for _, item in scored[:limit]]


def describe(target: str) -> str:
    """Return the full signature and docstring for one symbol by name.

    Accepts qualified or unqualified names (case-insensitive), e.g.
    ``"Model.punching_check"``, ``"punching_check"``, ``"beam.control"``,
    ``"Database.beam_forces"``, or ``"sofimshc.sln"``.
    """
    needle = target.strip().lower()
    if not needle:
        raise ValueError("give a symbol name to describe")

    all_entries = entries()
    exact = [e for e in all_entries if e.name.lower() == needle]
    if not exact:
        # Allow omitting the leading "model." / "Model." / "Database." prefix.
        exact = [
            e
            for e in all_entries
            if e.name.lower().endswith(f".{needle}")
        ]
    if not exact:
        raise KeyError(
            f"no bearskin symbol named {target!r}; try search({target!r})"
        )
    exact.sort(key=lambda e: (_LAYER_PRIORITY.get(e.layer, 9), e.name))
    return "\n\n---\n\n".join(e.full() for e in exact)


def overview() -> str:
    """A compact, grouped map of Layer 3, curated settings, and result readers."""
    lines: list[str] = [
        "bearskin API overview (use `python -m bearskin.lookup -s <name>` for details)",
        "",
    ]

    for heading, cls in _MODEL_GROUPS:
        methods = sorted(
            name
            for name, member in cls.__dict__.items()
            if not name.startswith("_") and callable(member)
        )
        if not methods:
            continue
        lines.append(f"## {heading}")
        for name in methods:
            member = getattr(Model, name)
            summary, _ = _clean_doc(member)
            tail = f" -- {summary}" if summary else ""
            lines.append(f"  Model.{name}{tail}")
        lines.append("")

    lines.append("## Handle methods")
    for cls in _HANDLE_CLASSES:
        methods = sorted(
            name
            for name, member in cls.__dict__.items()
            if not name.startswith("_")
            and name not in _INTERNAL_HANDLE_METHODS
            and callable(member)
        )
        if methods:
            lines.append(f"  {cls.__name__}: {', '.join(methods)}")
    lines.append("")

    lines.append("## Curated settings facades (bearskin.settings)")
    for prefix, cls in _SETTINGS_FACADES:
        methods = sorted(
            name
            for name, member in cls.__dict__.items()
            if not name.startswith("_") and callable(member)
        )
        lines.append(f"  {prefix}: {', '.join(methods)}")
    lines.append("")

    lines.append("## Results database (bearskin.cdb.Database)")
    db_methods = sorted(
        name
        for name, member in cdb.Database.__dict__.items()
        if not name.startswith("_") and callable(member)
    )
    for name in db_methods:
        summary, _ = _clean_doc(getattr(cdb.Database, name))
        tail = f" -- {summary}" if summary else ""
        lines.append(f"  Database.{name}{tail}")
    lines.append("")

    mods = _generated_module_names()
    if mods:
        lines.append(
            f"## Generated Layer-2 modules ({len(mods)}): {', '.join(mods)}"
        )
        lines.append(
            "  Query any command with: python -m bearskin.lookup -s <module>.<cmd>"
        )
    else:
        lines.append(
            "## Layer-2 modules: not generated yet (run `python -m bearskin.generate`)"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None, *, prog: str = "python -m bearskin.lookup") -> int:
    parser = argparse.ArgumentParser(
        prog=prog, allow_abbrev=False,
        description="Search and inspect bearskin Layer 3, settings, CDB, and Layer 2 APIs.",
    )
    parser.add_argument(
        "query",
        nargs="*",
        help="Keywords to search for (omit for a grouped Layer-3 overview).",
    )
    parser.add_argument(
        "-s",
        "--show",
        metavar="NAME",
        help=(
            "Show the full signature and docstring for one symbol "
            "(e.g. Model.area, beam.control, sofimshc.sln)."
        ),
    )
    parser.add_argument(
        "--layer",
        choices=LAYERS,
        default=None,
        help="Restrict search to one layer.",
    )
    parser.add_argument(
        "-n",
        "--limit",
        type=int,
        default=20,
        help="Maximum number of search results (default: 20).",
    )
    args = parser.parse_args(argv)

    if args.show:
        try:
            print(describe(args.show))
        except KeyError as exc:
            print(exc.args[0])
            return 1
        return 0

    if not args.query and args.layer is None:
        print(overview())
        return 0

    matches = search(" ".join(args.query), layer=args.layer, limit=args.limit)
    if not matches:
        print(f"No matches for {' '.join(args.query)!r}.")
        return 1
    for item in matches:
        print(item.one_line())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
