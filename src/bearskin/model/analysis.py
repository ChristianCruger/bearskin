"""ASE: analysis settings, and a slab analysed as one of another thickness."""

from __future__ import annotations

from dataclasses import dataclass
from typing import (
    TYPE_CHECKING, Any, Callable, Literal, Mapping, Sequence, overload,
)

from ..settings import (
    analysis_problem,
    group_hinges,
    group_selection,
    material_curve,
)
from ..values import Kw, Str
from ._bindings import _bare, ase
from .core import ModelCore
from .handles import LoadCaseRef

if TYPE_CHECKING:
    from ..emit import Node
    from ..settings import (
        AnalysisProblem,
        GroupHinges,
        GroupSelection,
        MaterialCurve,
    )
    from ..values import Keyword, Number
    from .handles import CaseLike, GroupLike
    from .stages import Stage


# --------------------------------------------------------------------------
# ASE: a quad group analysed as a slab of another thickness
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ThicknessFactors:
    """The ``GRP`` and ``GRP2`` factors that make a quad group act thicker.

    Pass them to the two methods that name each, and keep the bedding with
    ``bedding_factor=1.0``, because ``FACB`` defaults to ``FACS``::

        f = thickness_factors(1.5)
        model.analysis_group(zone, stiffness_factor=f.stiffness,
                             bedding_factor=1.0)
        model.group_stiffness_reduction(zone, membrane=f.membrane,
                                        modulus_x=f.modulus,
                                        modulus_y=f.modulus)
    """

    stiffness: float  # GRP FACS
    membrane: float  # GRP2 QUEA
    modulus: float  # GRP2 QEMX and QEMY


def thickness_factors(ratio: float) -> ThicknessFactors:
    """The factors of a quad group that acts ``ratio`` times as thick.

    A slab of thickness ``r t`` has ``r`` times the membrane and transverse
    shear stiffness of one of thickness ``t``, and ``r**3`` times the bending
    and torsional stiffness. ASE scales them, in each local direction, as

    * membrane: ``FACS * QUEA * QEMX``
    * bending and torsion: ``FACS * QEMX * QU_M``
    * transverse shear: ``FACS * sqrt(QEMX) * QU_M``

    **No pair of** ``FACS`` **and** ``QU_M`` **gets all three right.**
    ``FACS = r`` with ``QU_M = r**2`` makes the bending ``r**3`` and the shear
    ``r**3`` too. In ``examples/bedded_footing.py``, where bending governs,
    that moved a displacement by 0.8 %, 2.307 mm against 2.325 mm; the error
    grows as shear takes a larger share. And ASE refuses ``QU_M`` beside ``QEMX`` or
    ``QEMY`` (error 666), so the answer leaves ``QU_M`` out: bending over
    shear fixes ``QEMX = QEMY = r**4``, and then ``FACS = 1 / r`` and
    ``QUEA = r**-2``. ``tests/test_bedded_footing.py`` compares a group scaled
    so against the same group meshed at the real thickness, node by node.

    ``FACS`` is not 1, so the bedding under the group changes with it unless
    ``FACB`` says ``1.0``. The self weight is not scaled: it comes from the
    loads, not from the stiffness.

    Manual: ``ase_1.pdf`` 3.11 and 3.12.
    """
    if ratio <= 0:
        raise ValueError(f"a thickness ratio is positive, not {ratio}")
    return ThicknessFactors(
        stiffness=1 / ratio, membrane=ratio**-2, modulus=ratio**4
    )


def _continued(case: Any) -> Any:
    """A primary load case: a handle, a number, or ``"continue"`` (``CONT``)."""
    return Kw("CONT") if case == "continue" else _bare(case)


class Analysis(ModelCore):
    """ASE: what to analyse, and how."""

    def analysis_system(
        self,
        problem: "AnalysisProblem | Any" = None,
        *,
        iterations: int | None = None,
        tolerance: Number | None = None,
        nonlinear_material: bool | None = None,
        post_iteration: bool | None = None,
        primary_case: "CaseLike | Literal['continue'] | None" = None,
        **extra: Any,
    ) -> None:
        """Say what kind of analysis a block runs: ``ASE SYST``.

        ::

            model.analysis_system("nonlinear", iterations=300)

        writes ``SYST PROB NONL ITER 300``.

        problem (``PROB``)
            Which non-linearities are taken into account. A bedding that
            carries no tension, or a friction limit on it, only acts in a
            ``"nonlinear"`` analysis. See
            :func:`~bearskin.settings.analysis_problem`.
        iterations (``ITER``)
            The most iterations one load case may take. Default: 90.
        tolerance (``TOL``)
            The largest residual force accepted, as a fraction of the largest
            nodal load; a negative value is an absolute force in kN.
            Default: 0.001.
        nonlinear_material (``NMAT``)
            Cracked concrete and yielding steel in the quads, and soil yield
            in the bricks. Default: off, even in a non-linear analysis.
        post_iteration (``POST``)
            Once the iteration has converged or run out, iterate again from
            the state it reached, at the same load. That lowers the residual
            forces it left, and the second sequence is printed after the
            first. Default: off.
        primary_case (``PLC``)
            The load case this analysis starts from: its displacements,
            stresses and, in a non-linear analysis of quads, its cracks. The
            loads of that case stay in equilibrium with its stresses, so the
            load case analysed here carries the **whole** load, not the
            increase over the primary case. ``"continue"`` writes
            ``PLC CONT``: the last case of the :meth:`limit_load_iteration`
            or :meth:`push_iteration` before, as a push-over wants. The
            primary case must be stored before this block reads it, so it
            comes from an earlier :meth:`analysis`.

        ``SYST`` is written at the head of its block, before any ``GRP``,
        because ASE reads it first. **A non-linear analysis takes one load
        case per block**, so a model with many combinations writes one
        :meth:`analysis` for each and calls this inside every one of them.

        Manual: ``ase_1.pdf`` 3.4, and 2.12 for the primary load case.
        """
        self._starts_from("ASE", primary_case)
        self.add(
            "ASE",
            ase.syst(
                prob=analysis_problem(problem),
                iter=iterations,
                tol=tolerance,
                nmat=None if nonlinear_material is None
                else Kw("YES" if nonlinear_material else "NO"),
                post=None if post_iteration is None else int(post_iteration),
                plc=_continued(primary_case),
                **extra,
            ),
            group="system",
            rank=-1,
        )

    def analysis_group(
        self,
        no: "GroupLike",
        *,
        use: GroupSelection | Any = None,
        stiffness_factor: Number | None = None,
        bedding_factor: Number | None = None,
        hinges: GroupHinges | Any = None,
        **extra: Any,
    ) -> None:
        """Say how one element group takes part in the analysis: ``GRP``.

        The group numbers are the ones :meth:`line` and :meth:`area` were
        given, made selectable by the ``group_divisor`` of :meth:`system`.
        A secondary group works here too, by the handle
        :meth:`secondary_group` returned, which is how an analysis is
        restricted to a selection that cuts across the mesh. Every group takes
        part by default, so a model only needs this record for a group that is
        treated differently.

        no may also be ``"all"``, which writes ``GRP -``: every group, which
        is how a record sets one property for all of them at once. Any other
        keyword goes through bare.

        use (``VAL``)
            Whether the group carries stiffness at all, and whether its results
            are printed. See :func:`~bearskin.settings.group_selection`.
        stiffness_factor (``FACS``)
            Multiplies the stiffness of every element in the group. A large
            factor is how a support is modelled without a real foundation:
            ``stiffness_factor=1e6`` makes the supporting columns effectively
            rigid, so the beam above them behaves as if it sat on knife edges.
            Second-order analysis uses the same parameter the other way, to
            divide the stiffness down by the material safety factor.
        bedding_factor (``FACB``)
            Multiplies the bedding of the group's quads and piles. It
            defaults to stiffness_factor, so a slab made stiffer with
            ``stiffness_factor`` also stiffens the soil under it unless this
            says ``1.0``. Write both where only the slab should change.
        hinges (``HING``)
            Whether beam end hinges in the group stay open (``"active"``, the
            default) or are closed as fixed connections (``"fixed"``). See
            :func:`~bearskin.settings.group_hinges`.

        Anything else ``GRP`` accepts goes through extra unchanged, most
        usefully ``plc``, the primary load case a non-linear analysis starts
        from.

        Manual: ``ase_1.pdf`` 3.11.
        """
        if hinges is not None and "hing" in extra:
            raise TypeError("give hinges or hing, not both")
        self.add(
            "ASE",
            ase.grp(
                Kw("-") if no == "all" else _bare(no),
                val=group_selection(use),
                facs=stiffness_factor,
                facb=bedding_factor,
                **({} if hinges is None else {"hing": group_hinges(hinges)}),
                **extra,
            ),
            group="analysis_groups",
        )

    def analyse_at_stage(self, stage: "Stage | int") -> None:
        """Analyse on the structure as a stage left it: ``GRP 'CSM' CS``.

        Traffic crosses the finished bridge, not the bridge and its falsework.
        Without this an analysis after the construction stages takes every
        group, the temporary supports a stage removed among them::

            model.analyse_at_stage(opening)
            model.analyse([traffic])

        stage is the handle :meth:`ConstructionStages.stage` returned, or its
        number. It sets which groups act, and the section and the tendons
        each has.

        Manual: ``ase_1.pdf`` 3.11.
        """
        number = stage if isinstance(stage, int) else stage.no
        self.add("ASE", ase.grp(Str("CSM"), cs=number),
                 group="analysis_groups")

    def group_stiffness_reduction(
        self,
        group: "GroupLike",
        *,
        membrane: Number | None = None,
        modulus_x: Number | None = None,
        modulus_y: Number | None = None,
        bending: Number | None = None,
        **extra: Any,
    ) -> None:
        """Change the stiffness of a quad group for one analysis: ``GRP2``.

        Concrete that has cracked is softer than the gross section the mesh was
        built from, and a restraint effect -- temperature, creep, shrinkage,
        settlement -- is proportional to stiffness, so an uncracked deck
        attracts restraint moments no real deck ever sees. The usual answer is
        to run those load cases again against a reduced stiffness. The same
        record makes a group *stiffer*, which is how a slab of one thickness
        is analysed as a slab of another.

        membrane (``QUEA``)
            Factor on the membrane (E·A) stiffness of every quad in the group.
        bending (``QU_M``)
            Factor on the bending stiffness -- ``mxx``, ``myy``, ``mxy`` and
            the transverse shear -- with the membrane stiffness left as it is.
        modulus_x (``QEMX``), modulus_y (``QEMY``)
            Factors on the elastic modulus in the local x and y direction
            alone. **These are not bending and membrane**: each scales both
            the membrane and the bending stiffness in its direction, and the
            transverse shear by its square root, which is what an orthotropic
            deck wants, for example ``modulus_x=0.4`` for the temperature cases.

        All four multiply ``GRP FACS``. ASE refuses bending beside
        modulus_x or modulus_y (error 666), and so does this method.

        **A slab** ``r`` **times thicker is not** ``stiffness_factor=r`` **with**
        ``bending=r**2``: ``QU_M`` acts on the transverse shear as well, which
        then grows with ``r**3`` instead of ``r``. :func:`thickness_factors`
        works out the factors that get membrane, bending and shear right
        together.

        This applies to the analysis that writes it and, per the manual, to
        later ASE runs that write no ``GRP2`` of their own.

        Manual: ``ase_1.pdf`` 3.12.
        """
        if bending is not None and (modulus_x is not None or modulus_y is not None):
            raise TypeError(
                "ASE refuses GRP2 QU_M beside QEMX or QEMY (error 666); give "
                "bending, or modulus_x and modulus_y, not both"
            )
        self.add(
            "ASE",
            ase.grp2(
                _bare(group),
                quea=membrane,
                qemx=modulus_x,
                qemy=modulus_y,
                qu_m=bending,
                **extra,
            ),
            group="stiffness_reduction",
        )

    def buckling_analysis(
        self,
        *,
        primary_case: Any,
        modes: int = 1,
        first_case: int | None = None,
        axial_factor: float = 0.0,
        **extra: Any,
    ) -> None:
        """Find the linear buckling modes of a loaded system: ``SYST`` + ``EIGE``.

        The eigenvalue is the factor by which the primary load case has to be
        multiplied to buckle the structure, so it is read directly as a
        stability safety factor. It says nothing about the imperfections or the
        material non-linearity a real second-order check needs; it is the
        screening step that says whether one is required.

        primary_case (``PLC``)
            The load case whose axial force stiffens (or softens) the system.
            A slender pier is checked against the case that compresses it most.
        modes (``NEIG``)
            How many buckling modes to extract. Ten is common: the first mode
            is often a local one in a part of the model nobody is asking about.
        first_case (``LC``)
            The load case number the first mode is stored under; the rest
            follow it. Keep it clear of the analysis cases, for example from 1000 upwards.
        axial_factor (``FACV``)
            Factor on the primary case's deformations. 0.0 buckles the
            undeformed system, which is what a linear analysis means.

        **Put it in a block of its own**, with :meth:`Model.analysis`::

            model.analyse([dead])
            with model.analysis("Buckling Eigenvalues"):
                model.buckling_analysis(primary_case=dead, modes=10,
                                        first_case=1000)

        The primary case has to be stored before ``SYST PLC`` reads it, and a
        module reads its records once, so the run that computes it and the run
        that buckles it are two blocks. In one block SOFiSTiK reports *Primary
        loadcase 1 group 0 not stored or incompatible*.

        ``SYST`` and ``EIGE`` are written at the two ends of the block, as
        ASE requires and as the reference deck writes them: ``SYST`` before
        any ``GRP`` or ``GRP2``, ``EIGE`` after them. So the group records may
        be declared in whatever order reads best.

        Manual: ``ase_1.pdf`` 3.4 and 3.18.
        """
        self._starts_from("ASE", primary_case)
        self.add(
            "ASE",
            ase.syst(plc=primary_case, facv=axial_factor),
            group="buckling_system",
            caption="Linear buckling",
            rank=-1,
        )
        self.add(
            "ASE",
            ase.eige(
                neig=modes,
                etyp=Kw("BUCK"),
                lc=first_case,
                lmin=Kw("AUTO"),
                **extra,
            ),
            group="buckling_modes",
            rank=1,
        )

    def limit_load_iteration(
        self,
        steps: int | None = None,
        *,
        start_factor: Number | None = None,
        first_step: Number | None = None,
        progression: Number | None = None,
        end_factor: Number | None = None,
        accuracy: float | None = None,
        **extra: Any,
    ) -> None:
        """Raise the load step by step until the structure fails: ``ULTI``.

        The load case that follows is analysed at start_factor, then at
        start_factor + first_step, and on, one new load case per step,
        numbered up from the first. A step that does not converge is
        halved and tried again, so the factor closes in on the last one at
        which equilibrium exists: the ultimate load, as a multiple of the
        load case. Put it in a block of its own, with the non-linearity
        that fails::

            with model.analysis("Limit Load Iteration"):
                model.limit_load_iteration(30, accuracy=0.0001)
                model.analysis_system("third_order")
                model.analyse_case(101, of=[axial, imperfection])

        steps (``STEP``)
            The most analyses, converged or not. Default: 5.
        start_factor (``FAK1``)
            The factor of the first. It replaces any ``LC FACT``.
            Default: 1.
        first_step (``DFAK``)
            The first increase of the factor. Default: 1.
        progression (``PRO``)
            Each later increase is the one before times this. Default: 1.5.
        end_factor (``FAKE``)
            Stop at this factor.
        accuracy
            Stop once two successive factors differ by less than this
            fraction of the factor: ``0.005`` is 0.5 %, the default. It is
            ``FAKE`` written negative, which is how CADINP says a fraction
            rather than a factor, so give one of the two.

        The iteration stops at whichever comes first. **A factor printed
        as not convergent is not a result**, and its deformations can be
        anything; read the last convergent one. The parameters this does
        not name -- ``DL``, ``PRIM``, ``DMIN``, ``SLOW`` and the strain
        limits -- go through extra.

        Manual: ``ase_1.pdf`` 3.7.
        """
        if end_factor is not None and accuracy is not None:
            raise TypeError(
                "ULTI FAKE is an end factor or an accuracy; give end_factor "
                "or accuracy, not both"
            )
        if accuracy is not None and accuracy <= 0:
            raise ValueError(f"an accuracy is a positive fraction, not {accuracy}")
        self.add(
            "ASE",
            ase.ulti(
                *([] if steps is None else [steps]),
                fak1=start_factor,
                fake=-accuracy if accuracy is not None else end_factor,
                dfak=first_step,
                pro=progression,
                **extra,
            ),
            group="limit_load",
            rank=-1,
        )

    def designed_reinforcement(
        self,
        distribution: int,
        *,
        factor: Number | None = None,
        stored_as: int | None = None,
        steel_stress_limit: Number | None = None,
        **extra: Any,
    ) -> None:
        """Analyse cracked quads with the reinforcement a design found: ``REIQ``.

        ::

            with model.analysis("Non-linear SLS"):
                model.analysis_system("nonlinear", nonlinear_material=True)
                model.designed_reinforcement(1)
                model.material_curves("serviceability")
                model.analyse_case(101, of=[load])

        distribution (``LCR``)
            The reinforcement distribution a BEMESS design stored, the number
            its ``CTRL LCR`` gave it.
        factor (``FACT``)
            A factor on that reinforcement. Default: 1.
        stored_as (``LCRS``)
            The distribution the reinforcement ASE actually used is stored
            under, for a graphical check. Default: 99.
        steel_stress_limit (``CHKR``)
            A steel stress, N/mm2, above which ASE adds reinforcement during
            the iteration, and then ends with an error that says so.

        The minimum reinforcement of BEMESS ``PARA`` applies with or without
        this record, and so do its cover, bar diameter and directions.

        **The block is written after the BEMESS design blocks**, because it
        reads what they stored, while canonical order puts ASE before
        BEMESS. ``Model`` derives that from this call, so it must be inside a
        :meth:`analysis` of its own; the first ASE block, which the design
        itself usually reads, stays where it is.

        A block that starts from this one -- ``primary_case=`` its case, or
        ``"continue"`` -- moves with it, because ASE needs the primary case
        stored first (error 2074). **It does not inherit the reinforcement**:
        in ``tests/test_steel_fibre_design.py`` a step that starts from the
        designed case without its own ``REIQ`` fails (errors 350 and 353). A
        step that needs the design calls this again.

        Manual: ``ase_1.pdf`` 3.18.
        """
        self._follow("ASE", "BEMESS")
        self.add(
            "ASE",
            ase.reiq(lcr=distribution, fact=factor, lcrs=stored_as,
                     chkr=steel_stress_limit, **extra),
            group="system",
            rank=-1,
        )

    def material_curves(
        self,
        curve: "MaterialCurve | Keyword",
        *,
        reinforcement: "MaterialCurve | Keyword | None" = None,
        beams: "Keyword | None" = None,
        **extra: Any,
    ) -> None:
        """Say which stress-strain curves a non-linear analysis uses: ``NSTR``.

        ::

            model.material_curves("ultimate_design")

        writes ``NSTR KSV ULD``: the ultimate curves of AQUA, divided by the
        material safety factors.

        curve (``KSV``)
            The curve of the quads, beams, trusses, cables and springs. See
            :func:`~bearskin.settings.material_curve`. A quad of concrete
            needs ``SYST NMAT YES`` as well: :meth:`analysis_system` with
            ``nonlinear_material=True``.
        reinforcement (``KSB``)
            The curve of the reinforcement of a beam, where it differs from
            curve. A quad always takes curve, tension stiffening included.
        beams (``KMOD``)
            The non-linearity of the beam elements, as AQB names it: ``S0``
            linear; ``S1``, ``SN``, ``K1``, ``KN`` and the rest non-linear,
            through an internal AQB analysis. It is passed through bare,
            because its vocabulary is AQB's.

        **A quad of concrete cracks without NSTR too**, on the
        serviceability curve: in ``examples/steel_fibre_concrete.py`` the
        strip deflects 17.92 mm with no ``NSTR``, with ``NSTR KSV SL`` and
        with a bare ``NSTR`` alike, and 25.49 mm with ``NSTR KSV ULD``. The
        manual says a bare ``NSTR`` means ``ULD``, and for these quads it
        does not. So curve is required here, and the curve an analysis
        uses is always written down. The rest of ``NSTR`` (``KMIN``,
        ``KMAX``, ``ALPH``, ``FMAX`` ...) is for beams, and goes through
        extra.

        It is written with ``SYST``, at the head of its block. A non-linear
        analysis is one load case per block, so each block that needs it
        calls this, as it calls :meth:`analysis_system`.

        Manual: ``ase_1.pdf`` 3.41 and 3.42.
        """
        self.add(
            "ASE",
            ase.nstr(
                kmod=_bare(beams),
                ksv=material_curve(curve),
                ksb=material_curve(reinforcement),
                **extra,
            ),
            group="system",
            rank=-1,
        )

    def push_iteration(
        self,
        steps: int | None = None,
        *,
        first_step: Number | None = None,
        continue_from: "Literal['limit_load', 'push'] | CaseLike" = "limit_load",
        **extra: Any,
    ) -> None:
        """Push a structure on past its limit load, by displacement: ``PUSH``.

        A :meth:`limit_load_iteration` raises the load until a step does not
        converge. A push-over starts from its last step and raises the
        *displacement* instead, by a factor on the deformation of that step,
        and lets the load factor follow, down as well as up. That is how an
        analysis gets onto a plateau and past a local failure. It is a block
        of its own, after the limit load::

            with model.analysis("Limit load"):
                model.limit_load_iteration(14, start_factor=0.1)
                model.analysis_system("nonlinear", nonlinear_material=True)
                model.material_curves("ultimate_design")
                model.analyse_case(101, of=[load])
            with model.analysis("Push over"):
                model.push_iteration(4, first_step=0.2)
                model.analysis_system("nonlinear", nonlinear_material=True,
                                      primary_case="continue")
                model.material_curves("ultimate_design")
                model.analyse_case("continue", of=[load])

        steps (``N``)
            How many push steps. Default: 1.
        first_step (``FDL``)
            The first increase of the deformation, as a fraction of the
            deformation it starts from: 0.3 tries for 30 % more.
            Default: 0.2.
        continue_from (``CONT``)
            The load case to start from. ``"limit_load"`` (``ULTI``, the
            default) is the last step of the limit load iteration before;
            ``"push"`` (``PUSH``) the last step of a push-over before; a
            load case handle or number is that case.

        **A push step is not checked for equilibrium.** ASE does not demand
        that the residual forces converge, so a step is a result only where
        they did. Read the table *Statistic nonlinear effects* at the end,
        which also lists the strain limits a push ignores. ``PRIM`` and
        ``NNO`` go through extra.

        The cases it writes are numbered on from the case it continues,
        which is what ``LC CONT`` says. So the analysis takes
        ``primary_case="continue"`` and ``analyse_case("continue", ...)``.

        Manual: ``ase_1.pdf`` 3.8.
        """
        start: Any
        if continue_from == "limit_load":
            start = Kw("ULTI")
        elif continue_from == "push":
            start = Kw("PUSH")
        else:
            start = _bare(continue_from)
        self.add(
            "ASE",
            ase.push(n=steps, fdl=first_step, cont=start, **extra),
            group="limit_load",
            rank=-1,
        )

    def load_steps(
        self,
        first: int,
        *,
        of: "Mapping[Any, float] | Sequence[Any]",
        factors: Sequence[float],
        title: str = "Load step",
        problem: "AnalysisProblem | Any" = "nonlinear",
        nonlinear_material: bool | None = True,
        iterations: int | None = None,
        tolerance: "Number | None" = None,
        primary_case: "CaseLike | None" = None,
        each: "Callable[[], object] | None" = None,
        chained: bool = True,
    ) -> list[LoadCaseRef]:
        """Raise a load in steps, each step a non-linear analysis of its own.

        ::

            steps = model.load_steps(
                101, of={wheel: 1.0}, factors=[0.5, 1.0, 1.5, 2.0],
                each=lambda: model.material_curves("serviceability"),
            )

        writes four ASE analyses, of cases 101 to 104, and stores every one.
        Step 1 starts from nothing, or from primary_case. Each later step
        starts from the one before it, ``SYST PLC``, so a crack that opened
        in one step is there in the next.

        first
            The load case number of the first step. The steps count up from
            it, one each.
        of
            The loading at factor 1: a mapping from load case to factor, or
            a list of load cases, each at 1. Every step writes one ``LCC``
            per case.
        factors
            The load factor of each step. Each is the **whole** load, not an
            increase, and the step prints the total displacements.

            Each step after the first copies every case twice. ``LCC ...
            FACT f(i-1) PLC YES`` repeats the loads of the step before, which
            ASE needs to keep the primary stresses in equilibrium, without
            its temperature and strain loads, which those stresses hold
            already. ``LCC ... FACT f(i)-f(i-1)`` adds the increase, of both
            kinds. Copied in full with ``PLC NEW``, a temperature gradient
            held at one factor deflected the fibre strip 0.90, 1.81 and
            2.79 mm in three steps; so it deflects 0.90 mm in each. The step
            from 0.5 to 1.0 reaches the full gradient's 0.90 mm, and the
            wheel load at 0.9 still gives 25.38 mm against 25.49 mm in one
            go. ``LC FACT`` would not do: ASE does not scale a temperature
            load with it.
        title
            Each step's title, with its factor after it: ``Load step 1.5``.
        problem, nonlinear_material, iterations, tolerance
            The ``SYST`` of every step. See :meth:`analysis_system`.
            nonlinear_material is ``True`` unless given: the steps exist for
            the cracking of the quads.
        each
            Called inside every step's analysis, after its ``SYST``, to
            write what every block needs and this method does not know:
            :meth:`material_curves`, ``model.ase.control(...)``. A
            non-linear analysis is one load case per block, so those are
            written once per step.
        chained
            Read the steps after the first in one start of ASE, as
            :meth:`analysis` describes. The first step always opens a block
            of its own.

        It returns the handles of the steps, in order. **A step that does
        not converge is still stored**, and the next step starts from it.
        ASE reports warning 191 for it, and :class:`~bearskin.run.Result`
        carries the warning. A :meth:`limit_load_iteration` halves a step
        that fails instead, and so closes in on the limit load, but it
        chooses the factors itself.

        Manual: ``ase_1.pdf`` 2.12, 3.4 and 3.33.
        """
        if not factors:
            raise ValueError("load_steps needs at least one factor")
        base: dict[Any, float] = (
            dict(of) if isinstance(of, Mapping) else {case: 1.0 for case in of}
        )
        if not base:
            raise ValueError("load_steps needs at least one load case in of")
        steps: list[LoadCaseRef] = []
        previous: Any = primary_case
        last: float | None = None
        for index, factor in enumerate(factors):
            label = f"{title} {factor:g}"
            if last is None:
                kept: dict[Any, float] = {}
                added = {case: factor * part for case, part in base.items()}
            else:
                kept = {case: last * part for case, part in base.items()}
                added = {
                    case: (factor - last) * part
                    for case, part in base.items() if factor != last
                }
            with self.analysis(label, chained=chained and index > 0):
                self.analysis_system(
                    problem,
                    iterations=iterations,
                    tolerance=tolerance,
                    nonlinear_material=nonlinear_material,
                    primary_case=previous,
                )
                if each is not None:
                    each()
                step = self.analyse_case(
                    first + index, of=added, repeated=kept or None, title=label,
                )
            steps.append(step)
            previous = step
            last = factor
        return steps

    def analyse(self, cases: Any = None) -> None:
        """Run the analysis over the given load cases, or over all of them."""
        self.add("ASE", ase.lc(Kw("ALL") if cases is None else cases), group="analyse")

    @overload
    def analyse_case(
        self,
        no: int,
        *,
        of: Any = None,
        title: str = "",
        factor: Number | None = None,
        dead_load_factor: Number | None = None,
        held: Any = None,
        repeated: Any = None,
        **extra: Any,
    ) -> LoadCaseRef: ...

    @overload
    def analyse_case(
        self,
        no: Literal["continue"],
        *,
        of: Any = None,
        title: str = "",
        factor: Number | None = None,
        dead_load_factor: Number | None = None,
        held: Any = None,
        repeated: Any = None,
        **extra: Any,
    ) -> None: ...

    def analyse_case(
        self,
        no: "int | Literal['continue']",
        *,
        of: Any = None,
        title: str = "",
        factor: Number | None = None,
        dead_load_factor: Number | None = None,
        held: Any = None,
        repeated: Any = None,
        **extra: Any,
    ) -> LoadCaseRef | None:
        """Compute one load case built out of others: ``LC`` plus ``LCC``.

        :meth:`analyse` computes the load cases SOFILOAD declared, one result
        for each. This computes a *new* one, numbered here, whose loading is
        the sum of the cases named at of::

            base = model.analyse_case(1, of=[axial, shear], title="Base state")
            with model.analysis("Buckling factor"):
                model.buckling_analysis(primary_case=base, modes=5)

        That is how a buckling run gets a single primary load case out of
        several component loadings: ``SYST PLC`` takes one number, and the
        state the structure buckles from is usually the whole of them.

        no (``LC NO``)
            The number the result is stored under. It shares the numbering of
            the SOFILOAD cases, so keep it clear of them. ``"continue"``
            writes ``LC CONT``: the cases of a :meth:`push_iteration` are
            numbered on from the case it continues, so there is no number to
            give, and no handle comes back.
        of (``LCC NO``)
            The load cases whose loading is copied in, as handles or numbers.
            One ``LCC`` record carries the lot. Leave it out where the only
            loading is the self weight below, and no ``LCC`` is written.

            A mapping from case to factor gives each case a factor of its
            own, one ``LCC`` each, in the mapping's order. That is how a
            combination of unit load cases is built::

                model.analyse_case(1001, of={axial: 13.27, moment: -2.34})

        factor (``LCC FACT``)
            One factor on all of them, where of is a list.
        dead_load_factor (``LC FACD``)
            Self weight, on top of the copied loads. The copied cases should
            not carry it themselves.
        held (``LCC ... ULTI OFF``)
            Load cases a :meth:`limit_load_iteration` or a
            :meth:`push_iteration` keeps at their factor, while it raises
            those in of: the self weight under a wheel load that is raised
            to failure. A list, or a mapping from case to factor, as of is.
            Every case in of is raised, which is ``ULTI YES``, the default.
        repeated (``LCC ... PLC YES``)
            The loads of the primary case, given again. A case started from
            a primary case (``SYST PLC``) must repeat its real loads, or the
            primary stresses push the structure back; but a temperature or
            strain load is already in those stresses, and copied again with
            ASE's default ``PLC NEW`` it acts twice. ``PLC YES`` copies the
            real loads and leaves the temperature and strain loads out. A
            list, or a mapping from case to factor, as of is.
            :meth:`load_steps` uses it for every step after the first.

        The handle it returns renders as the number, so nothing downstream has
        to repeat it.

        Manual: ``ase_1.pdf`` 3.33 and 3.34.
        """
        ref = None if no == "continue" else LoadCaseRef(no)
        self._computed("ASE", no)
        records: list[Node] = [
            ase.lc(Kw("CONT") if ref is None else ref, facd=dead_load_factor,
                   titl=Str(title) if title else None, **extra)
        ]
        if isinstance(of, Mapping):
            if factor is not None:
                raise TypeError("give the factors in of, or one factor, not both")
            records.extend(
                ase.lcc(case, fact=part, _indent=2) for case, part in of.items()
            )
        elif of is not None and of != []:
            records.append(ase.lcc(of, fact=factor, _indent=2))
        if isinstance(held, Mapping):
            records.extend(
                ase.lcc(case, fact=part, ulti=Kw("OFF"), _indent=2)
                for case, part in held.items()
            )
        elif held is not None and held != []:
            records.append(ase.lcc(held, ulti=Kw("OFF"), _indent=2))
        if isinstance(repeated, Mapping):
            records.extend(
                ase.lcc(case, fact=part, plc=Kw("YES"), _indent=2)
                for case, part in repeated.items()
            )
        elif repeated is not None and repeated != []:
            records.append(ase.lcc(repeated, plc=Kw("YES"), _indent=2))
        self.add("ASE", *records, group=("analyse_case", no), caption=None)
        return ref
