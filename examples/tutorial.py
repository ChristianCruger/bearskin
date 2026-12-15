"""A two-span concrete beam: the model of docs/tutorial.md.

The tutorial builds this file step by step, and tests/test_tutorial.py checks
that the page and this file stay the same.

    python examples/tutorial.py             # print the deck
    python examples/tutorial.py out.dat     # write it, run SOFiSTiK, report
"""

from bearskin.cli import main
from bearskin.model import Model
from bearskin.run import Result

SPAN = 6.0  # m

model = Model(header="Two-span beam")
model.code("EN", "199X-200X")

# Materials and sections. Section dimensions are in millimetres.
concrete = model.concrete(grade="C30/37")
section = model.section(height=600, width=300, material=concrete)

# Geometry. Coordinates are in metres, and gravity acts along -z.
model.system("spatial", gravity="-z")
model.sofimshc.control(meshing="beams", element_size=0.5)
a = model.point(0.0, fix=["ux", "uy", "uz", "rx"])
b = model.point(SPAN, fix=["uy", "uz"])
c = model.point(2 * SPAN, fix=["uy", "uz"])
spans = model.lines([a, b, c], section=section)

# Loads.
dead = model.load_case(model.action("G"), "self weight", dead_load_factor=1.0)
live = model.load_case(model.action("Q"), "live load, span 1")
live.line_load(spans[0], "gravity", 20.0)

# Analysis.
model.analyse()


def build() -> Model:
    return model


def report(result: Result) -> None:
    with result.database() as db:
        for case in (dead, live):
            print(case.title)
            forces = db.beam_forces(case, at=spans[0])
            print(f"  span 1: My from {forces['my'].min():.2f} to {forces['my'].max():.2f} kNm")
            for name, point in zip("abc", (a, b, c)):
                pz = db.reactions(case, at=point)["pz"].iloc[0]
                print(f"  support {name}: Pz {pz:.2f} kN")


if __name__ == "__main__":
    raise SystemExit(main(model, after=report))
