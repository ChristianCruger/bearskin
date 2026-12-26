"""Pre-flight validation of a deck, before SOFiSTiK sees it.

A SOFiSTiK run takes seconds to say that ``MNO 7`` names a material that was
never declared. Python can say it at once, because the whole deck is in memory
before a single line is written.

Six checks, each cheap, and each on the finished :class:`~bearskin.emit.Deck`
rather than on :class:`~bearskin.model.Model`:

- **Enum values.** The ``.err`` file lists the keywords every declared
  parameter accepts, and layer 2 keeps them. ``Kw("UNIAX")`` is caught here.
- **Units.** Every :class:`~bearskin.values.Q` must name a valid CADINP unit,
  and where the ``.err`` file gives the parameter an implicit or explicit unit,
  the two must have a compatible physical dimension. ``Q(50, "kN")`` on a
  length parameter or ``Q(45, "degree")`` (which CADINP rejects in ASCII input)
  is caught here.
- **Duplicate object numbers.** CADINP needs a number to be unique per object
  type. A negative number is the deliberate exception: it modifies an object
  that exists already.
- **Unresolved references.** ``SLN NPA 9`` where no point 9 was declared.
- **Text too long to keep.** A title has room for as many characters as the
  ``.err`` file gives it, 32 for a load case, a stage or a combination.
  SOFiSTiK cuts a longer one with a warning, and two titles that differ only
  past the cut then read the same.
- **Unstated gravity.** A load along a global axis, ``PZZ`` above all, in a
  deck whose ``SYST`` never says which way gravity points. SOFiSTiK then takes
  +Z as down, and a reader who assumed Z up has the load the wrong way round.

The deck, not the model, is the thing to check. :class:`~bearskin.model.Model`
hands out :class:`~bearskin.model.Ref` handles, so a model built only from
layer-3 methods can hardly get a reference wrong. Hand-typed numbers come in
through the escape hatches -- ``Model.add`` with a layer-2 record, or a plain
number given to a layer-3 method -- and those land in the deck like any other
record.

What it does not do:

- **Order.** A reference resolves against the whole deck, so a point declared
  in a later block still counts as declared. SOFiSTiK would refuse that.
- **Anything outside the tables below.** A record named in none of
  :data:`DECLARES`, :data:`REFERENCES` and :data:`TYPED` is checked for its
  enum values and units and nothing else. The tables are hand-written, and grow
  when a model needs them, for the same reason :mod:`bearskin.settings` does:
  the ``.err`` file says a parameter is a reference but not what it refers to.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from numbers import Real
from typing import Any, Iterator

from .cadinp import CommandSpec, ParamSpec, is_reserved
from .emit import Deck, Record
from .errfile import unit_name
from .values import Kw, List, Q, Str

# --------------------------------------------------------------------------
# What the records mean
#
# A "space" is one pool of object numbers. Materials share one across AQUA's
# CONC, STEE and MAT; sections, points and lines each get their own. The names
# are the ones Model.ids allocates from, so the two read together.
# --------------------------------------------------------------------------

#: (module, record) -> (space, parameter) for a record that defines an object.
DECLARES: dict[tuple[str, str], tuple[str, str]] = {
    ("AQUA", "MAT"): ("material", "NO"),
    ("AQUA", "MATE"): ("material", "NO"),
    ("AQUA", "CONC"): ("material", "NO"),
    ("AQUA", "STEE"): ("material", "NO"),
    ("AQUA", "TIMB"): ("material", "NO"),
    ("AQUA", "MASO"): ("material", "NO"),
    ("AQUA", "SREC"): ("section", "NO"),
    ("AQUA", "SECT"): ("section", "NO"),
    ("AQUA", "SVAL"): ("section", "NO"),
    ("AQUA", "EDGB"): ("section", "NO"),
    ("AQUA", "SCIT"): ("section", "NO"),
    ("AQUA", "CABL"): ("section", "NO"),
    ("SOFIMSHC", "SPT"): ("point", "NO"),
    ("SOFIMSHC", "SLN"): ("line", "NO"),
    ("SOFIMSHC", "SAR"): ("area", "NO"),
    ("SOFIMSHC", "GRP"): ("group", "NO"),
    ("SOFIMSHC", "SVO"): ("volume", "NO"),
    ("SOFIMSHA", "NODE"): ("node", "NO"),
    ("SOFILOAD", "LC"): ("load_case", "NO"),
    ("TENDON", "SYSP"): ("prestressing_system", "NOPS"),
    ("TENDON", "TGEO"): ("duct", "NOG"),
    ("TENDON", "TEND"): ("tendon", "NOT"),
    ("DECREATOR", "DSLN"): ("design_line", "NO"),
    ("MAXIMA", "COMB"): ("superposition", "NO"),
    ("BEAM", "COMB"): ("design_combination", "LC"),
}

#: (module, record) -> {parameter: space} for a number a record brings into
#: being on the side. An element group has no record of its own in the decks
#: written so far: it exists because a structural line names it.
ALSO_DECLARES: dict[tuple[str, str], dict[str, str]] = {
    # PROF is a section of its own, or one shape of the SECT above it, and
    # then NO numbers the shape. So it declares, and is never a duplicate.
    # Manual: aqua_1.pdf 3.46.
    ("AQUA", "PROF"): {"NO": "section"},
    # In the .err file and not in the manual, so nothing more is claimed.
    ("AQUA", "TUBE"): {"NO": "section"},
    ("AQUA", "SCIR"): {"NO": "section"},
    ("SOFIMSHC", "SLN"): {"GRP": "group"},
    ("SOFIMSHC", "SAR"): {"GRP": "group"},
    # ASE LC is both. ``LC 11`` computes the case SOFILOAD declared, and
    # ``LC 1`` above an ``LCC`` declares a new one. Nothing in the record says
    # which, so it declares, and the cross-reference that is always a
    # reference -- LCC, below -- is what catches a number nothing defines.
    ("ASE", "LC"): {"NO": "load_case"},
    # An axis of several lines or corners is several records of one number.
    ("TENDON", "AXES"): {"NOH": "tendon_axis"},
    # TENDON makes the load case it loads, if SOFILOAD did not.
    ("TENDON", "TEND"): {"LC": "load_case"},
    # SOFiMSHA's GRP opens a group for the elements after it, and the same
    # number may be opened again. A name or ``*`` carries no number.
    ("SOFIMSHA", "GRP"): {"NO": "group"},
}

#: AQUA records that leave the ``SECT`` above them open, so that a ``PROF``
#: after them is one of its shapes. Each was run in SOFiSTiK 2027. After any
#: other record the check takes a ``PROF`` for a section of its own.
_IN_SECT = frozenset(
    {"POLY", "VERT", "PROF", "LRF", "RF", "CURF", "CUT", "SV", "ECHO"}
)

#: Where CSM stores construction stage n: its total state from
#: ``STAGE_TOTAL + n``, and what the stage changed from ``STAGE_CHANGE + n``.
STAGE_TOTAL = 4000
STAGE_CHANGE = 5000


def stage_cases(stage: int, steps: int | None, base: int) -> list[int]:
    """The load cases CSM stores one construction stage in, from ``base``.

    A stage takes one case, and a creep stage of ``steps`` steps takes that
    many consecutive numbers. :attr:`bearskin.model.Stage.difference_cases`
    and the check below both read the rule from here.

    Manual: ``csm_1.pdf`` 2.2.
    """
    return [base + stage + step for step in range(max(steps or 1, 1))]


def _stage_cases(params: dict[str, Any]) -> Iterator[tuple[str, int]]:
    """The load cases CSM stores one construction stage in.

    CSM analyses the stages in a deck of its own, so the deck being checked
    never declares these cases; a ``CS`` record does, by arithmetic. Stage n
    stores its total state in 4000 + n and what it changed in 5000 + n, and a
    creep stage of ``NCRE`` steps takes that many consecutive numbers from
    there. A superposition of the permanent actions names the 5000s.

    That is CSM's default increment. A ``CTRL DIFF`` that moves it is not
    followed.

    Manual: ``csm_1.pdf`` 2.2.
    """
    numbers = _numbers(params.get("NO"))
    steps = _numbers(params.get("NCRE")) or [1]
    for stage in numbers:
        for base in (STAGE_TOTAL, STAGE_CHANGE):
            for case in stage_cases(stage, steps[0], base):
                yield "load_case", case


#: (module, record) -> a function of the record's parameters, for numbers a
#: record brings into being by a rule rather than by naming them.
DERIVES: dict[tuple[str, str], Any] = {
    ("CSM", "CS"): _stage_cases,
}

#: (module, record) -> every space it declares in.
_SPACES: dict[tuple[str, str], set[str]] = {
    key: {space} for key, (space, _) in DECLARES.items()
}
for _key, _also in ALSO_DECLARES.items():
    _SPACES.setdefault(_key, set()).update(_also.values())
for _key in DERIVES:
    _SPACES.setdefault(_key, set()).add("load_case")

#: (module, record) -> {parameter: space} for a number that must exist already.
REFERENCES: dict[tuple[str, str], dict[str, str]] = {
    ("AQUA", "SREC"): {"MNO": "material", "MRF": "material"},
    ("AQUA", "SV"): {"MNO": "material"},
    ("AQUA", "PROF"): {"MNO": "material"},
    ("AQUA", "SCIT"): {"MNO": "material", "MRF": "material"},
    ("SOFIMSHC", "SLN"): {"NPA": "point", "NPE": "point", "SNO": "section"},
    ("SOFIMSHC", "SAR"): {"MNO": "material", "MRF": "material"},
    # SARB names the edges of the area above it, and the two spellings land in
    # different parameters: NL, the leading unnamed list, for structural
    # lines, and NA/NE for the two ends of an edge between structural points.
    ("SOFIMSHC", "SARB"): {"NL": "line", "NA": "point", "NE": "point"},
    ("SOFIMSHC", "SVOB"): {"NO": "area"},
    # A solid names its eight corners. SOFiMSHA declares the nodes it is
    # given; the nodes SOFiMSHC meshes are never in the deck, so a model that
    # loads one of those by number reaches it through an escape hatch.
    ("SOFIMSHA", "BRIC"): {f"N{i}": "node" for i in range(1, 9)},
    ("SOFIMSHA", "QUAD"): {
        **{f"N{i}": "node" for i in range(1, 5)},
        "MNO": "material",
        "MRF": "material",
    },
    ("SOFILOAD", "NODE"): {"NO": "node"},
    ("SOFILOAD", "COPY"): {"NO": "load_case"},
    ("ASE", "LCC"): {"NO": "load_case"},
    ("ASE", "GRP"): {"NO": "group"},
    ("TENDON", "SYSP"): {"MAT": "material"},
    ("TENDON", "TOPP"): {"NOH": "tendon_axis"},
    ("TENDON", "TGEO"): {"NOH": "tendon_axis", "NOPS": "prestressing_system"},
    ("TENDON", "TEND"): {"NOG": "duct"},
    ("DECREATOR", "LC"): {"NO": "load_case"},
    ("DECREATOR", "DSLN"): {"NCS": "section", "NCS2": "section"},
    ("MAXIMA", "LC"): {"NO": "load_case"},
    ("MAXIMA", "SUPP"): {"COMB": "superposition"},
    ("BEAM", "DSLN"): {"NO": "design_line"},
    ("BEAM", "COPY"): {"NO": "load_case"},
    ("BEAM", "LRF"): {"MRF": "material"},
    ("BEMESS", "LC"): {"NO": "load_case"},
    # BEMESS PARA is deliberately absent. Its NOG parameter names an element
    # group, a structural area or a secondary group, and nothing in the record
    # says which, so reading it as a group would report every area selection
    # as an undeclared group. That is the ASE LC problem again, and the answer
    # is the same: check the parameter that can only mean one thing.
}

#: Records that define an element when ``NO`` is a number and select elements
#: when it is a keyword. Inside a secondary group ``QUAD GRP 11`` takes every
#: quad of group 11, and its second slot is a group, not the first corner node.
SELECTS: set[tuple[str, str]] = {
    ("SOFIMSHA", "QUAD"),
    ("SOFIMSHA", "BEAM"),
}

#: (module, record) -> (keyword parameter, number parameter) for a record that
#: says what it points at: ``LINE SLN 1 ...``, ``DGEO SLN 1``.
TYPED: dict[tuple[str, str], tuple[str, str]] = {
    ("SOFILOAD", "POIN"): ("REF", "NO"),
    ("SOFILOAD", "LINE"): ("REF", "NO"),
    ("SOFILOAD", "AREA"): ("REF", "NO"),
    ("DECREATOR", "DGEO"): ("OPT", "ID"),
    ("DECREATOR", "DSEL"): ("OPT", "NO"),
}

#: The keyword a typed reference uses for each space.
SPACE_KEYWORDS = {
    "SPT": "point",
    "SLN": "line",
    "GRP": "group",
    "SAR": "area",
    "QSAR": "area",
    "SEC": "section",
}

#: How a space is named in a message.
SPACE_NAMES = {
    "material": "material",
    "section": "section",
    "point": "structural point",
    "line": "structural line",
    "area": "structural area",
    "volume": "structural volume",
    "node": "node",
    "group": "group",
    "load_case": "load case",
    "design_line": "design line",
    "superposition": "superposition",
    "design_combination": "design combination",
    "prestressing_system": "prestressing system",
    "tendon_axis": "tendon axis",
    "duct": "duct",
    "tendon": "tendon",
}


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a deck.

    ``kind`` is ``"enum"``, ``"unit"``, ``"duplicate"``, ``"undefined"``,
    ``"length"`` or ``"gravity"``. ``source`` is the block's trace comment,
    so a problem points back at the Python that produced it, exactly as a
    SOFiSTiK error does.
    """

    kind: str
    module: str
    record: str
    message: str
    source: str | None = None

    def __str__(self) -> str:
        text = f"{self.module} {self.record}: {self.message}"
        return f"{text}  ({self.source})" if self.source else text


class CheckError(ValueError):
    """Raised when pre-flight validation fails before a SOFiSTiK run."""

    def __init__(self, problems: list[Problem]) -> None:
        self.problems = problems
        super().__init__(report(problems))


def check(deck: Deck, *, include_advisories: bool = False) -> list[Problem]:
    """Report everything wrong with a deck that Python can see.

    An empty list means the deck passed the checks above. It does not mean the
    run will succeed. Pass ``include_advisories=True`` to also include soft
    engineering guardrails from :func:`advisories` (such as suspiciously small
    millimetre section/slab dimensions or load cases with no analysis block).
    """
    declared: dict[str, set[int]] = {}
    duplicates: list[Problem] = []
    enums: list[Problem] = []
    shapes = _shapes(deck)

    # First pass: every number the deck brings into being, plus the check that
    # needs no knowledge of the rest of the deck.
    for module, record, spec, source in _records(deck):
        key = (module, record.name)
        enums.extend(_check_enums(module, record, spec, source))
        enums.extend(_check_units(module, record, spec, source))
        enums.extend(_check_lengths(module, record, spec, source))
        if id(record) in shapes:
            continue
        for space, number, defines in _declarations(key, record, spec):
            pool = declared.setdefault(space, set())
            if number in pool and defines:
                duplicates.append(
                    Problem(
                        "duplicate", module, record.name,
                        f"{SPACE_NAMES.get(space, space)} {number} is declared twice",
                        source,
                    )
                )
            pool.add(number)

    # Second pass: references, now that every declaration is known.
    undefined: list[Problem] = []
    unread = _unread_spaces(deck)
    for module, record, spec, source in _records(deck):
        for space, number, param in _uses((module, record.name), record, spec):
            if space not in unread and number not in declared.get(space, ()):
                undefined.append(
                    Problem(
                        "undefined", module, record.name,
                        f"{param} names {SPACE_NAMES.get(space, space)} {number}, "
                        f"which is never declared",
                        source,
                    )
                )

    out = enums + duplicates + undefined + _check_gravity(deck)
    if include_advisories:
        out.extend(advisories(deck))
    return out


#: Section/area/quad thickness parameters checked for suspicious < 5 mm values.
#: Explicit ``Q(v, "mm")`` is always checked; plain numbers are checked only
#: when the parameter's ``.err`` default unit is ``mm`` (so plain ``SAR T 0.25``
#: in metres via Layer 2 is not misflagged, while ``Model.area(thickness=0.25)``
#: which emits ``0.25[mm]`` is caught).
_MM_DIMENSIONS: dict[tuple[str, str], tuple[str, ...]] = {
    ("AQUA", "SREC"): ("H", "B", "HO", "BO"),
    ("SOFIMSHC", "SAR"): ("T",),
    ("SOFIMSHA", "QUAD"): ("T", "T1", "T2", "T3", "T4"),
}
_MIN_PLAUSIBLE_MM = 5.0
_ANALYSIS_MODULES = frozenset({"ASE", "CSM", "STAR2", "DYNA"})


def advisories(deck: Deck) -> list[Problem]:
    """Soft guardrails for common modelling mistakes that SOFiSTiK still accepts.

    Unlike :func:`check`, these are warnings rather than definite errors:
    a valid model can legitimately trip one (e.g. a 3 mm sheet-metal plate, or
    a geometry-only deck with loads prepared for a separate run).

    Currently checks:

    - **Suspicious millimetre dimensions** (``kind="magnitude"``): ``SREC``
      ``H/B/HO/BO``, ``SAR T``, or ``QUAD T/T1..T4`` strictly between 0 and
      5 mm (either via explicit ``Q(v, "mm")`` or as a plain number on a
      parameter whose ``.err`` default unit is ``mm``), which usually means
      metres (like ``0.6`` or ``0.25``) were passed where Layer 3 expects
      millimetres.
    - **Unanalysed loads** (``kind="workflow"``): a deck that declares load
      cases in ``SOFILOAD`` but contains no analysis block (``ASE`` / ``CSM``
      / ``STAR2`` / ``DYNA``), or whose analyses leave some of them out.
    - **No support** (``kind="support"``): a deck that defines and analyses a
      system with nothing to hold it: no ``FIX``, spring or bedding.
    """
    out: list[Problem] = []
    modules = {block.module.upper() for block in deck.programs}
    has_load_cases = False
    first_lc_source: str | None = None

    for module, record, spec, source in _records(deck):
        if module == "SOFILOAD" and record.name == "LC":
            if not has_load_cases:
                first_lc_source = source
            has_load_cases = True

        dim_params = _MM_DIMENSIONS.get((module, record.name))
        if not dim_params:
            continue
        params = dict(_params(record, spec))
        for pname in dim_params:
            val = params.get(pname)
            if val is None:
                continue
            if isinstance(val, Q):
                if val.unit.lower() != "mm":
                    continue
                num = val.value
            else:
                param = _param_spec(record, spec, pname)
                if param is None or param.unit != "mm":
                    continue
                num = val
            if (
                isinstance(num, (int, float))
                and not isinstance(num, bool)
                and 0 < num < _MIN_PLAUSIBLE_MM
            ):
                out.append(
                    Problem(
                        "magnitude",
                        module,
                        record.name,
                        f"{pname}={num:g} mm is unusually small and looks like "
                        f"metres; pass millimetres (e.g. {num * 1000:g}) or "
                        f"Q({num:g}, 'm')",
                        source,
                    )
                )

    if has_load_cases and not (modules & _ANALYSIS_MODULES):
        out.append(
            Problem(
                "workflow",
                "SOFILOAD",
                "LC",
                "deck declares load cases but has no analysis block (ASE/CSM); "
                "call model.analyse() to compute results",
                first_lc_source,
            )
        )

    return out + _unanalysed_cases(deck) + _unsupported(deck)


#: Where an analysis takes up a load case, as (module, record) -> parameter.
#: A case that is copied into another one is not left out either.
_TAKES_CASE = {
    ("ASE", "LC"): "NO",
    ("ASE", "LCC"): "NO",
    ("ASE", "SYST"): "PLC",
    ("CSM", "LC"): "NO",
    ("SOFILOAD", "COPY"): "NO",
}


def _unanalysed_cases(deck: Deck) -> list[Problem]:
    """The load cases that no analysis names, when each analysis names its own.

    An analysis whose cases Python cannot read -- ``LC ALL``, a variable, raw
    text, another module -- may take any of them, so nothing is reported.
    """
    if not any(module == "ASE" and record.name == "LC"
               for module, record, _, _ in _records(deck)):
        return []
    cases: dict[int, str | None] = {}
    taken: set[int] = set()
    for module, record, spec, source in _records(deck):
        if module in _ANALYSIS_MODULES and (
            module not in ("ASE", "CSM") or _is_raw(record)
        ):
            return []
        params = dict(_params(record, spec))
        if module == "SOFILOAD" and record.name == "LC":
            cases.update(dict.fromkeys(_numbers(params.get("NO")), source))
        name = _TAKES_CASE.get((module, record.name))
        if name is None or name not in params:
            continue
        numbers = _numbers(params[name])
        if not numbers and record.name == "LC":
            return []
        taken.update(numbers)
    left = sorted(case for case in cases if case > 0 and case not in taken)
    if not left:
        return []
    return [
        Problem(
            "workflow", "SOFILOAD", "LC",
            f"no analysis computes load case {', '.join(map(str, left))}",
            cases[left[0]],
        )
    ]


#: Records that hold a structure by themselves; the rest do it with ``FIX``.
_SUPPORTS = frozenset({"SPTS", "SLNS", "SARS", "SPRI", "BOUN", "FLEX", "BMAT"})


def _unsupported(deck: Deck) -> list[Problem]:
    """A system that is defined and analysed here, with nothing to hold it."""
    if not _ANALYSIS_MODULES & {block.module.upper() for block in deck.programs}:
        return []
    system: tuple[str, str | None] | None = None
    for module, record, spec, source in _records(deck):
        if module not in ("AQUA", *_SYSTEMS):
            continue
        params = dict(_params(record, spec))
        if record.name in _SUPPORTS or "FIX" in params or _is_raw(record):
            return []
        if record.name == "SYST" and system is None:
            kind = params.get("TYPE", params.get(None))
            if isinstance(kind, Kw) and kind.text.upper() == "REST":
                return []  # the supports may be in the system it extends
            system = (module, source)
    if system is None:
        return []
    return [
        Problem(
            "support", system[0], "SYST",
            "the model has no support, spring or bedding to hold it",
            system[1],
        )
    ]


def _is_raw(record: Record) -> bool:
    """Whether a record is verbatim text, which nothing here reads."""
    return not record.args and len(record.name.split()) > 1


def _unread_spaces(deck: Deck) -> set[str]:
    """The spaces a raw record declares in, whose numbers nothing here reads.

    Only the names of the records in the text are looked at. An ``#include``
    may declare anything its module can.
    """
    out: set[str] = set()
    for module, record, _, _ in _records(deck):
        if not _is_raw(record):
            continue
        names = {
            words[0].upper()
            for line in record.name.splitlines()
            for statement in line.split(";")
            if (words := statement.split())
        }
        everything = any(name.startswith("#") for name in names)
        for (owner, name), spaces in _SPACES.items():
            if owner == module and (everything or name in names):
                out |= spaces
    return out


def _shapes(deck: Deck) -> set[int]:
    """The ``id`` of every ``PROF`` that is a shape of the ``SECT`` above it."""
    out: set[int] = set()
    for block in deck.programs:
        inside = False
        for node in block.body:
            if not isinstance(node, Record) or block.module.upper() != "AQUA":
                continue
            if inside and node.name == "PROF":
                out.add(id(node))
            inside = node.name == "SECT" or (inside and node.name in _IN_SECT)
    return out


def report(problems: list[Problem]) -> str:
    """Format problems as one line each, for a console."""
    return "\n".join(str(problem) for problem in problems)


# --------------------------------------------------------------------------
# Walking the deck
# --------------------------------------------------------------------------


def _records(
    deck: Deck,
) -> Iterator[tuple[str, Record, dict[str, CommandSpec], str | None]]:
    for block in deck.programs:
        module = block.module.upper()
        spec = _spec(module)
        for node in block.body:
            if isinstance(node, Record):
                yield module, node, spec, node.source or block.source


_SPECS: dict[str, dict[str, CommandSpec]] = {}


def _spec(module: str) -> dict[str, CommandSpec]:
    """The layer-2 spec table of one module, or an empty one if it has none."""
    if module not in _SPECS:
        try:
            binding = importlib.import_module(f".modules.{module.lower()}", __package__)
            _SPECS[module] = binding._SPEC
        except (ImportError, AttributeError):
            _SPECS[module] = {}
    return _SPECS[module]


def _params(
    record: Record, spec: dict[str, CommandSpec]
) -> Iterator[tuple[str | None, Any]]:
    """Pair each argument of a record with the parameter name it fills.

    A record keeps its arguments as they were written, so a leading argument
    given positionally carries no name. The declared parameter order puts it
    back.
    """
    command = spec.get(record.name)
    usable = [p for p in command.params if not is_reserved(p.name)] if command else []
    position = 0
    for key, value in record.args:
        if key is not None:
            yield key.upper(), value
            continue
        name = usable[position].name if position < len(usable) else None
        position += 1
        yield name, value


def _param_spec(
    record: Record, spec: dict[str, CommandSpec], name: str | None
) -> ParamSpec | None:
    command = spec.get(record.name)
    return command.get(name) if command and name else None


def _numbers(value: Any) -> list[int]:
    """The object numbers a value names, if it names any.

    A list is one CADINP value, so ``COPY NO 2,3`` names two. Anything the
    library cannot read as a whole number -- a keyword such as ``ALL``, a
    run-time variable, an expression -- names none, and is left to SOFiSTiK.
    """
    if isinstance(value, (list, tuple)):
        out: list[int] = []
        for item in value:
            out.extend(_numbers(item))
        return out
    if isinstance(value, bool):
        return []
    if isinstance(value, Real):  # a NumPy scalar is one too
        plain = float(value)
        return [int(plain)] if plain.is_integer() else []
    number = getattr(value, "no", None)
    return [number] if isinstance(number, int) else []


def _declarations(
    key: tuple[str, str], record: Record, spec: dict[str, CommandSpec]
) -> Iterator[tuple[str, int, bool]]:
    """Every (space, number, defines) one record brings into being.

    ``defines`` is True where the record is the definition of the object, and
    a second one of the same number is a duplicate. It is False for a number
    the record only implies, such as the group of a structural line: many
    lines name the same group, and that is how a group is built.
    """
    wanted: dict[str, tuple[str, bool]] = {
        param: (space, False) for param, space in ALSO_DECLARES.get(key, {}).items()
    }
    if key in DECLARES:
        space, param = DECLARES[key]
        wanted[param] = (space, True)
    if key in DERIVES:
        params = {name: value for name, value in _params(record, spec) if name}
        for space, number in DERIVES[key](params):
            yield space, number, False
    if not wanted:
        return
    command = spec.get(record.name)
    if command and not command.declared and key in DECLARES and record.args:
        # The .err file has no parameters for it, and its number comes first.
        if record.args[0][0] is None:
            wanted[""] = wanted[DECLARES[key][1]]
    for index, (name, value) in enumerate(_params(record, spec)):
        if name is None and index:
            continue
        found = wanted.get(name or "")
        if found is None:
            continue
        space, defines = found
        for number in _numbers(value):
            if number > 0:  # a negative number modifies an existing object
                yield space, number, defines


def _uses(
    key: tuple[str, str], record: Record, spec: dict[str, CommandSpec]
) -> Iterator[tuple[str, int, str]]:
    """Every (space, number, parameter) one record must find declared."""
    params = list(_params(record, spec))
    if key in SELECTS and any(
        name == "NO" and isinstance(value, Kw) for name, value in params
    ):
        return
    wanted = dict(REFERENCES.get(key, {}))
    if key in TYPED:
        keyword_param, number_param = TYPED[key]
        space = _typed_space(record, spec, keyword_param)
        if space is not None:
            wanted[number_param] = space
    if not wanted:
        return
    for name, value in params:
        space = wanted.get(name or "")
        if space is None:
            continue
        for number in _numbers(value):
            if number > 0:
                yield space, number, name or ""


def _typed_space(
    record: Record, spec: dict[str, CommandSpec], keyword_param: str
) -> str | None:
    """The space a ``LINE SLN ...`` style record points into, if it is known."""
    for name, value in _params(record, spec):
        if name == keyword_param and isinstance(value, Kw):
            return SPACE_KEYWORDS.get(value.text.upper())
    return None


# --------------------------------------------------------------------------
# Enum values
# --------------------------------------------------------------------------


def _iter_values(value: Any) -> Iterator[Any]:
    """Yield every scalar item inside arbitrarily nested CADINP/Python lists."""
    if isinstance(value, List):
        for item in value.items:
            yield from _iter_values(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_values(item)
    else:
        yield value


def _check_enums(
    module: str, record: Record, spec: dict[str, CommandSpec], source: str | None
) -> list[Problem]:
    out: list[Problem] = []
    for name, value in _params(record, spec):
        param = _param_spec(record, spec, name)
        if param is None or not param.enums:
            continue
        for item in _iter_values(value):
            if not isinstance(item, Kw) or _accepts(item.text, param.enums):
                continue
            out.append(
                Problem(
                    "enum", module, record.name,
                    f"{param.name} {item.text} is not one of: "
                    + " ".join(param.enums),
                    source,
                )
            )
    return out


def _accepts(text: str, enums: tuple[str, ...]) -> bool:
    """Whether a keyword is one of the values the .err file lists.

    Three spellings the list does not carry itself are accepted: several
    values in one comma list, as ``CTRL DEFL I,II``; a value with a qualifier
    after a colon, as ``RTYP ASYM:F``; and a value in quotes, which is how the
    hand-written reference deck writes ``RTYP 'ASYM:F'``.
    """
    allowed = {value.upper() for value in enums}
    for part in text.strip("'\"").split(","):
        base = part.split(":")[0].strip().upper()
        if base and base not in allowed:
            return False
    return True


# --------------------------------------------------------------------------
# Units
# --------------------------------------------------------------------------

#: Physical dimensions and the CADINP unit tokens SOFiSTiK accepts for each
#: (``cdbase.chm``, "Explicit Units"). Case is ignored by CADINP.
_UNIT_GROUPS: dict[str, tuple[str, ...]] = {
    "dimensionless": ("-", "o/o", "%", "o/oo"),
    "angle": ("rad", "mrad", "gon"),
    "curvature": (
        "1/m", "1/km", "1/mm", "1/cm", "1/ft", "1/in", "1/mile", "1/mrad",
        "rad/m", "gon/m", "gon/km",
    ),
    "temp_gradient": ("f/in",),
    "length": ("km", "m", "dm", "cm", "mm", "mi", "yd", "ft", "in"),
    "area": ("km2", "m2", "cm2", "mm2", "yd2", "ft2", "in2"),
    "area_per_length": ("m2/m", "cm2/m", "mm2/m", "ft2/ft", "in2/ft"),
    "area_per_area": ("m2/m2", "cm2/m2", "mm2/m2", "in2/ft2"),
    "volume": (
        "km3", "m3", "cm3", "mm3", "l", "yd3", "ft3", "in3", "gal", "imp-gal",
    ),
    "volume_per_length": ("m3/m",),
    "inertia_4": ("m4", "cm4", "mm4", "in4", "ft4"),
    "inertia_5": ("m5", "cm5", "mm5", "in5", "ft5"),
    "inertia_6": ("m6", "cm6", "mm6", "in6", "ft6"),
    "inv_area": ("1/m2", "1/cm2", "1/in2", "1/ft2"),
    "inv_volume": ("1/m3", "1/cm3", "1/in3"),
    "time": ("sec", "s", "min", "h", "d", "y", "msec"),
    "frequency": ("hz", "1/sec", "1/s", "1/min", "1/h"),
    "ang_velocity": ("rad/sec", "rad/min", "rad/h"),
    "twist_velocity": ("1/msec",),
    "ang_accel": ("rad/sec2", "1/sec2", "1/min2"),
    "twist_accel": ("1/msec2",),
    "speed": (
        "m/sec", "mm/sec", "km/sec", "km/h", "m/min", "m/h", "m/d",
        "in/sec", "ft/sec", "miles/h",
    ),
    "acceleration": ("m/sec2", "mm/sec2", "km/sec2", "ft/sec2"),
    "temperature": ("c", "k", "f"),
    "thermal_exp": ("1/k", "1/c", "1/f"),
    "mass": ("g", "kg", "t", "oz", "lbm", "ton", "slug"),
    "mass_per_length": ("t/m", "kg/m", "lbm/ft", "ton/ft", "kg/ft"),
    "mass_per_area": ("t/m2", "kg/m2", "lbm/ft2", "kg/ft2", "ton/ft2"),
    "density": ("t/m3", "kg/m3", "lbm/ft3"),
    "mass_length": ("tm", "lbm-ft", "ft-ton"),
    "mass_inertia": ("kgm2", "tm2", "ft2-lbm", "ft2-ton"),
    "mass_inertia_per_length": ("tm2/m", "kgm2/m"),
    "force": ("n", "kn", "mn", "lb", "kip"),
    "moment": (
        "nm", "nmm", "knm", "mnm", "in-lb", "ft-lb", "in-k", "ft-k",
        "wsec", "kwsec", "wh", "kwh", "mwh",
    ),
    "force_per_length": ("n/m", "n/mm", "kn/m", "mn/m", "lb/ft", "kip/ft"),
    "stress": (
        "pa", "kpa", "mpa", "n/m2", "kn/m2", "mn/m2", "n/mm2", "kn/cm2",
        "bar", "mbar", "psi", "ksi", "psf", "lb/in2", "kip/in2",
    ),
    "moment_per_length": (
        "nm/m", "nmm/m", "knm/m", "mnm/m", "in-k/ft", "ft-k/ft",
    ),
    "moment_per_area": (
        "nm/m2", "nmm/m2", "knm/m2", "nmm/mm2", "kip-ft/ft2",
    ),
    "force_per_volume": (
        "n/m3", "kn/m3", "n/mm3", "mn/m3", "lb/in3", "lb/ft3", "kip/ft3",
    ),
    "stiffness": ("nmm2", "nm2", "knm2", "mnm2", "kn*m2", "kip-in2"),
    "stiffness_per_length": ("knm2/m",),
    "stiffness_3": ("knm3", "nm3", "nmm3", "kip-in3"),
    "rot_stiffness_0": ("kn/rad", "n/rad", "kn/mrad", "n/mrad"),
    "rot_stiffness_1": (
        "nmm/rad", "nm/rad", "knm/rad", "mnm/rad", "in-k/rad", "ft-k/rad",
    ),
    "rot_stiffness_2": (
        "nmm/m/rad", "nm/m/rad", "knm/m/rad", "mnm/m/rad",
        "in-k/ft/rad", "ft-k/ft/rad",
    ),
    "rot_stiffness_3": (
        "nmm/m2/rad", "nm/m2/rad", "knm/m2/rad", "mnm/m2/rad",
    ),
    "rot_bimoment_stiffness": (
        "knm2/rad", "knm2/mrad", "nm2/rad", "nm2/mrad",
        "nmm2/rad", "nmm2/mrad",
    ),
    "impulse": ("nsec", "knsec", "lbsec", "kipsec"),
    "damping_1": ("nsec/m", "nsec/mm", "knsec/m", "k-sec/in"),
    "damping_2": ("nsec/m2", "nsec/mm2", "knsec/m2"),
    "damping_3": ("nsec/m3", "nsec/mm3", "knsec/m3"),
    "damping_m": ("knmsec", "knsecm", "k-in-sec"),
    "fluid_flux": (
        "m3/sec", "m3/min", "m3/h", "m3/d",
        "l/sec", "l/min", "l/h", "l/d", "gal/sec", "gal/min", "gal/h",
    ),
    "fluid_flux_per_length": (
        "m3/sec/m", "m3/min/m", "m3/h/m", "m3/d/m",
        "l/sec/m", "l/min/m", "l/h/m", "l/d/m",
    ),
    "fluid_flux_per_area": (
        "m3/sec/m2", "m3/min/m2", "m3/h/m2", "m3/d/m2",
        "l/sec/m2", "l/min/m2", "l/h/m2", "l/d/m2",
    ),
    "fluid_flux_per_volume": (
        "m3/sec/m3", "m3/min/m3", "m3/h/m3", "m3/d/m3",
        "l/sec/m3", "l/min/m3", "l/h/m3", "l/d/m3",
    ),
    "heat_power": ("w", "kw", "mw"),
    "heat_flux_per_length": ("w/m", "kw/m", "mw/m"),
    "heat_flux_per_area": ("w/m2", "kw/m2", "mw/m2"),
    "heat_flux_per_volume": ("w/m3", "kw/m3", "mw/m3"),
    "heat_cond": ("w/k/m", "kw/k/m", "mw/k/m"),
    "heat_transfer": ("w/k/m2", "kw/k/m2", "mw/k/m2"),
    "heat_resist": ("km2/w",),
    "heat_capacity_vol": ("kj/m3", "kj/k/m3", "j/k/m3"),
    "spec_heat": ("j/k/kg",),
    "enthalpy": ("wsec/kg",),
    "diffusivity": ("m2/sec",),
    "turb_energy": ("m2/sec2",),
    "turb_dissipation": ("m2/sec3",),
    "inv_diffusivity": ("sec/cm2", "sec/in2"),
    "inv_speed": ("sec/m",),
    "inv_speed2": ("sec2/m2",),
    "momentum": ("kgm/sec",),
    "mass_flow": ("kg/sec", "kg/min", "kg/h", "kg/d"),
    "mass_flow_per_length": ("kg/sec/m", "kg/min/m", "kg/h/m", "kg/d/m"),
    "mass_flow_per_area": ("kg/sec/m2", "kg/min/m2", "kg/h/m2", "kg/d/m2"),
    "mass_flow_per_volume": ("kg/sec/m3", "kg/min/m3", "kg/h/m3", "kg/d/m3"),
    "mass_viscosity": ("kg/msec",),
    "inv_mass": ("1/kg", "1/t"),
    "mass_capacity": ("kg/pa",),
    "co2e": ("tco2e",),
    "co2e_per_mass": ("kgco2e/kg",),
    "co2e_per_volume": ("kgco2e/m3",),
}

#: Lower-cased valid CADINP explicit unit token -> physical dimension name.
CADINP_UNITS: dict[str, str] = {
    unit: dim
    for dim, units in _UNIT_GROUPS.items()
    for unit in units
}

#: Codes from :mod:`bearskin.errfile` whose physical family differs from another
#: code sharing the same display label (for example ``7`` temperature gradient vs
#: ``19`` curvature, both displayed as ``degree/m``) or spans several families.
#: Keys are stripped of leading zeros.
_CODE_DIMENSIONS: dict[str, frozenset[str]] = {
    "3": frozenset({"angle"}),
    "4": frozenset({"angle"}),
    "5": frozenset({"angle"}),
    "7": frozenset({"temp_gradient"}),
    "10": frozenset({"curvature"}),
    "17": frozenset({"curvature"}),
    "18": frozenset({"curvature"}),
    "19": frozenset({"curvature"}),
    "20": frozenset({"curvature"}),
    "95": frozenset({"frequency"}),
    "98": frozenset({"ang_accel"}),
    "103": frozenset({"twist_velocity"}),
    "104": frozenset({"twist_accel"}),
    "191": frozenset({"curvature"}),
    "192": frozenset({"ang_velocity"}),
    "193": frozenset({"ang_velocity"}),
    "203": frozenset({"angle"}),
    "207": frozenset({"temp_gradient"}),
    "217": frozenset({"curvature"}),
    "218": frozenset({"curvature"}),
    "219": frozenset({"curvature"}),
    "220": frozenset({"curvature"}),
    "298": frozenset({"ang_accel"}),
    "400": frozenset({"curvature"}),
    "401": frozenset({"curvature"}),
    "417": frozenset({"frequency"}),
    "419": frozenset({"ang_velocity"}),
    "420": frozenset({"frequency"}),
    "421": frozenset({"frequency"}),
    "1004": frozenset({"angle"}),
    "1005": frozenset({"curvature"}),
    "1009": frozenset({"curvature"}),
    "1029": frozenset({"area", "area_per_length"}),
    "1033": frozenset({"angle"}),
    "1034": frozenset({"curvature"}),
    "1082": frozenset({"curvature"}),
    "1091": frozenset({"force_per_volume", "density"}),
    "1188": frozenset({"mass_per_length", "force_per_length"}),
    "1189": frozenset({"density", "force_per_volume"}),
    "1200": frozenset({"angle"}),
    "1206": frozenset({"ang_velocity"}),
    "1207": frozenset({"ang_accel"}),
    "1208": frozenset({"twist_velocity"}),
    "1209": frozenset({"twist_accel"}),
    "1235": frozenset({"temp_gradient"}),
    "1250": frozenset({"frequency"}),
    "1291": frozenset({"time", "frequency"}),
}

#: Unit codes whose accepted CADINP tokens come from a ``G=10`` weight/mass
#: conversion table rather than a full physical dimension (``cdbase.chm``,
#: "Explicit Units"): ``1091`` accepts ``kN/m3``, ``kg/m3``, ``lb/ft3``;
#: ``1188`` accepts ``kg/m``, ``lb/ft``; ``1189`` accepts ``kg/m3``, ``kN/m3``,
#: ``lb/ft3``, ``lbm/ft3``. Ordinary ``force_per_volume`` codes such as ``1097``
#: and ``1193`` stay strict.
_CODE_UNITS: dict[str, frozenset[str]] = {
    "1091": frozenset({"kn/m3", "kg/m3", "lb/ft3"}),
    "1188": frozenset({"kg/m", "lb/ft"}),
    "1189": frozenset({"kg/m3", "kn/m3", "lb/ft3", "lbm/ft3"}),
}

#: Display-label fallback where no ``unit_code`` is present on ``ParamSpec``
#: (for example synthetic specs or legacy bindings).
_PARAM_DIMENSIONS: dict[str, frozenset[str]] = {
    **{unit: frozenset({dim}) for unit, dim in CADINP_UNITS.items()},
    "0.001": frozenset({"dimensionless"}),
    "degree": frozenset({"angle"}),
    "degree/m": frozenset({"curvature"}),
    "degree/ft": frozenset({"curvature"}),
    "cm2 or cm2/m": frozenset({"area", "area_per_length"}),
    "sec or hz": frozenset({"time", "frequency"}),
}

#: AQUA parameters whose implicit unit is length or area but that also take
#: a bar count as ``[-]`` (e.g. ``RF AS 1[-]``, ``SREC ASO 4[-]``, ``LRF A 4[-]``).
#: ``CURF.A`` is strictly a spacing and does NOT take a count (``aqua_1.pdf`` 3.55).
_COUNT_PARAMS = frozenset({
    ("AQUA", "SREC", "ASO"),
    ("AQUA", "SREC", "ASU"),
    ("AQUA", "EDGB", "ASO"),
    ("AQUA", "EDGB", "ASU"),
    ("AQUA", "SCIT", "A"),
    ("AQUA", "SCIT", "ASA"),
    ("AQUA", "SCIT", "ASI"),
    ("AQUA", "SCIR", "ASA"),
    ("AQUA", "SCIR", "ASI"),
    ("AQUA", "RF", "AS"),
    ("AQUA", "RF", "ASMA"),
    ("AQUA", "LRF", "A"),
    ("AQUA", "LRF", "AS"),
    ("AQUA", "LRF", "ASMA"),
    ("AQUA", "CRF", "A"),
    ("AQUA", "CRF", "AS"),
    ("AQUA", "CRF", "ASMA"),
    ("AQUA", "CURF", "AS"),
    ("AQUA", "CURF", "ASMA"),
})

#: AQUA shear-link and shear-cut reinforcement slots that also accept
#: ``cm2/m2`` (1022) or a ratio ``[-]`` (``aqua_1.pdf`` 3.31, 3.32, 3.34, 3.44).
_AREA_RATIO_PARAMS = frozenset({
    ("AQUA", "SREC", "ASL"),
    ("AQUA", "EDGB", "ASL"),
    ("AQUA", "SCIT", "ASL"),
    ("AQUA", "CUT", "ASUP"),
})

#: AQUA cross-section property, lever-arm and plastic-resistance parameters
#: that accept a percentage/ratio (``[-]``, ``[%]``, ``[o/o]``, ``[o/oo]``)
#: instead of a dimensional value (``aqua_1.pdf`` 3.30-3.34, 3.38).
_AQUA_RATIO_PARAMS: dict[str, frozenset[str]] = {
    "SREC": frozenset({"IT", "AY", "AZ"}),
    "EDGB": frozenset({"IT", "AY", "AZ"}),
    "SCIT": frozenset({"IT", "AY", "AZ"}),
    "SVAL": frozenset({"A", "AY", "AZ", "IT", "IY", "IZ", "IYZ", "CM"}),
    "SV": frozenset({
        "IT", "AY", "AZ", "CMS", "LEVY", "LEVZ",
        "NPLT", "NPLC", "VYPL", "VZPL", "MTPL", "MYPL", "MZPL", "MBPL", "MT2P",
    }),
}


def _unit_code(param: ParamSpec | None) -> str | None:
    """Normalised unit code from ``param.unit_code`` or a numeric ``param.unit``."""
    if param is None:
        return None
    raw = param.unit_code or (
        param.unit if param.unit and param.unit.isdigit() else None
    )
    if not raw:
        return None
    return raw.lstrip("0") or "0"


def _expected_dimensions(
    module: str, record: str, param: ParamSpec | None
) -> frozenset[str] | None:
    """Compatible dimensions for ``param``, or ``None`` if unconstrained."""
    if param is None or (not param.unit and not param.unit_code):
        return None
    dims: frozenset[str] | None = None
    raw_code = _unit_code(param)
    if raw_code:
        dims = _CODE_DIMENSIONS.get(raw_code)
    label = param.unit or (unit_name(param.unit_code) if param.unit_code else None)
    if dims is None and label:
        resolved = unit_name(label) or label
        dims = _PARAM_DIMENSIONS.get(resolved.lower())
    if dims is None:
        return None
    key = (module, record, param.name)
    if key in _AREA_RATIO_PARAMS:
        return dims | {"area_per_area", "dimensionless"}
    if key in _COUNT_PARAMS or (
        module == "AQUA" and param.name in _AQUA_RATIO_PARAMS.get(record, ())
    ):
        return dims | {"dimensionless"}
    return dims


def _check_units(
    module: str, record: Record, spec: dict[str, CommandSpec], source: str | None
) -> list[Problem]:
    out: list[Problem] = []
    for name, value in _params(record, spec):
        param = _param_spec(record, spec, name)
        label = param.name if param else (name or "value")
        expected = _expected_dimensions(module, record.name, param)
        code = _unit_code(param)
        allowed_tokens = _CODE_UNITS.get(code) if code else None
        for item in _iter_values(value):
            if not isinstance(item, Q):
                continue
            token = item.unit.strip().lower()
            actual = CADINP_UNITS.get(token)
            if actual is None:
                hint = (
                    " (use rad, mrad or gon)"
                    if token in ("deg", "degree")
                    else ""
                )
                out.append(
                    Problem(
                        "unit", module, record.name,
                        f"{label} uses unknown CADINP unit {item.unit!r}{hint}",
                        source,
                    )
                )
                continue
            mismatch = (
                token not in allowed_tokens
                if allowed_tokens is not None
                else (expected is not None and actual not in expected)
            )
            if mismatch:
                raw_unit = param.unit or param.unit_code  # type: ignore[union-attr]
                declared = (
                    unit_name(raw_unit) if raw_unit and raw_unit.isdigit() else None
                ) or raw_unit
                out.append(
                    Problem(
                        "unit", module, record.name,
                        f"{label} expects {declared}, got {item.unit!r}",
                        source,
                    )
                )
    return out


# --------------------------------------------------------------------------
# Text lengths
# --------------------------------------------------------------------------


def _check_lengths(
    module: str, record: Record, spec: dict[str, CommandSpec], source: str | None
) -> list[Problem]:
    out: list[Problem] = []
    for name, value in _params(record, spec):
        param = _param_spec(record, spec, name)
        if param is None or param.length is None:
            continue
        text = value.text if isinstance(value, Str) else value
        if isinstance(text, str) and len(text) > param.length:
            out.append(
                Problem(
                    "length", module, record.name,
                    f"{param.name} is {len(text)} characters and SOFiSTiK "
                    f"keeps {param.length}: {text[:param.length]!r}",
                    source,
                )
            )
    return out


# --------------------------------------------------------------------------
# Gravity
# --------------------------------------------------------------------------

#: Load types that act along a global axis, and so mean nothing until the
#: deck says which way is down. ``PG`` is the one that does not: it follows
#: gravity, wherever that points. Manual: ``sofiload_1.pdf`` table 3.34.
GLOBAL_LOADS = frozenset({
    "PXX", "PYY", "PZZ", "PXP", "PYP", "PZP", "MXX", "MYY", "MZZ",
})

#: The modules whose ``SYST`` can carry ``GDIR``.
_SYSTEMS = ("SOFIMSHC", "SOFIMSHA")


def _check_gravity(deck: Deck) -> list[Problem]:
    """Report a global-axis load in a deck that never states gravity.

    One problem for the deck, naming the first such load: the fix is one
    argument to ``Model.system``, not one per load. A ``GDIR`` in either
    mesher's ``SYST`` counts, ``NONE`` included, because a model that says it
    has no gravity has said something.
    """
    stated = False
    first: Problem | None = None
    for module, record, spec, source in _records(deck):
        params = dict(_params(record, spec))
        if module in _SYSTEMS and record.name == "SYST" and params.get("GDIR") is not None:
            stated = True
        elif module == "SOFILOAD" and first is None:
            kind = params.get("TYPE")
            text = (kind.text if isinstance(kind, Kw) else str(kind)).upper()
            if kind is not None and text in GLOBAL_LOADS:
                first = Problem(
                    "gravity", module, record.name,
                    f"TYPE {text} acts along a global axis, and no SYST states "
                    f"GDIR, so SOFiSTiK takes +Z as down; "
                    f"pass gravity= to Model.system",
                    source,
                )
    return [] if stated or first is None else [first]
