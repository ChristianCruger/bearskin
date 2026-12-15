"""Read the tables SOFiSTiK prints, after a run.

bearskin writes the deck and runs it; this module reads back what the run
printed. It reads the text files SOFiSTiK writes beside the deck -- ``.lst``,
the printout of the last program block, and ``.erg``, the printout of the whole
run -- and nothing else. :mod:`bearskin.cdb` reads the results database;
this needs no SOFiSTiK installation, only the text files a run left behind.

A printout is made for reading, not for parsing, so every reader here names
the table it reads by a line that opens it, and says what it does when that
line is printed more than once. Three things about the printout shape all of
them:

* **It is cp1252.** SOFiSTiK writes the degree sign and the umlauts of its
  German headings in that code page.
* **An exact zero may be blank.** A table printed in fixed columns leaves a
  zero out in one run and prints ``0.0`` in the next. :func:`node_table` reads
  by column for that reason, and returns a blank as ``"0"``.
* **A number is kept as it was printed.** The readers return the printed
  text, because the number of digits is part of what was printed: two runs
  agree when they agree to the last printed digit, which is what
  :func:`within_one_printed_digit` tests. :func:`number` turns one into a
  ``float``. :func:`load_sums` is the exception, because a load sum is only
  ever compared with a hand calculation.

The test suite uses these readers to compare a rebuilt deck with SOFiSTiK's
own, so every one of them is exercised against a real printout there.
"""

from __future__ import annotations

import re
from typing import Union
from pathlib import Path

__all__ = [
    "NUMBER",
    "by_position",
    "load_sums",
    "node_table",
    "number",
    "read",
    "rows",
    "within_one_printed_digit",
]

#: One printed number. The exponent matters: AQUA prints section properties as
#: 1.180E-02, and without it 1.180E-02 and 1.180E-05 would compare equal.
#: Fortran's ``D`` exponent is accepted too.
NUMBER = re.compile(r"-?\d+\.\d+(?:[EeDd][-+]?\d+)?")

#: A title line of a printed report: six spaces and a capital. It ends the
#: table above it, and the page header that interrupts a long table is one too.
_TITLE = re.compile(r"^ {6}[A-Z]")

#: The heading of the table of node coordinates SOFiMSHA prints.
NODE_COORDINATES = "Number      X[m]      Y[m]      Z[m]"


#: A printout to read: a path, or ``Result.echo`` / ``Result.listing`` as
#: they come, which are ``None`` for a run that wrote no such file.
Printout = Union[Path, str, None]


def read(printout: Printout) -> str:
    """The text of a printout, decoded as SOFiSTiK wrote it.

    ``None`` raises :class:`FileNotFoundError`, so ``read(result.echo)``
    says what is missing rather than failing on a ``None`` path.
    """
    if printout is None:
        raise FileNotFoundError("the run wrote no such printout")
    return Path(printout).read_text(encoding="cp1252", errors="replace")


def number(printed: str) -> float:
    """A printed number as a ``float``. Reads a Fortran ``D`` exponent too."""
    return float(printed.replace("D", "E").replace("d", "e"))


def rows(
    printout: Printout,
    heading: str,
    values: int = 4,
    stop: str | None = None,
) -> list[tuple[str, ...]]:
    """The numeric rows of a printed report, in the order printed.

    heading
        A line that opens the report, such as ``"DESIGN OF BEAM"``.
        Everything before its **last** occurrence is dropped, so an earlier
        echo of the same table is never read by mistake. A heading the
        printout does not hold drops nothing.
    values
        The least number of decimal numbers a line must hold to count as a
        row. Four suits the wide design tables and keeps headings and stray
        single numbers out; a narrower report needs a smaller number.
    stop
        Ends the region at its first occurrence after heading, for a report
        followed by something that is not part of it. A stop string the
        printout does not hold cuts nothing.

    A row is every decimal number on its line. An integer, such as a beam or
    load case number, is not one, and is not returned.
    """
    text = read(printout)
    text = text[max(text.rfind(heading), 0) :]
    if stop is not None and stop in text:
        text = text[: text.find(stop)]
    return [
        tuple(found)
        for line in text.splitlines()
        if len(found := NUMBER.findall(line)) >= values
    ]


def node_table(printout: Printout, heading: str, columns: int) -> dict[int, tuple[str, ...]]:
    """A table printed one node per line, by node number.

    heading is a line that opens the table, such as ``"Nodal Displacements"``.
    A long table runs over several pages and repeats it on each, and every
    occurrence opens the table again; a title line closes it. A node printed
    twice keeps its last row, so name a heading that only one table carries
    -- ASE prints ``"Nodal Displacements  Loadcase    101"`` -- when the
    printout holds the table of more than one load case.

    The columns are read by position, ten characters each after a thirteen
    character node number, not split on spaces, because SOFiSTiK leaves an
    exact zero blank. A blank column is returned as ``"0"``.
    """
    found: dict[int, tuple[str, ...]] = {}
    inside = False
    for line in read(printout).splitlines():
        if heading in line:
            inside = True
            continue
        if _TITLE.match(line):
            inside = False
            continue
        node = line[:13].strip()
        if not inside or not node.isdigit():
            continue
        fields = [line[13 + 10 * i : 23 + 10 * i].strip() for i in range(columns)]
        if all(NUMBER.fullmatch(f) or not f for f in fields) and any(fields):
            found[int(node)] = tuple(f or "0" for f in fields)
    return found


def by_position(
    printout: Printout, heading: str, columns: int
) -> dict[tuple[str, ...], tuple[str, ...]]:
    """A per-node table, keyed by where the node is rather than by its number.

    Two models of the same mesh need not number its nodes alike. The key is
    the node's coordinates as SOFiMSHA printed them, to three decimals, so the
    printout must hold the SOFiMSHA node table as well as the one asked for.
    A node the coordinate table does not hold raises ``KeyError``.
    """
    where = node_table(printout, NODE_COORDINATES, 3)
    return {where[n]: row for n, row in node_table(printout, heading, columns).items()}


def load_sums(printout: Printout) -> dict[int, tuple[float, float, float]]:
    """The sum of loads ASE prints for each load case, as ``(x, y, z)``.

    Read from every ``Sum of Loadings`` table in the printout, so use the
    ``.erg`` of a run with more than one ASE block. The sums are in kN, along
    the global axes, and ASE prints them to one decimal; a case printed twice
    keeps its last sum.

    This is the check of a model that has no reference deck to compare with:
    every load a model applies should come back here as the total a hand
    calculation gives.
    """
    sums: dict[int, tuple[float, float, float]] = {}
    for table in read(printout).split("Sum of Loadings")[1:]:
        for line in table.splitlines()[3:]:
            fields = line.split()
            if len(fields) < 4 or not fields[0].isdigit():
                break
            x, y, z = (number(v) for v in fields[1:4])
            sums[int(fields[0])] = (x, y, z)
    return sums


def within_one_printed_digit(a: str, b: str) -> bool:
    """True when two printed numbers differ by at most one unit in the last place.

    The comparison of two runs that describe the same structure: SOFiSTiK
    prints to a fixed number of digits, so the last one may round either way.
    The finer of the two numbers sets the place, and an exponent moves it:
    the last place of ``1.180E-02`` is 1E-05.
    """
    place = min(_last_place(a), _last_place(b))
    if a == b:
        return True
    return abs(number(a) - number(b)) <= place * 1.000001


_PARTS = re.compile(
    r"[-+]?(?=\.?\d)\d*(?:\.(?P<fraction>\d*))?(?:[EeDd](?P<exponent>[-+]?\d+))?"
)


def _last_place(printed: str) -> float:
    """The value of one unit in the last printed place of a number."""
    match = _PARTS.fullmatch(printed.strip())
    if match is None:
        raise ValueError(f"not a printed number: {printed!r}")
    return 10.0 ** (int(match["exponent"] or 0) - len(match["fraction"] or ""))
