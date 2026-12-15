"""Model script safeguards that also run without generated bindings."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from bearskin import cli
from bearskin.check import Problem
from bearskin.emit import Deck
from bearskin.run import Result, SofistikNotFound


@pytest.mark.parametrize("args", [
    ["out.dat", "--no-ruN"], ["out.dat", "--no"], ["out.dat", "--fo"],
    ["out.dat", "extra.dat"], ["out.dat", "--no-run", "--force"],
    ["--force"], ["--no-run"],
])
def test_invalid_arguments_never_build(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    build = Mock()
    assert cli.main(build, args) == 2
    build.assert_not_called()
    assert "error" in capsys.readouterr().err


def test_preflight_guards_run_and_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "out.dat"
    target.write_text("original")
    problem = Problem("gravity", "SOFILOAD", "POIN", "missing gravity")
    monkeypatch.setattr(cli, "check", Mock(return_value=[problem]))
    run = Mock(return_value=Result(dat=target, returncode=0, stdout=""))
    monkeypatch.setattr(cli, "run", run)
    assert cli.main(Deck(), [str(target)]) == 1
    assert target.read_text() == "original"
    assert "--force" in capsys.readouterr().err
    assert cli.main(Deck(), [str(target), "--no-run"]) == 0
    assert target.read_text() != "original"
    run.assert_not_called()
    assert cli.main(Deck(), ["--force", str(target)]) == 0
    run.assert_called_once()
    assert "missing gravity" in capsys.readouterr().err


def test_missing_solver_fails_requested_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "run", Mock(side_effect=SofistikNotFound("not installed")))
    assert cli.main(Deck(), [str(tmp_path / "out.dat")]) == 1
    assert "not installed" in capsys.readouterr().err
