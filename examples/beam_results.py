"""Build a two-span beam, run it, and read the results back by handle.

The other examples stop at the deck. This one closes the loop: the handles
the model hands back -- a span, a support -- are the same objects that pick
the results out of the database afterwards, so no element or node number is
typed anywhere, before the run or after it.

Run it::

    pip install -e ".[results]"
    python examples/beam_results.py out.dat

It writes ``out.dat``, runs SOFiSTiK beside it, and prints the bending
moments of each span and the reactions of each support. Without a path it
prints the deck, as every other example does.
"""

from __future__ import annotations

from dataclasses import dataclass

from bearskin.cli import main
from bearskin.model import LineRef, LoadCase, Model, PointRef
from bearskin.run import Result

#: Support positions along the beam, in metres.
SUPPORTS = [0.0, 6.0, 12.0]


@dataclass(frozen=True)
class Beam:
    """The model, and the handles that name what to read afterwards."""

    model: Model
    spans: list[LineRef]
    supports: list[PointRef]
    dead: LoadCase
    traffic: LoadCase


def assemble() -> Beam:
    model = Model(header="Two-span beam, read back by handle")
    model.code("EN", "199X-200X")
    concrete = model.concrete(grade="C30/37")
    section = model.section(height=600, width=300, material=concrete)

    # Gravity along -z, so a "gravity" load acts down and z = 0 is the beam axis.
    model.system("spatial", gravity="-z")
    model.sofimshc.control(meshing="beams", element_size=0.5)
    # The first support also holds the twist about the beam axis; without
    # it the beam can spin on its supports and ASE reports a rigid body mode.
    first, others = ["ux", "uy", "uz", "rx"], ["uy", "uz"]
    supports = [
        model.point(x, fix=first if index == 0 else others)
        for index, x in enumerate(SUPPORTS)
    ]
    spans = model.lines(supports, section=section)

    dead = model.load_case(model.action("G"), "self weight", dead_load_factor=1.0)
    traffic = model.load_case(model.action("Q"), "traffic, first span")
    traffic.line_load(spans[0], "gravity", 20.0)

    model.analyse()
    return Beam(model, spans, supports, dead, traffic)


def build() -> Model:
    """The model alone, for ``bearskin.cli`` and ``bearskin.view``."""
    return assemble().model


def report(beam: Beam, result: Result) -> None:
    """Print what the run computed, picked out by the model's own handles."""
    with result.database() as db:
        for case in (beam.dead, beam.traffic):
            print(f"\n{case.title}")
            for number, span in enumerate(beam.spans, start=1):
                forces = db.beam_forces(case, at=span)
                print(
                    f"  span {number}: My from {forces['my'].min():8.1f} "
                    f"to {forces['my'].max():8.1f} kNm"
                )
            for support in beam.supports:
                pz = db.reactions(case, at=support)["pz"].iloc[0]
                print(f"  support at point {support.no}: Pz {pz:8.1f} kN")


if __name__ == "__main__":
    beam = assemble()
    raise SystemExit(main(beam.model, after=lambda result: report(beam, result)))
