"""Whether a results database still belongs to the model as it is now.

Python is the source of truth and the database is output, so the two drift
apart whenever a script is edited and not run again. Nothing in the database
says which deck made it, so :mod:`bearskin.run` leaves a stamp beside it after
each complete, successful run: a digest of the deck, and the size and time of
the database that run left behind. :func:`compare` reads it back::

    compare(digest(model.deck().render()), "out.cdb").state  # "stale"

The answer is ``"unknown"`` rather than a guess when there is no stamp, or
when something other than bearskin wrote the database since. What the digest
does not see is a file the deck reads itself, through ``+APPLY`` or an import.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

#: Written beside the database, in place of its ``.cdb``.
SUFFIX = ".cdb_stamp"


class StaleResults(UserWarning):
    """The results opened are not known to be those of the model as it is."""


@dataclass(frozen=True)
class Freshness:
    """What :func:`compare` found, and one sentence that says why."""

    state: Literal["current", "stale", "unknown"]
    note: str


def digest(text: str) -> str:
    """A digest of a deck that comments and blank lines do not change.

    The trace comments hold Python line numbers, which move when the model
    does not. Only whole comment lines are left out: finding a comment after
    a record would mean parsing CADINP, and to miss one only asks for a run
    that was not needed.
    """
    lines = (line.strip() for line in text.splitlines())
    kept = (
        line for line in lines
        if line and line != "$" and not line.startswith(("$ ", "!"))
    )
    return hashlib.sha256("\n".join(kept).encode("utf-8")).hexdigest()


def database_path(path: str | Path) -> Path:
    """The ``.cdb`` a path means, which may name the ``.dat`` instead."""
    path = Path(path)
    return path.with_suffix(".cdb") if path.suffix.lower() == ".dat" else path


def stamp_path(cdb: str | Path) -> Path:
    return Path(cdb).with_suffix(SUFFIX)


def write(deck: str, cdb: Path) -> None:
    """Record that the deck with this digest made ``cdb`` as it is now."""
    size, time = _identity(cdb)
    stamp_path(cdb).write_text(
        json.dumps({"deck": deck, "size": size, "mtime_ns": time}) + "\n",
        encoding="utf-8",
    )


def compare(deck: str, cdb: str | Path) -> Freshness:
    """Whether ``cdb`` holds the results of the deck with this digest."""
    cdb = database_path(cdb)
    try:
        identity = _identity(cdb)
    except OSError:
        return Freshness("unknown", f"There is no {cdb.name}. Run the model.")
    try:
        stamp = json.loads(stamp_path(cdb).read_text(encoding="utf-8"))
        made_by, stamped = stamp["deck"], (stamp["size"], stamp["mtime_ns"])
    except FileNotFoundError:
        return Freshness(
            "unknown", f"No complete bearskin run is on record for {cdb.name}."
        )
    except (OSError, ValueError, KeyError, TypeError):
        return Freshness("unknown", f"{stamp_path(cdb).name} cannot be read.")
    if stamped != identity:
        return Freshness(
            "unknown", f"{cdb.name} has changed since bearskin last ran it."
        )
    if made_by != deck:
        return Freshness(
            "stale",
            f"The model has changed since the run that made {cdb.name}. "
            f"Run it again.",
        )
    return Freshness("current", f"{cdb.name} holds the results of this model.")


def _identity(cdb: Path) -> tuple[int, int]:
    stat = cdb.stat()
    return stat.st_size, stat.st_mtime_ns
