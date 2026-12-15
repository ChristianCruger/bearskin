"""CSM: construction stages."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Mapping, Sequence

from ..check import STAGE_CHANGE, stage_cases
from ..settings import _choice
from ..values import Kw, Q, Str
from ._bindings import _bare, csm
from .core import _TO_MM, ModelCore, _plain

if TYPE_CHECKING:
    from ..emit import Node
    from ..values import Keyword, Number
    from .handles import ActionRef, CaseLike, GroupLike, MaterialRef, StageLike


#: What a stage design checks: ``DESI TYPE``. See :meth:`Stages.stage_design`.
StageCheck = Literal[
    "ultimate",
    "minimum_reinforcement",
    "crack_width",
    "stress",
    "decompression",
    "fatigue",
    "accidental",
    "earthquake",
    "nonlinear_stress",
    "standard",
]

_STAGE_CHECKS = {
    "ultimate": "ULTI",
    "minimum_reinforcement": "MREI",
    "crack_width": "CRAC",
    "stress": "SIG",
    "decompression": "DECO",
    "fatigue": "FAT",
    "accidental": "ACCI",
    "earthquake": "EARQ",
    "nonlinear_stress": "NSTR",
    "standard": "STAN",
}

#: Which design states a variable action enters: ``ACT FOR``.
DesignState = Literal[
    "serviceability", "ultimate", "fatigue", "accidental", "earthquake"
]

_DESIGN_STATES = {
    "serviceability": "SLS",
    "ultimate": "ULS",
    "fatigue": "FAT",
    "accidental": "ACCI",
    "earthquake": "EARQ",
}


def _word(value: Any, table: "Mapping[str, str]", what: str) -> Kw:
    """The keyword for a name, or a ``Kw`` as it is."""
    return value if isinstance(value, Kw) else Kw(_choice(value, table, what))


def _groups(groups: "GroupLike | Sequence[GroupLike]") -> "list[Any]":
    """One group or several, as a list that is not empty."""
    single = isinstance(groups, str) or not isinstance(groups, Sequence)
    chosen: list[Any] = [groups] if single else list(groups)  # type: ignore[arg-type]
    if not chosen:
        raise ValueError("groups is empty; leave it out for all of them")
    return [_bare(group) for group in chosen]


# --------------------------------------------------------------------------
# CSM: construction stages
# --------------------------------------------------------------------------


@dataclass
class Stage:
    """One construction stage: a ``CS`` record and what becomes active at it.

    A stage is a moment in the erection sequence. Two kinds matter: one where
    something is built or loaded, and one where nothing happens except time
    passing, which is how creep and shrinkage are stepped.
    """

    no: int
    action: "ActionRef | Keyword"
    parent: "ConstructionStages"
    days: Number | None = None
    humidity: Number | None = None
    temperature: Number | None = None
    steps: int | None = None
    title: str = ""

    def render(self) -> str:
        return str(self.no)

    def __int__(self) -> int:
        return self.no

    @property
    def difference_cases(self) -> list[int]:
        """The load cases CSM stores what this stage changed in.

        Stage n stores its change in 5000 + n, typed with the stage's
        action, and a creep stage of k steps in k consecutive cases from
        there. :meth:`Model.superposition` expands a :class:`Stage` handle
        passed in ``cases=`` using this property automatically; use
        ``stage.difference_cases`` directly when passing numbers elsewhere.

        CSM's default numbering; a ``CTRL DIFF`` that moves it is not
        followed.

        Manual: ``csm_1.pdf`` 2.2.
        """
        return stage_cases(self.no, self.steps, STAGE_CHANGE)

    def activate_groups(
        self,
        groups: "GroupLike | Sequence[GroupLike]",
        *,
        until: "StageLike | None" = None,
        creep_factor: Number | None = None,
        **extra: Any,
    ) -> "Stage":
        """Bring structural groups into the system at this stage: ``GRP``.

        Until the stage that activates it, a group carries neither stiffness
        nor load, which is the whole point: the deck does not help the pier
        carry the pier's own weight, because it did not exist yet.

        until (``ATIL``) is the last stage they are active in, for falsework
        and anything else that is taken away: they are still there at that
        stage, and gone at the next. It takes the handle
        :meth:`ConstructionStages.stage` returned.

        creep_factor (``PHIF``) controls whether springs, beddings and
        half-space elements of the group creep with the concrete: ``1.0`` is
        yes, ``0`` is no.

        See :meth:`ConstructionStages.groups` for the same record written the
        other way round, by group rather than by stage.
        """
        if creep_factor is not None and "phif" in extra:
            raise TypeError("give creep_factor or phif, not both")
        params: dict[str, Any] = dict(extra)
        if until is not None:
            params["atil"] = _bare(until)
        if creep_factor is not None:
            params["phif"] = creep_factor
        self.parent.activations.append((
            self.no,
            csm.grp(no=_bare(groups), ics1=self.no, **params),
        ))
        return self

    def activate_loads(
        self,
        cases: "CaseLike",
        *,
        factor: Number | None = None,
        until: "StageLike | None" = None,
        **extra: Any,
    ) -> "Stage":
        """Apply load cases at this stage: ``LC``.

        cases are handles from :meth:`Model.load_case`, or the numbers. A
        list applies several at once. until (``ATIL``) is the last stage they
        act at.
        """
        self.parent.activations.append((
            self.no,
            csm.lc(
                no=cases,
                ics1=self.no,
                atil=_bare(until),
                fact=factor,
                **extra,
            ),
        ))
        return self

    def record(self) -> Node:
        params: dict[str, Any] = {"type": _bare(self.action)}
        for name, value in (
            ("t", self.days),
            ("rh", self.humidity),
            ("temp", self.temperature),
            ("ncre", self.steps),
        ):
            if value is not None:
                params[name] = value
        if self.title:
            params["titl"] = Str(self.title)
        return csm.cs(self.no, **params)


@dataclass
class ConstructionStages:
    """The erection sequence, as a table of stages and what enters at each.

    The stage records come first and the activations after, so the ``.dat``
    reads as a timeline followed by what happens on it, rather than
    interleaving the two. Both are expanded when the deck is built, so a stage
    declared early can still be given groups and loads later -- which is what
    lets the geometry, the loads and the sequence live in different Python
    modules and still assemble into one block.

    Both tables are sorted by stage number, stably, for the same reason: which
    Python module ran first should not decide what the timeline looks like.
    Within one stage the order written is the order emitted.
    """

    creep_thickness: str | None = None
    dead_load: str | None = None
    stages: list[Stage] = field(default_factory=list)
    #: (stage number, record), so the table can be ordered by stage whatever
    #: order the parts of the model were assembled in.
    activations: list[tuple[int, Node]] = field(default_factory=list)
    #: The whole-life group table, and the result selections, both of which
    #: follow the timeline rather than sitting anywhere in it.
    group_table: list[Node] = field(default_factory=list)
    ages: list[Node] = field(default_factory=list)
    selections: list[Node] = field(default_factory=list)

    def stage(
        self,
        no: int,
        action: "ActionRef | Keyword",
        *,
        days: Number | None = None,
        humidity: Number | None = None,
        temperature: Number | None = None,
        steps: int | None = None,
        title: str = "",
    ) -> Stage:
        """Add a stage: ``CS``.

        no
            The stage number. They are ordered by it, and gaps are deliberate:
            numbering in tens leaves room to insert a stage later without
            renumbering the ones after it.
        action (``TYPE``)
            What the stage is, in CSM's own vocabulary -- ``G_1`` for the
            first dead load group, ``C_1`` for a creep and shrinkage step,
            ``G_2`` for the superimposed dead load, and so on. Not curated
            here: the list is long, it is in the CSM manual, and a wrong guess
            at what one of them means would be worse than passing it through.
        days (``T``)
            Concrete age at the stage, in days. This is what drives creep and
            shrinkage; ``100y`` in the manual's examples is the end of life.
        humidity (``RH``) and temperature (``TEMP``)
            Ambient relative humidity in percent and temperature in degrees.
        steps (``NCRE``)
            How many sub-steps the creep calculation takes over the interval.

        Manual: ``csm_1.pdf`` 3.4.
        """
        new = Stage(no, action, self, days, humidity, temperature, steps, title)
        self.stages.append(new)
        return new

    def groups(
        self,
        group: "GroupLike | Sequence[GroupLike]",
        *,
        first_stage: "StageLike | None" = None,
        until: "StageLike | None" = None,
        hinge_fixed: "StageLike | None" = None,
        in_situ: "StageLike | None" = None,
        age: Number | None = None,
        shrinkage_from: Number | None = None,
        stiffness_factor: Number | None = None,
        dead_load_from: "StageLike | None" = None,
        creep_factor: Number | None = None,
        **extra: Any,
    ) -> "ConstructionStages":
        """Describe the whole life of one element group: ``GRP``.

        The same record as :meth:`Stage.activate_groups`, and the other way of
        addressing it. ``activate_groups`` hangs off a stage and says *these
        groups enter here*; this one hangs off the sequence and says
        everything about one group at once, which is how a deck with a handful
        of groups and a long timeline reads best::

            stages.groups(1, first_stage=1, hinge_fixed=103, age=7)

        **Every stage below is a** :data:`StageLike`: the handle :meth:`stage`
        returned, its number, or one of CSM's own keywords. Prefer the handle,
        so that renumbering the timeline renumbers the table with it::

            cast = stages.stage(101, "G_1")
            joined = stages.stage(103, "C_1", days=20)
            stages.groups(deck, first_stage=cast, hinge_fixed=joined, age=7)

        **One row per group.** CSM takes the last row of a group and drops the
        ones before it, those of :meth:`Stage.activate_groups` included.

        group (``NO``)
            The element group, as a handle or a number. ``"ALL"`` and ``"-"``
            are every group, which is how a first row sets the defaults. It
            drops every row above it, those of :meth:`Stage.activate_groups`
            included.
        first_stage (``ICS1``)
            The stage the group's stiffness enters at. ``99999`` is never, and
            ``"ACTU"`` is the last stage of the table.
        until (``ATIL``)
            The last stage it is active in. Falsework, and nothing else.
        hinge_fixed (``HFIX``)
            The stage the group's beam hinges close at. That is what makes a
            beam built in halves continuous, and it is the whole point of the
            two-span creep model.
        in_situ (``SITU``)
            The stage the in-situ part of a composite section is loaded at.
            Not earlier than first_stage.
        age (``T0``)
            Effective concrete age at striking, in days, at 20 degrees.
            Default 7. Creep and shrinkage both run from it.
        shrinkage_from (``TS``)
            The age shrinkage starts at, in days. Shrinkage before it is
            dropped. Both ages are every concrete's in the group, each
            counted from its own casting; :meth:`concrete_age` gives one of
            them its own.
        stiffness_factor (``FAC1``)
            Stiffness factor at the first activation.
        dead_load_from (``ICSD``)
            The stage the group's self weight enters at, if that is later than
            its stiffness.
        creep_factor (``PHIF``)
            Whether springs, beddings and half-space elements of the group
            creep with the concrete. 1.0 is yes, 0 is no.

        Manual: ``csm_1.pdf`` 3.5.
        """
        self.group_table.append(
            csm.grp(
                no=_bare(group),
                ics1=_bare(first_stage),
                atil=_bare(until),
                hfix=_bare(hinge_fixed),
                situ=_bare(in_situ),
                t0=age,
                ts=shrinkage_from,
                fac1=stiffness_factor,
                icsd=_bare(dead_load_from),
                phif=creep_factor,
                **extra,
            )
        )
        return self

    def concrete_age(
        self,
        concrete: "MaterialRef | int",
        *,
        age: Number | None = None,
        shrinkage_from: Number | None = None,
        groups: "GroupLike | Sequence[GroupLike] | None" = None,
        **extra: Any,
    ) -> "ConstructionStages":
        """Give one concrete ages of its own: ``CREP MNO``.

        :meth:`groups` gives both ages to a whole element group. A section
        cast in parts has two concretes in one group, and this sets the slab
        apart from the girder under it::

            stages.groups(girders, first_stage=made, age=3, shrinkage_from=1)
            stages.concrete_age(slab_concrete, age=1, shrinkage_from=1)

        The two shrink differently without it: CSM computes each concrete by
        itself, and starts a :class:`SectionPart` at its own stage.

        concrete (``MNO``)
            The material, as :meth:`Model.concrete` returned it.
        age (``T0``)
            Its effective age in days when it first carries load. CSM drops
            the shrinkage before it, so ``age=1, shrinkage_from=1`` keeps
            nearly all of it; but a concrete that young may be too weak for
            its first load.
        shrinkage_from (``TS``)
            The age its shrinkage starts at, in days.
        groups (``GRP``)
            The element groups it holds in. Default: all.

        Manual: ``csm_1.pdf`` 3.5 and 3.11.
        """
        if age is None and shrinkage_from is None:
            raise ValueError("give age, shrinkage_from, or both")
        self.ages.append(
            csm.crep(
                mno=concrete,
                grp=None if groups is None else _groups(groups),
                t0=age,
                ts=shrinkage_from,
                **extra,
            )
        )
        return self

    def output_beam(
        self, beam: int, *, x: Number | None = None, **extra: Any
    ) -> "ConstructionStages":
        """Print the stress history of one beam section: ``SELE BEAM``.

        A staged analysis produces one result per stage, and the interesting
        question is usually what happened at one section over the whole
        sequence. This selects that section, and AQB then prints its stresses
        stage by stage.

        x is the station along the element, in metres, so ``x=Q(0, "m")``
        is its start.

        **beam is the element number in the results database, which is not
        the number the element was declared with.** A group offsets its
        elements by its base, so the fourth beam of group 1 under
        ``group_divisor=1000`` is 1004 here. This is why it takes a number and
        not the handle :meth:`Model.beam_element` returned: with a negative
        divisor SOFiSTiK picks the bases once the mesh exists, and no handle
        written beforehand could carry the right number.

        Manual: ``csm_1.pdf`` 3.16.
        """
        self.selections.append(csm.sele(beam=beam, x=x, **extra))
        return self

    def nodes(self) -> list[Node]:
        out: list[Node] = []
        if self.dead_load is not None:
            out.append(csm.ctrl(Kw("DL"), Kw(self.dead_load)))
        if self.creep_thickness is not None:
            out.append(csm.crep(defq=Kw(self.creep_thickness)))
        out.extend(
            stage.record() for stage in sorted(self.stages, key=lambda s: s.no)
        )
        # Stable, so activations of one stage keep the order they were
        # written in, but the table reads as a timeline however many Python
        # modules contributed to it.
        out.extend(node for _, node in sorted(self.activations, key=lambda p: p[0]))
        out.extend(self.group_table)
        out.extend(self.ages)
        out.extend(self.selections)
        return out


class Stages(ModelCore):
    """CSM: the construction stages."""

    def construction_stages(
        self,
        *,
        creep_thickness: str | None = None,
        dead_load: str | None = None,
    ) -> ConstructionStages:
        """Declare the erection sequence: ``CSM``.

        Add stages to the returned handle; they land in the CSM block however
        late they are added::

            stages = model.construction_stages(creep_thickness="GRP")
            cast = stages.stage(10, "G_1", title="Cast foundation and pier")
            cast.activate_groups([foundation, pier])
            stages.stage(12, "C_1", days=15, humidity=70, temperature=10)

        creep_thickness (``CREP DEFQ``)
            How the notional thickness that governs creep and shrinkage is
            taken. ``"GRP"`` derives one value per group rather than per
            element, which is what a deck of varying thickness wants.
        dead_load (``CTRL DL``)
            Where the self weight of each stage comes from. ``"AUTO"`` takes
            it from the unit weight of the materials, so no load case has to
            carry it.

        **The block alone computes nothing.** CSM does not analyse the stages
        it is given: it writes a second deck, ``<name>_csm.dat``, beside this
        one, and that deck has to be applied. So this method also writes

        .. code-block:: text

            +apply "$(NAME)_csm.dat"

        after the CSM block, as a :class:`~bearskin.emit.Directive`. Without
        it the run is clean, every record is accepted, and no stage is
        analysed, which is the worst way for a deck to be wrong.

        Manual: ``csm_1.pdf`` 3.3 and 3.4.
        """
        stages = ConstructionStages(creep_thickness, dead_load)
        self.add("CSM", stages, group="construction_stages")
        key = ("CSM", self._runs.get("CSM", 0))
        if not self._directives.get(key):
            self.directive(
                '+apply "$(NAME)_csm.dat"',
                after="CSM",
                comment="run the stages CSM wrote",
            )
        return stages

    def stage_superposition(
        self,
        actions: "Mapping[Any, DesignState | Kw | Sequence[DesignState | Kw]]",
        *,
        title: str = "Superposition for Design",
        file: str = "maxi",
        **extra: Any,
    ) -> None:
        """Superpose the variable actions, for :meth:`stage_design`.

        The permanent actions, the prestress and the creep come out of the
        construction stages, and CSM adds them by itself. It has to be told
        which variable actions there are, and which design states each of
        them enters (``ACT TYPE FOR``)::

            model.analyse([lane_1, lane_2, warm, cold])
            model.stage_superposition({
                traffic: ["serviceability", "ultimate"],
                temperature: ["serviceability", "ultimate"],
                settlement: "serviceability",
            })
            model.stage_design("ultimate")

        The load cases of those actions are the ones :meth:`analyse`
        computed, on the finished structure. An action is the handle
        :meth:`action` returned.

        It is a CSM run of its own, after the analysis, that superposes and
        designs nothing (``DESI MAX``). file names the deck it writes,
        ``<name>_maxi.dat``, which this applies.

        Manual: ``csm_1.pdf`` 3.14 and 3.15.
        """
        if not actions:
            raise ValueError("a superposition needs at least one variable action")
        nodes: list[Node] = []
        for action, states in actions.items():
            chosen: list[Any] = (
                [states] if isinstance(states, (str, Kw)) else list(states)
            )
            if not chosen:
                raise ValueError(f"action {action!r} enters no design state")
            words = [_word(state, _DESIGN_STATES, "design state") for state in chosen]
            nodes.append(
                csm.act(_bare(action), for_=words[0] if len(words) == 1 else words)
            )
        nodes.append(csm.desi(Kw("MAX"), **extra))
        self._stage_run(nodes, title, file)

    def stage_design(
        self,
        *checks: StageCheck | Kw,
        groups: "GroupLike | Sequence[GroupLike] | None" = None,
        crack_width: float | Q | None = None,
        title: str | None = None,
        file: str | None = None,
        **extra: Any,
    ) -> None:
        """Design the staged structure: ``CSM DESI``.

        This is the design a prestressed or a composite beam needs. The
        sections change over the stages -- the duct is open, then grouted --
        so each permanent action acts on the section of its own stage, and
        the forces cannot be added up first. CSM writes an AQB run that
        knows this, and this method applies it. Give the variable actions
        to :meth:`stage_superposition` first.

        checks (``TYPE``)
            ``"ultimate"`` bending and shear; ``"minimum_reinforcement"``;
            ``"crack_width"``; ``"stress"`` in the concrete, the
            reinforcement and the tendons; ``"decompression"``;
            ``"fatigue"``; ``"accidental"``; ``"earthquake"``;
            ``"nonlinear_stress"``; and ``"standard"``, all the usual ones.
            Several checks in one call share one run. A run for each gives
            a report that is easier to read. A ``Kw`` is written as it is.
        groups (``GRPD``)
            The element groups to design. Default: all.
        crack_width (``DESI CRAC PAR1``)
            The permitted crack width in mm, for ``"crack_width"``.
        title, file
            The heading of the run, and the name of the deck CSM writes,
            ``<name>_<file>.dat``. Default: from the first check.

        extra goes to every ``DESI`` record.

        Manual: ``csm_1.pdf`` 2.12 and 3.15.
        """
        if not checks:
            raise ValueError(
                f"name at least one check: {', '.join(_STAGE_CHECKS)}"
            )
        if crack_width is not None and "crack_width" not in checks:
            raise ValueError("crack_width is for the 'crack_width' check")
        if crack_width is not None and "par1" in extra:
            raise ValueError("crack_width is par1; give one of them")
        nodes: list[Node] = []
        for check in checks:
            word = _word(check, _STAGE_CHECKS, "stage check")
            params = dict(extra)
            if check == "crack_width" and crack_width is not None:
                # PAR1 has no unit: 0.2[mm] there would be read as 0.0002.
                params["par1"] = _plain(crack_width, _TO_MM, "crack_width")
            nodes.append(csm.desi(word, **params))
        if groups is not None:
            nodes.append(csm.grpd(_groups(groups)))
        names = [c.text if isinstance(c, Kw) else c.replace("_", " ") for c in checks]
        self._stage_run(
            nodes,
            title or "Design: " + ", ".join(names),
            file or _word(checks[0], _STAGE_CHECKS, "stage check").text.lower(),
        )

    def stage_check_print(
        self, beam: int, *, x: "Number | None" = None, file: str = "chek"
    ) -> None:
        """Print the whole design of one beam section: ``DESI CHEK``.

        Every check at one section, with its stress points, short enough to
        check by hand. beam and x are as
        :meth:`ConstructionStages.output_beam` takes them. It comes after
        :meth:`stage_superposition`.

        Manual: ``csm_1.pdf`` 3.15.
        """
        self._stage_run(
            [csm.desi(Kw("CHEK")), csm.sele(beam=beam, x=x)],
            "Check print of one section", file,
        )

    def _stage_run(self, nodes: "Sequence[Node]", title: str, file: str) -> None:
        """One more CSM run, after the analysis, and the deck it writes."""
        with self.analysis(title, module="CSM"):
            # The stages are analysed before ASE; what designs them reads
            # the variable load cases ASE computes, so it comes after.
            self._follow("CSM", "ASE")
            self.add("CSM", *nodes, csm.ctrl(Kw("FILE"), Str(file)),
                     group="stage_design")
            self.directive(f'+apply "$(NAME)_{file}.dat"', after="CSM",
                           comment="run the design CSM wrote")
