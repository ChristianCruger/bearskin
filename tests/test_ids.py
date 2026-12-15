"""Object-number allocation.

None of this emits a record, so it runs without a SOFiSTiK installation.
"""

from __future__ import annotations

import pytest

from bearskin.model import SPACES, Ids, Model


def test_numbers_are_allocated_per_name_space():
    ids = Ids()
    assert (ids.take("material"), ids.take("material"), ids.take("section")) == (1, 2, 1)


def test_an_explicit_number_is_honoured_and_moves_the_counter():
    ids = Ids()
    assert ids.take("point", 500) == 500
    assert ids.take("point") == 501


def test_taking_the_same_number_twice_is_an_error():
    ids = Ids()
    ids.take("point", 7)
    with pytest.raises(ValueError, match="already used"):
        ids.take("point", 7)


def test_the_cursor_does_not_consume():
    ids = Ids()
    assert ids.cursor("line") == 1
    assert ids.cursor("line") == 1
    assert ids.take("line") == 1


# -- blocks of numbers per subsystem --------------------------------------


def test_a_space_can_start_from_a_given_number():
    ids = Ids()
    ids.start("point", 13000)
    assert (ids.take("point"), ids.take("point")) == (13000, 13001)


def test_starting_a_block_leaves_the_other_spaces_alone():
    ids = Ids()
    ids.start("point", 13000)
    assert ids.take("line") == 1


def test_a_block_may_start_below_what_is_already_allocated():
    """Nothing reserves a range, so the counter only has to be free to move."""
    ids = Ids()
    ids.take("point", 3000)
    ids.start("point", 1000)
    assert ids.take("point") == 1000


def test_a_number_already_taken_is_skipped_rather_than_refused():
    ids = Ids()
    ids.take("point", 1000)
    ids.start("point", 1000)
    assert ids.take("point") == 1001


def test_an_unknown_name_space_is_a_typo_not_a_new_counter():
    ids = Ids()
    with pytest.raises(ValueError, match="unknown name space 'pont'"):
        ids.start("pont", 1)


def test_numbers_start_at_one():
    ids = Ids()
    with pytest.raises(ValueError, match="start at 1"):
        ids.start("point", 0)


# -- Model.numbers_from ----------------------------------------------------


def test_numbers_from_applies_immediately():
    model = Model(trace=False)
    model.numbers_from(point=13000, line=13000)
    assert model.ids.take("point") == 13000
    assert model.ids.take("line") == 13000


def test_numbers_from_restores_the_counter_on_exit():
    model = Model(trace=False)
    model.numbers_from(point=1000)
    assert model.ids.take("point") == 1000
    with model.numbers_from(point=13000):
        assert model.ids.take("point") == 13000
    assert model.ids.take("point") == 1001


def test_numbers_from_restores_only_the_spaces_it_was_given():
    model = Model(trace=False)
    with model.numbers_from(point=13000):
        assert model.ids.take("point") == 13000
        assert model.ids.take("line") == 1
    assert model.ids.take("line") == 2


def test_numbers_from_nests():
    model = Model(trace=False)
    with model.numbers_from(point=1000):
        with model.numbers_from(point=13000):
            assert model.ids.take("point") == 13000
        assert model.ids.take("point") == 1000
    assert model.ids.take("point") == 1


def test_numbers_from_restores_after_an_exception():
    model = Model(trace=False)
    with pytest.raises(RuntimeError):
        with model.numbers_from(point=13000):
            raise RuntimeError("the submodule failed")
    assert model.ids.take("point") == 1


def test_numbers_from_rejects_a_misspelled_space():
    model = Model(trace=False)
    with pytest.raises(ValueError, match="unknown name space"):
        model.numbers_from(pont=1000)


def test_numbers_from_leaves_the_counters_alone_when_it_rejects_one():
    """A typo in the second argument must not half-apply the first."""
    model = Model(trace=False)
    with pytest.raises(ValueError, match="'pont'"):
        model.numbers_from(point=1000, pont=1000)
    assert model.ids.take("point") == 1


def test_every_space_a_model_method_allocates_from_is_named():
    """SPACES is what `numbers_from` validates against, so it has to be whole."""
    import re
    from pathlib import Path

    package = Path(__file__).resolve().parents[1] / "src" / "bearskin" / "model"
    source = "".join(path.read_text() for path in package.glob("*.py"))
    used = set(re.findall(r'ids\.take\("(\w+)"', source))
    assert used
    assert used <= set(SPACES), f"not in SPACES: {sorted(used - set(SPACES))}"
