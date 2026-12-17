"""The part of :class:`~bearskin.model.Model` every module section builds on."""

from __future__ import annotations

import warnings
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from ..check import CheckError, check as check_deck
from ..emit import Blank, Block, Comment, Deck, Directive, Record
from ..settings import _mesh, gravity_direction, system_type
from ..values import Kw, Q, Var, render_value
from ._bindings import _binding, aqua, sofimsha, sofimshc
from .handles import SPACES, Ids, _Numbers
from .layout import (
    _MISSING,
    CANONICAL_ORDER,
    DEFAULT_TITLES,
    ELEMENTS_TITLE,
    INTERPOLATION_RUN,
    INTERPOLATION_TITLE,
    MESH_MODULES,
    PARAMETER_RUN,
    BlockPlan,
    Entry,
    _Analysis,
    _caller,
    _expand,
    _open_block,
    _Parent,
    _statements,
    _writes,
)

if TYPE_CHECKING:
    from ..cdb import Database
    from ..check import Problem
    from ..emit import Node
    from ..run import Result
    from ..values import Keyword


def _quantity(value: Any, unit: str) -> Any:
    """A number with a default CADINP unit, unless it already renders itself.

    A plain number gets the unit suffix. A value that renders itself -- a
    :class:`~bearskin.values.Q` in another unit, a ``Var``, an expression --
    is passed through, because wrapping it again would write the Python
    repr into the deck.
    """
    if value is None or hasattr(value, "render"):
        return value
    return Q(value, unit)


def _plain(value: Any, units: "Mapping[str, float]", what: str) -> Any:
    """A bare number, for a parameter SOFiSTiK declares without a unit.

    A unit suffix there is not harmless: CADINP converts the number to its
    base unit and the module reads the result in its own, so a
    :class:`~bearskin.values.Q` is converted here. units are the ones it may
    have, and what to multiply each by.
    """
    if not isinstance(value, Q):
        return value
    factor = units.get(value.unit.strip())
    if factor is None:
        raise ValueError(
            f"{what} is in one of {', '.join(units)}, not {value.unit!r}"
        )
    return round(value.value * factor, 9)


#: What :func:`_plain` multiplies a length by to give mm, a force to give kN
#: and a stress to give N/mm2.
_TO_MM = {"mm": 1, "cm": 10, "m": 1000}
_TO_KN = {"kN": 1, "N": 0.001, "MN": 1000}
_TO_N_PER_MM2 = {"N/mm2": 1, "MPa": 1, "kN/m2": 0.001, "kPa": 0.001,
                 "kN/cm2": 10, "MN/m2": 1, "GPa": 1000, "kN/mm2": 1000}


def _millimetres(value: Any) -> Any:
    """A length in millimetres, unless it already says what it is."""
    return _quantity(value, "mm")


class ModelCore:
    """What every module section of :class:`~bearskin.model.Model` builds on.

    It holds the declarations and the object numbers, and turns them into a
    deck. The methods that declare something live in one class per module
    section, each a subclass of this one, and ``Model`` inherits them all.
    """

    def __init__(self, *, header: str | None = None, trace: bool = True) -> None:
        self.ids = Ids()
        self.header = header
        self.trace = trace
        self._entries: list[Entry] = []
        self._plans: dict[tuple[str, int], BlockPlan] = {}
        #: The block each module is writing into now, by module name. It is 0
        #: until :meth:`analysis` opens another one.
        self._runs: dict[str, int] = {}
        #: How many blocks each module has opened, so the next one is new.
        self._opened: dict[str, int] = {}
        #: Directives to write after a given block, keyed by ``(module, run)``.
        self._directives: dict[tuple[str, int], list[Directive]] = {}
        #: Blocks that read what another module's blocks computed, and so
        #: are written after the last of them. See :meth:`_follow`.
        self._follows: dict[tuple[str, int], str] = {}
        #: The primary load case each block starts from, and the block that
        #: computes each load case, so a block that starts from a moved one
        #: moves with it. See :meth:`_starts_from`.
        self._primaries: dict[tuple[str, int], Any] = {}
        self._computes: dict[int, tuple[str, int]] = {}
        #: The records a sub-record may bind to, by their handle. See
        #: :class:`_Parent`.
        self._parents: dict[Any, _Parent] = {}
        #: The ``SYST`` record of :meth:`system`. Which mesher's block it
        #: belongs in is known only once the model is complete. See
        #: :meth:`_placed`.
        self._system: Record | None = None
        #: ``element_shape`` given without ``meshing``: added to the meshing
        #: mode :meth:`_placed` derives.
        self._element_shape: str | None = None
        self._interpolated = False
        #: The SOFiMSHA element group that is open, as CADINP spells
        #: it. "*" is none: each element carries its own group number.
        self._open_group = "*"

    # -- object numbers --------------------------------------------------
    def numbers_from(self, **spaces: int) -> _Numbers:
        """Allocate the next object numbers in each name space from there on.

        A bridge model gives each subsystem its own block of numbers -- deck
        areas from 1000, piers from 13000, abutments from 3000, traffic load
        cases from 1000, combinations from 30000 -- so that a number says
        which part of the structure it belongs to. Written by hand that means
        typing every number out; here it is one call, and the handles still
        carry the numbers::

            model.numbers_from(point=13000, line=13000)
            head = model.point(x=0, y=0, z=8.4)      # SPT 13000

        The return value undoes it, so a block of the script can borrow a
        range without the rest of the model knowing::

            with model.numbers_from(point=13000, line=13000):
                piers.build(model)                   # pier numbers only
            deck = model.point(x=0, y=0, z=0)        # back where it was

        which is what makes a model split over Python modules work: the
        submodule declares geometry and the file assembling the model decides
        where its numbers land.

        A name space that :data:`SPACES` does not list is an error rather than
        a counter nobody reads. `no=` on the individual methods is still there
        for one exact number.
        """
        unknown = [space for space in spaces if space not in SPACES]
        if unknown:
            # Check every name before moving any counter, so a typo in the
            # second argument does not leave the first one applied.
            raise ValueError(
                f"unknown name space {', '.join(repr(s) for s in unknown)}; "
                f"expected one of {', '.join(SPACES)}"
            )
        previous = {space: self.ids.cursor(space) for space in spaces}
        for space, start in spaces.items():
            self.ids.start(space, start)
        return _Numbers(self.ids, previous)

    # -- layout ----------------------------------------------------------
    def block(
        self,
        module: str,
        title: str | None = None,
        *,
        comment: str | None = None,
        pad_top: bool = False,
        pad_bottom: bool = False,
    ) -> BlockPlan:
        """Override the layout of one block. Defaults cover the usual case."""
        module = module.upper()
        plan = BlockPlan(
            module,
            title,
            comment,
            pad_top,
            pad_bottom,
        )
        self._plans[(module, self._runs.get(module, 0))] = plan
        return plan

    def analysis(
        self,
        title: str | None = None,
        *,
        module: str = "ASE",
        comment: str | None = None,
        chained: bool = False,
    ) -> _Analysis:
        """Open a second block of one module, for a second analysis.

        A model script must never write block structure, so it cannot ask for
        a ``+PROG`` block. It can say that what follows is a *separate
        analysis*, which is a statement about the model, and ``Model`` derives
        the block from that::

            model.analyse([dead, traffic])            # one +PROG ASE
            with model.analysis("Buckling Eigenvalues"):
                model.analysis_group(1, stiffness_factor=1)
                model.group_stiffness_reduction(deck, modulus_x=0.4)
                model.buckling_analysis(primary_case=dead, modes=10,
                                        first_case=1000)

        Two analyses need two blocks because a module reads its own records
        once. A linear buckling run starts from a load case that another run
        computed, so ``SYST PLC`` has to be read after that run finished;
        written into the one block SOFiSTiK reports *Primary loadcase 1 group
        0 not stored or incompatible*. The same holds for a cracked-stiffness
        run, or any second pass over a system the first pass changed.

        title
            The ``HEAD`` title of the new block. Defaults to the module's.
        module
            Which module gets the extra block. ``"ASE"`` is the only one a
            workflow here has needed; the mechanism is not ASE's.
        chained
            Read this analysis in the same program start as the analysis
            before it: its records follow an ``END`` inside that analysis's
            block, and its title becomes a ``$`` comment there. The module
            still reads each analysis's records on their own, as it reads
            two blocks, but it starts once. ASE takes about two seconds to
            start, so a foundation with a hundred non-linear combinations,
            one analysis each, runs in half the time chained. The analysis
            before must be of the same module, with no directive after it.

        The return value is a context manager, and it yields the new block's
        :class:`BlockPlan`. Declarations of *other* modules inside the ``with``
        are untouched: only the module named is redirected.
        """
        module = module.upper()
        run = self._opened.get(module, 0) + 1
        self._opened[module] = run
        plan = BlockPlan(
            module,
            title,
            comment,
            chained=chained,
        )
        self._plans[(module, run)] = plan
        return _Analysis(self, module, run, plan)

    def directive(
        self,
        text: str,
        *,
        after: str,
        comment: str | None = None,
        run: int | None = None,
    ) -> None:
        """Write a preprocessor line between blocks: ``+apply``, ``+sys``.

        This is the escape hatch of :class:`~bearskin.emit.Directive`, the way
        :meth:`raw` is the escape hatch of a record. ``after`` names the module
        whose block the line follows.

        A model should not normally need it: ``+apply`` for the construction
        stages is derived by :meth:`construction_stages`.
        """
        after = after.upper()
        key = (after, self._runs.get(after, 0) if run is None else run)
        self._directives.setdefault(key, []).append(Directive(text, comment))

    def add(
        self,
        module: str,
        *nodes: Any,
        group: object | None = None,
        caption: str | None = None,
        rank: int = 0,
    ) -> None:
        """Place records in a module's block.

        This is the way out of the model and into layer 2: anything the model
        does not cover goes through here and still lands in the right block.
        Entries sharing a ``group`` form one section; without a group each call
        is its own section.

        ``rank`` moves a section within its block, low first, for the records
        CADINP will not read in declaration order. See :class:`Entry`.
        """
        key = object() if group is None else group
        source = _caller() if self.trace else None
        module = module.upper()
        run = self._runs.get(module, 0)
        for node in nodes:
            self._entries.append(
                Entry(module, key, caption, node, source, run, rank)
            )
            caption = None  # only the first record of a section carries it

    def _add_parent(
        self, module: str, ref: Any, node: Any, *, group: object, caption: str | None
    ) -> None:
        """Place a record that sub-records may later bind to, by ref."""
        holder = _Parent(node)
        self._parents[ref] = holder
        self.add(module, holder, group=group, caption=caption)

    def _attach(self, parent: Any, node: Node, what: str, kinds: str) -> None:
        """Write a sub-record after its parent, wherever the parent is.

        parent is a handle this model handed out. An :class:`Area` or a
        :class:`Section` carries its ref, and is looked up by it.
        """
        holder = self._parents.get(getattr(parent, "ref", parent))
        if holder is None:
            raise TypeError(
                f"{what} binds to a {kinds} this model declared, not {parent!r}"
            )
        holder.children.append(node)

    def _add_parameters(
        self, *nodes: Any, group: object, caption: str | None
    ) -> None:
        """Place BEMESS design parameters in their own block. See PARAMETER_RUN."""
        self._plans.setdefault(
            ("BEMESS", PARAMETER_RUN), BlockPlan("BEMESS", "Design Parameters")
        )
        previous = self._runs.get("BEMESS", 0)
        self._runs["BEMESS"] = PARAMETER_RUN
        try:
            self.add("BEMESS", *nodes, group=group, caption=caption)
        finally:
            self._runs["BEMESS"] = previous

    def raw(self, module: str, text: str, *, group: object | None = None) -> None:
        """Place verbatim CADINP text in a module's block."""
        self.add(module, Record(text, ()), group=group)

    def deck(self) -> Deck:
        """Build the deck. Call it once, at the end."""
        deck = Deck(header=self.header, trace=self.trace)
        previous: tuple[tuple[str, int], Block] | None = None
        entries = self._placed()
        for key in self._block_order(entries):
            module, _ = key
            plan = self._plans.get(key) or BlockPlan(module)
            if plan.title is None:
                plan = replace(plan, title=self._default_title(module, entries))
            if plan.chained:
                block = self._chain(key, plan, previous, entries)
            else:
                comment = plan.comment if plan.comment is not None else plan.title or None
                block = Block(module, plan.title or "", comment=comment)
                block.source = self._source(key, entries)
                block.body = self._body(key, plan, entries)
                deck.add(block)
            deck.add(*self._directives.get(key, ()))
            previous = (key, block)
        for module, run in self._directives:
            if not any(e.module == module and e.run == run for e in entries):
                raise ValueError(
                    f"a directive follows {module}, and this model writes no "
                    f"such block"
                )
        return deck

    def _chain(self, key: tuple[str, int], plan: BlockPlan,
               previous: "tuple[tuple[str, int], Block] | None",
               entries: list[Entry]) -> Block:
        """Append a chained analysis to the block before it, after an END."""
        if (previous is None or previous[0][0] != key[0]
                or self._directives.get(previous[0])):
            raise ValueError(
                f"{key[0]} analysis {plan.title!r} is chained, but the block "
                f"before it is not a {key[0]} analysis with nothing after it"
            )
        block = previous[1]
        block.add(Record("END", ()))
        # The block's trace names the first analysis; a message from this one
        # must find its own, the nearest trace above it. See run.TRACE_PREFIX.
        source = self._source(key, entries)
        if self.trace and source:
            block.add(Comment(f"generated by {source}"))
        if plan.title:
            block.add(Comment(plan.title))
        block.add(*self._body(key, plan, entries))
        return block

    def check(self, *, include_advisories: bool = False) -> list[Problem]:
        """Validate the deck this model builds, without running SOFiSTiK.

        See :mod:`bearskin.check` for what is checked and what is not. Call it
        before :meth:`deck`, or beside it; it builds its own deck and changes
        nothing. Pass ``include_advisories=True`` to include soft engineering
        guardrails from :func:`bearskin.check.advisories`.
        """
        return check_deck(self.deck(), include_advisories=include_advisories)

    def summary(self) -> str:
        """Return a compact headless text summary of the built deck.

        Reports blocks, gravity, geometry counts and bounding box, supports,
        load cases, and pre-flight :meth:`check` results without launching the
        3D viewer or SOFiSTiK.
        """
        from ..view import summary as deck_summary

        return deck_summary(self.deck(), title=self.header or "")

    def run(
        self,
        dat: str | Path,
        *,
        precheck: bool = True,
        sofistik: str | Path | None = None,
        version: str | None = None,
        urs: int | None = None,
        cdb: str | Path | None = None,
        echo: bool = True,
        continue_on_error: bool = False,
        timeout: float | None = None,
        check: bool = False,
        extra_args: Sequence[str] = (),
        script: Path | None = None,
    ) -> Result:
        """Validate, write and run this model through SOFiSTiK.

        Builds the deck once, runs :func:`bearskin.check.check` first when
        ``precheck=True`` (raising :class:`~bearskin.check.CheckError` before
        spawning ``sps.exe`` if anything fails), writes ``dat``, and runs
        :func:`bearskin.run.run` with the deck's exact record-level
        :meth:`~bearskin.emit.Deck.source_map` so diagnostics point at the
        exact Python line that created the failing record.

        Like the default in :func:`bearskin.cli.main`, ``precheck=True`` aborts on any
        :func:`~bearskin.check.check` problem (pass ``precheck=False`` for a
        deck that deliberately relies on SOFiSTiK's unstated ``+Z`` gravity
        default with global loads). ``check=True`` is forwarded to
        :func:`bearskin.run.run` and raises :class:`~bearskin.run.SofistikError`
        if the SOFiSTiK run itself fails.
        """
        from ..run import run as run_deck

        built = self.deck()
        if precheck:
            problems = check_deck(built)
            if problems:
                raise CheckError(problems)
        built.write(dat)
        return run_deck(
            dat,
            sofistik=sofistik,
            version=version,
            urs=urs,
            cdb=cdb,
            echo=echo,
            continue_on_error=continue_on_error,
            timeout=timeout,
            check=check,
            extra_args=extra_args,
            sources=built.source_map(),
            script=script,
        )

    def database(self, path: str | Path, *, install: Path | None = None) -> "Database":
        """Open the results of an earlier run, for :mod:`bearskin.cdb`::

            with model.database("out.dat") as db:
                forces = db.beam_forces(dead)

        ``path`` is the ``.cdb``, or the ``.dat`` it was made from. Warns with
        :class:`~bearskin.stamp.StaleResults` unless the database is known to
        hold the results of this model as it is now. See :mod:`bearskin.stamp`.
        """
        from ..cdb import Database
        from ..stamp import StaleResults, compare, database_path, digest

        cdb = database_path(path)
        found = compare(digest(self.deck().render()), cdb)
        database = Database(cdb, install=install)
        if found.state != "current":
            try:
                warnings.warn(found.note, StaleResults, stacklevel=2)
            except StaleResults:  # a filter made it an error
                database.close()
                raise
        return database

    def _placed(self) -> list[Entry]:
        """The declarations, with what only the complete model can say.

        Three things follow from what a model declares, and none of them from
        any one call, so they are worked out here each time a deck is built:

        * **Which mesher defines the system.** A model that writes nothing
          else in SOFiMSHC has no such block, so its ``SYST`` heads the
          first SOFiMSHA one.
        * **``SYST REST``.** Every other SOFiMSHA block must re-open the
          database: any other ``SYST`` deletes the system first, results
          included. Manual: ``sofimsha_1.pdf`` 3.4 and 3.7.
        * **``CTRL MESH``.** SOFiMSHC meshes nothing without it, and its value
          is the highest kind of geometry declared. Manual:
          ``sofimshc_1.pdf`` 3.5.3.

        Both records go ahead of everything in their block but the ``CTRL``
        and ``ECHO`` a model declared before them. A block whose ``SYST`` the
        model wrote itself, through :meth:`add` or :meth:`raw`, is left alone.
        """
        entries = list(self._entries)
        system = next((e for e in entries if e.node is self._system), None)
        mode = None
        if system is not None:
            declared = next(i for i, e in enumerate(entries) if e is system)
            del entries[declared]
            mesher = [e for e in entries if e.module == "SOFIMSHC"]
            runs = sorted({e.run for e in entries if e.module == "SOFIMSHA"})
            stated = {e.run for e in entries
                      if e.module == "SOFIMSHA" and _writes(e, "SYST")}
            if runs and not mesher and not stated:
                system = replace(system, module="SOFIMSHA", run=runs.pop(0))
            else:
                mode = self._meshing_mode([e for e in mesher if e.run == system.run])
            opening = [system]
            if mode is not None:
                record = sofimshc.ctrl(Kw("MESH"), _mesh(mode, self._element_shape))
                opening.append(replace(system, node=record))
            _open_block(entries, *opening, latest=declared)
            for run in runs:
                if run not in stated:
                    _open_block(entries, Entry(
                        "SOFIMSHA", "system", None, sofimsha.syst(Kw("REST")),
                        self._source(("SOFIMSHA", run), entries), run,
                    ))
        if self._element_shape is not None and mode is None:
            raise ValueError(
                "element_shape is part of CTRL MESH, and this model has no "
                "derived one; give it in one control() call with meshing"
            )
        return entries

    def _meshing_mode(self, mesher: list[Entry]) -> str | None:
        """What SOFiMSHC has to mesh, or None where that is not derived.

        Not where the model states ``CTRL MESH`` itself, nor under ``SYST
        REST``, which extends a system this model cannot see.
        """
        system = self._system
        if system is None or render_value(system.args[0][1]).upper() == "REST":
            return None
        names = set()
        for entry in mesher:
            for name, words in _statements(entry.node):
                if name == "CTRL" and "MESH" in words:
                    return None
                names.add(name)
        if "SVO" in names:
            return "beams_shells_and_volumes"
        if "SAR" in names:
            return "beams_and_shells"
        if names & {"SLN", "SPT"}:
            return "beams"
        return None

    def _default_title(self, module: str, entries: list[Entry]) -> str:
        if module == "SOFIMSHA" and any(
            e.module == module and _writes(e, "NODE") for e in entries
        ):
            return ELEMENTS_TITLE
        return DEFAULT_TITLES.get(module, "")

    def _source(self, key: tuple[str, int], entries: list[Entry]) -> str | None:
        """Where the block's first declaration was written."""
        for entry in entries:
            if (entry.module, entry.run) == key:
                return entry.source
        return None

    def _block_order(self, entries: list[Entry]) -> list[tuple[str, int]]:
        """One key per block: the module, and which of its blocks it is.

        Modules keep canonical order; a module with more than one block keeps
        those blocks together, in the order :meth:`analysis` opened them. The
        one exception is BEMESS's parameter run, which follows the mesh. See
        :data:`PARAMETER_RUN`.
        """
        seen = list(dict.fromkeys(entry.module for entry in entries))
        known = [m for m in CANONICAL_ORDER if m in seen]
        order = known + [m for m in seen if m not in known]
        runs: dict[str, list[int]] = {}
        for entry in entries:
            numbers = runs.setdefault(entry.module, [])
            if entry.run not in numbers:
                numbers.append(entry.run)
        keys = [(module, run) for module in order for run in sorted(runs[module])]
        # Both derived runs go straight after the mesh: the sections are
        # interpolated first, and the BEMESS parameters follow them.
        for derived in (("AQUA", INTERPOLATION_RUN), ("BEMESS", PARAMETER_RUN)):
            if derived not in keys:
                continue
            keys.remove(derived)
            after_mesh = next(
                (at for at, key in enumerate(keys)
                 if key[0] not in MESH_MODULES or key == ("AQUA", INTERPOLATION_RUN)),
                len(keys),
            )
            if derived == ("BEMESS", PARAMETER_RUN) and after_mesh < len(keys)                     and keys[after_mesh] == ("AQUA", INTERPOLATION_RUN):
                after_mesh += 1
            keys.insert(after_mesh, derived)
        follows = self._derived_follows()
        for key in [key for key in keys if key in follows]:
            source = follows[key]
            keys.remove(key)
            last = max(
                (at for at, (module, run) in enumerate(keys)
                 if module == source and run != PARAMETER_RUN),
                default=None,
            )
            if last is None:
                raise ValueError(
                    f"a {key[0]} analysis reads what {source} computed, and the "
                    f"model has no {source} block to compute it"
                )
            # After the source's last block, and after anything moved there
            # before it, so two such blocks keep their own order.
            while last + 1 < len(keys) and keys[last + 1] in follows:
                last += 1
            keys.insert(last + 1, key)
        return keys

    def _follow(self, module: str, source: str) -> None:
        """Write the block module is writing into after source's blocks.

        A non-linear ASE analysis that takes its reinforcement from a BEMESS
        design must run after that design, while canonical order puts every
        ASE block before every BEMESS one. The method that writes the record
        that reads the result says so; the model script does not.
        """
        key = (module, self._runs.get(module, 0))
        if key[1] == 0:
            raise ValueError(
                f"a {module} block that reads what {source} computed must be a "
                f"separate analysis; open one with model.analysis()"
            )
        self._follows[key] = source

    def _starts_from(self, module: str, case: Any) -> None:
        """Record the primary load case the current block of module reads."""
        if case is not None:
            self._primaries[(module, self._runs.get(module, 0))] = case

    def _computed(self, module: str, no: Any) -> None:
        """Record that the current block of module computes load case no."""
        if isinstance(no, int):
            self._computes[no] = (module, self._runs.get(module, 0))

    def _derived_follows(self) -> dict[tuple[str, int], str]:
        """:meth:`_follow`, carried on to every block that starts from a
        block that moves: a continuation must follow what it continues.

        A primary case names the block that computed it; ``"continue"``
        names the analysis of the same module opened just before.
        """
        follows = dict(self._follows)
        changed = True
        while changed:
            changed = False
            for key, case in self._primaries.items():
                if key in follows:
                    continue
                if case == "continue":
                    source: Any = (key[0], key[1] - 1)
                else:
                    number = getattr(case, "no", case)
                    source = self._computes.get(number) if isinstance(number, int) else None
                if source in follows:
                    if key[1] == 0:
                        raise ValueError(
                            f"the first {key[0]} block starts from load case "
                            f"{case}, which is computed after "
                            f"{follows[source]}; open it with model.analysis()"
                        )
                    follows[key] = follows[source]
                    changed = True
        return follows

    def _body(
        self, key: tuple[str, int], plan: BlockPlan, entries: list[Entry]
    ) -> list[Node]:
        body: list[Node] = [Blank()] if plan.pad_top else []
        for index, (caption, nodes) in enumerate(self._sections(key, entries)):
            if index:
                body.append(Blank())
            if caption:
                body.append(Comment(caption))
            body.extend(nodes)
        if plan.pad_bottom:
            body.append(Blank())
        return body

    def _sections(
        self, key: tuple[str, int], entries: list[Entry]
    ) -> list[tuple[str | None, list[Node]]]:
        out: list[tuple[str | None, list[Node]]] = []
        current: object = _MISSING
        entries = [e for e in entries if (e.module, e.run) == key]
        # Stable, so a rank nobody set changes nothing.
        entries.sort(key=lambda e: e.rank)
        for entry in entries:
            # A new caption starts a section even within one group, so that
            # two runs of the same kind of record can be labelled separately.
            new_caption = entry.caption is not None and (
                not out or entry.caption != out[-1][0]
            )
            if entry.group is not current or new_caption:
                out.append((entry.caption, []))
                current = entry.group
            nodes = _expand(entry.node)
            for node in nodes:
                if isinstance(node, Record) and node.source is None:
                    node.source = entry.source
            out[-1][1].extend(nodes)
        return out

    def control(
        self, module: str, option: Keyword, *values: Any, **params: Any
    ) -> None:
        """Set a module control parameter: ``CTRL``.

        Control records group with the module's ``SYST`` record, which is where
        they sit in a hand-written deck.
        """
        self.add(module, _binding(module, "ctrl")(option, *values, **params),
                 group="system")

    def echo(self, module: str, *options: Any, **params: Any) -> None:
        """Set the print detail for one module: ``ECHO``."""
        self.add(module, _binding(module, "echo")(*options, **params), group="echo")

    def store(self, name: str, value: Any, note: str = "",
              module: str = "DECREATOR") -> Var:
        """Store a value in the database as a run-time constant: ``STO#``.

        Returns the :class:`~bearskin.values.Var` that refers to it, so the
        value can be used in later parameters without repeating its name::

            depth = model.store("d", 0.74, "effective depth")
            ... s=7.0 - depth ...

        Prefer a plain Python variable unless the value must survive into the
        ``.dat`` for someone to edit by hand, or into the results database,
        where stored constants can be read back after the run.

        module is where the ``STO#`` record is written, and defaults to
        ``DECREATOR``, because a stored constant is most often a design
        dimension. The modules run in order, so a constant an earlier module
        reads must be stored in that earlier module.
        """
        self.add(module, Record(f"STO#{name}", [(None, value)], comment=note or None),
                 group="stored_constants")
        return Var(name)

    def _declare_system(
        self, kind: Any, group_divisor: Any, gravity: Any, extra: Mapping[str, Any]
    ) -> None:
        """Declare the one ``SYST`` of the model. :meth:`_placed` places it."""
        if self._system is not None:
            raise ValueError("the model already has a system; call system() once")
        # SOFiMSHC and SOFiMSHA declare the same SYST, so either binding does.
        self._system = sofimshc.syst(
            system_type(kind),
            gdiv=group_divisor,
            gdir=gravity_direction(gravity),
            **extra,
        )
        self.add("SOFIMSHC", self._system, group="system")

    def _interpolate_sections(self) -> None:
        """Write AQUA ``INTE ALL`` once, in a block after the mesh.

        A section on an axis is a master section: AQUA builds one section
        from it per node, with the variables the axis gives there, and only
        after SOFiMSHC has stored the axis and the beams. So the record goes
        into a block of its own. See :data:`INTERPOLATION_RUN`.

        ``ECHO SECT`` prints the interpolated sections; without it the block
        prints nothing a reader can check.

        Manual: ``aqua_1.pdf`` 3.57.
        """
        if self._interpolated:
            return
        self._interpolated = True
        key = ("AQUA", INTERPOLATION_RUN)
        self._plans.setdefault(key, BlockPlan("AQUA", INTERPOLATION_TITLE))
        previous = self._runs.get("AQUA", 0)
        self._runs["AQUA"] = INTERPOLATION_RUN
        try:
            self.add("AQUA", aqua.echo(Kw("SECT")), aqua.inte(Kw("ALL")),
                     group="interpolation")
        finally:
            self._runs["AQUA"] = previous
