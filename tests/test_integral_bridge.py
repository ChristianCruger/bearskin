"""The two-span integral bridge: a model nothing is compared against.

``examples/integral_bridge/`` is a generic integral bridge -- slab deck,
abutment walls on bedded footings, three columns fixed at their feet, an
erection sequence in two halves. No SOFiSTiK deck matches it, so there is
no reference deck to run beside it, and no printed table to agree with to
the last digit.

**What it checks instead**, and why that is enough to call it verified:

* SOFiSTiK runs the whole deck clean: the mesh, every construction stage in
  the deck CSM writes, both analyses and all three envelopes, with no error
  and no warning anywhere in the protocol. A rigid body mode in one stage, a
  title SOFiSTiK truncates, a spring left to creep -- each of those was a
  warning or an error on the way here, and each would show up again.
* ASE prints the sum of every load case it applies. Those sums are worked
  out by hand below from ``config.py``, independently of the model: the
  earth pressure triangle, the surcharge, the wind, the traffic, and the
  weight of every concrete member. Agreement says the loads act where they
  should, in the direction they should -- the traffic once pushed the deck
  up, which the sum caught and a clean run did not -- and that the geometry
  has the areas and thicknesses it was given.

**What it does not check:** any internal force. Nothing here knows what the
deck moments should be, and no test pretends to.
"""

from __future__ import annotations

import math
import re

import pytest

from bearskin.check import check
from bearskin.printout import load_sums
from bearskin.run import SofistikNotFound, find_sofistik, run

from integral_bridge import config  # noqa: E402
from integral_bridge import main as bridge  # noqa: E402

try:
    find_sofistik()
    HAS_SOFISTIK = True
except SofistikNotFound:
    HAS_SOFISTIK = False

needs_sofistik = pytest.mark.skipif(
    not HAS_SOFISTIK, reason="no local SOFiSTiK installation"
)

#: Unit weight of concrete in the code SOFiSTiK is given, in kN/m3.
CONCRETE_WEIGHT = 25.0


# -- the deck itself ------------------------------------------------------


def lines() -> list[str]:
    return bridge.build().deck().lines()


def test_the_deck_passes_its_own_checks():
    assert check(bridge.build().deck()) == []


def test_every_sub_record_follows_the_record_it_belongs_to():
    """SPTP, SLNS and SARS bind to the record above them, so nothing may
    come between -- least of all a point the sketch declared on the way."""
    parents = {"SPTP": ("SPT", "SPTP"), "SLNS": ("SLN", "SLNS"),
               "SARS": ("SARB", "SARS")}
    records = [line for line in lines() if line and not line.startswith("$")]
    for above, line in zip(records, records[1:]):
        name = line.split()[0]
        if name in parents:
            assert above.split()[0] in parents[name], (above, line)


def test_a_shared_edge_is_one_structural_line():
    """Two areas that touch name the same line; no two lines join one pair."""
    ends = [
        frozenset(re.findall(r"NP[AE] (\d+)", line))
        for line in lines() if line.startswith("SLN ")
    ]
    assert len(ends) == len(set(ends))


def test_every_column_end_is_hung_off_a_ring_of_springs():
    rings = [line for line in lines() if line.startswith("SLNS")]
    assert len(rings) == 4 * len(config.COLUMNS)
    assert all("REFT >SPT" in line for line in rings)


def test_every_footing_is_bedded():
    beds = [line for line in lines() if line.startswith("SARS")]
    # Toe and heel of two abutments.
    assert len(beds) == 2 * 2


def test_every_column_is_fixed_at_its_foot():
    feet = [line for line in lines()
            if line.startswith("SPT") and line.endswith("FIX F")]
    assert len(feet) == len(config.COLUMNS)
    assert all(" Z 0 " in line for line in feet)


# -- the run ---------------------------------------------------------------


@pytest.fixture(scope="module")
def printed(tmp_path_factory) -> dict[int, tuple[float, float, float]]:
    """Run the deck once, and read the sum of loads ASE printed per case."""
    dat = tmp_path_factory.mktemp("integral_bridge") / "bridge.dat"
    bridge.build().deck().write(dat)
    result = run(dat, timeout=900)
    assert result.ok and not result.warnings, result.summary()
    return load_sums(dat.with_suffix(".erg"))


def by_title(title: str) -> int:
    """The load case number of a case, found by its title in the deck."""
    for line in lines():
        match = re.match(rf'LC (\d+) .*TITL "{re.escape(title)}"', line)
        if match:
            return int(match.group(1))
    raise KeyError(title)


def agree(printed: float, expected: float) -> bool:
    """ASE prints sums to one decimal."""
    return math.isclose(printed, expected, abs_tol=0.1)


@needs_sofistik
def test_the_earth_pressure_is_a_triangle_down_from_the_road(printed):
    wall = config.DECK_LEVEL
    depth = config.ROAD_LEVEL
    # The integral of k0 * gamma * (road - z) from the footing to the deck.
    per_metre = config.K0 * config.SOIL_WEIGHT * (depth * wall - wall**2 / 2)
    x, y, z = printed[by_title("Earth pressure, abutment 1")]
    assert agree(x, per_metre * config.WIDTH)
    assert (y, z) == (0.0, 0.0)
    x, y, z = printed[by_title("Earth pressure, abutment 2")]
    assert agree(x, -per_metre * config.WIDTH)
    assert (y, z) == (0.0, 0.0)


@needs_sofistik
def test_the_surcharge_pushes_each_wall_towards_the_span(printed):
    total = config.K0 * config.SURCHARGE * config.DECK_LEVEL * config.WIDTH
    assert agree(printed[by_title("Traffic surcharge, abutment 1")][0], total)
    assert agree(printed[by_title("Traffic surcharge, abutment 2")][0], -total)


@needs_sofistik
def test_the_wind_acts_across_the_deck(printed):
    length = sum(config.SPANS)
    assert agree(printed[by_title("Wind towards +y")][1], config.WIND * length)
    assert agree(printed[by_title("Wind towards -y")][1], -config.WIND * length)


@needs_sofistik
def test_the_traffic_acts_downwards_on_one_span_at_a_time(printed):
    lane = config.LANE_UDL * config.LANE_WIDTH
    rest = config.REMAINING_UDL * (config.WIDTH - config.LANE_WIDTH)
    for index, span in enumerate(config.SPANS):
        _, _, z = printed[by_title(f"LM1 uniform load, span {index + 1}")]
        assert agree(z, -(lane + rest) * span)


@needs_sofistik
def test_a_temperature_load_is_in_equilibrium_by_itself(printed):
    for title in ("Uniform contraction", "Uniform expansion",
                  "Deck top warmer", "Deck top cooler"):
        assert printed[by_title(title)] == (0.0, 0.0, 0.0)


@needs_sofistik
def test_the_concrete_weighs_what_the_geometry_says(printed):
    """Every member's volume, from the dimensions alone, times 25 kN/m3."""
    length = sum(config.SPANS)
    height = config.DECK_LEVEL
    abutment_footing = (config.TOE + config.HEEL) * (
        config.WIDTH + 2 * config.FOOTING_OVERHANG
    )
    column = config.COLUMN_DEPTH * config.COLUMN_WIDTH
    column_height = height - config.DECK_THICKNESS / 2000
    volume = (
        length * config.WIDTH * config.DECK_THICKNESS / 1000
        + 2 * config.WIDTH * height * config.WALL_THICKNESS / 1000
        + 2 * abutment_footing * config.FOOTING_THICKNESS / 1000
        + len(config.COLUMNS) * column * column_height
    )
    x, y, z = printed[by_title("Self weight, cast in one")]
    assert (x, y) == (0.0, 0.0)
    assert agree(z, -CONCRETE_WEIGHT * volume)
