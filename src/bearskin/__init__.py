"""bearskin: generate SOFiSTiK CADINP input files from Python.

Three layers, described in README.md:

* :mod:`bearskin.emit` and :mod:`bearskin.values` -- the core emitter;
* :mod:`bearskin.modules` -- bindings generated from the SOFiSTiK .err files;
* :mod:`bearskin.model` -- the hand-written ergonomic layer.

:mod:`bearskin.run` closes the loop: it runs a generated deck through SOFiSTiK
and returns the diagnostics as Python objects, traced back to the code that
produced them.
"""

from .check import CheckError, Problem, advisories, check, report
from .emit import Blank, Block, Comment, Deck, Node, Record, align_comments
from .run import Message, Result, SofistikError, SofistikNotFound, find_sofistik, run
from .stamp import StaleResults
from .values import Kw, Q, Raw, Str, Var, render_value

__version__ = "0.2.0"

__all__ = [
    "Blank",
    "Block",
    "CheckError",
    "Comment",
    "Deck",
    "Kw",
    "Message",
    "Node",
    "Problem",
    "Q",
    "Raw",
    "Record",
    "Result",
    "SofistikError",
    "SofistikNotFound",
    "StaleResults",
    "Str",
    "Var",
    "advisories",
    "align_comments",
    "check",
    "find_sofistik",
    "render_value",
    "report",
    "run",
]
