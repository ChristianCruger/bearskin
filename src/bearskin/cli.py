"""The command line every model script wants.

A model script is a ``build()`` that returns a deck, and then the same dozen
lines around it: check the deck, print it or write it, run SOFiSTiK, report.
:func:`main` is those lines, so a script ends with::

    if __name__ == "__main__":
        raise SystemExit(main(build))

``build`` may be the deck itself, a :class:`~bearskin.model.Model`, or any
callable returning either.

Usage of the resulting script::

    python model.py                 # print the deck to stdout
    python model.py out.dat         # write it, then run SOFiSTiK
    python model.py out.dat --no-run

Exit codes: 0 for success, 1 for a blocked, unavailable or failed run,
2 for invalid arguments. Printing and write-only mode still report check
problems so the deck can be inspected.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .check import check, report
from .emit import Deck
from .run import Result, SofistikNotFound, run

__all__ = ["main", "resolve"]

#: What :func:`main` accepts as its first argument.
Source = Deck | Any | Callable[[], Any]


def resolve(source: Source) -> Deck:
    """Turn a deck, a model, or a callable returning either into a deck."""
    if callable(source) and not isinstance(source, Deck):
        source = source()
    deck = getattr(source, "deck", None)
    if deck is not None and callable(deck):
        source = deck()
    if not isinstance(source, Deck):
        raise TypeError(f"expected a Deck or a Model, got {type(source).__name__}")
    return source


def main(
    source: Source,
    argv: list[str] | None = None,
    *,
    echo: bool = False,
    name: str | None = None,
    after: Callable[[Result], Any] | None = None,
) -> int:
    """Build, check, write and run one model. Return the process exit code.

    ``argv`` is the argument list **without** the program name; it defaults to
    ``sys.argv[1:]``. Set ``echo`` to let SOFiSTiK write to the console while
    it runs.

    ``after`` is an optional callback invoked with the :class:`Result` when
    SOFiSTiK ran and succeeded (``result.ok``), for post-processing such as
    reading the ``.cdb`` database via ``result.database()``. It is not called
    in stdout mode, with ``--no-run``, when SOFiSTiK is not installed, or when
    the run reports errors.
    """
    parser = argparse.ArgumentParser(
        prog=name or Path(sys.argv[0]).name, allow_abbrev=False,
        description="Print the deck to stdout, or write it and run SOFiSTiK.",
    )
    parser.add_argument("target", metavar="out.dat", type=Path, nargs="?",
                        help="write the deck to this file, then run SOFiSTiK")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--no-run", action="store_true", help="write the file only")
    mode.add_argument("--force", action="store_true", help="run despite preflight problems")
    try:
        args = parser.parse_args(argv)
        if args.target is None and (args.no_run or args.force):
            parser.error("--no-run and --force require an output file")
    except SystemExit as exc:
        # Model scripts own the process exit. Keep main() callable in Python.
        return int(exc.code or 0)

    return execute(source, args.target, no_run=args.no_run, force=args.force,
                   echo=echo, after=after)


def execute(
    source: Source,
    target: Path | None,
    *,
    no_run: bool,
    force: bool,
    echo: bool = False,
    after: Callable[[Result], Any] | None = None,
    script: Path | None = None,
) -> int:
    """Apply the same preflight and run policy to both command-line interfaces."""
    deck = resolve(source)

    problems = check(deck)
    if problems:
        print(report(problems), file=sys.stderr)
        if target is not None and not no_run and not force:
            print("Run blocked. Use --no-run to inspect the deck or --force to run anyway.",
                  file=sys.stderr)
            return 1

    if target is None:
        # stdout translates "\n" itself, so ask for LF and let it do that.
        sys.stdout.write(deck.render(newline="\n"))
        return 0

    deck.write(target)
    print(f"wrote {target}")
    if no_run:
        return 0

    try:
        result = run(target, echo=echo, sources=deck.source_map(), script=script)
    except SofistikNotFound as exc:
        print(f"not run: {exc}", file=sys.stderr)
        return 1

    print(result.summary())
    if result.cdb and result.ok:
        print(f"results: {result.cdb}")
    if result.ok and after is not None:
        after(result)
    return 0 if result.ok else 1
