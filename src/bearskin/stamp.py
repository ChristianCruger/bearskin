"""Whether a results database still belongs to the model as it is now.

Python is the source of truth and the database is output, so the two drift
apart whenever a script is edited and not run again. Nothing in the database
says which deck made it, so :mod:`bearskin.run` leaves a stamp beside it after
each complete, successful run: a digest of the deck, and the size and time of
the database that run left behind. It also names the script, so that the
viewer can :func:`find` the results of a script whatever their file is called.
:func:`compare` reads the stamp back::

    compare(digest(model.deck().render()), "out.cdb").state  # "stale"

The answer is ``"unknown"`` rather than a guess when there is no stamp, or
when something other than bearskin wrote the database since. What the digest
does not see is a file the deck reads itself, through ``+APPLY`` or an import.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Literal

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


def running_script() -> Path | None:
    """The script Python was started with, unless that is bearskin itself."""
    file = getattr(sys.modules.get("__main__"), "__file__", None)
    if file is None:
        return None
    path = Path(file).resolve()
    return None if path.parent == Path(__file__).resolve().parent else path


def write(deck: str | None, cdb: Path, script: Path | None = None) -> None:
    """Record that the deck with this digest made ``cdb`` as it is now.

    ``deck=None`` records that nothing vouches for the database, which is how
    a run that has started, failed or was partial leaves it.
    """
    size, mtime = (identity(cdb) if deck is not None else None) or (0, 0)
    stamp_path(cdb).write_text(
        json.dumps({
            "deck": deck, "size": size, "mtime_ns": mtime,
            "script": None if script is None else str(script.resolve()),
        }) + "\n",
        encoding="utf-8",
    )


def find(script: Path, name: str, folders: Iterable[Path]) -> list[Path]:
    """The databases in ``folders`` that ``script`` made, newest first.

    Those are the ones whose stamp names the script, and ``<name>.cdb``, the
    default of ``bearskin run``, unless its stamp names another script.
    """
    script = script.resolve()
    found: set[Path] = set()
    for folder in {folder.resolve() for folder in folders}:
        for path in folder.glob(f"*{SUFFIX}"):
            if _script(path) == script:
                found.add(path.with_suffix(".cdb"))
        usual = folder / f"{name}.cdb"
        if usual.is_file() and _script(stamp_path(usual)) in (None, script):
            found.add(usual)
    return sorted(found, key=_time, reverse=True)


def _script(path: Path) -> Path | None:
    try:
        return Path(_read(path)["script"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _read(path: Path) -> Any:
    """The stamp, read again if it was caught half written."""
    for pause in (0.01, 0.02):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise
        except (OSError, ValueError):
            time.sleep(pause)
    return json.loads(path.read_text(encoding="utf-8"))


def _time(cdb: Path) -> int:
    return (identity(cdb) or (0, 0))[1]


def compare(deck: str, cdb: str | Path) -> Freshness:
    """Whether ``cdb`` holds the results of the deck with this digest."""
    cdb = database_path(cdb)
    now = identity(cdb)
    if now is None:
        return Freshness("unknown", f"There is no {cdb.name}. Run the model.")
    try:
        stamp = _read(stamp_path(cdb))
        made_by, stamped = stamp["deck"], (stamp["size"], stamp["mtime_ns"])
    except FileNotFoundError:
        made_by, stamped = None, (0, 0)
    except (OSError, ValueError, KeyError, TypeError):
        return Freshness("unknown", f"{stamp_path(cdb).name} cannot be read.")
    if made_by is None:
        return Freshness(
            "unknown", f"No complete bearskin run is on record for {cdb.name}."
        )
    if stamped != now:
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


def identity(cdb: Path) -> tuple[int, int] | None:
    """The size and time of a database, or ``None`` if there is none."""
    try:
        if not cdb.is_file():
            return None
        stat = cdb.stat()
    except OSError:
        return None
    return stat.st_size, stat.st_mtime_ns
