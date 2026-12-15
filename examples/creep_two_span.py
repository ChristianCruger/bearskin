"""Rebuild csm2_simplecreep.dat with bearskin.

The construction-stage reference model. It ships with SOFiSTiK 2027 as
``csm.dat/english/csm2_simplecreep.dat``: a two-span T-beam cast in two halves
with a hinge at the middle, and then made continuous. Creep redistributes the
moments towards the moments the beam would have had if it had been cast in
one, which is the classic Trost problem and what the deck's own closing
comment says to compare.

It is the reason ``+apply`` is a ``Directive``. CSM writes a second deck and
computes nothing itself, so without the line between the blocks the run is
clean, every record is accepted, and no stage is analysed::

    +apply "$(NAME)_csm.dat"

``Model.construction_stages()`` writes it. See ``AGENTS.md``, "One module,
more than one block, and a directive between two".

It is also the first model here given as **elements** rather than as
structural geometry: thirteen nodes, twelve beams and three springs, through
``model.element_system()``, ``model.node()``, ``model.beam_element()`` and
``model.spring()``. A hinge inside one element is quicker to say that way than
through a mesh generator, and the reference deck says it that way.

``model.element_group()`` is a ``with`` block here because ``GRP`` is a mode:
everything written inside it joins the group, and leaving writes ``GRP *``.
The original titles the group in a second ``GRP`` record at the end, for the
graphics; one record does both, so this deck titles it where it opens it.

Three things the original does that this rebuild leaves out, each deliberate:

* ``UNIT 5``. This deck writes ``[mm]`` on the section dimensions instead,
  which is what the other examples here do;
* the ``TEMPLATE`` block that prints the stage numbers back. It reads results
  and computes none, and layer 3 does not cover TEMPLATE;
* the ``+sys del`` housekeeping line at the end.

It needs no ``model.add()`` escape into layer 2.

See ``tests/test_creep_two_span.py``.

Run it::

    python examples/creep_two_span.py out.dat
"""

from __future__ import annotations

from bearskin.cli import main
from bearskin.model import Model, RebarLayer
from bearskin.values import Q

HEADER = """Creep redistribution of a two-span beam built in two halves.
Rebuilt from csm.dat/english/csm2_simplecreep.dat."""

#: Thirteen nodes at 2.5 m, so two 15 m spans.
SPACING = 2.5
NODES = 13

#: Which beam element carries the hinge, counting from one. It is the one
#: that ends at the middle support, and the hinge is at that end.
HINGED = 6

#: Which nodes sit on a support, counting from one.
SUPPORTS = [1, 7, 13]

#: The erection sequence: stage number, CSM stage type, title, and the
#: concrete age in days the stage is analysed at.
STAGES = [
    (101, "G_1", "G", None),
    (102, "C_1", "C+S 10t", 10),
    (103, "C_1", "C+S 20t GFIX", 20),
    (104, "C_1", "C+S 50t", 50),
    (105, "C_1", "C+S 100t", 100),
    (106, "C_2", "C+S t-infinite", 365 * 100),
]

#: The stage the hinge is fixed at, which is what makes the beam continuous.
#: It indexes STAGES above, and the model passes the handle, not the number.
HINGE_FIXED = 103

#: How many creep steps the last stage is integrated in.
LAST_STEPS = 5

#: The load case that holds the cast-in-one moment, for comparison.
CAST_IN_ONE = 901


def build() -> Model:
    model = Model(header=HEADER)

    # -- materials and the T-beam section ---------------------------------
    model.code("NS", "en199X-200X-BRIDGE", category="B")
    concrete = model.concrete(grade="C40/50")
    rebar = model.steel(grade="S500")
    section = model.section(
        height=1100,
        width=500,
        flange_height=350,
        flange_width=2450,
        material=concrete,
        rebar=rebar,
        top=RebarLayer(cover=50, area=8),
        bottom=RebarLayer(cover=50, area=8),
        no=1,
    )

    # -- the beam, as elements --------------------------------------------
    # SOFiMSHA is the mesh generator here, not the post-processing pass it
    # is in the other examples, so the block is titled for what it does.
    model.block("SOFIMSHA", "CSM two-span beam as Trost")
    model.element_system("spatial", group_divisor=1000, gravity="+z")
    nodes = [
        model.node(
            x=index * SPACING,
            fix=["rx"] if index + 1 in (1, NODES) else None,
            no=index + 1,
        )
        for index in range(NODES)
    ]

    with model.element_group(1, title="Superstructure") as elem_group:
        for index in range(NODES - 1):
            model.beam_element(
                nodes[index],
                nodes[index + 1],
                section=section,
                divisions=2,
                hinge_end=["ry"] if index + 1 == HINGED else None,
                no=index + 1,
            )
        for node in SUPPORTS:
            model.spring(
                nodes[node - 1],
                direction=(0, 0, 1.0),
                stiffness=1e6,
                transverse=1,
                no=node,
            )

    # -- the actions ------------------------------------------------------
    # The loads a construction stage carries are the stage's own business, so
    # only the actions are declared here. See CSM below. Nothing takes the
    # handles: a stage's TYPE is CSM's own vocabulary, not this list -- the
    # action is C and the stage types are C_1 and C_2.
    for action in ["G_1", "G_2", "P", "C"]:
        model.action(action)

    # -- the beam as if cast in one ---------------------------------------
    # The comparison the reference deck asks for. HING FIX closes the hinge,
    # so this is the continuous beam under its own weight, and the staged
    # analysis should creep towards it.
    model.analysis_group("all", hinges="fixed")
    model.analyse_case(CAST_IN_ONE, dead_load_factor=1,
                       title="cast in one moment")

    # -- the erection sequence --------------------------------------------
    stages = model.construction_stages(dead_load="AUTO")
    timeline = {
        number: stages.stage(
            number,
            kind,
            title=title,
            days=days,
            steps=LAST_STEPS if number == STAGES[-1][0] else None,
        )
        for number, kind, title, days in STAGES
    }
    # The hinge closes at a stage, so the table names the stage rather than
    # repeating its number. first_stage is 1, not the first stage: the
    # original writes ICS1 1, which is any stage at or before the first, so
    # the group is there from the start.
    stages.groups(elem_group, first_stage=1, hinge_fixed=timeline[HINGE_FIXED],
                  age=7, creep_factor=1)
    # 1004, not 4: group 1 offsets its elements by group_divisor, so the
    # fourth beam is element 1004 in the database. See output_beam.
    stages.output_beam(1004, x=Q(0, "m"))

    return model


if __name__ == "__main__":
    raise SystemExit(main(build))
