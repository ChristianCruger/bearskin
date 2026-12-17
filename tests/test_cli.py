"""The shared model-script command line."""

from __future__ import annotations

import pytest

from bearskin.cli import main, resolve
from bearskin.emit import Block, Deck
from bearskin.model import Model
from bearskin.modules import aqua


def sample() -> Deck:
    deck = Deck(trace=False)
    block = Block("AQUA")
    block.raw("NORM DIN EN1992-2004")
    deck.add(block)
    return deck


def test_resolve_accepts_a_deck() -> None:
    deck = sample()
    assert resolve(deck) is deck


def test_resolve_calls_a_builder() -> None:
    assert resolve(sample).lines() == sample().lines()


def test_resolve_takes_the_deck_of_a_model() -> None:
    model = Model(trace=False)
    model.code("EN 1992-2004")
    assert "+PROG AQUA" in "\n".join(resolve(model).lines())


def test_resolve_refuses_anything_else() -> None:
    with pytest.raises(TypeError):
        resolve(object())


def test_no_file_prints_the_deck(capsys) -> None:
    assert main(sample, []) == 0
    assert "NORM DIN EN1992-2004" in capsys.readouterr().out


def test_printed_deck_uses_lf(capsys) -> None:
    main(sample, [])
    assert "\r" not in capsys.readouterr().out


def test_a_file_is_written_and_not_run(tmp_path, capsys) -> None:
    target = tmp_path / "out.dat"
    assert main(sample, [str(target), "--no-run"]) == 0
    assert "NORM" in target.read_text(encoding="ascii")
    assert f"wrote {target}" in capsys.readouterr().out


def test_written_file_keeps_crlf(tmp_path) -> None:
    target = tmp_path / "out.dat"
    main(sample, [str(target), "--no-run"])
    assert b"\r\n" in target.read_bytes()


def test_help_prints_usage(capsys) -> None:
    assert main(sample, ["--help"], name="model.py") == 0
    assert "usage: model.py" in capsys.readouterr().out


def test_problems_go_to_stderr(capsys) -> None:
    def broken() -> Deck:
        model = Model(trace=False)
        # A section naming a material nothing declares.
        model.add("AQUA", aqua.srec(no=9, h=0.5, b=0.3, mno=7))
        return model.deck()

    assert main(broken, []) == 0
    captured = capsys.readouterr()
    assert "undefined" in captured.err or "7" in captured.err
    assert "SREC" in captured.out


def test_after_callback_runs_only_on_successful_sofistik_run(
    tmp_path, monkeypatch
) -> None:
    from bearskin import cli
    from bearskin.run import Result, SofistikNotFound

    target = tmp_path / "out.dat"
    seen: list[Result] = []

    seen_sources: list[object] = []

    def ok_run(path, *, echo=False, sources=None, script=None):
        seen_sources.append(sources)
        return Result(
            dat=path,
            returncode=0,
            stdout="",
            artifacts={"cdb": path.with_suffix(".cdb")},
        )

    monkeypatch.setattr(cli, "run", ok_run)
    assert main(sample, [str(target)], after=seen.append) == 0
    assert len(seen) == 1
    assert seen[0].dat == target
    assert isinstance(seen_sources[0], dict)

    # --no-run skips the callback.
    seen.clear()
    assert main(sample, [str(target), "--no-run"], after=seen.append) == 0
    assert seen == []

    # stdout mode skips the callback.
    assert main(sample, [], after=seen.append) == 0
    assert seen == []

    # Failed SOFiSTiK run skips the callback and returns 1.
    def failing_run(path, *, echo=False, sources=None, script=None):
        return Result(dat=path, returncode=1, stdout="")

    monkeypatch.setattr(cli, "run", failing_run)
    assert main(sample, [str(target)], after=seen.append) == 1
    assert seen == []

    # Missing SOFiSTiK installation skips the callback and returns 1.
    def missing_run(path, *, echo=False, sources=None, script=None):
        raise SofistikNotFound("not installed")

    monkeypatch.setattr(cli, "run", missing_run)
    assert main(sample, [str(target)], after=seen.append) == 1
    assert seen == []

