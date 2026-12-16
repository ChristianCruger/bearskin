"""How declarations become blocks: plans, entries and the module order."""

from __future__ import annotations

import functools
import inspect
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Sequence

from ..emit import Record
from ..values import render_value

if TYPE_CHECKING:
    from ..emit import Node
    from .core import ModelCore


#: Modules must run in dependency order. This is the canonical CADINP order;
#: a module not listed keeps its first-declared position, after the known ones.
CANONICAL_ORDER = [
    "AQUA",
    "SOFIMSHC",
    # SOFIMSHA runs *after* SOFIMSHC, not before it. Where a model has both,
    # it re-opens the database the mesh generator filled -- SYST REST -- to
    # add elements to the mesh, or to name secondary groups and result sets
    # over it.
    "SOFIMSHA",
    "SOFILOAD",
    # TENDON cuts its ducts with the finished mesh and sections, adds the
    # prestress to load cases SOFILOAD declared, and CSM and ASE read it.
    "TENDON",
    "CSM",
    "ASE",
    "DECREATOR",
    "MAXIMA",
    "BEAM",
    "COLUMN",
    "BEMESS",
    "AQB",
]

#: BEMESS reads its design parameters in a block of its own. ``GEOM``, ``DIRE``
#: and ``PARA`` together are a global design parameter input, and SOFiSTiK
#: refuses them in a block that also designs: *Global design parameter PARA
#: only allowed in sepatate BEMESS run!*. So layer 3 derives that block instead
#: of asking a model script for it, and the parameters go into a run numbered
#: below every other one, which :meth:`Model._block_order` then writes first.
#: :meth:`Model.analysis` counts up from 0, so it can never reach this number.
#:
#: **And it is written straight after the mesh, not with the design.** The
#: parameters are model data: a non-linear ASE run reads them as the smeared
#: reinforcement of its solids, so a parameter run in BEMESS's canonical place,
#: after ASE, reaches that run too late. SOFiSTiK's punching example puts it
#: after SOFiMSHA for the same reason.
PARAMETER_RUN = -1

#: The modules that build the mesh. The BEMESS parameter run follows them.
MESH_MODULES = ("AQUA", "SOFIMSHC", "SOFIMSHA")

#: AQUA interpolates the sections along an axis in a block of its own, after
#: the mesh: ``INTE ALL`` reads the axis and the beam stations SOFiMSHC
#: stored, so in the first AQUA block it would find neither. Layer 3 derives
#: the block, as it derives :data:`PARAMETER_RUN`, from a structural line
#: with a section on an axis. Like that run it is a number no
#: :meth:`Model.analysis` reaches, and :meth:`Model._block_order` moves it to
#: straight after the mesh, ahead of the BEMESS parameters.
INTERPOLATION_RUN = -2

#: Default ``HEAD`` title per module. Override with :meth:`Model.block`.
DEFAULT_TITLES = {
    "AQUA": "Cross-Section & Material",
    "SOFIMSHC": "System",
    "SOFIMSHA": "Secondary Groups",
    "SOFILOAD": "Load Definition",
    "TENDON": "Prestressing",
    "CSM": "Construction Stages",
    "ASE": "Analysis",
    "DECREATOR": "Design Elements Definition",
    "MAXIMA": "Superposition",
    "BEAM": "Design",
    "BEMESS": "Shell Design",
    "AQB": "Section Design",
}

#: The ``HEAD`` title of a SOFIMSHA block that defines elements rather than
#: naming groups over a mesh.
ELEMENTS_TITLE = "Elements"

#: The ``HEAD`` title of the derived AQUA interpolation block.
INTERPOLATION_TITLE = "Section Interpolation"


# --------------------------------------------------------------------------
# Deck layout
# --------------------------------------------------------------------------

@dataclass
class BlockPlan:
    """How one ``+PROG`` block is laid out.

    ``pad_top`` and ``pad_bottom`` add a blank line just inside the block.
    Sections within a block are always separated by one blank line, so these
    only control the edges.

    ``chained`` writes the block's records into the block before it, after an
    ``END``, instead of into a ``+PROG`` of their own. See
    :meth:`Model.analysis`.
    """

    module: str
    #: None is the default of the module, found when the deck is built.
    title: str | None = None
    comment: str | None = None
    pad_top: bool = False
    pad_bottom: bool = False
    chained: bool = False


@dataclass
class Entry:
    """One declaration, waiting to be placed in a block.

    ``group`` decides section breaks: consecutive entries sharing a group land
    in one section, and a change of group starts a new one. ``node`` is either
    a :class:`~bearskin.emit.Node` or an object with a ``nodes()`` method,
    which is expanded when the deck is built so that later edits are picked up.
    """

    module: str
    group: object
    caption: str | None
    node: Any
    source: str | None = None
    #: Which block of that module the entry belongs to. A module writes one
    #: block per run, and :meth:`Model.analysis` is what opens a second.
    run: int = 0
    #: Where the entry sits inside its block, low first. It exists because a
    #: CADINP block is not always free to be written in the order a model
    #: declares it: ASE reads ``SYST`` before any ``GRP``, and a model asks
    #: for the stiffness of a group long before it says what analysis to run.
    #: Sections of equal rank keep their declared order.
    rank: int = 0


class _Missing:
    """Sentinel for 'no section started yet'."""


_MISSING = _Missing()


class _Analysis:
    """What :meth:`Model.analysis` returns: one more block of one module.

    Entering it sends every later declaration of that module into a block of
    its own; leaving it puts them back where they were. The
    :class:`BlockPlan` it yields is the new block's, so the ``with`` statement
    can title it.
    """

    def __init__(self, model: "ModelCore", module: str, run: int, plan: BlockPlan) -> None:
        self._model = model
        self._module = module
        self._run = run
        self._previous = model._runs.get(module, 0)
        self.plan = plan

    def __enter__(self) -> BlockPlan:
        self._model._runs[self._module] = self._run
        return self.plan

    def __exit__(self, *exc: object) -> None:
        self._model._runs[self._module] = self._previous


def _expand(node: Any) -> list[Node]:
    method = getattr(node, "nodes", None)
    return list(method()) if callable(method) else [node]


def _statements(node: Any) -> Iterator[tuple[str, Sequence[str]]]:
    """The name of every record a node writes, with the words of a ``CTRL``.

    Enough to tell what a record is, whichever way it was written: by a
    layer-3 method, through :meth:`Model.add`, or as the text of
    :meth:`Model.raw`, where one record may hold several statements.
    """
    for record in _expand(node):
        if not isinstance(record, Record):
            continue
        if record.args:
            name = record.name.upper()
            words = [render_value(value).strip("'\"").upper()
                     for _, value in record.args] if name == "CTRL" else ()
            yield name, words
            continue
        for line in record.name.upper().splitlines():
            # What is quoted is a title, and may hold a $ or a ; of its own.
            text = re.sub(r"'[^']*'|\"[^\"]*\"", "_", line).partition("$")[0]
            for statement in text.split(";"):
                if found := statement.split():
                    yield found[0], found[1:]


def _writes(entry: Entry, *names: str) -> bool:
    """Whether an entry writes a record of one of these names."""
    return any(name in names for name, _ in _statements(entry.node))


def _open_block(
    entries: list[Entry], *opening: Entry, latest: int | None = None
) -> None:
    """Insert entries at the head of their block, after its ``CTRL``/``ECHO``.

    Only those declared first: ``CTRL REST`` says what a ``SYST REST`` after
    it may delete, so a model that puts it ahead means it. latest is where
    the model declared the entries, and they never move down from there.
    """
    key = (opening[0].module, opening[0].run)
    at = next(
        (i for i, e in enumerate(entries) if (e.module, e.run) == key
         and not _writes(e, "CTRL", "ECHO")),
        len(entries),
    )
    if latest is not None:
        at = min(at, latest)
    entries[at:at] = opening


@dataclass
class _Parent:
    """A record, and the sub-records that bind to it.

    CADINP binds ``SSLA``, ``SPTP``, ``SLNS`` and ``SARS`` to the record of
    their kind just above them. So the sub-record is held here, by its
    parent, and written after it when the deck is built: a model names the
    parent and never has to declare the two next to each other.
    """

    node: Any
    children: list[Node] = field(default_factory=list)

    def nodes(self) -> list[Node]:
        return [*_expand(self.node), *self.children]


#: The directories whose frames :func:`_caller` passes over: the package
#: and this subpackage of it.
_PACKAGE = (Path(__file__).parent.parent, Path(__file__).parent)


@functools.lru_cache(maxsize=256)
def _external_name(filename: str) -> str | None:
    """Basename of ``filename`` if it lies outside bearskin, else ``None``.

    Caches against :data:`_PACKAGE`, which is constant at runtime.
    """
    path = Path(filename)
    if path.parent in _PACKAGE:
        return None
    return path.name


def _caller() -> str | None:
    """Name the first stack frame outside bearskin.

    SOFiSTiK reports errors against .dat line numbers, so a deck written with
    ``trace=True`` carries this above each block. :mod:`bearskin.run` reads it
    back to say which Python produced a failing record.

    Walks ``f_back`` from :func:`inspect.currentframe` rather than calling
    :func:`inspect.stack`: ``inspect.stack`` inspects source files for every
    frame on the call stack, which costs milliseconds per record on a large
    mesh.
    """
    frame = inspect.currentframe()
    if frame is None:
        return None
    try:
        frame = frame.f_back
        while frame is not None:
            name = _external_name(frame.f_code.co_filename)
            if name is not None:
                return f"{frame.f_code.co_name} in {name}:{frame.f_lineno}"
            frame = frame.f_back
        return None
    finally:
        del frame
