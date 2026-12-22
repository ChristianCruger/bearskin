"""Value wrappers for CADINP parameter values (layer 1).

The emitter maps Python objects onto CADINP tokens. Plain builtins cover the
common cases; the wrappers below force a representation when the default is
not what CADINP needs.

    int / float   ->  number          NO 1        FACD 1.0
    Q(9.43,"cm2") ->  number + unit   AS 9.43[cm2]
    Kw("C")       ->  bare keyword    TYPE C
    Str("EN")     ->  quoted string   DC "EN"
    Raw("(D)")    ->  verbatim text   TYPE (D)
    [1, 2]        ->  comma list      SLN 1,2
    Var("d") / 2  ->  runtime expr    S #d/2
    Formula("#H") ->  delayed formula Z '=#H'   (re-read at every station)
    str           ->  quoted string, unless the parameter is declared as a
                      keyword parameter in the .err file (layer 2 decides)
"""

from __future__ import annotations

from dataclasses import dataclass
from numbers import Integral, Real
from typing import Any, TypeAlias


@dataclass(frozen=True)
class Q:
    """A number with an explicit CADINP unit suffix, e.g. ``50[mm]``."""

    value: float | int
    unit: str

    def render(self) -> str:
        return f"{_number(self.value)}[{self.unit}]"


@dataclass(frozen=True)
class Kw:
    """A bare keyword token, emitted without quotes."""

    text: str

    def render(self) -> str:
        return self.text


@dataclass(frozen=True)
class Str:
    """A quoted string, even where a bare keyword would also be legal."""

    text: str

    def render(self) -> str:
        quote = "'" if '"' in self.text else '"'
        return f"{quote}{self.text}{quote}"


@dataclass(frozen=True)
class Raw:
    """Verbatim text. The escape hatch for anything the library cannot express."""

    text: str

    def render(self) -> str:
        return self.text


class _Arithmetic:
    """Mixin giving a value the CADINP arithmetic operators.

    CADINP evaluates expressions at run time, so an expression built from a
    :class:`Var` must stay as text rather than being folded away in Python.
    This is the static/runtime boundary: anything SOFiSTiK must compute for
    itself is written with these operators.
    """

    def _binary(self, other: object, op: str, swap: bool = False) -> "Any":
        left, right = (other, self) if swap else (self, other)
        text = f"{_operand(left)}{op}{_operand(right)}"
        if _delayed(left) or _delayed(right):
            return Formula(text, _leaves(left) + _leaves(right))
        return Expr(text)

    def __add__(self, other): return self._binary(other, "+")
    def __radd__(self, other): return self._binary(other, "+", swap=True)
    def __sub__(self, other): return self._binary(other, "-")
    def __rsub__(self, other): return self._binary(other, "-", swap=True)
    def __mul__(self, other): return self._binary(other, "*")
    def __rmul__(self, other): return self._binary(other, "*", swap=True)
    def __truediv__(self, other): return self._binary(other, "/")
    def __rtruediv__(self, other): return self._binary(other, "/", swap=True)
    def __pow__(self, other): return self._binary(other, "^")

    def __neg__(self) -> "Any":
        text = f"-{_operand(self)}"
        if _delayed(self):
            return Formula(text, _leaves(self))
        return Expr(text)


@dataclass(frozen=True)
class Var(_Arithmetic):
    """A CADINP runtime variable reference, e.g. ``#span``.

    Arithmetic on it produces an :class:`Expr`, evaluated by SOFiSTiK::

        Var("rav") / 2          ->  #rav/2
        7.0 - Var("av")         ->  7.0-#av
    """

    name: str

    def render(self) -> str:
        return f"#{self.name}"


@dataclass(frozen=True)
class Expr(_Arithmetic):
    """A CADINP expression, evaluated by SOFiSTiK rather than by Python."""

    text: str

    def render(self) -> str:
        return self.text


@dataclass(frozen=True)
class Formula(_Arithmetic):
    """A formula SOFiSTiK evaluates again wherever the value is read.

    An :class:`Expr` is read once, at input. A formula is written quoted
    with a leading ``=``, ``'=#H+100'``, and a cross section keeps it and
    works it out again for every station of an axis it is interpolated
    along (``aqua_1.pdf`` 3.36.1). That delay is the whole difference.

    Arithmetic on one gives another, so a term built from a section
    variable stays a formula however it is combined::

        -width * incline        ->  '=(-#WIDTHU)*#INC'

    ``leaves`` are the named terms it was built from. Layer 3 reads them to
    declare each variable the section uses; this layer never looks.
    """

    text: str
    leaves: "tuple[Any, ...]" = ()

    def term(self) -> str:
        """The formula as one operand of a larger one, bracketed."""
        return f"({self.text})"

    def render(self) -> str:
        return f"'={self.text}'"


@dataclass(frozen=True)
class List:
    """A comma-separated list of values, e.g. ``SLN 1,2`` or ``TYPE Vz,My``.

    A plain Python list or tuple is rendered this way too; this wrapper exists
    for when the intent should be explicit.
    """

    items: "tuple[object, ...]"

    def __init__(self, *items: object) -> None:
        flat = items[0] if len(items) == 1 and isinstance(items[0], (list, tuple)) else items
        object.__setattr__(self, "items", tuple(flat))

    def render(self) -> str:
        return ",".join(render_value(item) for item in self.items)


#: What may stand where CADINP wants a number.
#:
#: A Python ``int`` or ``float`` covers almost every case, and should. The rest
#: are values SOFiSTiK works out for itself, so they must reach the ``.dat``
#: unevaluated: a quantity carrying its own unit, a run-time variable, an
#: expression over one, or verbatim text.
#:
#: Use it for a parameter an engineer may want to leave symbolic -- a load, a
#: station along a beam. A parameter this library computes with, such as the
#: ``start`` and ``end`` of a partial line load, stays a plain ``float``.
Number: TypeAlias = int | float | Q | Var | Expr | Formula | Raw


#: A CADINP keyword value: a plain string, or a wrapper that fixes how the
#: string is rendered.
#:
#: Layer 2 decides bare or quoted from the .err declaration and is right
#: almost always. Where it is not, the caller says so -- ``Str("30")`` to
#: quote a material grade, ``Kw("PSOF")`` to reach a system type the curated
#: table does not name -- so a layer-3 parameter that takes a keyword takes
#: these too.
Keyword: TypeAlias = str | Kw | Str | Raw | Var


def _operand(value: object) -> str:
    """Render one side of an expression, parenthesised if it is compound.

    A delayed term -- a :class:`Formula`, or a layer-3 handle that behaves
    as one -- gives its bare text through ``term()``; its own ``render()``
    would quote it a second time.
    """
    term = getattr(value, "term", None)
    if callable(term):
        return str(term())
    if isinstance(value, Expr):
        return f"({value.text})"
    return render_value(value)


def _delayed(value: object) -> bool:
    """True for a value that must stay a formula: it has a ``term()``."""
    return callable(getattr(value, "term", None))


def _leaves(value: object) -> "tuple[Any, ...]":
    return tuple(getattr(value, "leaves", ())) if _delayed(value) else ()


def _number(value: Any) -> str:
    if isinstance(value, bool):
        raise TypeError("bool is not a CADINP value; use Kw('YES') or Kw('NO')")
    if isinstance(value, Integral):
        return str(int(value))
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"cannot emit non-finite number {value!r}")
    text = repr(float(value))
    return text


def render_value(value: object) -> str:
    """Render one parameter value as CADINP text."""
    if value is None:
        raise TypeError("None is not a CADINP value; omit the parameter instead")
    render = getattr(value, "render", None)
    if callable(render):
        # Covers the wrappers above and any layer-3 object that names itself,
        # so a model object can be passed straight into a binding call.
        return render()
    if isinstance(value, Real):  # a NumPy scalar is one too
        return _number(value)
    if isinstance(value, str):
        return Str(value).render()
    if isinstance(value, (list, tuple)):
        if not value:
            raise ValueError("an empty list is not a CADINP value")
        return List(value).render()
    raise TypeError(f"cannot emit {type(value).__name__} as a CADINP value")
