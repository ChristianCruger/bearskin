"""Runtime support for the generated layer-2 bindings.

The generated modules in :mod:`bearskin.modules` hold one compact ``_SPEC``
table per SOFiSTiK module and one thin function per CADINP command. All of the
behaviour lives here so that the generated files stay small and boring.
"""

from __future__ import annotations

import difflib
import keyword
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .emit import Record
from .values import Kw, Q, Raw, Str, Var

#: Parameter types whose string values are emitted as bare keywords.
BARE_KINDS = frozenset({"kw", "var", "ref"})

#: Value objects that already carry their own rendering.
PASSTHROUGH = (Kw, Q, Raw, Str, Var)


def py_name(name: str) -> str:
    """Turn a CADINP parameter or command name into a Python identifier."""
    text = name.lower().replace("+", "_plus").replace("-", "_minus")
    text = re.sub(r"[^0-9a-z_]", "_", text).strip("_")
    if not text:
        return "_"
    if text[0].isdigit():
        text = "p" + text
    if keyword.iskeyword(text):
        text += "_"
    return text


def is_reserved(name: str) -> bool:
    """True for the placeholder slots the module accepts but ignores."""
    stripped = name.strip(". ")
    return not stripped or stripped.upper() == "XXXX"


@dataclass(frozen=True)
class ParamSpec:
    """One parameter of one command, as declared in the module's .err file."""

    name: str
    kind: str = "float"
    unit: str | None = None
    enums: tuple[str, ...] = ()
    #: The most characters a text parameter holds, where the .err file says.
    length: int | None = None
    #: The raw implicit/explicit unit code from the ``.err`` file.
    unit_code: str | None = None

    @property
    def py(self) -> str:
        return py_name(self.name)


@dataclass
class CommandSpec:
    """One CADINP command."""

    name: str
    params: tuple[ParamSpec, ...] = ()
    help: str | None = None
    _by_name: dict[str, ParamSpec] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        for param in self.params:
            self._by_name.setdefault(param.name, param)
            self._by_name.setdefault(param.py, param)

    @property
    def declared(self) -> bool:
        """False for commands the .err file registers by name only.

        AQUA's material records (``CONC``, ``STEE``, ``NORM``, ...) are declared
        this way: the file says the command exists but not what it takes. Such
        commands accept any parameter and validate nothing.
        """
        return bool(self.params)

    def get(self, name: str) -> ParamSpec | None:
        return self._by_name.get(name) or self._by_name.get(name.upper())


def make_spec(table: Mapping[str, Any]) -> dict[str, CommandSpec]:
    """Build the runtime spec from the compact table in a generated module."""
    out: dict[str, CommandSpec] = {}
    for name, (help_text, params) in table.items():
        out[name] = CommandSpec(
            name=name,
            params=tuple(
                ParamSpec(
                    p[0],
                    p[1],
                    p[2] or None,
                    tuple(p[3]),
                    # Bindings generated before lengths were recorded have four;
                    # before unit codes were recorded have four or five.
                    p[4] if len(p) > 4 else None,
                    (p[5] or None) if len(p) > 5 else None,
                )
                for p in params
            ),
            help=help_text,
        )
    return out


def coerce(param: ParamSpec | None, value: Any) -> Any:
    """Apply the parameter's declared type to a plain Python value.

    A string given for a keyword parameter becomes a bare CADINP keyword;
    everywhere else a string is quoted. Wrapped values pass through untouched.

    A list is one value in CADINP -- ``TYPE Vz,My`` -- so the declared type
    applies to each of its items, not to the list. Without that, a keyword
    parameter given a list would quote every item.
    """
    if isinstance(value, PASSTHROUGH):
        return value
    if isinstance(value, (list, tuple)):
        return [coerce(param, item) for item in value]
    if isinstance(value, str) and param is not None and param.kind in BARE_KINDS:
        return Kw(value)
    return value


def build(
    spec: CommandSpec,
    positional: Sequence[Any],
    params: Mapping[str, Any],
    comment: str | None = None,
    indent: int = 0,
) -> Record:
    """Assemble one :class:`~bearskin.emit.Record` from a binding call.

    Leading arguments given positionally are emitted without their parameter
    keyword, which is how the reference decks write ``SPT 1 X 0 ...``. Keyword
    arguments are emitted in call order, because CADINP does not fix the order
    of keyed parameters and preserving it keeps generated decks reviewable
    against hand-written ones.
    """
    usable = [p for p in spec.params if not is_reserved(p.name)]
    if spec.declared and len(positional) > len(usable):
        raise TypeError(
            f"{spec.name} accepts {len(usable)} parameters, "
            f"got {len(positional)} positional arguments"
        )

    args: list[tuple[str | None, Any]] = []
    taken: set[str] = set()
    for index, value in enumerate(positional):
        param = usable[index] if index < len(usable) else None
        if param is not None:
            taken.add(param.name)
        args.append((None, coerce(param, value)))

    for key, value in params.items():
        if value is None:
            continue
        param = spec.get(key)
        if param is None:
            if spec.declared:
                valid = sorted({p.py for p in usable})
                names = ", ".join(valid)
                close = difflib.get_close_matches(key.lower(), valid, n=3, cutoff=0.6)
                hint = (
                    f" (did you mean {', '.join(repr(m) for m in close)}?)"
                    if close
                    else ""
                )
                raise TypeError(
                    f"{spec.name} has no parameter {key!r}{hint}; expected one of: {names}"
                )
            name = key.upper().rstrip("_")
        else:
            name = param.name
            if name in taken:
                raise TypeError(
                    f"{spec.name} parameter {name} given both positionally "
                    f"and as a keyword argument"
                )
        taken.add(name)
        args.append((name, coerce(param, value)))

    return Record(spec.name, args, comment=comment, indent=indent)


def docstring(spec: CommandSpec, module: str) -> str:
    """Build the docstring shown in the editor for a generated binding."""
    lines = [f"CADINP record ``{spec.name}`` of module {module}.", ""]
    if spec.help:
        lines += [spec.help, ""]
    if not spec.declared:
        lines += [
            f"{module}.err registers {spec.name} by name only and declares no",
            "parameters for it, so nothing is validated. Strings are quoted;",
            "use Kw('...') where a bare keyword is wanted.",
            "",
        ]
        return "\n".join(lines).rstrip()
    lines.append("Parameters:")
    for param in spec.params:
        if is_reserved(param.name):
            continue
        bits = [f"    {param.py:<10}{param.name:<6}{param.kind}"]
        if param.unit:
            bits.append(f"[{param.unit}]")
        if param.length:
            bits.append(f"(max {param.length} chars)")
        if param.enums:
            bits.append("| " + " ".join(param.enums))
        lines.append(" ".join(bits))
    return "\n".join(lines)
