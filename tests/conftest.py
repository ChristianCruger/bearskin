"""Shared test setup.

Two things are not in this repository, on purpose:

* the layer-2 bindings, which are generated from a licensed SOFiSTiK
  installation rather than distributed;
* SOFiSTiK's own example decks, which the reference tests compare against.

Both are taken from the local installation when there is one. Without one, the
tests that need them skip rather than fail.
"""

from __future__ import annotations

import ast
import functools
import sys
from pathlib import Path
from typing import NoReturn

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "examples"))

from bearskin import modules as bearskin_modules  # noqa: E402
from bearskin.generate import STUB_MARKER  # noqa: E402
from bearskin.modules import BindingsNotGenerated  # noqa: E402
from bearskin.run import SofistikNotFound, find_sofistik  # noqa: E402


def sofistik_install() -> Path | None:
    """The SOFiSTiK installation directory, or None."""
    try:
        return find_sofistik().parent
    except SofistikNotFound:
        return None


INSTALL = sofistik_install()


def example_deck(*parts: str) -> Path | None:
    """One of SOFiSTiK's shipped example decks, if the installation has it."""
    if INSTALL is None:
        return None
    path = INSTALL.joinpath(*parts)
    return path if path.is_file() else None


def _generate_bindings() -> bool:
    """Build layer 2 if it is missing. True once it is available."""
    from bearskin import modules

    if modules.is_generated():
        return True
    if INSTALL is None:
        return False
    from bearskin.generate import main

    main(["--install", str(INSTALL)])
    return modules.is_generated()


# -- comparing two SOFiSTiK runs -------------------------------------------
#
# The reference tests do not compare characters. They run both decks and
# compare what SOFiSTiK printed. The readers are public, in
# bearskin.printout; these names stay so the tests read as they did.

from bearskin.printout import NUMBER, within_one_printed_digit  # noqa: E402,F401
from bearskin.printout import rows as _rows  # noqa: E402


def design_rows(
    listing: Path,
    heading: str = "DESIGN OF BEAM",
    values: int = 4,
    stop: str | None = None,
) -> list[tuple[str, ...]]:
    """:func:`bearskin.printout.rows`, defaulting to the BEAM design table."""
    return _rows(listing, heading, values, stop)


def _is_type_checking(test: ast.expr) -> bool:
    """`if TYPE_CHECKING:` or `if typing.TYPE_CHECKING:`."""
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _imports(path: Path, package: str) -> set[str]:
    """Every module name imported anywhere in one source file, at run time.

    Imports inside a function count: a test that imports an example lazily
    still cannot run without it. Imports under `if TYPE_CHECKING:` do not,
    because they never execute — that is the whole point of writing one, and
    `bearskin.model` names its layer-2 modules there so an editor can still
    read their stubs.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):  # pragma: no cover - not our business here
        return set()
    names: set[str] = set()

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            for statement in node.orelse:
                visit(statement)
            return
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                # `package` is the one the file is in: `from ..check` in
                # bearskin/model/core.py is bearskin.check.
                parent = package.split(".")[: max(0, package.count(".") + 2 - node.level)]
                base = ".".join(part for part in (*parent, base) if part)
            # ``from bearskin.modules import aqua`` names a module, not an
            # attribute, so both spellings have to be considered.
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return names


def _sources() -> dict[str, Path]:
    """Importable module name -> file, for everything in this repository."""
    found: dict[str, Path] = {}
    package_root = ROOT / "src"
    for path in (package_root / "bearskin").rglob("*.py"):
        parts = list(path.relative_to(package_root).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        found[".".join(parts)] = path
    # rglob, not glob: an example may be a package rather than one file, so
    # `examples/quad_bridge/main.py` resolves as `quad_bridge.main`. A module
    # this map does not hold ends the walk, and an import graph that ends
    # early can only ever under-report what a test needs.
    for directory in (ROOT / "examples", ROOT / "tests"):
        for path in sorted(directory.rglob("*.py")):
            parts = list(path.relative_to(directory).with_suffix("").parts)
            if parts[-1] == "__init__":
                parts.pop()
            if parts:
                found.setdefault(".".join(parts), path)
    return found


SOURCES = _sources()
LAYER_2 = "bearskin.modules."

#: What the hand-written `bearskin.modules` defines itself. `from
#: bearskin.modules import X` is ambiguous in the syntax — X may be a
#: submodule or an attribute — and this is what tells the two apart:
#: `aqua` is a binding that has to be generated, `BindingsNotGenerated` is a
#: class that is always there. Reading it off the package rather than listing
#: it keeps the two from drifting. `vars()`, not `dir()`, because the
#: package's `__getattr__` would import a generated module to answer.
HAND_WRITTEN = set(vars(bearskin_modules))


@functools.cache
def _imported_by(name: str) -> frozenset[str]:
    """The modules one module of this repository imports; none for others."""
    path = SOURCES.get(name)
    if path is None:
        return frozenset()
    # A package's __init__ is in the package itself; a module is in its parent.
    package = name if path.name == "__init__.py" else name.rpartition(".")[0]
    return frozenset(_imports(path, package))


def _needs_bindings(name: str) -> bool:
    """True if importing `name` reaches a generated layer-2 module.

    ``bearskin.modules`` itself is hand-written and imports fine without them;
    it is ``bearskin.modules.aqua`` and its siblings that do not exist yet.

    A search that visits each module once. It once walked every *path*
    through the import graph, which grows exponentially with the imports,
    and one more import in ``bearskin.model`` made collection hang.
    """
    seen: set[str] = set()
    queue = [name]
    while queue:
        current = queue.pop()
        if current in seen:
            continue
        seen.add(current)
        if current.startswith(LAYER_2):
            if current[len(LAYER_2):].split(".")[0] not in HAND_WRITTEN:
                return True
            continue
        queue.extend(_imported_by(current) - seen)
    return False


#: Test modules that reach layer 2, and so cannot even be collected without
#: it. Collection happens before any skip marker applies, so they are dropped
#: here rather than marked. The list is derived rather than written down,
#: because a hand-maintained one goes stale silently: the suite stops
#: skipping and starts erroring on any machine with no SOFiSTiK.
NEEDS_BINDINGS = sorted(
    path.name
    for path in (ROOT / "tests").glob("test_*.py")
    if _needs_bindings(path.stem)
)

collect_ignore = [] if _generate_bindings() else list(NEEDS_BINDINGS)


def block_body(model, module: str) -> list[str]:
    """The records of one `+PROG` block, without its scaffolding.

    Drops the `+PROG`/`HEAD`/`END` lines, the trace comments and the blank
    lines, so a test can assert on the records a `Model` method produced
    without restating the layout `Model.deck()` derives. Section captions
    (`$ ...`) go too; `tests/test_model.py` is where layout is checked.
    """
    out: list[str] = []
    inside = False
    for line in model.deck().lines():
        if line.startswith(f"+PROG {module} "):
            inside = True
            continue
        if not inside:
            continue
        if line.startswith("END"):
            break
        if line and not line.startswith(("HEAD", "$")):
            out.append(line)
    return out


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item):
    """Skip, rather than fail, a test that turns out to need layer 2.

    `bearskin.model` imports without the bindings and only reaches them when
    it builds a record, so whether a test needs them is a run-time fact now,
    not something the import graph can answer. `tests/test_settings.py` is the
    case in point: its encoders are pure Python and run anywhere, and the
    tests either side of them emit a CTRL record and cannot.

    Narrow on purpose: one exception type, and only when there is no
    installation to generate from. With one present this does nothing, and a
    BindingsNotGenerated is the real failure it looks like.
    """
    try:
        return (yield)
    except BindingsNotGenerated as exc:
        _skip_without_bindings(exc)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item):
    """The same, for a fixture that builds a model.

    A module-scoped fixture such as `test_view.py`'s `bridge` runs in the
    setup phase, which `pytest_runtest_call` does not see, so without this
    a machine with no SOFiSTiK reports it as an error rather than a skip.
    """
    try:
        return (yield)
    except BindingsNotGenerated as exc:
        _skip_without_bindings(exc)


def _skip_without_bindings(exc: BindingsNotGenerated) -> NoReturn:
    if INSTALL is None:
        pytest.skip(f"needs layer 2: {str(exc).splitlines()[0]}")
    raise exc


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark every `@needs_sofistik` test `slow`: it runs SOFiSTiK.

    First, so that `-m "not slow"` sees the marker. A test that gets its run
    another way, through a fixture that skips without an installation for
    one, is marked `slow` by hand.
    """
    for item in items:
        needs = getattr(getattr(item, "module", None), "needs_sofistik", None)
        if needs is not None and needs.mark in item.iter_markers("skipif"):
            item.add_marker(pytest.mark.slow)


#: Written by tools/stub_bindings.py beside the stubs it installs.
STUBS = (Path(bearskin_modules.__file__).parent / STUB_MARKER).is_file()


@pytest.hookimpl
def pytest_itemcollected(item: pytest.Item) -> None:
    """Expect the tests of real_bindings.txt to fail against the stubs.

    Strictly, so the list stays true: a test that passes against the stubs
    after all fails the run until its line is deleted.
    """
    if STUBS and item.nodeid in _needs_real_bindings():
        item.add_marker(pytest.mark.xfail(strict=True, reason="needs real bindings"))


@functools.cache
def _needs_real_bindings() -> frozenset[str]:
    text = (ROOT / "tests" / "real_bindings.txt").read_text(encoding="utf-8")
    return frozenset(
        line for line in text.splitlines() if line and not line.startswith("#")
    )


def pytest_report_header(config: pytest.Config) -> str:
    if collect_ignore:
        return (
            "bearskin: layer-2 bindings unavailable, "
            f"skipping {len(collect_ignore)} test modules "
            "(run python -m bearskin.generate)"
        )
    if STUBS:
        return "bearskin: STUB layer-2 bindings, see tools/stub_bindings.py"
    return f"bearskin: layer 2 generated from {INSTALL}"
