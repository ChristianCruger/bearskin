"""Run a bearskin deck and its reference deck, and compare what SOFiSTiK printed.

Every results test does the same four things: write our deck, run it, run the
original beside it, then compare the printed design rows. Only the deck, the
report heading and the row count differ. They live here so a new results test
is a call rather than a copy.

The comparison is deliberately loose. Two decks that describe the same
structure need not produce identical characters, and SOFiSTiK prints to a fixed
number of digits, so agreement to one unit of the last printed digit is the
honest test. See ``docs/devlog.md``, "The second reference model".

The helpers this builds on -- :func:`conftest.design_rows` and
:func:`conftest.within_one_printed_digit` -- are in ``conftest.py``, because a
test that reads a report without running anything still needs them.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from bearskin.printout import by_position, node_table  # noqa: F401
from conftest import design_rows, within_one_printed_digit

#: Seconds to allow one SOFiSTiK run. The reference decks are small; a deck
#: that needs longer than this has stopped being a unit test.
TIMEOUT = 900


def build_and_run(deck, dat: Path, *, timeout: float = TIMEOUT) -> Path:
    """Write one deck, run it, and return the path of its listing.

    Raises AssertionError when SOFiSTiK reports an error, naming the problems
    it reported, because a failed run makes every later comparison meaningless.
    """
    from bearskin.run import run

    dat.parent.mkdir(parents=True, exist_ok=True)
    deck.write(dat)
    result = run(dat, echo=False, timeout=timeout)
    assert result.ok, f"{dat.name} did not run clean:\n{result.summary()}"
    return result.listing or dat.with_suffix(".lst")


def compare_designs(
    original: Path,
    generated,
    tmp_path: Path,
    *,
    heading: str = "DESIGN OF BEAM",
    values: int = 4,
    stop: str | None = None,
    min_rows: int = 1,
    suffix: str = ".lst",
    columns: slice = slice(None),
    timeout: float = TIMEOUT,
) -> None:
    """Run a bearskin deck and its reference, and compare their design rows.

    original
        The reference deck, from the SOFiSTiK installation. It is copied into
        tmp_path first, because SOFiSTiK writes its output beside its input and
        the installation must stay untouched.
    generated
        The :class:`~bearskin.emit.Deck` bearskin built.
    tmp_path
        pytest's temporary directory. The two runs go in separate
        sub-directories, so neither can read the other's database.
    heading
        The printed report to compare. Pass a different one for a module other
        than BEAM. See :func:`conftest.design_rows`.
    values
        How many numbers a line must hold to count as a row of that report.
        See :func:`conftest.design_rows`.
    stop
        Ends the region at its first occurrence after heading, for a reference
        deck that prints something afterwards the rebuild does not. See
        :func:`conftest.design_rows`.
    suffix
        Which output file to read. SOFiSTiK writes the last block's printout
        to ``.lst`` and the whole run's to ``.erg``, so a table printed by an
        earlier block needs ``".erg"``.
    columns
        Which of each row's numbers to compare, for a report that prints a
        number which is not a result: the eigenvalue table prints the
        solver's relative error, round-off near 1E-20, beside each factor.
    min_rows
        The least number of rows the report must hold. Guards against a
        comparison that passes because both reports are empty, which is the one
        way this test can lie.

    Raises AssertionError naming every value that differs by more than one unit
    of the last printed digit.
    """
    ours = build_and_run(generated, tmp_path / "ours" / "bearskin.dat", timeout=timeout)

    theirs_dat = tmp_path / "theirs" / original.name
    theirs_dat.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(original, theirs_dat)

    from bearskin.run import run

    result = run(theirs_dat, echo=False, timeout=timeout)
    assert result.ok, f"the reference deck did not run clean:\n{result.summary()}"
    theirs = result.listing or theirs_dat.with_suffix(".lst")

    compare_rows(
        [row[columns] for row in design_rows(ours.with_suffix(suffix), heading, values, stop)],
        [row[columns] for row in design_rows(theirs.with_suffix(suffix), heading, values, stop)],
        heading=heading,
        min_rows=min_rows,
    )


def compare_rows(
    mine: list[tuple[str, ...]],
    reference: list[tuple[str, ...]],
    *,
    heading: str = "DESIGN OF BEAM",
    min_rows: int = 1,
) -> None:
    """Compare two sets of printed rows. The half of the comparison that is pure.

    Separated from :func:`compare_designs` so the comparison itself can be
    tested without a SOFiSTiK installation. See ``tests/test_reference_run.py``.
    """
    assert len(reference) >= min_rows, (
        f"the reference report {heading!r} holds {len(reference)} rows, "
        f"fewer than the {min_rows} expected; the comparison would prove nothing"
    )
    assert len(mine) == len(reference), (
        f"{heading!r}: our deck printed {len(mine)} rows, "
        f"the reference printed {len(reference)}"
    )

    mismatches = [
        (row, a, b)
        for row, (row_a, row_b) in enumerate(zip(reference, mine))
        for a, b in zip(row_a, row_b)
        if not within_one_printed_digit(a, b)
    ]
    assert not mismatches, (
        f"{len(mismatches)} values differ by more than one printed digit; "
        f"first five: {mismatches[:5]}"
    )


# --------------------------------------------------------------------------
# Tables printed per node, compared by position
# --------------------------------------------------------------------------

#: The readers are public now; the old names stay for the tests.
node_rows = node_table


def compare_by_position(
    mine: dict[tuple[str, ...], tuple[str, ...]],
    reference: dict[tuple[str, ...], tuple[str, ...]],
    *,
    heading: str,
    min_rows: int = 1,
) -> None:
    """Compare two per-node tables node by node, to one printed digit."""
    assert len(reference) >= min_rows, (
        f"the reference table {heading!r} holds {len(reference)} nodes, "
        f"fewer than the {min_rows} expected; the comparison would prove nothing"
    )
    assert mine.keys() == reference.keys(), (
        f"{heading!r}: the two runs print different nodes; only ours: "
        f"{sorted(mine.keys() - reference.keys())[:5]}, only the reference: "
        f"{sorted(reference.keys() - mine.keys())[:5]}"
    )
    mismatches = [
        (where, a, b)
        for where, row in reference.items()
        for a, b in zip(row, mine[where])
        if not within_one_printed_digit(a, b)
    ]
    assert not mismatches, (
        f"{len(mismatches)} values differ by more than one printed digit; "
        f"first five: {mismatches[:5]}"
    )
