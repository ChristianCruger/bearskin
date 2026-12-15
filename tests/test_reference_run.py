"""The results-comparison harness, tested without SOFiSTiK.

``reference_run.compare_designs`` runs two decks and compares what they
printed. The running half needs an installation; the comparing half does not,
and it is the half that can be wrong in a way nothing else would catch. A
comparison that never fails is worse than no comparison, so each way it must
fail has a test here.
"""

from __future__ import annotations

import pytest

from conftest import design_rows, within_one_printed_digit
from reference_run import compare_rows

# -- reading a report ------------------------------------------------------

LISTING = """\
      some header text
      DESIGN OF BEAM ELEMENTS
      BEAM     X       AS-TOP    AS-BOT     VZ
         1  0.000       4.520     0.000  -120.30
         1  2.500       0.000     6.180    12.40
      words only, no numbers
      1  two  values
"""


def test_only_decimal_numbers_are_read(tmp_path):
    # The pattern needs a decimal point, so the leading integer element number
    # is not a value. Four decimals on a line make it a row.
    listing = tmp_path / "run.lst"
    listing.write_text(LISTING, encoding="cp1252")
    assert design_rows(listing) == [
        ("0.000", "4.520", "0.000", "-120.30"),
        ("2.500", "0.000", "6.180", "12.40"),
    ]


def test_text_before_the_heading_is_dropped(tmp_path):
    listing = tmp_path / "run.lst"
    listing.write_text(
        "  9.99  9.99  9.99  9.99  9.99\n" + LISTING, encoding="cp1252"
    )
    assert len(design_rows(listing)) == 2


def test_another_report_can_be_read_by_its_heading(tmp_path):
    listing = tmp_path / "run.lst"
    listing.write_text(
        LISTING + "  PUNCHING SHEAR\n  1.00  2.00  3.00  4.00\n", encoding="cp1252"
    )
    assert design_rows(listing, "PUNCHING SHEAR") == [("1.00", "2.00", "3.00", "4.00")]


def test_a_missing_heading_reads_the_whole_listing(tmp_path):
    # rfind returns -1, and max() clamps it to 0. Nothing is dropped, so a
    # heading typo cannot silently produce an empty report.
    listing = tmp_path / "run.lst"
    listing.write_text(LISTING, encoding="cp1252")
    assert design_rows(listing, "NO SUCH REPORT") == design_rows(listing)


# -- comparing two numbers -------------------------------------------------


@pytest.mark.parametrize(
    "a, b",
    [
        ("4.520", "4.520"),
        ("4.520", "4.521"),
        ("4.521", "4.520"),
        ("-120.30", "-120.31"),
        ("4.5", "4.6"),
    ],
)
def test_one_unit_of_the_last_digit_is_agreement(a, b):
    assert within_one_printed_digit(a, b)


@pytest.mark.parametrize(
    "a, b",
    [
        ("4.520", "4.522"),
        ("4.5", "4.7"),
        ("-120.30", "120.30"),
        ("0.000", "0.002"),
    ],
)
def test_more_than_one_unit_is_a_mismatch(a, b):
    assert not within_one_printed_digit(a, b)


def test_a_shorter_printed_number_is_compared_at_the_finer_precision():
    # The tolerance follows the more precise of the two, so a value printed to
    # fewer digits does not widen the comparison.
    assert within_one_printed_digit("4.5", "4.50")
    assert not within_one_printed_digit("4.5", "4.52")


# -- comparing two reports -------------------------------------------------

ROWS = [("0.000", "4.520", "1.10", "2.20"), ("2.500", "6.180", "3.30", "4.40")]


def test_equal_reports_pass():
    compare_rows(ROWS, ROWS, min_rows=2)


def test_a_value_that_differs_too_much_fails():
    theirs = [("0.000", "4.520", "1.10", "2.20"), ("2.500", "9.999", "3.30", "4.40")]
    with pytest.raises(AssertionError, match="differ by more than one printed digit"):
        compare_rows(ROWS, theirs)


def test_the_message_names_the_row_and_both_values():
    theirs = [("0.000", "4.520", "1.10", "2.20"), ("2.500", "9.999", "3.30", "4.40")]
    with pytest.raises(AssertionError) as caught:
        compare_rows(ROWS, theirs)
    assert "(1, '9.999', '6.180')" in str(caught.value)


def test_a_different_row_count_fails():
    with pytest.raises(AssertionError, match="printed 1 rows"):
        compare_rows(ROWS[:1], ROWS)


def test_an_empty_report_fails_even_when_both_are_empty():
    # Without min_rows this is the way the comparison lies: two runs that
    # printed nothing agree perfectly.
    with pytest.raises(AssertionError, match="would prove nothing"):
        compare_rows([], [], min_rows=1)


def test_min_rows_guards_against_a_truncated_report():
    with pytest.raises(AssertionError, match="fewer than the 100 expected"):
        compare_rows(ROWS, ROWS, min_rows=100)
