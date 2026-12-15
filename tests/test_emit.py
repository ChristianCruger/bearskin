"""Layer 1 and layer 2 unit tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bearskin.emit import (  # noqa: E402
    Blank,
    Comment,
    Deck,
    Directive,
    Record,
    align_comments,
)
from bearskin.modules import aqua, beam, decreator, maxima, sofimshc  # noqa: E402
from bearskin.values import Expr, Kw, List, Q, Raw, Str, Var, render_value  # noqa: E402


# -- values ---------------------------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [
        (1, "1"),
        (-1000, "-1000"),
        (1.0, "1.0"),
        (0.25, "0.25"),
        (Q(9.43, "cm2"), "9.43[cm2]"),
        (Q(0, "m"), "0[m]"),
        (Kw("PPMX"), "PPMX"),
        ("C 30/37", '"C 30/37"'),
        (Str("EN"), '"EN"'),
        (Raw("(D)"), "(D)"),
    ],
)
def test_render_value(value, expected):
    assert render_value(value) == expected


def test_a_string_holding_a_double_quote_switches_quote_character():
    assert render_value('say "hi"') == "'say \"hi\"'"


def test_bool_is_rejected_because_cadinp_has_no_boolean():
    with pytest.raises(TypeError):
        render_value(True)


def test_none_is_rejected():
    with pytest.raises(TypeError):
        render_value(None)


# -- records --------------------------------------------------------------


def test_positional_arguments_omit_the_parameter_keyword():
    record = sofimshc.spt(1, x=0, y=0, z=0, fix="PPMX")
    assert record.render(None) == ["SPT 1 X 0 Y 0 Z 0 FIX PPMX"]


def test_keyword_arguments_keep_their_call_order():
    with_sno_first = sofimshc.sln(1, npa=1, npe=3, sno=1, grp=1).render(None)[0]
    with_grp_first = sofimshc.sln(1, npa=1, npe=3, grp=1, sno=1).render(None)[0]
    assert with_sno_first == "SLN 1 NPA 1 NPE 3 SNO 1 GRP 1"
    assert with_grp_first == "SLN 1 NPA 1 NPE 3 GRP 1 SNO 1"


def test_a_string_for_a_keyword_parameter_is_not_quoted():
    # DSLC REF and TYPM are declared as keyword parameters in decreator.err.
    record = decreator.dslc(ref="STRT", s=0, typm="SUPP")
    assert record.render(None) == ["DSLC REF STRT S 0 TYPM SUPP"]


def test_a_string_for_a_numeric_parameter_is_quoted():
    record = sofimshc.spt(1, bx="unset")
    assert record.render(None) == ['SPT 1 BX "unset"']


def test_a_list_for_a_keyword_parameter_is_bare_item_by_item():
    """A list is one CADINP value, so the declared type applies to each item."""
    record = maxima.supp(101, etyp="DSLN", type=["Vz", "My"])
    assert record.render(None) == ["SUPP 101 ETYP DSLN TYPE Vz,My"]


def test_none_valued_parameters_are_dropped():
    assert sofimshc.spt(1, x=0, fix=None).render(None) == ["SPT 1 X 0"]


def test_an_unknown_parameter_raises():
    with pytest.raises(TypeError, match="no parameter 'nope'"):
        sofimshc.spt(1, nope=1)


def test_a_parameter_given_twice_raises():
    with pytest.raises(TypeError, match="both positionally"):
        sofimshc.spt(1, no=2)


def test_too_many_positional_arguments_raise():
    with pytest.raises(TypeError, match="accepts 4 parameters"):
        beam.comb(1, 2, 3, 4, 5)


def test_a_command_the_err_file_does_not_declare_accepts_anything():
    # aqua.err registers CONC by name only, so nothing can be validated.
    record = aqua.conc(no=1, type=Kw("C"), fcn="30", titl="C 30/37")
    assert record.render(None) == ['CONC NO 1 TYPE C FCN "30" TITL "C 30/37"']


def test_raw_is_available_at_the_record_level():
    assert Record("LET#span", [(None, Raw("5.0"))]).render(None) == ["LET#span 5.0"]


# -- formatting -----------------------------------------------------------


def test_long_records_wrap_only_when_a_width_is_set():
    record = Record("SREC", [(f"P{n}", 123456) for n in range(12)])
    assert len(record.render(None)) == 1
    assert len(record.render(40)) > 1


def test_wrapping_uses_the_continuation_marker():
    record = Record("SREC", [(f"P{n}", 123456) for n in range(12)])
    lines = record.render(40)
    assert len(lines) > 1
    assert all(line.endswith("$$") for line in lines[:-1])
    assert " ".join(line.rstrip("$ ") for line in lines).split() == record.tokens()


def test_align_comments_puts_every_dollar_in_one_column():
    lines = [
        line
        for record in align_comments(
            beam.ctrl("SMOO", Kw("YES"), _comment="a"),
            beam.ctrl("DEFL", Kw("I,II"), _comment="b"),
        )
        for line in record.render(None)
    ]
    assert [line.index("$") for line in lines] == [15, 15]


def test_blocks_are_numbered_in_order():
    deck = Deck(trace=False)
    deck.block("AQUA", "one")
    deck.block("ASE", "two")
    assert deck.lines()[0] == "+PROG AQUA urs:1"
    assert "+PROG ASE urs:2" in deck.lines()


def test_render_ends_every_line_with_crlf():
    deck = Deck(trace=False)
    deck.block("ASE", "x")
    text = deck.render()
    assert text.endswith("END\r\n")
    assert "\n" not in text.replace("\r\n", "")


# -- lists and runtime expressions ----------------------------------------


def test_a_list_renders_as_a_comma_separated_value():
    assert render_value([1, 2]) == "1,2"
    assert render_value((Kw("Vz"), Kw("My"))) == "Vz,My"
    assert render_value(List(1, 2, 3)) == "1,2,3"


def test_an_empty_list_is_rejected():
    with pytest.raises(ValueError, match="empty list"):
        render_value([])


def test_a_variable_renders_with_its_hash():
    assert render_value(Var("span")) == "#span"


@pytest.mark.parametrize(
    "value,expected",
    [
        (Var("d") / 2, "#d/2"),
        (7.0 - Var("av"), "7.0-#av"),
        (Var("a") + Var("b"), "#a+#b"),
        (2 * Var("d"), "2*#d"),
        (-Var("d"), "-#d"),
        (Var("d") ** 2, "#d^2"),
        ((7.0 - Var("av")) - Var("d"), "(7.0-#av)-#d"),
    ],
)
def test_arithmetic_on_a_variable_stays_symbolic(value, expected):
    # CADINP evaluates these at run time; Python must not fold them away.
    assert render_value(value) == expected


def test_a_compound_operand_is_parenthesised():
    assert isinstance(Var("a") + 1, Expr)
    assert render_value((Var("a") + 1) * 2) == "(#a+1)*2"


# -- directives between blocks --------------------------------------------


def test_a_directive_sits_between_blocks_and_takes_no_number():
    """`urs:` counts +PROG blocks. +apply is read by the preprocessor."""
    deck = Deck(trace=False)
    deck.block("CSM", "stages")
    deck.add(Directive('+apply "$(NAME)_csm.dat"'))
    deck.block("ASE", "analysis")
    lines = [line for line in deck.lines() if line]
    assert lines == [
        "+PROG CSM urs:1",
        "HEAD stages",
        "END",
        '+apply "$(NAME)_csm.dat"',
        "+PROG ASE urs:2",
        "HEAD analysis",
        "END",
    ]


def test_a_directive_carries_a_comment():
    deck = Deck(trace=False)
    deck.add(Directive("+sys del *.tmp", comment="clean up"))
    assert deck.lines() == ["+sys del *.tmp  $ clean up"]


def test_programs_skips_the_directives():
    deck = Deck(trace=False)
    deck.block("CSM")
    deck.add(Directive("+apply x"))
    assert [block.module for block in deck.programs] == ["CSM"]
