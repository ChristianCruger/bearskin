"""Handles on numbered objects, positions, and the number allocator."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Sequence, TypeAlias

from ..values import Kw, Str
from ._bindings import decreator

if TYPE_CHECKING:
    from ..emit import Node
    from ..values import Keyword, Number
    from .elements import ElementGroup
    from .loads import LoadCase
    from .stages import Stage


@dataclass(frozen=True)
class Ref:
    """A handle on a numbered CADINP object.

    It renders as its number, so it can be passed straight to any layer-2
    binding: ``sofimshc.sln(1, npa=start, npe=end)``.
    """

    no: int
    kind: str = ""
    name: str = ""

    def render(self) -> str:
        return str(self.no)

    def __int__(self) -> int:
        return self.no


#: Every object-number name space layer 3 allocates from.
#:
#: CADINP requires a number to be unique per command type within a module, so
#: a name space is the group of commands that share one: all AQUA materials
#: share ``material``, because a CONC and a STEE cannot both be 1, while
#: sections, points, lines, load cases and design lines each get their own.
#:
#: Grow this when a `Model` method needs a space, not in anticipation. It is
#: what `numbers_from` checks its arguments against, so a name that is not
#: here is a typo as far as that method is concerned.
SPACES = (
    "material",
    "section",
    "point",
    "line",
    "area",
    "volume",
    "group",
    "load_case",
    "design_line",
    "superposition",
    # A model given as finite elements rather than as structural geometry
    # numbers them itself. Beams, springs and bricks count separately, as
    # SOFiSTiK numbers them: BEAM 1 and SPRI 1 are two different elements.
    "node",
    "beam",
    "spring",
    "quad",
    "brick",
    # TENDON numbers its four kinds of object separately.
    "prestressing_system",
    "tendon_axis",
    "duct",
    "tendon",
)


#: The kinds of numbered object layer 3 declares. Each is a :class:`Ref` and
#: nothing more: the class *is* the kind, so a signature can say which handle
#: it wants and the editor reports a material passed where a point belongs.
#: They add no behaviour, and :mod:`bearskin.check` treats them as the ``Ref``
#: they are.


@dataclass(frozen=True)
class MaterialRef(Ref):
    """A material: a concrete, a reinforcing steel, a ``MAT``."""

    kind: str = "material"


@dataclass(frozen=True)
class SectionRef(Ref):
    """A cross section. :class:`Section` and :class:`PolygonSection` hold one."""

    kind: str = "section"


@dataclass(frozen=True)
class PointRef(Ref):
    """A structural point: ``SPT``."""

    kind: str = "point"


@dataclass(frozen=True)
class GroupRef(Ref):
    """A primary element group: ``GRP``."""

    kind: str = "group"


@dataclass(frozen=True)
class LineRef(Ref):
    """A structural line: ``SLN``."""

    kind: str = "line"


@dataclass(frozen=True)
class AreaRef(Ref):
    """A structural area: ``SAR``. :class:`Area` holds one."""

    kind: str = "area"


@dataclass(frozen=True)
class LoadCaseRef(Ref):
    """A load case: ``LC``. :class:`LoadCase` holds one."""

    kind: str = "load_case"


@dataclass(frozen=True)
class DesignLineRef(Ref):
    """A design element: ``DSLN``."""

    kind: str = "design_line"


@dataclass(frozen=True)
class SuperpositionRef(Ref):
    """A superposition of load cases: ``COMB``."""

    kind: str = "superposition"


@dataclass(frozen=True)
class NodeRef(Ref):
    """A finite-element node: ``NODE``. Not a structural point."""

    kind: str = "node"


@dataclass(frozen=True)
class BeamRef(Ref):
    """A beam element: ``BEAM``. Not a structural line."""

    kind: str = "beam"


@dataclass(frozen=True)
class SpringRef(Ref):
    """A spring element: ``SPRI``."""

    kind: str = "spring"


@dataclass(frozen=True)
class VolumeRef(Ref):
    """A three-dimensional structural volume: ``SVO``."""

    kind: str = "volume"


@dataclass(frozen=True)
class QuadRef(Ref):
    """A plane element: ``QUAD``. Not a structural area."""

    kind: str = "quad"


@dataclass(frozen=True)
class BrickRef(Ref):
    """A solid element: ``BRIC``. Not a structural volume."""

    kind: str = "brick"


@dataclass(frozen=True)
class PrestressingSystemRef(Ref):
    """A prestressing system: ``SYSP``."""

    kind: str = "prestressing_system"


@dataclass(frozen=True)
class TendonAxisRef(Ref):
    """A reference axis of ducts: ``AXES``. :class:`TendonAxis` holds one."""

    kind: str = "tendon_axis"


@dataclass(frozen=True)
class DuctRef(Ref):
    """A duct: ``TGEO``. :class:`Duct` holds one."""

    kind: str = "duct"


@dataclass(frozen=True)
class TendonRef(Ref):
    """A tendon: ``TEND``."""

    kind: str = "tendon"


@dataclass(frozen=True)
class ActionRef:
    """An action: ``ACT``. Named by a keyword rather than numbered.

    An action is a cause of loading -- self weight, traffic, wind -- and every
    load case of that cause inherits its partial factors. CADINP names it with
    a keyword, ``G`` or ``Q`` or ``G_1``, and writes that keyword bare, so
    this renders bare where :class:`NamedRef` renders quoted.

    It is deliberately not a :class:`Ref`: a ``Ref`` carries an integer and
    the duplicate-number check in :mod:`bearskin.check` counts on that.

    It prints as the keyword too, so :func:`combination_title` reads an action
    off a load case and writes ``1.35G(1)`` without knowing it has a handle.
    """

    name: str
    kind: str = "action"

    def render(self) -> str:
        return Kw(self.name).render()

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True)
class NamedRef:
    """A handle on a CADINP object named by a string rather than a number.

    SOFiMSHA's secondary groups are the case this exists for: ``GRP "PRQ1"``
    names a group with at most four characters, and ``AREA QGRP 'PRQ1'``
    loads it. It renders quoted.

    It is deliberately not a :class:`Ref`. A ``Ref`` carries an integer, and
    the duplicate-number check in :mod:`bearskin.check` counts on that; a
    ``NamedRef`` carries no number, so the checker passes over it.
    """

    name: str
    kind: str = ""

    def render(self) -> str:
        return Str(self.name).render()


@dataclass(frozen=True)
class Point:
    """A position in three coordinates, x, y and z.

    A load has to say where it acts, and the CADINP record spells that as
    three parameters. Passing a bare number for one of them reads as a
    position along the global X axis, which no model has to be. A ``Point``
    carries all three, so the record can never be given one of them by
    accident.

    Each coordinate defaults to zero, which is what CADINP itself assumes, so
    ``Point(5)`` is a position on the x axis and says so.

    A ``Point`` means a different thing in different records, and it does not
    know which: on a structural line it is a station along the line plus the
    two transverse offsets of the load; free in the model it is a global
    coordinate. The method taking it says which.

    The coordinates are metres, because that is the unit CADINP reads a bare
    length in. Nothing writes a ``[m]`` suffix for you: a deck that wants one
    says so, with ``Point(Q(0, "m"))``.
    """

    x: Number = 0
    y: Number = 0
    z: Number = 0


@dataclass(frozen=True)
class AtPoint:
    """A position given by naming an object, not by three coordinates.

    CADINP has two spellings for the position of a free load, and this is the
    second one. ``LINE X1 GPT 101`` starts the load at structural point 101,
    wherever that is, and the coordinate parameters are then absent. The trick
    in the spelling is that ``GPT`` fills the ``X`` parameter and the number
    fills ``Y``: a keyword where a coordinate was expected says the next value
    is an object number.

    It is **not** a kind of :class:`Point`. A subclass would be accepted
    everywhere a ``Point`` is while rendering as something else entirely, so
    every method taking a position would have to guess which it had. Build one
    with :func:`at_point`.

    Manual: ``sofiload_1.pdf`` 3.17 to 3.19, under ``X1``.
    """

    ref: Any
    kind: str = "GPT"


def at_point(ref: "PointRef | NodeRef | int", kind: str = "GPT") -> AtPoint:
    """Place a load at a named object rather than at a coordinate.

    ``at_point(pier_top)`` writes ``GPT <no>``, which follows the structural
    point if the model moves it. :meth:`LoadCase.line_load` takes the
    handle itself, and writes the same record::

        wind.line_load(kind="global_x", value=12.0,
                       start=bottom_left, end=top_left)

    kind is the sort of object named. ``"GPT"`` is a structural point, the
    usual case; ``"SPT"`` is a finite-element node, which only exists after
    the mesh does.

    See :class:`AtPoint` for why this is not a :class:`Point`.
    """
    return AtPoint(ref, kind)


def _section(value: Any) -> Any:
    """What a parameter that takes a section writes: a ref, or a number.

    A handle of another kind raises: ``section=concrete`` would otherwise
    write the material's number, which is some section's number too.
    """
    ref = getattr(value, "ref", value)
    if isinstance(ref, (Ref, NamedRef, ActionRef)) and ref.kind != "section":
        raise TypeError(f"section takes a section, not {value!r}")
    return ref


def _position(value: Any, name: str) -> "Point":
    """Read one position argument, or say what it should have been."""
    if isinstance(value, Point):
        return value
    raise TypeError(
        f"{name} is a Point, not {type(value).__name__}: "
        f"write {name}=Point({value!r}) to place it on the x axis"
    )


def _coordinates(value: Any, name: str, index: str) -> "dict[str, Any]":
    """The ``X``/``Y``/``Z`` parameters of one end of a free load.

    A :class:`Point` fills all three. An :class:`AtPoint` fills two, the
    keyword and the object number, and leaves the third off. A
    :class:`PointRef` or a :class:`NodeRef` is that same spelling, ``GPT``
    and ``SPT``: the handle says which kind of object it names, so nothing
    is guessed, and ``at_point()`` is only needed to say something else.
    """
    if isinstance(value, PointRef):
        value = AtPoint(value, "GPT")
    elif isinstance(value, NodeRef):
        value = AtPoint(value, "SPT")
    if isinstance(value, AtPoint):
        return {f"x{index}": Kw(value.kind), f"y{index}": value.ref}
    here = _position(value, name)
    return {f"x{index}": here.x, f"y{index}": here.y, f"z{index}": here.z}


@dataclass(frozen=True)
class BoundingBox:
    """An axis-aligned box, in metres. Every bound is optional.

    A bound left at ``None`` is not written, and SOFiSTiK then takes the
    extreme coordinate of the model in that direction. So
    ``BoundingBox(xmin=5, xmax=10)`` is a slab of the model between those two
    X coordinates, unbounded in Y and Z.

    One box, used by several records with different parameter names, so the
    mapping onto ``SBOX A1X`` or ``PARA XMIN`` belongs to the caller.
    """

    xmin: float | None = None
    xmax: float | None = None
    ymin: float | None = None
    ymax: float | None = None
    zmin: float | None = None
    zmax: float | None = None

    def lower(self) -> "tuple[float | None, float | None, float | None]":
        return (self.xmin, self.ymin, self.zmin)

    def upper(self) -> "tuple[float | None, float | None, float | None]":
        return (self.xmax, self.ymax, self.zmax)

    def is_empty(self) -> bool:
        return all(bound is None for bound in self.lower() + self.upper())


@dataclass(frozen=True)
class IntegrationBox:
    """Which finite elements a design element integrates its forces over.

    A design element turns a patch of shell or solid elements into one beam,
    and this says which elements belong to it. The box is in the *local* y-z
    system of the design element, not the global one.

    ``IntegrationBox()`` with nothing set is a bare ``DSEL BOX``: every
    element, unbounded in both directions. That is the form SOFiSTiK's own
    ``decreator_02_quads_simple.dat`` uses, and it is the right one whenever
    the design element stands alone in its part of the model.

    groups is an extra filter, and the manual is explicit that it only ever
    narrows a selection made some other way, so it writes a second ``DSEL``
    record after the box.

    Manual: ``decreator.pdf`` 2.5.
    """

    bounds: "BoundingBox | None" = None
    groups: "Sequence[int | GroupRef | ElementGroup] | None" = None

    def nodes(self, indent: int = 0) -> list[Node]:
        box = self.bounds or BoundingBox()
        params: dict[str, Any] = {}
        for name, value in (
            ("ymin", box.ymin), ("zmin", box.zmin),
            ("ymax", box.ymax), ("zmax", box.zmax),
        ):
            if value is not None:
                params[name] = value
        out: list[Node] = [decreator.dsel(Kw("BOX"), **params, _indent=indent)]
        if self.groups is not None:
            out.append(decreator.dsel(Kw("GRP"), self.groups, _indent=indent))
        return out


class Ids:
    """Object-number allocator, one counter per name space.

    See :data:`SPACES` for what a name space is and which ones there are.

    Each space counts from 1 by default. :meth:`start` moves that counter,
    which is how a model reserves a block of numbers for one subsystem -- deck
    areas from 1000, piers from 13000, traffic load cases from 1000 -- the way
    a hand-written bridge deck does by typing the numbers out.
    """

    def __init__(self) -> None:
        self._next: dict[str, int] = defaultdict(lambda: 1)
        self._taken: dict[str, set[int]] = defaultdict(set)

    def take(self, space: str, no: int | None = None) -> int:
        if no is None:
            no = self._next[space]
            while no in self._taken[space]:
                no += 1
        if no in self._taken[space]:
            raise ValueError(f"{space} number {no} is already used")
        self._taken[space].add(no)
        self._next[space] = no + 1
        return no

    def holds(self, space: str, no: int) -> bool:
        """True once `no` has been taken in `space`."""
        return no in self._taken[space]

    def cursor(self, space: str) -> int:
        """The number :meth:`take` would start looking from. Does not consume."""
        return self._next.get(space, 1)

    def start(self, space: str, number: int) -> None:
        """Allocate the next number in `space` from `number` on.

        Numbers already taken are still skipped, so starting a block on one
        that is in use gives the next free number rather than an error. It
        does not reserve the block: nothing stops a later allocation running
        into it, which is the same bargain a hand-written deck makes.
        """
        if space not in SPACES:
            raise ValueError(
                f"unknown name space {space!r}; expected one of {', '.join(SPACES)}"
            )
        if number < 1:
            raise ValueError(f"{space} numbers start at 1, not {number}")
        self._next[space] = number


class _Numbers:
    """What :meth:`Model.numbers_from` returns, to undo itself on exit."""

    def __init__(self, ids: Ids, previous: dict[str, int]) -> None:
        self._ids = ids
        self._previous = previous

    def __enter__(self) -> "_Numbers":
        return self

    def __exit__(self, *exc: object) -> None:
        for space, number in self._previous.items():
            self._ids.start(space, number)


# --------------------------------------------------------------------------
# What a signature says it will take
#
# Three unions recur, because three kinds of thing are named over and over by
# records in four different modules. Each is a handle, or the number the
# handle carries, or the CADINP keyword that names what a number cannot.
# Every parameter annotated with one passes its value through ``_bare``, so
# the keyword reaches the deck unquoted whatever the .err file declares.
# --------------------------------------------------------------------------

#: Where a record wants a construction stage. The handle
#: :meth:`ConstructionStages.stage` returned is the usual one; a bare number is
#: the same stage typed out. The keywords are CSM's own and name a stage the
#: table cannot number: ``ACTU`` is the last ``CS`` record above the row and
#: ``ACT1`` to ``ACT9`` add one to nine to its number, and ``99999`` means never.
StageLike: TypeAlias = "Stage | int | Keyword"

#: Where a record wants an element group: the handle
#: :meth:`Model.element_group` or :meth:`Model.group` returned, a secondary
#: group by name, a number, or a keyword -- ``ALL`` and ``-`` are every group,
#: which is how a first row sets the defaults for the rest.
GroupLike: TypeAlias = "ElementGroup | GroupRef | NamedRef | int | Keyword"

#: Where a record wants load cases: handles, numbers, or a list of either.
CaseLike: TypeAlias = "LoadCase | LoadCaseRef | int | Sequence[Any]"
