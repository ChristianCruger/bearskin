"""Command discovery and preflight must also work in a clean checkout."""

from pathlib import Path

import pytest

from bearskin import SofistikNotFound, cdb, generate
from bearskin import __main__ as commands
from bearskin.catalogue import EXAMPLES

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = """from bearskin import Deck, Block

def build():
    deck = Deck(trace=False)
    block = Block("AQUA")
    block.raw("NORM DIN EN1992-2004")
    deck.add(block)
    return deck

if __name__ == "__main__":
    raise AssertionError("ran script entry point")
"""


def test_catalogue_covers_scripts_and_folders(capsys):
    examples = ROOT / "examples"
    names = {path.name for path in examples.glob("*.py")}
    names.update(path.parent.name for path in examples.glob("*/main.py"))
    assert set(EXAMPLES) == names
    page = (examples / "README.md").read_text(encoding="utf-8")
    for name, task in EXAMPLES.items():
        assert f"| {task} | [`{name}`]" in page
    assert commands.main(["examples", "PUNCHING"]) == 0
    assert "punching_check.py" in capsys.readouterr().out
    assert commands.main(["examples", "no-match"]) == 1


@pytest.mark.parametrize("command", ["generate", "view", "lookup", "check", "run"])
def test_help_uses_invoked_command(command, capsys):
    with pytest.raises(SystemExit) as exc:
        commands.main([command, "--help"])
    assert exc.value.code == 0
    assert f"usage: bearskin {command}" in capsys.readouterr().out


def test_directory_and_script(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "bridge"
    folder.mkdir()
    script = folder / "main.py"
    script.write_text(SCRIPT)
    assert commands.main(["check", str(script)]) == 0
    assert not list(tmp_path.glob("*.dat"))
    assert commands.main(["run", str(folder), "--no-run"]) == 0
    assert "NORM" in (tmp_path / "bridge.dat").read_text()
    for arg in ("--no-ruN", str(script)):
        with pytest.raises(SystemExit) as exc:
            commands.main(["run", str(script), arg])
        assert exc.value.code == 2
    assert script.read_text() == SCRIPT


def test_failed_check_blocks_run(tmp_path, monkeypatch):
    script = tmp_path / "beam.py"
    script.write_text(SCRIPT)
    target = tmp_path / "beam.dat"
    monkeypatch.setattr(commands, "check", lambda deck: ["bad deck"])
    monkeypatch.setattr(commands.cli, "check", commands.check)
    assert commands.main(["check", str(script)]) == 1
    assert commands.main(["run", str(script), str(target)]) == 1
    assert not target.exists()


def test_doctor_without_install(tmp_path, monkeypatch, capsys):
    def missing():
        raise SofistikNotFound("no SPS")

    monkeypatch.setattr(commands, "find_sofistik", missing)
    monkeypatch.setattr(generate, "OUT_DIR", tmp_path)
    assert commands.main(["doctor"]) == 1
    output = capsys.readouterr().out
    assert "no SPS" in output and "Missing bindings" in output


def test_doctor_reports_stale_stub_without_changing_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(generate, "DEFAULT_MODULES", ["mymod"])
    monkeypatch.setattr(generate, "OUT_DIR", tmp_path)
    monkeypatch.setattr(commands, "find_sofistik", lambda: tmp_path / "sps.exe")
    monkeypatch.setattr(cdb, "interface", lambda path: None)
    fixture = ROOT / "tests" / "reference" / "mymod.err"
    (tmp_path / fixture.name).write_bytes(fixture.read_bytes())
    assert commands.main(["generate", "--install", str(tmp_path)]) == 0
    assert commands.main(["doctor"]) == 0
    stub = tmp_path / "mymod.pyi"
    stub.write_text("stale")
    assert commands.main(["doctor"]) == 1
    assert "Out of date: mymod.pyi" in capsys.readouterr().out
    assert stub.read_text() == "stale"
