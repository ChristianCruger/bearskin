"""bearskin.printout, on printouts written here.

The readers are also exercised against real SOFiSTiK printouts by every
results test; these cases pin the shapes that matter without an installation.
``tests/test_reference_run.py`` covers ``rows`` and the plain-decimal half of
``within_one_printed_digit`` through the names the harness keeps.
"""

from __future__ import annotations

import pytest

from bearskin import printout
from bearskin.printout import (
    by_position,
    load_sums,
    node_table,
    number,
    within_one_printed_digit,
)

# -- numbers ----------------------------------------------------------------


def test_a_fortran_exponent_is_read():
    assert number("1.5D-03") == pytest.approx(1.5e-3)
    assert printout.NUMBER.fullmatch("1.5D-03")


@pytest.mark.parametrize(
    "a, b",
    [
        ("1.180E-02", "1.181E-02"),
        ("1.180E-02", "1.179E-02"),
        ("2.5E+03", "2.6E+03"),
    ],
)
def test_an_exponent_moves_the_last_place(a, b):
    assert within_one_printed_digit(a, b)


def test_an_exponent_does_not_widen_the_comparison_past_one_unit():
    assert not within_one_printed_digit("1.180E-02", "1.182E-02")
    # The exponent counts: 1.180E-02 and 1.180E-05 are not one number.
    assert not within_one_printed_digit("1.180E-02", "1.180E-05")


def test_a_blank_zero_is_compared_at_the_place_of_the_other_number():
    # node_table returns a blank column as "0".
    assert within_one_printed_digit("0", "0.001")
    assert not within_one_printed_digit("0", "0.002")


def test_text_that_is_not_a_number_raises():
    with pytest.raises(ValueError, match="not a printed number"):
        within_one_printed_digit("1.0", "n/a")


# -- load sums --------------------------------------------------------------

SUMS = """\
 Sum of Loadings                         Loadcase     1
   LC        PX[kN]      PY[kN]      PZ[kN]
 ----------------------------------------------
     1          0.0         0.0      -120.5
     2         10.0        -2.5       -40.0

      next title
 Sum of Loadings                         Loadcase  1001
   LC        PX[kN]      PY[kN]      PZ[kN]
 ----------------------------------------------
  1001          0.0         0.0      -310.7
"""


def test_load_sums_are_read_from_every_table(tmp_path):
    erg = tmp_path / "run.erg"
    erg.write_text(SUMS, encoding="cp1252")
    assert load_sums(erg) == {
        1: (0.0, 0.0, -120.5),
        2: (10.0, -2.5, -40.0),
        1001: (0.0, 0.0, -310.7),
    }


def test_a_printout_with_no_sums_reads_none(tmp_path):
    erg = tmp_path / "run.erg"
    erg.write_text("      no ASE here\n", encoding="cp1252")
    assert load_sums(erg) == {}


# -- per-node tables --------------------------------------------------------


def _row(node: int, *values: str) -> str:
    return f"{node:>13}" + "".join(f"{v:>10}" for v in values)


NODES = "\n".join([
    "      Nodes",
    "       Number      X[m]      Y[m]      Z[m]",
    _row(1, "0.000", "0.000", "0.000"),
    _row(2, "1.000", "0.000", "0.000"),
    "      Nodal Displacements  Loadcase    101",
    _row(1, "0.000", "", "-1.25"),
    _row(2, "0.001", "", "-2.50"),
    "      Page 2 header",
    "             not a node row",
    "",
])


def test_a_blank_column_is_read_as_zero(tmp_path):
    lst = tmp_path / "run.lst"
    lst.write_text(NODES, encoding="cp1252")
    assert node_table(lst, "Nodal Displacements", 3) == {
        1: ("0.000", "0", "-1.25"),
        2: ("0.001", "0", "-2.50"),
    }


def test_a_title_line_closes_the_table(tmp_path):
    lst = tmp_path / "run.lst"
    lst.write_text(NODES + _row(3, "9.0", "9.0", "9.0") + "\n", encoding="cp1252")
    assert 3 not in node_table(lst, "Nodal Displacements", 3)


def test_a_node_is_keyed_by_where_it_is(tmp_path):
    lst = tmp_path / "run.lst"
    lst.write_text(NODES, encoding="cp1252")
    table = by_position(lst, "Nodal Displacements", 3)
    assert table[("1.000", "0.000", "0.000")] == ("0.001", "0", "-2.50")


@pytest.mark.parametrize("text", ["", "-", ".", "E5", "n/a"])
def test_a_text_with_no_digit_is_not_a_printed_number(text):
    with pytest.raises(ValueError, match="not a printed number"):
        within_one_printed_digit(text, "1.0")


def test_two_equal_texts_must_still_be_numbers():
    with pytest.raises(ValueError, match="not a printed number"):
        within_one_printed_digit("n/a", "n/a")


def test_a_run_that_wrote_no_printout_says_so():
    from bearskin.printout import read

    with pytest.raises(FileNotFoundError, match="no such printout"):
        read(None)
