"""Which modules the generator picks, and what it does when one is absent.

The generation itself needs a real installation and is covered by the reference
tests. What can be pinned here is the selection rule, using the synthetic
`mymod.err` fixture renamed into a temporary "installation".
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bearskin import generate as generator  # noqa: E402

FIXTURE = ROOT / "tests" / "reference" / "mymod.err"


@pytest.fixture
def install(tmp_path):
    """Build a fake installation directory holding the named .err files."""

    def build(*modules: str) -> Path:
        directory = tmp_path / "install"
        directory.mkdir(exist_ok=True)
        for module in modules:
            (directory / f"{module}.err").write_bytes(FIXTURE.read_bytes())
        return directory

    return build


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    """Write the bindings somewhere harmless, not over the real layer 2."""
    directory = tmp_path / "modules"
    monkeypatch.setattr(generator, "OUT_DIR", directory)
    return directory


def run(*argv: str) -> int:
    return generator.main(list(argv))


def test_named_modules_are_generated(install, out_dir):
    assert run("--install", str(install("mymod")), "mymod") == 0
    assert (out_dir / "mymod.py").is_file()
    assert (out_dir / "mymod.pyi").is_file()
    text = (out_dir / "mymod.py").read_text(encoding="utf-8")
    assert "('VAL', 'float', 'm', [], None, '1001')" in text


def test_stub_carries_literals_units_and_parameter_docstring(install, out_dir):
    import ast

    assert run("--install", str(install("mymod")), "mymod") == 0
    stub = (out_dir / "mymod.pyi").read_text(encoding="utf-8")
    ast.parse(stub)  # must remain valid Python syntax
    assert "from typing import Any, Literal" in stub
    assert "Literal[" in stub
    assert "# [m]" in stub
    assert "Parameters:" in stub
    assert "val" in stub and "[m]" in stub


def test_real_bindings_are_no_longer_marked_as_stubs(install, out_dir):
    """The marker makes the test suite expect failures."""
    out_dir.mkdir()
    marker = out_dir / generator.STUB_MARKER
    marker.write_text("# stubs\nmymod\nase\n")
    fake = str(install("mymod", "ase"))
    assert run("--install", fake, "mymod") == 0  # one at a time
    assert generator.stub_modules() == {"ase"}
    assert run("--install", fake, "ase") == 0
    assert not marker.exists()


def test_the_stub_tool_leaves_real_bindings_alone(install, out_dir, monkeypatch):
    tool = load_tool()
    monkeypatch.setattr(tool, "OUT_DIR", out_dir)
    monkeypatch.setattr(tool, "MARKER", out_dir / generator.STUB_MARKER)
    assert tool.install(force=False) == 0
    assert generator.stub_modules() == set(tool.COMMANDS)
    assert tool.install(force=False) == 0  # stubs may replace stubs
    assert run("--install", str(install("ase")), "ase") == 0
    assert tool.install(force=False) == 1  # and not a real module
    assert tool.remove() == 0
    assert {path.name for path in out_dir.iterdir()} == {"ase.py", "ase.pyi"}


def test_a_named_module_that_is_absent_is_an_error(install, out_dir):
    """Asked for by name, so not finding it is the user's mistake."""
    with pytest.raises(SystemExit):
        run("--install", str(install("mymod")), "nosuch")
    assert not out_dir.exists()


def test_absent_default_modules_are_skipped(install, out_dir, capsys, monkeypatch):
    """The default list is this project's suggestion, not the user's request.

    An installation missing one of them should still get the others, rather
    than no layer 2 at all.
    """
    monkeypatch.setattr(generator, "DEFAULT_MODULES", ["mymod", "nosuch"])
    assert run("--install", str(install("mymod"))) == 0
    assert (out_dir / "mymod.py").is_file()
    assert "skipped" in capsys.readouterr().out


def test_an_installation_with_none_of_them_is_an_error(install, out_dir, monkeypatch):
    monkeypatch.setattr(generator, "DEFAULT_MODULES", ["nosuch"])
    with pytest.raises(SystemExit):
        run("--install", str(install("mymod")))


def test_a_directory_with_no_err_files_at_all_is_an_error(tmp_path, out_dir):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit):
        run("--install", str(empty))


def test_the_default_list_has_no_duplicates():
    assert len(generator.DEFAULT_MODULES) == len(set(generator.DEFAULT_MODULES))
    assert all(m == m.lower() for m in generator.DEFAULT_MODULES)


# -- the stub bindings dev tool -------------------------------------------


def load_tool():
    """`tools/` is not a package; load the script by path."""
    import importlib.util

    path = ROOT / "tools" / "stub_bindings.py"
    spec = importlib.util.spec_from_file_location("stub_bindings", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_stub_err_files_declare_no_parameters(tmp_path):
    """Alias-only registration is what makes everything pass through."""
    from bearskin.errfile import parse

    tool = load_tool()
    tool.write_err_files(tmp_path)
    assert parse(tmp_path / "csm.err")["CS"].params == []


def test_the_stub_covers_every_command_layer_3_emits():
    """A record layer 3 builds that the stub does not know raises
    AttributeError, which reads as a bug in layer 3 and is not one.

    Per module, not pooled: BEAM has a DSLN of its own and so does DECREATOR,
    and MAXIMA has an ACT as well as SOFILOAD. A flattened set calls both of
    those covered when only one of them is.

    The examples count too: running the whole suite against the stubs is the
    point, and they are most of it.
    """
    import re

    tool = load_tool()
    # The lookbehind keeps `model.aqua.report(...)` out of it: that is the
    # settings facade hanging off Model, not the generated aqua module.
    pattern = re.compile(r"(?<![.\w])(" + "|".join(tool.COMMANDS) + r")\.(\w+)\(")
    # rglob, because an example may be a package: see examples/quad_bridge/.
    sources = [*(ROOT / "src" / "bearskin" / "model").glob("*.py"),
               *(ROOT / "examples").rglob("*.py")]
    missing = {
        (module, command.upper())
        for path in sources
        for module, command in pattern.findall(path.read_text())
        if command.upper() not in tool.COMMANDS[module].split()
    }
    assert not missing, f"add to tools/stub_bindings.py COMMANDS: {sorted(missing)}"


def test_every_test_that_needs_real_bindings_exists():
    """A renamed test would leave its line behind, and fail in CI alone."""
    import re

    listed = (ROOT / "tests" / "real_bindings.txt").read_text(encoding="utf-8")
    gone = []
    for line in listed.splitlines():
        if not line or line.startswith("#"):
            continue
        path, name = line.split("::")
        source = (ROOT / path).read_text(encoding="utf-8")
        if not re.search(rf"^def {name.split('[')[0]}\(", source, re.MULTILINE):
            gone.append(line)
    assert not gone
