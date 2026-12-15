"""The layer-2 bindings, imported lazily, and the helpers that pass values to them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping

from ..values import Kw


class _Lazy:
    """One generated layer-2 module, imported the first time a record is built.

    `bearskin.modules` already imports the generated files lazily, and naming
    them in an `import` here defeated that: `bearskin.model` could not be
    imported at all without a SOFiSTiK installation, which put every part of
    layer 3 that emits no record -- `Ids`, `design_positions`, the geometry on
    `Section` -- behind bindings it does not use. Failure moves to the point
    where a record is built, and says the same thing it said before.
    """

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name = name

    def __getattr__(self, command: str) -> Any:
        if command.startswith("__"):  # let introspection past, not through
            raise AttributeError(command)
        from .. import modules

        return getattr(getattr(modules, self._name), command)

    def __repr__(self) -> str:
        return f"<layer 2: {self._name}, not imported yet>"


if TYPE_CHECKING:  # the real modules, so an editor still reads the .pyi stubs
    from ..modules import (
        aqb,
        aqua,
        ase,
        beam,
        bemess,
        csm,
        decreator,
        maxima,
        sofiload,
        sofimsha,
        sofimshc,
        tendon,
    )
else:
    aqua = _Lazy("aqua")
    aqb = _Lazy("aqb")
    ase = _Lazy("ase")
    bemess = _Lazy("bemess")
    csm = _Lazy("csm")
    beam = _Lazy("beam")
    decreator = _Lazy("decreator")
    maxima = _Lazy("maxima")
    sofiload = _Lazy("sofiload")
    sofimsha = _Lazy("sofimsha")
    sofimshc = _Lazy("sofimshc")
    tendon = _Lazy("tendon")


def _binding(module: str, command: str) -> Any:
    """Look up one generated binding by module and command name.

    Every generated module is reachable, not only the seven layer 3 has
    methods for: `model.control("BEMESS", Kw("SLS"), ...)` finds BEMESS's
    CTRL without `Model` knowing that BEMESS exists. This used to be a
    hand-written table of the seven, which went stale the moment the
    generator learned a new module and then reported it as ungeneratable.
    """
    from .. import modules

    return getattr(getattr(modules, module.lower()), command)


def _bare(value: Any) -> Any:
    """Emit a plain string as a bare keyword rather than a quoted string.

    Layer 2 decides this from the .err declaration and is right almost always.
    The exceptions are what this covers: parameters declared numeric that take
    keyword values in practice (several in MAXIMA and BEAM), and the commands
    the .err file registers by name only, with no parameter list at all, where
    layer 2 has nothing to decide from. AQUA's ``CONC`` and ``STEE`` are the
    second kind, which is why ``CLAS 500B`` needs saying here.
    """
    return Kw(value) if isinstance(value, str) else value


def _reference(target: Any, kinds: "Mapping[str, str]") -> "tuple[Any, Any]":
    """Split a handle into the ``REFT`` keyword and the ``REF`` number.

    SOFiMSHC names the object a support or coupling acts against with two
    parameters: what kind of object, and which one. A handle already knows
    both, so the kind is read off it. kinds maps a handle's ``kind`` to the
    keyword this record spells it with; a kind it does not list raises,
    rather than writing a reference SOFiSTiK would read as something else.
    """
    if target is None:
        return None, None
    # An Area is a handle that carries data, and its kind is on its ref.
    kind = getattr(target, "kind", None) or getattr(
        getattr(target, "ref", None), "kind", None
    )
    if not isinstance(kind, str) or kind not in kinds:
        allowed = " or ".join(sorted(kinds))
        raise TypeError(f"a reference here is a {allowed}, not {target!r}")
    return Kw(kinds[kind]), target


def _keywords(params: "dict[str, Any]") -> "dict[str, Any]":
    """Apply :func:`_bare` to every value of a parameter dict."""
    return {key: _bare(value) for key, value in params.items()}
