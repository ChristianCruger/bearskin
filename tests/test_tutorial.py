"""docs/tutorial.md and examples/tutorial.py must not drift apart.

The page builds the example step by step and prints what it reports. These
tests check that every code block on the page is in the example, that the
example's deck checks clean, and -- with SOFiSTiK -- that a run reports
exactly the numbers the page shows. The page's hand calculation is the
textbook case that tests/test_cdb.py already checks for beam_results.py.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bearskin.run import SofistikNotFound, find_sofistik, run

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "tutorial.md"
EXAMPLE = ROOT / "examples" / "tutorial.py"

try:
    find_sofistik()
    HAS_SOFISTIK = True
except SofistikNotFound:
    HAS_SOFISTIK = False

needs_sofistik = pytest.mark.skipif(not HAS_SOFISTIK, reason="no local SOFiSTiK installation")


def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def test_every_code_block_on_the_page_is_in_the_example() -> None:
    example = EXAMPLE.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", _page(), re.DOTALL)
    assert len(blocks) == 5
    for block in blocks:
        # Step 4 ends the script with main(model); step 8 replaces that
        # ending with main(model, after=report), which is what the file has.
        # Step 8 also puts report() between build() and the ending.
        block = block.replace("main(model))", "main(model, after=report))")
        for part in re.split(r"\n+(?=if __name__)", block):
            assert part.strip() in example, part


def test_the_example_checks_clean() -> None:
    import tutorial
    from bearskin.check import check

    assert check(tutorial.model.deck()) == []


@needs_sofistik
def test_a_run_reports_what_the_page_shows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import tutorial

    shown = re.search(r"<!-- output: report -->\n```text\n(.*?)```", _page(), re.DOTALL)
    assert shown is not None
    dat = tmp_path / "out.dat"
    tutorial.model.deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok and not result.warnings, result.summary()
    capsys.readouterr()
    tutorial.report(result)
    assert capsys.readouterr().out == shown.group(1)
