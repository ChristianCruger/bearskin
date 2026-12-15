"""A two-span post-tensioned bridge, built in stages and designed.

The prestressing reference model, and the whole workflow in one file:

* a T-beam over two spans of 21.4 m, with four 19-strand tendons in one
  draped duct (TENDON);
* cast, stressed, grouted, finished and left to creep for a hundred years
  (CSM);
* a traffic load, superposed with the permanent actions, and the ultimate,
  stress and decompression checks of the staged section (CSM, AQB).

The tendon layout is that of SOFiSTiK's ``csm.dat/english/design/
csm31_design.dat``. The rest of that deck -- its piers, its load model, its
polygon section -- is left out, so this is a model to read and not a rebuild.

The forces along a tendon are checked against the hand calculation of the
TENDON manual in ``tests/test_tendons.py``.

Run it::

    python examples/post_tensioned_bridge.py out.dat
"""

from __future__ import annotations

import math

from bearskin.cli import main
from bearskin.model import DuctPoint, Model, RebarLayer, StressLimits

HEADER = "Two-span post-tensioned bridge, built in stages"

#: Length of each of the two spans, in metres.
SPAN = 21.4


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials and section ---------------------------------------------
    model.code("NS", "en199X-200X-BRIDGE", category="B")
    concrete = model.concrete(grade="C40/50")
    rebar = model.steel(grade="B500B")
    strand = model.steel(grade="Y1860A", title="Strand")
    section = model.section(
        height=1350,
        width=2200,
        flange_height=300,
        flange_width=8000,
        material=concrete,
        rebar=rebar,
        top=RebarLayer(cover=60, area=20),
        bottom=RebarLayer(cover=60, area=20),
    )

    # -- geometry -----------------------------------------------------------
    model.system("spatial", gravity="+z", group_divisor=1000)
    model.sofimshc.control(meshing="beams", element_size=1.0)
    abutment = model.point(0, fix=["ux", "uy", "uz", "rx"])
    pier = model.point(SPAN, fix=["uy", "uz"])
    far_abutment = model.point(2 * SPAN, fix=["uy", "uz"])
    spans = model.lines([abutment, pier, far_abutment], section=section, group=1)

    # -- actions and loads --------------------------------------------------
    # The stages compute the self weight, the prestress and the creep, so
    # their load cases belong to no action: see Model.tendon.
    for permanent in ("G_1", "G_2", "P", "C"):
        model.action(permanent)
    traffic = model.action("L", partial_uls=1.35, psi0=0.75, psi1=0.75, psi2=0.3,
                           superposition="exclusive", title="Traffic")
    prestress = model.load_case(title="Prestress")
    surfacing = model.load_case(title="Surfacing and parapets")
    surfacing.line_load(spans, kind="global_z", value=25.0)
    cases = []
    for title, loaded in (("left", spans[:1]), ("right", spans[1:]), ("both", spans)):
        case = model.load_case(traffic, f"Traffic, {title}")
        case.line_load(loaded, kind="global_z", value=45.0)
        cases.append(case)

    # -- the sequence -------------------------------------------------------
    stages = model.construction_stages(dead_load="AUTO")
    cast = stages.stage(10, "G_1", title="Cast")
    stressed = stages.stage(11, "P", title="Stress")
    stages.stage(15, "C_1", days=40, title="Creep until finishes")
    finished = stages.stage(20, "G_2", title="Surfacing")
    stages.stage(25, "C_1", days=40, title="Creep until opening")
    stages.stage(35, "C_2", days=365 * 100, steps=2, title="Creep, design life")
    stages.groups("-", first_stage=cast, age=14)
    finished.activate_loads(surfacing)

    # -- prestressing -------------------------------------------------------
    system = model.prestressing_system(
        strand,
        area=2850,
        strands=19,
        reference_force=3848,
        minimum_radius=6.5,
        friction=0.21,
        wobble=math.radians(0.3),
        slip=3,
        eccentricity=4,
        duct_diameter=97,
        title="19 strands",
    )
    axis = model.tendon_axis(spans, title="Beam axis")
    axis.spans([0, SPAN, 2 * SPAN])
    duct = model.duct(axis, system, [
        DuctPoint(1.0, y=0, z=0.40),
        DuctPoint(1.4, z=1.22, slope_z=0),
        DuctPoint(2.0, y=0, z=0.16, slope_z=0, radius_z=9.5, radius_length=1.3),
        DuctPoint(2.6, z=1.22, slope_z=0),
        DuctPoint(3.0, y=0, z=0.40),
    ], stations="spans", title="Web")
    model.tendon(
        duct,
        StressLimits("end_then_start", transfer=1280),
        count=4,
        installed=stressed,
        load_case=prestress,
        title="T1 to T4",
    )

    # -- analysis and design ------------------------------------------------
    model.analyse([prestress, *cases])
    model.stage_superposition({traffic: ["serviceability", "ultimate"]})
    model.stage_design("ultimate")
    model.stage_design("stress", "decompression", title="Stress and decompression")
    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
