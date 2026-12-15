"""The layer boundaries, as the import graph sees them.

Three rules are checked here, and they are one rule from three sides.

Layer 1 must not reach layer 2: `bearskin.emit` and `bearskin.values` are
CADINP text structure with no SOFiSTiK semantics in them, and an import of a
generated module would be the first crack in that.

Layer 3 must not reach it *at import time*. It plainly depends on layer 2 to
build a record, but naming the modules in an `import` put `Ids`,
`design_positions` and every other part of layer 3 that emits nothing behind
bindings they never use.

And the suite must know which of its own modules reach layer 2, because those
cannot be collected on a machine with no SOFiSTiK installation. `conftest`
derives that list from the import graph; this pins the derivation, which used
to be a hand-written list that went stale without anyone noticing.
"""

from __future__ import annotations

import pytest

import conftest
from bearskin.modules import BindingsNotGenerated, is_generated


def test_layer_1_does_not_import_layer_2():
    assert not conftest._needs_bindings("bearskin.emit")
    assert not conftest._needs_bindings("bearskin.values")
    assert not conftest._needs_bindings("bearskin.errfile")


def test_layer_3_imports_without_layer_2():
    """`bearskin.model` names its bindings under `if TYPE_CHECKING:`.

    They never execute, so the walk must not count them, and importing the
    module must not need them.
    """
    assert not conftest._needs_bindings("bearskin.model")

    import bearskin.model  # noqa: F401  - the assertion is that this works


@pytest.mark.skipif(
    is_generated(), reason="only observable while the bindings are absent"
)
def test_layer_3_still_needs_layer_2_to_build_a_record():
    """Deferring the import must not have quietly stopped it happening.

    With the bindings generated the record simply builds, which is the point;
    the failure is only visible on a machine that has none.
    """
    from bearskin.model import Model

    model = Model(trace=False)
    with pytest.raises(BindingsNotGenerated):
        model.concrete(grade="C30/37")


def test_pure_layer_3_logic_runs_with_no_bindings():
    """What deferring the import was for.

    `design_positions` itself emits DSLC records and still needs layer 2; the
    station arithmetic underneath it does not, and neither does `Ids`.
    """
    from bearskin.model import Ids, _span_positions, _station

    ids = Ids()
    assert ids.take("point") == 1
    assert ids.take("point", 500) == 500
    assert ids.take("point") == 501

    assert _station(1 - 0.8) == 0.2
    # The SHEA positions land on the HFAC stations here and are dropped as
    # duplicates; a deeper section separates them.
    assert _span_positions(0.0, 10.0, 0.5, 1.0) == [(0.5, "HFAC"), (9.5, "HFAC")]
    assert _span_positions(0.0, 10.0, 2.0, 1.0) == [
        (0.5, "HFAC"),
        (2.0, "SHEA"),
        (8.0, "SHEA"),
        (9.5, "HFAC"),
    ]


def test_an_attribute_of_bearskin_modules_is_not_a_binding():
    """`from bearskin.modules import BindingsNotGenerated` needs nothing.

    `from bearskin.modules import aqua` needs a generated file. The syntax is
    the same; only the package's own namespace tells them apart.
    """
    assert "BindingsNotGenerated" in conftest.HAND_WRITTEN
    assert "aqua" not in conftest.HAND_WRITTEN
    assert not conftest._needs_bindings("bearskin.modules.BindingsNotGenerated")
    assert conftest._needs_bindings("bearskin.modules.aqua")


def test_a_test_module_reaching_layer_2_through_an_example_is_found():
    """test_wommelsdorf imports no bearskin module that needs layer 2.

    It gets there through `import wommelsdorf_beam`, two hops away, which is
    why the list is a graph walk and not a grep.
    """
    assert conftest._needs_bindings("test_wommelsdorf")
    assert "test_wommelsdorf.py" in conftest.NEEDS_BINDINGS


def test_a_test_module_that_needs_nothing_is_left_alone():
    assert not conftest._needs_bindings("test_errfile")
    assert "test_errfile.py" not in conftest.NEEDS_BINDINGS
    assert "test_layering.py" not in conftest.NEEDS_BINDINGS


def test_every_test_module_is_accounted_for():
    """No test file is missing from the source map the walk runs over."""
    for path in (conftest.ROOT / "tests").glob("test_*.py"):
        assert conftest.SOURCES[path.stem] == path
