"""Layer 1: the core emitter.

This layer knows about CADINP text structure and nothing about SOFiSTiK
semantics: records, parameters, comments, indentation, program blocks and the
line-continuation rule. Everything above it produces objects defined here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .values import render_value

NEWLINE = "\r\n"
MAX_RECORD_WIDTH = 100
CONTINUATION = "$$"


class Node:
    """One item in the body of a program block."""

    def render(self, width: int | None) -> list[str]:  # pragma: no cover - abstract
        raise NotImplementedError


@dataclass
class Blank(Node):
    """An empty line, used to separate groups of records."""

    count: int = 1

    def render(self, width: int | None) -> list[str]:
        return [""] * self.count


@dataclass
class Comment(Node):
    """A comment line.

    ``style="$"`` is the ordinary inline comment character. ``style="!"`` is
    used for file and block headers. ``style="label"`` emits a Teddy fold
    marker (``!*!Label ...``).
    """

    text: str
    style: str = "$"
    indent: int = 0

    def render(self, width: int | None) -> list[str]:
        prefix = {"$": "$ ", "!": "! ", "label": "!*!Label "}[self.style]
        pad = " " * self.indent
        return [f"{pad}{prefix}{line}".rstrip() for line in self.text.split("\n")]


@dataclass
class Record(Node):
    """One CADINP record, e.g. ``SPT 1 X 0 Y 0 Z 0 FIX PPMX``.

    ``args`` is an ordered list of ``(key, value)`` pairs. A ``key`` of ``None``
    emits the value positionally, which CADINP allows for leading parameters
    given in their declared order.
    """

    name: str
    args: Sequence[tuple[str | None, object]] = ()
    comment: str | None = None
    indent: int = 0
    comment_col: int | None = None
    #: The Python line that declared it, when the model traces. Never written:
    #: the deck carries one trace comment per block, and this is for tools,
    #: such as :mod:`bearskin.view`, that want it per object.
    source: str | None = field(default=None, compare=False, repr=False)

    def tokens(self) -> list[str]:
        out = [self.name]
        for key, value in self.args:
            if key is not None:
                out.append(key)
            out.append(render_value(value))
        return out

    def render(self, width: int | None) -> list[str]:
        pad = " " * self.indent
        body = " ".join(self.tokens())
        line = f"{pad}{body}"
        if self.comment:
            if not body:
                line = f"{pad}$ {self.comment}"
            else:
                column = self.comment_col or len(line) + 2
                line = f"{line:<{column}}$ {self.comment}"
        if width is None or len(line) <= width:
            return [line]
        return _wrap(pad, self.tokens(), self.comment, width)


def _wrap(pad: str, tokens: list[str], comment: str | None, width: int) -> list[str]:
    """Break a long record across lines with the ``$$`` continuation marker."""
    lines: list[str] = []
    current = pad + tokens[0]
    for token in tokens[1:]:
        candidate = f"{current} {token}"
        if len(candidate) + 1 + len(CONTINUATION) > width and current.strip():
            lines.append(f"{current} {CONTINUATION}")
            current = f"{pad}    {token}"
        else:
            current = candidate
    if comment:
        current = f"{current}  $ {comment}"
    lines.append(current)
    return lines


@dataclass
class Directive:
    """A CADINP line that sits *between* program blocks.

    ``+apply``, ``+sys`` and ``#include`` are read by the CADINP preprocessor
    before any module starts, so they are not records and they belong to no
    block. CSM is the reason this exists: it does not compute in its own
    block. It writes a second deck, ``<name>_csm.dat``, and the first deck has
    to apply it, or the stage table parses and nothing is analysed.

    A directive is not numbered. :class:`Deck` counts ``urs:`` over the
    ``+PROG`` blocks alone.
    """

    text: str
    comment: str | None = None

    def render(self) -> list[str]:
        if self.comment:
            return [f"{self.text}  $ {self.comment}"]
        return [self.text]


@dataclass
class Block:
    """A ``+PROG ... END`` program block.

    ``urs`` is filled in by :class:`Deck` so that the run sequence stays
    consecutive no matter how the blocks were assembled.
    """

    module: str
    title: str = ""
    comment: str | None = None
    body: list[Node] = field(default_factory=list)
    source: str | None = None

    def add(self, *nodes: Node) -> "Block":
        self.body.extend(nodes)
        return self

    def record(self, name: str, *args, **kwargs) -> "Block":
        return self.add(Record(name, *args, **kwargs))

    def comment_line(self, text: str, style: str = "$", indent: int = 0) -> "Block":
        return self.add(Comment(text, style, indent))

    def blank(self, count: int = 1) -> "Block":
        return self.add(Blank(count))

    def raw(self, text: str) -> "Block":
        """Escape hatch: insert verbatim CADINP text."""
        return self.add(Record(text.rstrip("\n"), ()))

    def _emitted(
        self, urs: int, width: int | None, trace: bool
    ) -> list[tuple[str, str | None]]:
        """Physical lines of this block paired with their Python source."""
        out: list[tuple[str, str | None]] = []
        if trace and self.source:
            out.append((f"$ generated by {self.source}", None))
        head = f"+PROG {self.module.upper()} urs:{urs}"
        if self.comment:
            head = f"{head} $ {self.comment}"
        out.append((head, self.source))
        if self.title:
            out.append((f"HEAD {self.title}", self.source))
        for node in self.body:
            origin = (
                node.source
                if isinstance(node, Record) and node.source
                else self.source
            )
            for rendered in node.render(width):
                for physical in rendered.split("\n"):
                    out.append((physical, origin))
        out.append(("END", self.source))
        return out

    def render(self, urs: int, width: int | None, trace: bool) -> list[str]:
        return [line for line, _ in self._emitted(urs, width, trace)]


@dataclass
class Deck:
    """A whole ``.dat`` file: a header comment plus an ordered list of blocks.

    ``trace`` adds a comment above each block naming the Python code that
    produced it. SOFiSTiK reports errors against ``.dat`` line numbers, so this
    is how a reported line is traced back to its source.

    ``width`` is off by default. Set it to enable ``$$`` continuation: CADINP
    accepts long records and SOFiSTiK's own decks run past 100 characters, so
    wrapping is a house style, not a syntax rule.
    """

    header: str | None = None
    blocks: list[Block | Directive] = field(default_factory=list)
    width: int | None = None
    trace: bool = True

    def block(self, module: str, title: str = "", **kwargs) -> Block:
        blk = Block(module, title, **kwargs)
        self.blocks.append(blk)
        return blk

    def add(self, *blocks: "Block | Directive") -> "Deck":
        self.blocks.extend(blocks)
        return self

    @property
    def programs(self) -> list[Block]:
        """The ``+PROG`` blocks alone, without the directives between them."""
        return [item for item in self.blocks if isinstance(item, Block)]

    def _emitted(self) -> list[tuple[str, str | None]]:
        """Physical lines of the whole deck paired with their Python source.

        Single source of truth for :meth:`lines` and :meth:`source_map` so
        line numbers always stay in sync across headers, directives, trace
        comments, ``$$`` wrapping and multi-line raw text.
        """
        out: list[tuple[str, str | None]] = []
        if self.header:
            for line in _banner(self.header):
                out.append((line, None))
            out.append(("", None))
        urs = 0
        for index, item in enumerate(self.blocks):
            if isinstance(item, Directive):
                for rendered in item.render():
                    for physical in rendered.split("\n"):
                        out.append((physical, None))
            else:
                urs += 1
                out.extend(item._emitted(urs, self.width, self.trace))
            if index == len(self.blocks) - 1:
                continue
            # A directive belongs to the block it follows, so it is separated
            # by one blank line; two blank lines stay between whole blocks.
            neighbour = self.blocks[index + 1]
            gap = (
                1
                if isinstance(item, Directive) or isinstance(neighbour, Directive)
                else 2
            )
            out.extend([("", None)] * gap)
        return out

    def lines(self) -> list[str]:
        return [line for line, _ in self._emitted()]

    def source_map(self) -> dict[int, str]:
        """Map 1-based ``.dat`` line numbers to the Python source that emitted them.

        Prefers each :class:`Record`'s own :attr:`Record.source`, falling back
        to the enclosing :class:`Block.source`. Used by :meth:`Model.run` and
        :func:`bearskin.cli.main` to attribute a SOFiSTiK diagnostic to the
        exact Python line without emitting per-record trace comments into the
        ``.dat`` file.
        """
        return {
            line_no: source
            for line_no, (_, source) in enumerate(self._emitted(), start=1)
            if source
        }

    def render(self, newline: str = NEWLINE) -> str:
        return "".join(line + newline for line in self.lines())

    def write(self, path, newline: str = NEWLINE, encoding: str = "utf-8") -> None:
        """Write the ``.dat`` file.

        SOFiSTiK 2026 and 2027 read UTF-8 without a byte order mark, so a
        title may hold any letter. The text is built and encoded before the
        file is opened: a deck that cannot be written leaves the old one.
        """
        data = self.render(newline).encode(encoding)
        Path(path).write_bytes(data)


def _banner(text: str) -> list[str]:
    """Render a file header as a boxed ``!`` comment."""
    body = text.strip("\n").split("\n")
    rule = "!" + "*" * max(83, max(len(line) for line in body) + 1)
    lines = [rule, "!"]
    lines.extend(f"! {line}".rstrip() for line in body)
    lines.extend(["!", rule])
    return lines


def align_comments(*nodes: Node) -> tuple[Node, ...]:
    """Line up the inline comments of a run of records in one column.

    Returns the same nodes, so it can wrap an ``add`` call directly.
    """
    records = [n for n in nodes if isinstance(n, Record) and n.comment]
    if not records:
        return nodes
    column = max(len(" ".join(r.tokens())) + r.indent for r in records) + 1
    for record in records:
        record.comment_col = column
    return nodes
