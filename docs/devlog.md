# Development Log & Historical Notes

Full archival copy of the reference-model build journal, design audit notes,
and CDB / slices / stacks / runner implementation notes moved here verbatim
from `AGENTS.md` (from `origin/master`) so `AGENTS.md` stays concise
enough for coding agents to read without truncation.

---

## The spine of the project

`tests/test_continuous_beam.py` compares the output of
`examples/continuous_beam.py` **byte for byte** against
`tests/reference/VIKTOR_Continuous_Beam_App.dat`, a deck that ships with
SOFiSTiK 2027. Any change to formatting, parameter ordering or value rendering
shows up there first. Run it after touching layer 1 or layer 2.

Byte-exactness is why `.gitattributes` marks `*.dat` and `*.err` as `-text`, and
why the reference file must never be reformatted.

**It is a self-imposed constraint, not a goal.** It is worth keeping because it
makes any change to layer 1 or layer 2 visible, and it is cheap to keep: where
this deck spells something unusually, `continuous_beam.py` asks for that
spelling explicitly, as with `Str("30")` for a quoted material grade. When
keeping it would instead distort the layer-3 API — a method growing a mode
switch, or a worse name, so that one generated file still matches — the API
wins. Say so in the commit, and prefer moving the oddity into an explicit
escape hatch in `continuous_beam.py` over bending `Model`.

**This has happened, and it is what the escape hatch looks like.** An audit in
September 2026 found four places where a layer-3 method wrote something nobody
asked for, purely so this one deck still matched: `line_load` fabricated `P2`
and four zero transverse offsets, `Combination` titled itself from its parts,
`line` put every line in element group 1, and `design_line` wrote `TYPE BEAM`.
All four moved to the call site. `continuous_beam.py` now asks for them, and
in `combination_title(parts)`, and says in a comment why. (The four offsets
later came back through `Point`, which carries them: they are written because
the call site passes a point, not because the library invented them.)
The test still passes byte for byte. When the next one turns up, do the same:
the model script carries the oddity, and the library stays honest.

## The second reference model

`tests/test_wommelsdorf.py` rebuilds a **hand-written** SOFiSTiK example and
compares it by **results, not bytes**: both decks are run, and the BEAM design
rows must agree to within one unit of the last printed digit.

Use this test, not the byte-exact one, when judging a layer-3 change. The
byte-exact test is pinned to one machine-generated file and will happily keep
passing while the API drifts away from how an engineer writes a model.

Things it establishes:

- **A list is a value.** `[1, 2]` renders as `1,2` (`LINE SLN 1,2`, `COPY NO 2,3`,
  `TYPE Vz,My`).
- **`Var` is niche; do not push it as the way to parametrise a model.** A plain
  Python variable is better for almost everything. `model.store()` earns its
  place only when the value must stay editable in the `.dat`, or must reach the
  CDB, where stored constants are readable afterwards. The one value that
  must stay symbolic is a `SectionVariable`, which AQUA changes along an
  axis; see "The eighteenth model".
- **Arithmetic on a `Var` must not be evaluated in Python.** `Var("d") / 2`
  produces an `Expr` rendering `#d/2`. Compound operands are parenthesised, so
  `(7.0 - Var("av")) - Var("d")` gives `(7.0-#av)-#d`, which is correct but
  noisier than the hand-written `7.0-#av-#d`. Precedence-aware bracketing would
  be a fair improvement.
- **Optional-everything dataclasses.** `RebarLayer` originally required cover,
  area and diameter because the VIKTOR file always gave all three. A real
  section fixes the diameter and leaves the area to the design. Watch for the
  same mistake elsewhere.
- **An expression is a value where a number is expected.** A load may be
  `Expr("62.0/1.35")` — a design load over its partial factor — so that the
  `.dat` keeps both numbers instead of `45.925925925925924`. `values.Number` is
  the type for such a parameter: the union of the Python numbers and the
  wrappers that stay unevaluated. Use it wherever an engineer may reasonably
  want to leave a value symbolic, and a plain `float` where the library itself
  computes with the value.
- **Where the `.err` file declares nothing, layer 3 must decide bare or
  quoted.** AQUA registers `CONC`, `STEE`, `NORM` and `MAT` by name only, so
  layer 2 has no parameter kind to dispatch on and falls back to quoting a
  `str`. `model.concrete` and `model.steel` therefore pass the grade through
  `_bare()`: `grade="500B"` writes `CLAS 500B`, as the hand-written deck does.
  The VIKTOR deck quotes both of its grades, and gets there with `Str("30")`.
- `**extra` passthrough on `Model.section` and `Model.line` keeps layer 3 small
  without blocking anything.

The example is also the measure of layer-3 coverage. It began with twelve
`model.add()` escapes into layer 2 and now has one, kept deliberately to show
the escape hatch still works. A new escape appearing there is a signal that
`Model` is missing a method.

## Architecture

Three layers, bottom up. Put new code in the lowest layer that can hold it.

### Layer 1 — `bearskin.emit`, `bearskin.values`

CADINP text structure only, no SOFiSTiK semantics. `Record` -> `Block`
(`+PROG`/`END`) -> `Deck` (whole file). `Deck` assigns `urs:` numbers, so block
order in Python decides run order.

`values.render_value` maps Python objects to CADINP tokens. It dispatches on a
`render()` method first, so any object that defines `render()` can be passed as
a parameter value — that is how layer-3 `Ref` and `LoadCase` render as their
object numbers.

Defaults that matter:
- `Deck.width = None`. Wrapping with `$$` is opt-in, because SOFiSTiK's own
  decks run past 100 characters (the reference has a 105-character `SREC`).
- `Deck.trace = True` emits `$ generated by ...` above each block. The reference
  example sets it `False` only because it must match a file generated elsewhere.
- Output is CRLF, written as UTF-8 without a byte order mark. SOFiSTiK 2026
  and 2027 read it, Greek and Polish letters in a title included. It was
  `ascii` until December 2026, when a title with an umlaut raised after the
  old `.dat` had been emptied.

### Layer 2 — `bearskin.modules` (generated, do not edit, NOT committed)

`bearskin/generate.py` reads the installed `.err` files via `bearskin.errfile`
and writes one `.py` plus one `.pyi` per SOFiSTiK module. Runtime behaviour
lives in `bearskin.cadinp`; the generated files are a spec table and thin
wrappers. **Edit the generator, never the output.**

**Never commit the generated modules.** They hold SOFiSTiK's command syntax —
283 commands, 2,729 parameter names, 3,288 enum values — extracted from the
`.err` files of a licensed installation. This project is intended to be open
source, so that data must not be redistributed. `src/bearskin/modules/*` is
gitignored apart from the hand-written `__init__.py`, which imports the
generated modules lazily and raises `BindingsNotGenerated` with instructions
when they are absent.

The same rule covers SOFiSTiK's example decks: read them from the installation
via `tests/conftest.py`'s `example_deck()`, never copy one into `tests/`.
`tests/reference/mymod.err` is fine — it is a synthetic fixture written here.

`tests/conftest.py` generates the bindings automatically when an installation
is present. Without one it works out which test modules reach layer 2, by
walking the import graph from each of them, and drops those from collection;
`pytest_runtest_call` skips anything left that turns out to need a binding at
run time. Neither is a list anyone maintains, because the list that used to be
there went stale and turned the skip into four collection errors. See
`tests/test_layering.py`.

Currently generated: AQUA, SOFIMSHC, SOFIMSHA, SOFILOAD, ASE, CSM, MAXIMA,
DECREATOR, BEAM, COLUMN, BEMESS, AQB (`DEFAULT_MODULES` in the generator). One
the installation does not have is reported and skipped; one named on the
command line and not found is an error.

**`bearskin.model` does not import layer 2 at module level.** The bindings are
`_Lazy` proxies that import on first use, with the real modules named under
`if TYPE_CHECKING:` so an editor still reads the `.pyi` stubs. That keeps the
pure parts of layer 3 — `Ids`, the station arithmetic, `Combination.describe`
— usable and testable with no SOFiSTiK installation. Do not turn that back
into a plain `from .modules import ...`.

Calling convention, all of it load-bearing for the byte-exact test:
- Leading arguments passed positionally are emitted **without** their parameter
  keyword: `sofimshc.spt(1, x=0)` -> `SPT 1 X 0`.
- Keyword arguments are emitted **in call order**, not declared order. The
  reference writes `SLN 1 NPA 1 NPE 3 SNO 1 GRP 1` while `sofimshc.err` declares
  `GRP` before `SNO`. This is why bindings take `**params` at runtime and carry
  their typed keyword list in a `.pyi` stub instead of a real signature.
- A `str` is quoted, unless the `.err` file declares the parameter as a keyword
  type (`kw`, `var`, `ref`), where it is emitted bare. Use `Kw(...)` to force
  bare, `Str(...)` to force quoted.
- An unknown parameter raises `TypeError` naming the valid ones.

### Layer 3 — `bearskin.model` (hand-written, deliberately incomplete)

Only covers the continuous beam workflow. Grow it when a workflow is actually
used, not in anticipation.

`Model` collects declarations and `Model.deck()` derives the whole `.dat`
layout from them. **A model script must never write block structure.** If you
find yourself adding `Deck`/`Block`/`add()` calls to a model, the missing piece
belongs in `Model` instead.

**`bearskin.model` is a package, one file per SOFiSTiK module.** Each file
holds that module's handle classes and one class of `Model` methods:
`materials.py` (AQUA), `structure.py` (SOFiMSHC), `elements.py` (SOFiMSHA),
`loads.py` (SOFiLOAD), `stages.py` (CSM), `analysis.py` (ASE), `design.py`
(DECREATOR, MAXIMA, BEAM, AQB) and `shells.py` (BEMESS). Each of those
classes subclasses `core.ModelCore`, which holds the declarations and builds
the deck, and `Model` in `__init__.py` inherits them all. `handles.py` holds
`Ref` and its kinds, `layout.py` the block plan, `_bindings.py` the lazy
layer-2 modules. Import from `bearskin.model`, never from a file in it: the
package re-exports every public name, so the split stays private.

- **A new method goes in its module's file**, and calls only its own class
  and `ModelCore`. A helper two files need belongs in `ModelCore`, as
  `_restart` does. mypy reports a call into another file's class.
- **A class that holds the model to add to it annotates `ModelCore`**, not
  `Model`: `ElementGroup`, `Superposition` and `_Analysis` do.

Each declaration becomes an `Entry(module, group, caption, node)`:

- Block order comes from `CANONICAL_ORDER`; unknown modules follow, in
  declared order.
- Consecutive entries sharing a `group` form one section. A group change starts
  a new section: one blank line, plus a `$ caption` if the first entry has one.
- `BlockPlan.pad_top` / `pad_bottom` add a blank line at the block edges. These
  exist only because the reference file has them in two blocks; do not make
  them defaults.
- `Entry.node` may be a `Node` or any object with `nodes()`. The latter is
  expanded at `deck()` time, which is why a load added to a `LoadCase` after
  the case was declared still lands with its case.

#### `bearskin.settings` — names for the CADINP keywords

`model.beam.control(moment_smoothing=True, forces="uniaxial")` writes
`CTRL SMOO YES` / `CTRL AXIA UNIA`. One curated, documented facade per module
hangs off `Model`: `model.aqua`, `model.sofimshc`, `model.sofiload`,
`model.decreator`, `model.maxima`, `model.beam`, `model.bemess`, `model.ase`,
each with `control()` and/or `report()`.

The same module also holds the encoders for a single keyword *inside* some
other record — `system_type()`, `gravity_direction()`, `group_selection()` —
which the `Model` method owning that record calls. They keep the vocabulary in
one file rather than scattering `Kw` tables through `bearskin.model`. Each passes a
`Kw`/`Raw`/`Var` straight through, so a keyword the table does not name is
still reachable: `model.system(Kw("PSOF"))`.

Rules for growing it:

- **Hand-written on purpose.** The `.err` files carry no meaning, so a new
  option needs the module PDF. Cite the manual section in the docstring.
- **Explicit keyword-only parameters, not `**kwargs`.** That is what gives the
  editor completion, the `Literal` types and the signature help. The cost is
  that emission order is *declaration* order, not call order; keep declaration
  order the same as the manual's.
- **`None` means not set.** `False` is a real value and writes `NO` or `0`.
- Do not curate an option nobody has used. `model.control(module, Kw(opt),
  value)` still reaches every one of them.

This is the standard for new layer-3 work: a named, typed, documented API over
the CADINP spelling, with the escape hatch left open underneath it.

`tests/test_settings.py` covers the encoders and the ordering rule.
The TypeScript sister repo has the same layer in `src/settings.ts`.

#### The third reference model: 2D areas and secondary groups

`examples/secondary_groups.py` and `tests/test_secondary_groups.py` rebuild
SOFiSTiK's `sofimsha.dat/deutsch/sekundaere_gruppen_01.dat`. It is the first
model here that is a slab rather than a beam, and it settled four things:

- **A structural area is a handle, like a section.** `Model.area()` returns an
  `Area` that renders as its number, and `Area.nodes()` writes `SAR` plus one
  `SARB`. The boundary is a closed loop of structural *lines* or structural
  *points*, and the two are two spellings of one record, so a mixed list
  raises rather than guessing.
- **`SOFIMSHA` runs after `SOFIMSHC`, not before it.** `CANONICAL_ORDER` had
  it the other way. Here it is a post-processing pass over the mesh, and
  `Model` therefore writes its `SYST REST` itself, once, when the model has a
  SOFiMSHC system. Deriving that is the sort of thing layer 3 exists for.
- **A `Ref` is not the only kind of handle.** A secondary group is named, not
  numbered: `NamedRef` renders as `'PRQ1'` and carries no number, so
  `check.py` passes over it. `Ref` stays integer-only, because the
  duplicate-number check depends on that.
- **Optional-everything, again.** `Section.rebar`, `line(section=)` and
  `line(group=)` all became optional, because a line that only bounds an area
  has no section and belongs to no group. Same mistake as `RebarLayer`; watch
  for the next one.

The test compares the ASE reaction sums, because the deck prints nothing else
that is a computed number. That is a weaker comparison than the design tables,
and the test docstring says so, and says exactly what it does and does not
prove. Write that down for every results test that cannot reach a design table.

#### The fourth and fifth reference models: quads into a beam, and a polygon

`tests/test_quad_tbeam.py` rebuilds `decreator_02_quads_simple.dat`: a T-beam
meshed as two structural areas, integrated into one design element, enveloped
and designed. It runs in seconds and it touches every layer-3 domain at once,
so **run it after any change to `bearskin.model`**, not only the byte-exact test.

`tests/test_polygon_section.py` rebuilds `aqua1_polygon.dat`, an L-shaped
column section given twice. Between them they settled:

- **A section is not always a rectangle.** `PolygonSection` is the same kind of
  handle as `Section`, `height` included: it reports the z extent of its
  outline, in millimetres, which is the same quantity the `Section.height`
  field holds.
- **Nothing in CADINP defaults a shear design position.** Every `DSLC ... TYPM
  SHEA` station is an explicit number, and the reference decks disagree about
  which one. The VIKTOR deck uses the overall height from the support *axis*;
  SOFiSTiK's own `decreator_03_hybrid_tbeam.dat` uses the effective depth from
  the support *face*, `(#d + #b*0.5)`. So the model script works the station
  out and passes it to `design_positions` itself, and `design_positions` says
  all of this in its docstring. Do not let a docstring call it a SOFiSTiK
  default.
- **A section reports its height, never its depth.** Both classes once had a
  `depth` property, in metres, that existed to feed one argument of
  `design_positions`. The name claimed an effective depth neither of them
  computes, and the unit was the only one in layer 3 that was not millimetres.
  A derived value that exists for one call site belongs at that call site:
  `section.height / 1000`.
- **Three ways to read a printout, all in the harness now.** `design_rows`
  takes `stop`, to end before a block the rebuild drops, and its number pattern
  carries the exponent, because AQUA prints `1.180E-02`. `compare_designs`
  takes `suffix`: SOFiSTiK writes only the **last block's** printout to `.lst`
  and the whole run's to `.erg`.
- **A `.err` redirect is not a list of values.** `-218 ->  TORS@CTRL` says the
  keywords are those of `CTRL TORS`; read literally it gave the parameter two
  values that are not values, and `check()` then rejected every real one. Such
  a parameter now carries no list. See `errfile._redirects`.

`Model.add(module, *records, group=, caption=)` is the escape into layer 2 that
keeps `Model` small. `Model.raw(module, text)` is the escape out of both.

Object numbers come from `Ids`, per name space (materials share one;
sections/points/lines each get their own). The spaces are listed in `SPACES`;
add to it when a new `Model` method allocates. Methods return `Ref`, `Section`
or `LoadCase` handles that render as their number, so numbers are never typed.

`model.numbers_from(point=13000, line=13000)` starts a space from a given
number, which is how a large model gives each subsystem its own block — deck
areas from 1000, piers from 13000, combinations from 30000. It applies
immediately and the return value undoes it, so `with model.numbers_from(...)`
lends a range to one part of the script and takes it back. Nothing reserves a
range; a later allocation can run into it.

`design_positions()` is the model for what belongs here: a plain, unit-tested
function that replaces a block of repetitive hand-written records.

**It is called at the call site, not from inside `Model.design_line`.**
`design_line` once took `supports` and `depth`, used them for nothing but that
one call, and chose between two behaviours depending on whether they were
given. A method that changes shape with its arguments is the mode switch this
file warns about, and the arguments that drove it were invisible: nothing in
the signature said that `depth` meant "where the shear sections go". So
`positions` is now the only way in:

```python
positions=design_positions(SUPPORTS, section.height / 1000, STEP)  # at the axis
positions=face_positions(SUPPORTS, [0.35, 0.40, 0.35], d)   # at the faces
positions=[design_section(0.9, "SECT")]                     # one station
positions=()                                                # HDIV alone
```

The two patterns are two helpers, not one helper with a `widths=` switch.
`face_positions` takes the **full** width of each support; one SOFiSTiK
example deck stores half of it under the name of the width.

Prefer this shape when a layer-3 method is tempted to derive something: hand
back the helper, and let the model script call it.

#### Every kind of object has its own `Ref` subclass

`Ref` carried a `kind` string that **nothing ever read**, so `model.line(c30,
b500)` — two materials where two points belong — built a nonsense deck in
silence. The kinds are classes now, nine of them, each empty but for the
default it gives `kind`:

```python
@dataclass(frozen=True)
class PointRef(Ref):
    kind: str = "point"
```

`MaterialRef`, `SectionRef`, `PointRef`, `GroupRef`, `LineRef`, `AreaRef`,
`VolumeRef`, `LoadCaseRef`, `DesignLineRef`, `SuperpositionRef`, and
`NodeRef`, `BeamRef`, `SpringRef`, `QuadRef` and `BrickRef` for a model
given as elements. Signatures name the one they
want: `line(start: PointRef, end: PointRef) -> LineRef`.

Two handles are numbered by nothing and so are not `Ref`s. `NamedRef` carries
a string and renders it quoted, which is SOFiMSHA's secondary group.
`ActionRef` carries a keyword and renders it **bare**, which is `ACT G_1` and
the `TYPE` of every load case of that action; it also prints as the keyword,
so `combination_title` writes `1.35G(1)` without knowing it holds a handle.
Both stay outside `Ref` because the duplicate-number check counts on a `Ref`
carrying an integer.

- **This finishes a pattern that was already half here.** `Section`, `Area`
  and `LoadCase` were typed handles already, because they carry data as well.
  The kinds that carry nothing stayed a bare `Ref`. Now they do not.
- **The classes add no behaviour.** `check.py` sees the `Ref` it always saw,
  and every handle still renders as its number.
- **Nothing raises.** A bare `Ref`, or a plain integer, still goes through.
  The error is reported by the editor, which is the same bargain
  `settings.py` makes for its `Literal` types.
- **`mypy` runs clean over `src`, `tests` and `examples`, and is the point.**
  `model.line(c30, b500)` reports *Argument 1 to "line" of "Model" has
  incompatible type "MaterialRef"; expected "PointRef"*, and the correct call
  reports nothing. Keep it clean: an annotation nothing checks is a comment
  that rots. It needs the generated layer 2, exactly as `pytest` does.
- **`values.Keyword` is the alias for a parameter that takes a CADINP
  keyword**, as `values.Number` is for one that takes a number: a plain
  `str`, or the wrapper that fixes how it renders. `model.code`,
  `model.concrete`, `model.steel` and `model.control` take it, because all
  four document `Str(...)` or `Kw(...)` as the way through.

#### A position is a `Point`, never a bare number

`LoadCase.line_load` took `start` and `end` as numbers, `point_load` took
`at`, `x`, `y` and `z`, and `quad_patch_load` took `(x, y, z)` tuples. A bare
number there reads as a position on the global X axis, and nothing in a model
says a beam runs along X. So they take a `Point(x, y, z)` instead, and a
number raises:

```python
dead.line_load(span, "gravity", 70, start=Point(0), end=Point(5))
dead.point_load(span, "global_z", 20, at=Point(2))
case.quad_patch_load([Point(0), Point(8), Point(8, 2)], value=5.0)
model.point(Point(5, z=2))
```

Four things this settled:

- **A `Point` is data, not a value.** It has no `render()`. It holds three
  `Number`s, and the method taking it maps them onto the record's parameter
  names, the way `BoundingBox` does.
- **One `Point`, two meanings, and the method says which.** On a structural
  line, `x` is the station along it and `y` and `z` are the transverse
  offsets of the load. Free in the model, the three are global coordinates.
- **Each coordinate defaults to zero, and all three are written.** That is
  how the four zero offsets of `continuous_beam.py` came back without the
  `FLAT` constant: the call site asks for them by passing a point.
- **No layer-3 method adds `[m]` to a position.** Every coordinate parameter
  in the `.err` files carries unit code `1001`, so a bare number is metres
  already. `continuous_beam.py` asks for the suffix its reference file
  writes, with `Point(M(0))`.


**USER COMMENT:** Im not 100% sure that the 'Point' abstraction is the correct choice.
For a line load fx it makes sense that start/end are coordinates along a referenced line, like the original implementation. However sofitisk aslo accepts straight x/y/z coordinates, where the 'Point' make sense.
We keep the abstraction for now, but may reconsider it later.


**A `Ref` is not a `Point`, and must not become one.** `Model.point()` takes a
`Point` and returns a `Ref`. CADINP has a second spelling for a position --
`LINE X1 GPT 101`, a named object instead of three coordinates -- and a
`RefPoint(Point)` subclass would be accepted everywhere a `Point` is while
rendering as something else entirely, so `line_load` would have to guess
between them.

That spelling has its own name now, because the buckling reference model needs
it: `at_point(ref)` is an `AtPoint`, a separate type, and `line_load` takes
either. The odd part is in the CADINP, not in the API -- the keyword fills the
record's `X` parameter and the object number fills `Y`, so `X1 GPT Y1 101` and
the hand-written `X1 GPT 101` are one record. `S` and `SX`, the two values of
the same slot that name no object, are still open. See ROADMAP item 9.

**`Point` belongs where three numbers have to travel together, and nowhere
else.** `line_load(start=, end=)` is that case: the record has six coordinate
parameters and a bare number in one of them would read as a station on global
X. `Model.point` and `Model.node` are not: they take `x`, `y` and `z`
themselves, so `model.point(x=0, z=1.8)` says the same thing as
`model.point(Point(0, z=1.8))` with one fewer name in it. Prefer the plain
arguments there. A `Point` built for one call and thrown away is syntax, not
an abstraction; one held in a variable and passed to several calls is the
thing the class is for.

#### One module, more than one block, and a directive between two

A module writes one block, until a workflow needs two. Two did, and both
produced decks SOFiSTiK accepts and does not compute.

**A second block is asked for as a second *analysis*, not as a block.**
`Model.analysis()` is a context manager, and everything the named module
declares inside it lands in a block of its own:

```python
model.analyse([dead, traffic])            # one +PROG ASE
with model.analysis("Buckling Eigenvalues"):
    model.analysis_group(1, stiffness_factor=1)
    model.group_stiffness_reduction(deck, modulus_x=0.4)
    model.buckling_analysis(primary_case=dead, modes=10, first_case=1000)
```

Two other shapes were on the table, and the rule in this file decided it.
A model script must never write block structure, so `model.block()` used as a
boundary was out: a boundary *is* block structure, spelled in the model's own
file. A `run=` argument on each method that starts an analysis says nothing
about the model either -- it is a block number in a parameter, passed to every
call that must agree, with nothing checking that they do. `analysis()` says
something true about the model instead -- *this is a separate analysis* -- and
`Model` derives the block from it. That is the same move as `CANONICAL_ORDER`
and `Entry.group`: the script states a fact, the layout follows.

It cost two fields on `Entry`. `run` is which block of its module an entry
belongs to; a block is keyed by `(module, run)` throughout `deck()`, and
`_plans` and the `+apply` table are keyed the same way. `rank` orders sections
*inside* a block, low first and stable, because a CADINP block is not always
free to be written in declaration order: **ASE reads `SYST` before any `GRP`**,
and a model asks for the stiffness of a group long before it says what to run.
So `buckling_analysis` writes `SYST` at rank -1 and `EIGE` at rank +1, and the
group records fall between them whatever order they were declared in. That is
the `SYST PLC` / `GRP` / `GRP2` / `EIGE` order of a buckling deck.

Only the named module is redirected. A load case declared inside the `with`
still lands in SOFILOAD.

**`+apply` is a `Directive`, a node between blocks.** CSM does not compute.
It writes a second deck, `<name>_csm.dat`, and the first deck has to apply it:

```
+apply "$(NAME)_csm.dat"
```

`emit.Directive` is that line, and `Deck.blocks` now holds `Block | Directive`.
It carries no `urs:`: `Deck.lines()` counts the `+PROG` blocks alone, and
`Deck.programs` is the list of them, which is what `check.py` walks.
`Model.construction_stages()` registers the directive itself, once, because
deriving it is what layer 3 is for; `Model.directive(text, after=)` is the
escape hatch, for `+sys` and `#include`.

**Both faults were silent, which is why they are written down.** A buckling
run in one block reports *Primary loadcase 1 group 0 not stored or
incompatible*, and a stage table with no `+apply` reports nothing at all: the
run is clean, every record is accepted, and no stage is analysed. Measured on
a two-span beam, the deck with the directive prints 21 construction-stage
analyses and the same deck without it prints none.

#### The sixth and seventh reference models: a buckling factor and a timeline

`tests/test_plate_buckling.py` rebuilds
`verification.dat/dcbenchmarks.dat/dce-en34/eccs_plate_buckling.dat` and
compares five printed buckling factors.
`tests/test_creep_two_span.py` rebuilds `csm.dat/english/csm2_simplecreep.dat`
and compares twenty rows of a staged stress report. Both agree with a run of
the original to the last digit SOFiSTiK prints. They are the acceptance gates
of WP8 and WP9 of the first-release plan, and between them they settled
five things.

- **A model is given as structural geometry or as elements, and layer 3 now
  writes both.** SOFiMSHC meshes points, lines and areas; SOFiMSHA takes the
  nodes, beams and springs themselves. `element_system()`, `element_group()`,
  `node()`, `beam_element()` and `spring()` are the second kind, and they are
  not mixed with the first: a model with a structural system that reaches
  SOFiMSHA is post-processing its own mesh, which is what `SYST REST` and
  `Model._restart` are for. `beam_element` is named in full because
  `model.beam` was already the BEAM design module's settings facade.
- **A CADINP mode is a `with` block.** SOFiMSHA's `GRP` is not a declaration:
  every element written after it joins that group until another `GRP` changes
  it, and `GRP *` puts it back to reading the group off the element number.
  That is a span of the script, so `element_group()` returns a handle that
  closes it:

  ```python
  with model.element_group(1, title="Superstructure") as deck:
      model.beam_element(a, b, section=girder)
  ```

  Used without `with` the mode simply stays on, which is what a model of one
  group wants and what the reference decks write. `Model.numbers_from` made
  the same bargain first. The handle renders as the group number, so
  `stages.groups(deck, ...)` needs no number typed anywhere.

  Look for this shape whenever a record turns something on. A parameter on
  every following call would be a number every call has to agree on, which is
  the `run=` argument this file already rejected.
- **An analysis may need a load case of its own.** `model.analyse_case(no,
  of=[...])` writes ASE `LC` plus `LCC`: a result computed from the sum of
  other load cases. A buckling run needs one, because `SYST PLC` takes a
  single number and the state a structure buckles from is usually several
  loadings. It made `Model.load_case(None, ...)` legal too -- a case that one
  analysis reads and nothing superposes belongs to no action, and giving it
  one would put it into combinations nobody asked for.
- **Two spellings that read as the same deck and are not.** `SAR T 12.00` and
  `SAR T 12.0[mm]` are both 12 mm; the second meshes two stiffness entries
  differently and moves the fifth buckling factor by 0.04. A line load on a
  structural line and the same load between the two structural points at its
  ends distribute differently, and the first factor moves by 0.003. Neither is
  visible in the records. Both were found by running the rebuild against the
  original and reading the numbers, which is the whole argument for a results
  test over a byte-exact one.
- **The model script carries the oddity, again.** `examples/plate_buckling.py`
  writes `thickness=Raw(f"{THICKNESS:.2f}")` and says in a comment why, rather
  than `Model.area` growing a mode switch. That is the same escape hatch as
  `Str("30")` in `continuous_beam.py`.

**A handle wherever one can be right, and a number where none can.** An
action is a handle now: `model.action("G")` returns an `ActionRef`, which
renders as the bare keyword and prints as it too, so `load_case`,
`superposition` and `combination_title` all take it and the letter is typed
once. `LoadCase.area_load` takes the `Area` its `Model.area` handed back --
`quad_tbeam.py` passed a literal `1` and nothing checked it.

**A parameter that names something takes the handle, and the alias says
which.** `StageLike`, `GroupLike` and `CaseLike` in `model/handles.py` are the three
that recur: a handle, or the number, or the CADINP keyword that names what the
table cannot number -- `ACTU` for the stage being analysed, `ALL` and `-` for
every group. They replaced a row of `Any`s on `ConstructionStages.groups` and
on the two `Stage.activate_*` methods, and writing them down found a bug: a
plain `"ACTU"` was being quoted, because the `.err` file declares `ICS1`
numeric. Those parameters go through `_bare()` now, which is what `_bare`
exists for.

The exception is worth knowing, because it looks like an oversight and is not.
**An element number in SOFiMSHA is not the number the element ends up with.**
A group offsets its elements by its base, so `BEAM 4` in group 1 under
`group_divisor=1000` is element 1004 in the database, and 1004 is what `SELE`
and `RSET` want. Under a *negative* divisor -- the usual bridge choice --
SOFiSTiK picks the bases after the whole mesh exists, so no handle written
beforehand could carry the right number. `ConstructionStages.output_beam`
therefore takes a number, and says why in its docstring. A handle that is
right under one setting and silently wrong under another is worse than none.

Two names were wrong and are fixed. `Model.section(concrete=...)` is
`material=`, because the reference model's section is steel and
`concrete=steel` is nonsense; `Model.rebar` is `Model.steel`, because AQUA's
`STEE` is one record for reinforcing, structural and prestressing steel and
the method always covered all three. A parameter named after the usual case is
a parameter that lies in the unusual one.

`check.py` learned one thing here. ASE `LC` both declares and references a load
case -- `LC 11` computes the case SOFILOAD declared, `LC 1` above an `LCC`
declares a new one -- and nothing in the record says which. So it declares, and
`LCC`, which is always a reference, is what now catches a number nothing
defines.

#### The eighth reference model: a slab, and a block the model never asks for

`tests/test_punching.py` rebuilds `bemess.dat/english/bemess2_punching_check.dat`
and compares every printed quantity of an EN 1992-1-1 6.4 punching check. It is
the first model here that designs a **shell** rather than a beam, and it is the
acceptance gate of WP7 of the first-release plan. It settled five things.

- **A block a model script must not ask for, and must not be given a switch
  for either.** BEMESS refuses `GEOM`, `DIRE` and `PARA` in a block that also
  designs: *Global design parameter PARA only allowed in sepatate BEMESS
  run!*. `Model.analysis()` would reach it, and is the wrong tool -- it exists
  for a second *analysis*, and a parameter run is not one. So `Model` derives
  the block. `shell_reinforcement` and `reinforcement_zone` write into
  `PARAMETER_RUN`, a run numbered **below** every other, and `_block_order`
  sorts runs numerically and so writes it first. `Model.analysis` counts up
  from 0 and can never reach it. Same move as SOFiMSHA's `SYST REST`: when
  CADINP forces a layout, layer 3 derives it and the model script says
  nothing.
- **A positional parameter is not a control option.** `CTRL ULTI` is the
  `TYPE` parameter of `CTRL`, so the record carries no value at all;
  `CTRL LCR 2` is an option with one. `ShellDesignSettings.control` writes the
  first through `model.control(module, Kw(...))` with no value and the second
  through `_controls`. A facade that assumed every `CTRL` is `option value`
  would have written `CTRL ULTI YES`.
- **Two records, two dataclasses, and neither is "a layer".** `GEOM` says
  where the three layers of one face sit and `PARA` says what the design may
  do with each. `ShellCover(main=, transverse=, inner=)` is the first and
  `ShellLayer(diameter=, crack_width=, steel_stress=, minimum_area=,
  maximum_area=)` is the second. The plan sketched one class holding
  `spacing`, `diameter` and `tolerance`, which is three parameters from two
  records under a name that fits neither. Read the `.pyi` and the manual
  before naming a dataclass after a sketch.
- **A load case selection belongs to its module, once.** The plan put
  `cases=` on all three check methods, which would have let one model write
  three `LC` records and mean one. `shell_design_load_cases()` is BEMESS's,
  as `design_load_cases()` is DECREATOR's, and the shell checks take none.
- **`ECHO FULL` is written before every named section.** `report(all=...)`
  emits `ECHO FULL` first in all four facades, because `ECHO FULL NO` after
  `ECHO PUNC EXTR` would wipe the section that was asked for. That is the one
  place where declaration order is not the manual's, and it is deliberate.

**The mesh is not the original's, and the test says exactly what that costs.**
The reference deck meshes with SOFiMSHA `QUAD - 101 102 103 104 M 10 N 10`,
which layer 3 does not write, so the rebuild gives the same slab as a
`Model.area()` at the same element size. Every punching quantity agrees --
the critical perimeter, `v_Ed`, `v_Rd,c`, the radial spacing, the three shear
reinforcement perimeters and the summary row. The interim eccentricity table
does not: a free mesh is not exactly symmetric about the column, so `Mxs` and
`Mys` come out -14.5 and -2.1 rather than zero and the computed beta rises
from 1.00 to 1.03. Neither reaches the design, because the flat minimum of
1.10 governs in both. The test names that region and leaves it outside every
comparison, rather than widening a tolerance until it passes. **Do that
whenever a rebuild differs for a reason you understand.**

#### A model is split in Python, and the deck stays one file

`examples/quad_bridge/` is `examples/quad_tbeam.py` in six modules, and
`tests/test_quad_bridge.py` asserts that it writes the same deck line for
line. A Teddy project of any size is split over dozens of `.dat` files held
together by `#include`, global `let#` variables and a spreadsheet.
**bearskin does not reproduce that.** Python already has packages, modules and
dataclasses, so the split happens there and one resolved deck comes out.

Three rules are the whole of the pattern:

- **One `Model`, passed in.** Each module takes it as its first argument and
  adds to it. No module builds a deck, and no module is a singleton.
- **A module hands back handles, not numbers.** Each `build` returns a frozen
  dataclass of the `Ref` objects the next module needs, so nothing downstream
  types an object number and moving a declaration between modules cannot
  silently repoint a reference.
- **Block order stays derived.** `design.py` declares ASE, DECREATOR, MAXIMA
  and BEAM records in one function, after `materials.py` declared AQUA, and
  the blocks still come out in canonical order, because `Model.deck()` decides
  that and not the import order.

`Model.numbers_from` is what scales it: a submodule that owns part of a real
bridge is given its block of object numbers by the file that calls it, rather
than reserving one for itself.

Two harness files had to learn that an example may be a package rather than
one file, and both globbed `examples/*.py`: `tests/conftest.py::_sources`,
which maps a module name to a file for the import-graph walk, and
`tests/test_generate.py`, which checks that `tools/stub_bindings.py` registers
every command layer 3 emits. An import graph that ends early can only ever
under-report what a test needs.

#### The ninth model: the bridge, and nothing to compare it with

`examples/integral_bridge/` assembles a generic two-span integral bridge:
slab deck in two casts, abutment walls on rectangular bedded footings, three
columns fixed at their feet, the erection sequence, a linear and a
cracked-stiffness analysis, and three MAXIMA envelopes.
`tests/test_integral_bridge.py` runs it.

**It is generic, and must stay so.** It is straight and level, and its
dimensions are round numbers. Never put a project name, a coordinate or a
group title from a real project into it: that is the same leak as a
committed `.err` file.

So there is **no reference to compare against**, and the test says what it
checks instead: a run with no error and no warning anywhere in the `.prt`,
and every load sum ASE prints against a hand calculation from `config.py`.
That caught a real fault -- see below -- that a clean run did not. Use the
same pair of checks for the next model that has no reference deck.

It settled five things:

- **Three sub-records, one pattern.** `point_coupling()` (`SPTP`),
  `area_support()` (`SARS`) and `line_support()` all bind to the record
  declared just before them, like `SSLA`, and CADINP gives them no way to
  say which one they mean. So each now takes its parent's handle as its
  first argument -- `model.line_support(edge, ...)`,
  `model.stress_strain(concrete, ...)` -- and `Model` holds the sub-record
  with its parent (`_Parent`) and writes it there, whatever came between in
  the script. The bridge once needed `Sketch.fresh_point` and
  `line(..., fresh=True)` to defend against the old rule; they are gone. A
  test still walks the deck to check every sub-record's parent.
- **A reference names its own kind.** `line_support(ring, reference=head)` writes
  `REFT >SPT REF 2`, because a `PointRef` knows it is a point; `_reference()`
  in `model/_bindings.py` reads the kind off the handle and raises on one the record
  cannot take. The same helper serves `area_support`, whose reference may be
  another area.
- **A column is hung off a shell by a ring of springs** to the column end,
  plus a `PXPYMZ` coupling at the centre. Two things
  about it only a run found. The links enter **with the slab their
  ring lies in**, not with the column: in one stage together, CSM reports a
  rigid body mode at the column foot, and a one-column deck reproduces it.
  And **no deck joint may cross a ring**: with the joint on the column axis,
  half of each head ring sat in a cast that did not exist yet.
- **How CSM reads its `GRP` table**, measured on SOFiSTiK 2027 from the
  `_csm.dat` it wrote, where the manual is unclear. `ATIL` is inclusive: with
  `ATIL 20` a group or a load is in stage 20 and not in stage 30. The last row
  of a group replaces the ones before it entirely, so `GRP 7 ICS1 20` then
  `GRP 7 T0 8` enters at neither 20 nor the start: a row with no `ICS1` means
  `ACTU`, the `CS` record above it. The first row of the table is the
  exception and means from the start. `GRP -` drops every row above it. A
  group in no row is never active, and CSM warns (132). `view._Walk` follows
  these.

- **`check.py` derives the cases CSM stores.** A `CS n` record declares load
  cases 4000 + n and 5000 + n, one per creep step, because CSM analyses the
  stages in a deck of its own and the superposition names them. That is a
  rule, not a parameter, so it lives in `DERIVES` beside the three tables.
  `Stage.difference_cases` is the model-side half; `check.stage_cases`
  holds the numbering once, for both.
- **`PZZ` is global +z.** With gravity along -z it pushes the deck up. The
  traffic ran clean that way, and only the printed load sum was wrong. Use
  `"gravity"` (`PG`) for anything that acts with gravity. `"gravity"` is now
  the default `kind` of every load method; see below.

It also found four smaller things, all fixed in December 2026.

#### Supports, releases and loads, in an engineer's words

The October 2026 review of the examples (item 12, at the end of this file) read them as
someone who knows FEM and not CADINP, and three things went first.

- **A support is the degrees of freedom it holds.** `fix=` on `point`,
  `line`, `node`, `line_support` and `area_support` takes `"fixed"`,
  `"pinned"`, or a list of `ux uy uz rx ry rz warping`, through
  `settings.support()`. A CADINP literal still works and is written as
  given, which is how `continuous_beam.py` keeps `XP` (= *PY + PZ*) for its
  bytes; one that is not in the manual's table raises. `point_coupling()`
  uses the same DOF vocabulary plus `"rigid"` (`KF`) and `"pinned"` (`KP`),
  through `settings.coupling()`.
- **A release names what is free, and CADINP names what vanishes.**
  `line(release_start=, release_end=)` and `beam_element(hinge_start=,
  hinge_end=)` take the same list, in the beam's local axes, through
  `settings.release()`, which writes the *force* literal: `["ry"]` is `MY`,
  `["ux"]` is `N`, `["rx"]` is `MT`. The two tables differ, so they are two
  encoders.
- **Every load method has one shape**: target, `kind="gravity"`, `value`, the
  magnitude, always required. `p=` is gone from `area_load`, `quad_load` and
  `quad_patch_load`, and the defaults that were `PZZ` and `PZ` are
  `"gravity"` (`PG`). `settings.load_kind()` maps FEM words (`"gravity"`,
  `"global_x/y/z"`, `"projected_x/y/z"`, `"local_x/y/z"`,
  `"global_moment_x/y/z"`, `"local_moment_x/y/z"`, `"temperature"`,
  `"temperature_gradient"`) onto SOFiLOAD `TYPE` tokens while passing raw
  1–4 letter CADINP literals through; `settings.LoadKind` is the `Literal`
  the editor offers.

- **Gravity is stated, not assumed.** With no `GDIR`, SOFiSTiK takes Z
  down, so `z=+3` is below the origin and `PZZ` pushes down. Every example
  whose reference allows it now passes `gravity=` and says why in a
  comment; `continuous_beam.py` cannot, for its bytes. `check()` reports a
  `"gravity"` problem, once per deck, for a load along a global axis
  (`PZZ`, `PXX`, `MYY`, ...) where no `SYST` states `GDIR`. Writing
  `GDIR POSZ` where the original relied on the default changed no result.
  Stating it found one wrong name: `plate_buckling.py` called its z=0 edge
  the bottom, and it is the top.

- **A chain of lines is one call.** `model.lines(points, closed=True)` is
  the boundary of an area and `model.lines(points, section=, group=)` the
  spans of a beam; `first=` numbers them from a given number. Every example
  once wrote its own modulo loop for this.
- **A superposition takes load cases and stages, and each knows its action.**
  `model.superposition(101, rule="fundamental", cases=[dead, left, right])`
  writes the `ACT`/`LC` nesting itself, and `cases=` accepts `Stage` handles
  too (expanding `stage.difference_cases` under `stage.action`). `actions=`
  remains for raw numbered cases no handle stands for. `rule=` is the EN 1990
  equation by name (`settings.combination_rule`), and `Superposition.include`
  is the only way to write `SUPP`.
- **A section option is a word, not a parameter name.**
  `model.section(layout="asymmetric", shear_deformation=False)` writes
  `RTYP ASYM AY 0[o/o] AZ 0[o/o]` (`settings.reinforcement_layout`).
- **A combination kind is a word, not a code.** `model.combination(1001,
  "fundamental", parts)` writes `TYPE (D)`; the names are those of
  `rule=`. `model.combination("auto", forces=[...])` leaves the
  combinations to BEAM. The factors of a numbered one stay at the call site.

Both `Support` and `Release` admit `Sequence[str]` beside the `Literal`
list on purpose: a list held in a variable is a `list[str]` to a type
checker, and the editor would mark a correct call as wrong.

#### The tenth and eleventh reference models: solids

`tests/test_brick_compression.py` rebuilds
`bemess.dat/english/special/bric_design_compression.dat`, a concrete block of
500 hexahedra under a patch load, designed by BEMESS.
`tests/test_volume_beam.py` rebuilds `decreator.dat/decreator_06_volume_elements.dat`,
two beams of solids -- one of tetrahedra, one of hexahedra -- that DECREATOR
integrates into beam forces and AQB designs. They settled six things.

- **A structured block of solids is written element by element.** SOFiMSHA
  generates one from a single `BRIC - N1 ... N8 M 10 N 10 K 5`, and both
  originals use it -- and then support and load the generated nodes by
  number, `(1001 1036 1)`. That is the typed number every handle here exists
  to remove, so layer 3 does not write the generator. `brick_grid(corners,
  divisions)` is a pure function that returns the coordinates and the cells;
  the model script makes the nodes with `model.node` and the elements with
  `model.brick`, in two loops, and picks the base or the load patch by
  coordinate. The mesh is the original's, so the results are too: all 726
  displacements and 121 reactions agree to the printed digit. The price is
  deck size, 5,700 records for the beam, and it is worth paying.
- **A structured mesh is SOFiMSHA's, a free one SOFiMSHC's.**
  `model.volume(boundary=areas)` writes `SVO` and `SVOB`, which SOFiMSHC
  meshes with tetrahedra under `CTRL MESH 3`. An area that only bounds a
  volume has no thickness and no material, so `Model.area` made both
  optional: the `RebarLayer` mistake again. Two faces that meet must name
  **one** structural line between them, or the shell does not close;
  `volume_beam.py` makes each edge once and looks it up after that.
- **Elements added to a SOFiMSHC mesh restart it.** `node()` and `brick()`
  call `_restart()`, as `secondary_group()` does, so `SYST REST` is written
  once, ahead of them. Number the nodes clear of the mesh with
  `numbers_from(node=...)`: SOFiMSHC numbers its own from 1.
- **A design element along a straight line.** A solid has no structural line
  on its axis to name, so `design_line` also takes a `StraightLine(start,
  end, local_z)`, which writes `DGEO LINE`. It is the second spelling of one
  record, chosen by the type of the argument, as an `Area`'s boundary is.
- **A control that applies to what follows it is written first.** DECREATOR
  applies `CTRL GAUS` only to the design elements after it, so
  `model.decreator.control` writes at `rank=-1`, whatever order the script
  declares the two in. And a parameter of `CTRL` is not an option of it:
  BEMESS's `LCR` is a named parameter, and passing it as an option put it in
  `TYPE`, where `check()` rightly rejected it. The text is the same.
- **What the printout cannot show, the test says.** BEMESS designs solids
  and prints none of the reinforcement -- *can be plotted in WINGRAF (not
  printed here)* -- so the block test inserts `ECHO DISP FULL` and
  `ECHO REAC FULL` into the ASE block of **both** decks and compares the
  stiffness instead. The tetrahedral beam is a different free mesh with
  different noise, so it is checked against the statics with a bound coarse
  enough to catch a fault and nothing finer, and the test says so.

Reading the original is a skill of its own, and the printout is the check.
`BRIC GRP 1,2` is a list of two groups, not `TO 1 INC 2`. `(101 103 1) 0 0
(0 -0.8)` is a start and an **increment**, so the beam is 1.6 m deep, not
0.8 m. The second only came out because the printed load sum, 128 kN, was
twice the hand calculation.

#### The twelfth and thirteenth models: a slab on the ground

`tests/test_bed_uplift.py` rebuilds `ase.dat/english/nonlinear_quad/ase_bed_uplift.dat`,
80 quads on a bedding that lifts off, and compares all six displacements of
all 99 nodes to the printed digit. `tests/test_bedded_footing.py` runs
`examples/bedded_footing.py`, which no SOFiSTiK deck matches: the workflow of
a parametric foundation study in miniature, checked as the bridge is, by a
clean run and hand-calculated load sums. They came from a gap list drawn up
against a real project's decks, and settled seven things.

- **`group_stiffness_reduction` named the wrong parameters, and nothing
  noticed.** `bending=` wrote `QEMX` and `membrane=` wrote `QEMY`. The
  manual (`ase_1.pdf` 3.12) says `QEMX` and `QEMY` scale the *modulus* in
  local x and y -- membrane and bending together, in one direction.
  `bending=` is `QU_M` now and `membrane=` is `QUEA`; `modulus_x=` and
  `modulus_y=` are the old records. The bridge keeps writing `QEMX 0.4`,
  because that is what its original wrote, through `modulus_x=`. A run
  accepted the old deck, and only reading the manual found it: a parameter
  named after what it is used for in one model is the same lie as
  `concrete=steel`.
- **A slab analysed as a thicker one is three factors, and two looked
  right.** The first footing wrote `GRP FACS r` with `GRP2 QU_M r²`, the
  scheme of the project decks the gap list came from. A review found that
  `QU_M` scales the transverse shear too, so shear grew with `r³` instead
  of `r`. `QU_M` cannot be mended by `QEMX`, because ASE refuses the two
  together (error 666). `thickness_factors(r)` gives `FACS 1/r`, `QUEA
  r⁻²` and `QEMX = QEMY = r⁴`, from the three equations in `ase_1.pdf`
  3.12, and `tests/test_bedded_footing.py` compares the scaled half with
  the same half meshed 1.5 times as thick: every displacement agrees to the
  printed digit, where the old pair was 0.8 % off. Load sums and a clean
  run passed with the wrong pair. **A factor that stands for a geometry
  wants a comparison with that geometry.**
- **A non-linear analysis is one load case per block.** ASE analyses one
  case per non-linear run, so a model with forty combinations writes forty
  `with model.analysis(...)` blocks in a Python loop, each with its own
  `analysis_system("nonlinear")`. `analysis_system` and `model.ase.control`
  write at `rank=-1`, because ASE reads `SYST` and `CTRL` before any `GRP`,
  and a loop body is free to set the groups first.
- **A combination of unit cases is a mapping.** `analyse_case(1001,
  of={axial: 1.35, shear: 1.5, weight: 1.0})` writes one `LCC` per case.
  That made `LoadCase` hashable, by identity (`eq=False`): it is a handle,
  and two cases with the same loads are still two cases.
- **A non-linear envelope is its own method, not a rule.**
  `nonlinear_envelope(1, cases=..., result_type=...)` writes `COMB ... EXTR
  NONL` with the cases under no `ACT`, and `result_type` is required,
  because the manual gives `NONL` no default. Making it `rule="nonlinear"`
  on `superposition` would have been a mode switch that changes how the
  cases are written and which argument is required.
- **A quad bedding carries no tension in a non-linear run, `CRAC` or not.**
  Two manuals say why, and it took both. ASE presets `CRAC 0` on a quad
  bedding that AQUA gave no value (`ase_1.pdf` 3.42, note 5), and AQUA
  presets `CRAC`, `YIEL`, `MUE`, `COH` and `DIL` to 0 together once one of
  them is given (`aqua_1.pdf` 3.12). The bed-uplift deck gives the same 99
  rows with `CRAC` left out, with `CRAC` and `MUE` left out, and with
  `CRAC 0` alone. That alone proves nothing unless the bedding would go
  into tension, so it was checked too: `CRAC 1E9` lifts the far corner
  3.7 mm instead of 29.4 mm. So `bedding(tension_limit=)` is a tension the
  bedding *may* carry, and a large one is what switches the cut-off off.
  The first draft said `0` switched it on, and the second named only one
  of the two presets. Running variants of a reference deck is how such a
  claim gets checked -- including the variant that shows the effect is
  there at all. Do it for the next parameter the reference cannot show.
- **A record name can mean two things in one module.** In SOFiMSHA,
  `QUAD 1 1 2 3 4` defines an element and `QUAD GRP 11` selects one for a
  secondary group. `check.py` learned `SELECTS`: when `NO` is a keyword, the
  corner references are not checked.

Smaller ones: `model.quad` is `model.brick`'s plane twin, thickness in mm as
`area` takes it, one value or one per corner. `model.bedding` writes `BMAT`
after its material, as `stress_strain` does. `node_load` takes a list for a
vector (`"PP"`) and an `eccentricity=Point(...)`, which is `EXX EYY EZZ`:
three numbers that travel together, which is what `Point` is for.
`LoadCase.copy` is `COPY`. `area(meshing="regular")` is `MCTL REGM`.
`model.bemess.control` gained `storage` (`RMOD`), `method` (`LAY`),
`shear_avoidance_ratio` (`RO_V`) and `minimum_shear_factor` (`MINS`), in the
manual's order; a cumulative design is one `with model.analysis(...,
module="BEMESS")` per step. `element_type("bedding")` is `QBED`.

The footing first loaded its wall on one node, and BEMESS warned of a steel
strain cut by concrete crushing at that node. That was the model, not the
deck: a wall delivers a line load. A load that makes a clean run warn is
worth reading before it is silenced.

#### The fourteenth model: a girder of solids that cracks

`tests/test_smeared_girder.py` rebuilds
`ase.dat/english/bric/bric_smeared_cracked_girder.dat`: a two-span girder
of 1152 hexahedra, a LADE concrete, and reinforcement given to BEMESS as
areas per group, analysed linear and then cracked. It settled four things.

- **A material may be its constants and a law.** `model.material()` is
  AQUA `MATE`, and `model.material_law(material, Lade(...))` writes `NMAT`
  after it, as `bedding` writes `BMAT`. A law is a dataclass naming the
  manual's `P1` to `P6`; only `Lade` exists, because only it has been used.
- **The BEMESS parameter run follows the mesh.** It was written in BEMESS's
  canonical place, after ASE, where a non-linear run that reads it as smeared
  reinforcement cannot see it. `_block_order` now puts it after the last of
  `MESH_MODULES`, which is where SOFiSTiK's punching example has it. Moved in
  this deck's original, it changes no printed digit.
- **A non-linear iteration amplifies round-off, and round-off follows the
  equation order.** The linear case agrees at all 1617 nodes to the printed
  digit; the cracked case to 0.01 mm. The original's post-iteration converges
  at 1.967 kN against a 2 kN tolerance, and the rebuild's does not converge in
  90 steps, in every node and element order tried. Every input that could
  differ was put back to the original's spelling and the warning stayed, so
  the test expects warning 191 and bounds the displacements, and says so.
  **Before blaming the numbering, run the original twice and once renumbered
  (`CTRL OPTI 2`)**: that is how the size of the noise was measured.
- `model.ase.control` gained `solver` (`SOLV`) and
  `tension_stiffening_strength` (`CONC V3`, written without the softening
  length a LADE law refuses), `model.ase.report(residuals=)` is `ECHO RESI`,
  and `analysis_system(post_iteration=)` is `SYST POST`.

#### The fifteenth model: a limit load, and a law with a closed form

`tests/test_buckling_bar.py` rebuilds
`verification.dat/benchmarks.dat/be13/buckling_bar.dat`: a cantilever whose
Euler load is found by a buckling eigenvalue and by a limit load iteration.
`tests/test_mohr_cube.py` runs `examples/mohr_cube.py`, one hexahedron of
Mohr-Coulomb soil crushed in unconfined compression. They settled four things.

- **`ULTI` is `model.limit_load_iteration()`**, written at `rank=-1` in a
  block of its own. `FAKE` is an end factor when positive and an accuracy
  when negative, so it is two arguments, `end_factor=` and `accuracy=`, and
  giving both raises. A sign that changes the meaning of a number is a mode
  switch in one parameter.
- **A limit load table is compared exactly up to the first divergence and
  loosely after it.** All 49 steps of the benchmark agree in load case,
  factor and verdict. Past the Euler load the tangent stiffness is nearly
  singular, and the converged displacements differ by up to 0.002 mm; the
  rows of a step that did not converge are not compared at all.
- **`Mohr` is checked against a closed form, because no reference fits.**
  Every shipped ASE deck with `NMAT MOHR` is a tunnel or a dam built with
  generators layer 3 does not write. One linear hexahedron under four equal
  corner loads has a uniform uniaxial stress, so it yields at `2c cos phi /
  (1 - sin phi)`. ASE accepts a step as convergent once the residual is
  under its tolerance, even after 90 iterations, so the test brackets the
  limit rather than equating it. **Look for a closed form when no deck
  fits**, and say in the test how tight it is.
- **A law is a dataclass, and `MaterialLaw` is the union** that
  `material_law` takes. `Mohr` names `P1` to `P4`; the softening and creep
  parameters go through `**extra`, because no model has used them.

#### The sixteenth and seventeenth models: fibre concrete, and a design an analysis reads

`tests/test_steel_fibre_concrete.py` rebuilds
`ase.dat/english/nonlinear_quad/steel_fibre_concrete.dat`, a strip cracked
with and without fibres, as two models (`build(fibres=False)`), because the
original redefines its concrete in a second AQUA block.
`tests/test_steel_fibre_design.py` rebuilds `bemess.dat/english/steelfiberdesign.dat`:
the same strip with a hand-built curve, designed by BEMESS, then analysed
with that design (`REIQ`). Both agree with the original at every node, from
the databases. `tests/test_fibre_slab_on_grade.py` runs
`examples/fibre_slab_on_grade.py`, which no deck matches: a quarter slab on
a bedding that carries no tension, checked against Westergaard (+2.5 %) and
by the bedding force of every step. They settled seven things.

- **`model.concrete` names the fibre strengths**: `design_tensile_strength`
  (`FCTD`), `post_cracking_strength_l1`/`_l2` (`FEQR`/`FEQT`) and
  `fracture_energy` (`GF`), in the manual's order. Without `FEQR`/`FEQT` the
  strip fails at the full load: AQUA gives a concrete a tensile strength the
  analysis uses only when one of them is given.
- **`stress_strain(points=[(eps, sig), (eps, sig, "spline")])`** writes the
  vertices after the header, and checks the manual's two rules: (0, 0) is a
  vertex, and the strains run one way, rising or falling.
- **`material_curves(curve)` is `NSTR KSV`, and the curve is required.**
  The manual says a quad keeps its linear modulus without `NSTR` and takes
  `ULD` with a bare one. Run, the strip gives 17.92 mm with no `NSTR`, with
  a bare one and with `KSV SL`, and 25.49 mm with `ULD`: it cracks on the
  serviceability curve either way. **Measure a manual's default before a
  docstring repeats it.**
- **`load_steps` writes one analysis per step**, `SYST PLC` from the one
  before, and each step carries the *whole* load: step 0.9 gives 25.38 mm
  against 25.49 mm in one go, where increments would give 41 mm. A step
  after the first repeats the one before with `LCC ... PLC YES` and adds
  the increase: a temperature load is in the primary stresses already, and
  copied in full it acted again in every step (0.90, 1.81, 2.79 mm at one
  factor). `analyse_case(repeated=)` writes those records.
  `push_iteration`, `primary_case="continue"` and `analyse_case("continue")`
  are `PUSH`, `PLC CONT` and `LC CONT`. `Result.unconverged` lists the cases
  of warning 191, because the database holds no documented flag for it.
  `analyse_case(of=[wheel], held=[dead])` writes `LCC ... ULTI OFF`, a case
  the limit load iteration keeps at its factor: half the strip's load held
  and a tenth raised fails at 0.5 + 0.1 x 5.365, 0.2 % from the plain limit.
- **An analysis that reads a design is written after it.**
  `designed_reinforcement(1)` is `REIQ LCR 1`, and it calls
  `ModelCore._follow("ASE", "BEMESS")`, so its block lands after the last
  BEMESS block whatever canonical order says. Same move as the parameter
  run: the script states a fact, the layout follows. It must be inside a
  `model.analysis()`, so the first ASE block, which the design reads, stays.
  A block that starts from a moved one (`SYST PLC` its case, or `CONT`)
  moves with it, or ASE stops with error 2074: `analysis_system` and
  `analyse_case` record what each block reads and computes, and
  `_derived_follows` carries the move along. It does not carry the
  reinforcement: such a step without its own `REIQ` fails.
- **An original can carry input that does nothing.** `steelfiberdesign.dat`
  has two BEMESS parameter blocks, and the second replaces the first
  entirely: deleting the first changes no digit, merging it into the second
  changes the deflection by 13 %. The rebuild writes the second only. Run
  the variant before deciding a record matters.
- **A bedding that carries no tension lies on the quad's local +z face**,
  along gravity, or ASE stops with error 449. `quad_grid` gives each quad
  the global axes, so a bedded slab built with it has Z down.

`graded_axis` and `quad_grid` are pure functions beside `brick_grid`: a
uniform element in each fine zone, growing outside them and towards the
middle of a gap between two. `LoadCase.circular_load(centre, r, kind, value,
angles=(0, 90))` is a circle or a sector as one `AREA` polygon with `TYPE
CONT` records; its radius is scaled so the polygon has the circle's area,
and the value is written once, because a CADINP line holds 255 characters
and every corner's value ran past it. The slab's bedding carries the load
it applies to 0.003 %. `Database.bedding_pressures`
(`213/LC`) and `Database.quad_states` (`215/LC`, cracks, crack widths, layer
strains) are the readers, and `quad_gauss_states` the same at the four
Gauss points: key 215 stores each element's record and then its points
(`NR` -1 to -4), so it is read in storage order, and the test checks that
each element's centre strain is the mean of its points. Where each point
lies is not documented. A layered quad stores nothing under `220/LC`. Stored units 1026 (m), 1081 (-) and 1155 (kN/m2)
joined `STORED_UNITS`. `model.ase.control` gained the rest of `CTRL CONC`
(`VAL` to `V5`) and `CTRL NLAY`. `ROADMAP.md` item 20 holds what is open.

`tests/conftest.py`'s import walk once visited every *path* through the
import graph; one more import made collection hang. It visits each module
once now.

#### The eighteenth model: a section that varies along an axis

`tests/test_varying_section.py` rebuilds `aqua.dat/english/aqua33_bridge.dat`:
a box girder whose height, bottom width and cross-fall change along a 160 m
axis. AQUA builds one section per node after the mesh. All 33 interpolated
sections and the master section agree with the original to the printed
digit. Interpolation along an axis needs the CABD licence option
(`aqua_1.pdf` 3.57). It settled six things.

- **A section variable is the one proper home of a delayed value.**
  `SectionVariable("HEIGHT", Q(4, "m"))` renders as `'=#HEIGHT'`, and
  arithmetic on it gives a `values.Formula`: quoted, with a leading `=`,
  which AQUA keeps and evaluates again at every station. A `Var` is read
  once, at input. A `Formula` carries its `leaves`, and a `PolygonSection`
  writes a `TVAR` for each variable its points, vertices and bars use: the
  variable is data, not a `Model` method, because `TVAR` belongs to a section.
- **A vertex may be measured from a named point.** `SectionPoint` is
  `SPT ... MNO 0`, a point of no material, and `reference=`/`direction=` on
  `Vertex`, `SectionPoint`, `Bar`, `Circle` and `CircleBars` write
  `REFP`/`REFD`. A record with two ends -- `LineBars`, `NonEffective`, a
  `ShearCut` segment -- takes a `SectionPosition` per end, which carries the
  same four fields.
- **A second point says how it is used, and a bare one is refused.**
  `towards(pt)` is `~PT`, polar; `along(pt)` and `scaled(pt)` are `+PT` and
  `*PT`, polar and scaling; `mirrored(pt)` is `-PT`; `z_from(pt)` is the bare
  `PT`, which is **Cartesian** -- y from the reference, z from the second
  point. The manual lists no `~`, and a run settled both: `REFE OR ~OM`
  puts a bar 100 mm from OR towards OM, at (3500, 120), and `REFE OR OM` at
  (3700, -120). `-OL` is not the mirror image of `+OL` either: written that
  way, the left flange zone gives the same master section and 137 different
  interpolated rows. A direction may also be an angle variable.
- **An axis is a named handle that collects its records**, as a `LoadCase`
  does: `axis.straight(40)` is `GAXA L`, `axis.vary(v, {s: value})` is
  `GAXV`, `axis.at(40)` is a `Station` -- a third spelling of a position,
  beside `Point` and `AtPoint` -- and `line(axis=)` is `SLN REF`.
- **A slope belongs to a point, not to the table.** `GAXV TYPE D+/D-/D*`
  fixes the slope (`DV`) behind, before or on both sides of one point
  (`sofimshc_1.pdf` 4.10): `Sloped(value, side="after")`. The roadmap had
  planned `interpolation="parabolic"` for the whole table; the manual says
  otherwise.
- **A function is evaluated in Python, as a table at every node.** The
  original gives three variables as `TYPE FUNC` formulas in `#S_ACT`. The
  original with just those three rows replaced by tables prints the same 33
  sections to the digit, and a wrong table changes 111 lines, so the test
  can see one. AQUA builds a section at a node and nowhere else; a table
  coarser than the mesh is not the same thing.
- **`INTE ALL` is derived.** A line with a section on an axis makes `Model`
  write `ECHO SECT` and `INTE ALL` in an AQUA block of its own,
  `INTERPOLATION_RUN`, which `_block_order` puts after the last mesh module
  and ahead of the BEMESS parameter run. The script says nothing.

**The rest of the section grammar is layer 3 too**, because the example
must read as the library at its best: `polygon_section` takes `layers=`
(`LAY`, by word: `"minimum"`, `"optional"`, `"sequential"`), `openings=`
(polygons of no material and `Circle`s), `non_effective=` (`NonEffective`,
with `ineffective_for=` naming forces rather than `TYPE` letters),
`line_bars=` (`LineBars`, `LRF`) and `circle_bars=` (`CircleBars`, `CRF`,
with `count=` for `A 4[-]`); `ShearCut` takes `start`/`end` segments and
`vy_factor`/`vz_factor`; `line()` takes `title=`.
`tests/test_varying_section.py` asserts the example writes no escape.

**A section writes its parts in one fixed order**: `TVAR`, `SPT`, `LAY`,
the outline, polygon openings, circles, `NEFF`, `RF`, `LRF`, `CRF`, `CURF`,
`CUT`. Two runs fixed it. `LAY` must come before the first bar of its layer
-- *Layer type may not be changed any more*. And AQUA prints a section's
parts in input order, so the master section's 187 printed rows agree with
the original's **in order** only when the deck writes them in its order.

Two records of the original are left out and say so in the example:
`CTRL LSUP 1` and `FIX PPMM`, for which `"fixed"` (`FIX F`) stands. A run
without the first and with the second prints the same master section, the
same 33 sections and the same structural points: measured, not assumed.

The angles `ALFR` and `ALFL` turn two points nothing refers to, so no
printed number shows them; a wrong sign passes. The test says so.
`ROADMAP.md` item 19 holds what is open.

#### The nineteenth model: an alignment in plan and elevation

`tests/test_alignment.py` rebuilds
`sofimshc.dat/english/bridge_design/Varying_Section.dat`: a two-span beam on
an axis that runs straight, through a clothoid into a 60 m curve and out
again, and crests under a 200 m vertical curve, standing on two sprung
bearings at each support. The 97 rows of ASE results, the 19 rows of the
plan and elevation tables and the section agree with the original to the
digit. A curve turned left changes 94 of the 97 rows, and a crest without its
vertical curve all 97, so the comparison sees the alignment. It settled five
things.

- **The plan is segment after segment, the elevation a table of heights.**
  `axis.straight(L)`, `axis.arc(L, radius=R)` and `axis.transition(L,
  start_radius=, end_radius=)` are `GAXA L`, `L R` and `L RA RE`;
  `axis.elevation(s, h, radius=)` is `GAXH`. A straight end of a transition
  is `None`, which CADINP writes as radius 0; a caller's 0 raises, because
  it reads as a curve. A height is positive against gravity.
- **A placement names a station, and is the origin of a level coordinate
  system.** `axis.placement("BB", 25.0)` is `GAXP`, and `with
  model.coordinates(pier):` writes `COOR GAXP` and, on leaving, `COOR WRLD`
  -- a CADINP mode is a `with` block. It is **not** a point on the axis with
  an offset: `SPT REF AX SX SY SZ` measures in the axis frame, which tilts
  with the gradient, and on a 5 % grade a bearing 2.5 m below the axis moved
  0.125 m along it. A run found that, not the manual.
- **Placements do not make the system.** The original lets `CTRL TOPO GAXP`
  generate the support points and spans from the placements. Layer 3
  declares them with `axis.at()` and `lines(axis=)`, so the handles exist in
  Python; the original rewritten that way gives the same 97 rows.
- **A bearing is a point, a coupling and a spring.** `point_spring(point,
  axial=, lateral=, direction="local_z")` is `SPTS`, a sub-record like
  `point_coupling`. The original's `FIX F->100` with `SPTP CZ VAL VALQ` and
  the rebuild's `SPTP KF REF 100` with `SPTS TYPE CZ CP CQ` give the same
  results.
- **`CTRL STYP` changes the beam forces.** The 2014 deck's `CTRL STYP 0`
  is `model.aqua.control(shear_method="force")`, `FORC`, which the manual's
  conversion table names and a run confirmed. Left out, AQUA's default mesh
  method gives other shear areas and another shear centre, and on a curved
  axis other forces. `GAX TYPE LANE` and `SECT BTYP 'BEAM'` changed nothing
  and are not written.

**The viewer works the axis out instead of guessing.** A point on an axis
holds a station, not coordinates, and a point inside `COOR` is in a local
system; `bearskin.view` once drew both as if their numbers were global, the
first at the origin. Now two pure modules do what SOFiMSHC and AQUA do:

- **`bearskin.alignment`** walks the plan (Simpson's rule on a heading whose
  curvature is linear in each segment), the elevation (parabolic crests over
  `R * |g1 - g2| / 2`) and the frames: a placement's is level, the axis's own
  turns with the grade. A positive radius turns towards +Y with Z down and
  towards -Y with Z up; a run settled that, not the manual. All 33 nodes of
  the alignment example agree with the database to 0.01 mm.
- **`bearskin.outline`** resolves a master section -- `REFP`, and `REFD` as
  `~` polar, `+`/`*` scaled against the master, a bare point as z-from, an
  angle -- and interpolates `GAXV`. **The interpolation rule is fitted, not
  read**: each piece between two rows fixes the slope at its start for
  `D+`/`D*` and at its end for `D-`/`D*`, so it is linear, a parabola or a
  cubic. It reproduces the slopes SOFiMSHC prints at plain rows and the area
  of every one of aqua33's 33 sections to the printed digit
  (`tests/test_outline.py`). In the alignment example one computed section is
  missing from the printout because AQUA merges sections whose variables
  differ by less than 1/1000 of their sum (`aqua_1.pdf` 3.57); that is the
  printout, not the geometry.

Whatever either module does not work out -- a tangent-polygon `GAXA`, a
`-PT` reference, a `FUNC` row -- is counted in the page's notes and not
drawn, which is the viewer's rule everywhere.

#### The twentieth model: a post-tensioned bridge

`examples/post_tensioned_bridge.py`: TENDON between SOFiLOAD and CSM, then
CSM's own design runs. What it taught:

- **A load case without `TYPE` takes the last action its block declared.** It
  does not mean no action. Bearskin had left `TYPE` off for `None`, and its
  docstring said the two were the same; they are only when the block declares
  no action. Here the prestress and the surfacing became traffic and were
  counted twice. `LoadCase` now writes `TYPE NONE`.
- **A wobble is in rad/m.** CADINP takes `[1/m]` and `[°/m]` and rejects
  `[deg/m]` (error 10171), so layer 3 takes radians. A value over 0.05 is
  degrees by mistake and raises.
- **TENDON keeps `CS` and the stressing for the tendons after it.** Layer 3
  writes both before every tendon, so that none depends on another.
- The forces agree with the hand calculation in the TENDON manual (chapter
  4): `tests/test_tendons.py`.

#### The twenty-first model: a section cast in parts

`examples/composite_beam.py` rebuilds `csm3_composite_beam.dat`: a precast
girder and the deck cast on it, as one beam element. What it taught:

- **Creep needs elements along a beam.** AQB computes the creep curvature at
  the ends of each element and at the sections between them. The original has
  four sections in 12 m; with only the two ends the elastic stages agree to
  the digit and the creep moment is wrong by 200 kNm. Nothing warns.
- **`VERT EXP` is the value of the edge that starts there**, not the geometric
  mean the manual gives: only that reproduces the `deff` AQUA prints. So an
  outline mirrored in Python takes each value from its neighbour.
- **An analysis after CSM takes every group**, the removed falsework too.
  `GRP 'CSM' CS 55` (`Model.analyse_at_stage`) is what stops it.
- **One steel in two concretes** warns (10468); the slab wants its own.

#### Beyond the continuous beam

Layer 3 grew a bridge's worth of methods; the open items are `ROADMAP.md`
item 21. They were written with no SOFiSTiK
installation to hand and checked only against `tools/stub_bindings.py`, then
verified against a real `.err` file and a real run.

- `model.secondary_group(name, quads=[...])` and `model.result_set(name)` put
  already-meshed elements into a second group and track concurrent forces.
  `Model` writes SOFIMSHA's `SYST REST` once ahead of them, because a group
  filled from an empty database collects nothing.
- `model.group_stiffness_reduction(group, modulus_x=0.4)` covers a
  cracked-stiffness run. `model.buckling_analysis(primary_case=...)` runs in
  a block of its own, inside `with model.analysis(...)`: ASE wants `SYST PLC`
  before the `GRP` records. See *One module, more than one block*.
- `model.construction_stages()` holds the erection sequence. Both its stage
  table and its activation table sort by stage number, stably, so which Python
  module ran first does not decide what the timeline looks like.
- `LoadCase.surface_pressure` and `LoadCase.temperature_gradient` are the 2D
  counterparts of `line_load`, over a general `quad_load`. A group is selected
  as `QUAD FROM GRP TO <no>`: `FROM` takes an element number or the keyword
  `GRP`, and `TO` then carries the group. There is no `GRP` parameter on
  `QUAD`, whatever the hand-written decks appear to say.

Deliberately **not** curated, because the `.err` files carry no meaning:
CSM's stage `TYPE` vocabulary, BEMESS's `THRE` angles, and everything in
milestone 5. Guessing what a keyword means is worse than
`model.control(...)`.

#### `tools/stub_bindings.py` — layer 3 without a licence

Writes fake layer-2 bindings that register the command names and no
parameters, so `Model` builds records instead of raising. It checks the
**shape** of a record -- call order, `Kw` against `Str`, comma lists,
indentation, which block it lands in -- and **validates no parameter name**.
CI runs the suite against it. `tests/real_bindings.txt` lists the tests that
need real bindings, and `tests/conftest.py` expects those, and no others, to
fail. `install` refuses to overwrite real bindings.

**It is a scaffold, not a check.** Three of the methods above passed it while
writing CADINP that SOFiSTiK rejects: `QUAD GRP`, which is not a parameter;
`QUAD 1651,3113` in SOFIMSHA, which fills `NO` and `N1` and so reads the
second element number as a node; and a secondary group numbered rather than
named. Nothing is verified until it has run.

#### `bearskin.check` — pre-flight validation

`check(deck)` reports enum values the `.err` file does not list, invalid CADINP
unit tokens or incompatible physical dimensions on `Q(...)` values, duplicate
object numbers, references to objects nothing declares, and text longer than
its parameter keeps (`ParamSpec.length`: a text parameter's `XXXX` slots in
the `.err` file are the four-character items it runs on into). `Model.check()`
builds the deck and checks it. Problems carry the block's trace comment, so
they name the Python that produced them.

It works on the **deck**, not on `Model`. A model built from layer-3 methods
alone passes by construction, because `Ref` handles carry the numbers; the
faults arrive through the escape hatches, and those are in the deck like
anything else. Nothing here raises: `coerce()` deliberately stays a formatter,
and enum lists in the `.err` file are not always complete. Unit checking treats
unknown/undeclared command parameters as unconstrained so valid `Q(...)` units
on them still pass, while still rejecting unknown CADINP unit tokens (such as
`deg`/`degree`, which CADINP refuses in ASCII input) and dimension mismatches on
declared parameters (allowing AQUA bar counts `[-]` and section ratios `[o/o]`).

Three hand-written tables give the records their meaning, because the `.err`
file says a parameter is a reference but not what it refers to:
`DECLARES` (record defines an object), `REFERENCES` (parameter names one) and
`TYPED` (the record says what it points at, as `LINE SLN 1`). Grow them the
way `settings.py` grows: when a model needs one, not in anticipation. A record
in none of them still gets its enum values checked.

Not checked: **order**. A reference resolves against the whole deck, so a
point declared in a later block counts as declared, which SOFiSTiK would
refuse.

**A section has more records than `SREC` and `SECT`.** `SVAL`, `EDGB`, `SCIT`
and `CABL` each define one. `PROF` defines one only without a `SECT` above
it; inside a `SECT` its `NO` numbers the shape (`aqua_1.pdf` 3.46), so it
declares a section and is never reported as a duplicate. Until December 2026
a line on a rolled profile was "never declared", which blocked a deck
SOFiSTiK runs.

The tables were kept honest by running them against all three examples; every
false positive they produced (a group named by many lines, `RTYP 'ASYM:F'`,
`CTRL DEFL I,II`) is now a case in `tests/test_check.py`.

#### `bearskin.cli` — the model script's command line

`main(build)` is the tail every model script had copied: build the deck, run
`check()` and print problems to stderr, then either print the deck to stdout or
write it and run SOFiSTiK. A script ends with
`raise SystemExit(main(build))`, and `build` may be a `Deck`, a `Model`, or a
callable returning either (`resolve()` sorts that out).

It exits 1 only when the run reported errors; a missing installation prints a
note and exits 0, so a machine without SOFiSTiK does not fail a script.
stdout gets LF, because the console translates newlines itself; the written
file keeps CRLF.

#### `bearskin.duct` — the curve TENDON fits

The viewer draws a tendon before the run, so it has to fit the spline that
TENDON fits, and the manual does not say which. Measured on SOFiSTiK 2027,
from the B-spline stored at `3/igref` (`CGAXD_CPT`, `CGAXD_NKN`), which
`41/duct` (`CTENDSPLI`) names:

- **It is not the C2 spline.** That one is right for three points and up to
  60 mm off for five. The slope at a point that gives none is the mean of the
  two chords weighted by the *other* chord's length, so it depends on the two
  neighbours alone; a free end has no curvature, but between two points
  alone it takes the slope of the chord.
- **A coordinate given at one point alone is taken as 0**, and one given at
  several keeps its value past the first and the last of them.
- **A radius ignores `DVS`.** The arc is level with the mean of the chords,
  and TENDON refuses a radius beside a slope other than 0 with error 2125,
  whose text is about `DL` and `DR`.
- **`AXES KIND BEAM TYPE POLY` is the beams under the polygon**, not the
  polygon: a corner the beams do not turn is not there.
- **`AXES S` does not move the stations.** With `S 5`, stations still ran
  from 0, and a point past the end was clamped to it. The manual says
  otherwise, so the viewer counts such a duct and does not draw it.

`tests/test_duct.py` runs SOFiSTiK and holds the curves to 2 mm (8 mm by an
arc) and the local frames to 6 mm.

#### `bearskin.view` — the geometry before the run

`python -m bearskin.view examples/integral_bridge --once page.html` draws the
structural geometry of a model script with three.js, from the records in the
deck: it walks them as `check.py` does, and parses nothing. `scene()` is the
JSON, `page()` puts it in `view.html`, `load()` runs a script's `build`
without its `__main__` block. Anything it does not read -- `raw()` text, a
`Var` coordinate, a record it has no handler for -- is counted on the page,
never dropped in silence. `Record.source` carries each record's Python line
for it; it is never rendered. SOFILOAD is read too: Python works out every
arrow (position, direction, value) and the page only draws them, so the
tests can check a load without a browser. An expression of numbers alone,
`114.8/1.35`, is evaluated for the arrow length and shown as written.

Without `--once` it serves the page and redraws it on every save. Each
rebuild runs in a **fresh process** (`Worker`, this module with a hidden
`--worker`), because `importlib.reload` does not reload what a script
imports and a model split over modules is the case that matters. The watch
loop starts the next worker after each rebuild, so it has imported bearskin
before the save; it must import nothing from the script's folder, and a
change to bearskin makes it stale (`Worker.fresh`). The
page gets each scene over Server-Sent Events from `http.server`, so the
watch loop, like the rest of bearskin, needs nothing outside the standard
library. A failed build keeps the last scene and sends the traceback.
`--run out.dat` runs each deck that builds, and cancels a run the next save
overtakes. `run.start()` is the non-blocking half of `run()`, and
`Running.cancel()` uses `taskkill /T` on Windows, because `sps.exe` starts
one process per program block and killing `sps` alone leaves that one
computing. `ROADMAP.md` item 13 holds what is still open.

## Reading the results database

`bearskin.cdb` reads the `.cdb` through SOFiSTiK's own DLL, and it follows
the layer-2 rule: **nothing of SOFiSTiK's is committed or shipped.** The DLL
(`interfaces/64bit/sof_cdb_w-<version>.dll`) and the ctypes record classes
(`interfaces/examples/python/sofistik_daten.py`, generated by SOFiSTiK per
version) are loaded from the installation the first time a database is
opened. `tests/test_run.py` checks that importing bearskin loads neither.

Two halves, as layers 2 and 3 are:

- `Database.records(name, kwl)` is generic: every record of one class under
  its key, as dicts, with SOFiSTiK's field names less `m_`. The first key and
  the selector come from the comment beside the class (`# 102/LC:Z!`), which
  `_specs()` parses, so one key holding several record classes is sorted out
  by `selects()`. That is `cdbase.chm`'s notation, documented there.
- The named readers -- `load_cases`, `nodes`, `displacements`,
  `reactions`, `beam_forces`, `quad_forces`, `bedding_pressures`,
  `quad_states`, `quad_gauss_states`, `design_forces`,
  `design_cases`, `design_reinforcement`, `reinforcement_layers`,
  `section_layers`, `quad_design_cases`, `quad_reinforcement`, `bricks`,
  `brick_stresses`, `nodal_stresses` -- return
  a long-format pandas frame, with each column's
  implicit unit code in `frame.attrs["units"]`. pandas is the `results`
  extra, imported only when a named reader is called. The database holds
  base units (m, rad, kN); the printout scales displacements to mm and mrad.
  **`attrs["units"]` comes from `cdb.STORED_UNITS`, never `errfile.UNITS`**:
  `cdbase.chm`'s Implicit Units page gives each code a base unit (stored)
  and a default unit (input, printout), and the two differ by powers of ten
  for 1011, 1020 and 1090.

**`at=` takes the handle that made the object.** `beam_forces(case,
at=span)` reads the beams the mesh generated on a `LineRef`, and
`displacements(case, at=support)` the node on a `PointRef`. Both maps are
read from the database, not assumed, and a handle of the wrong kind raises:

- **A node knows what it lies on.** `NCOD` bits 6-7 give the kind (0 point,
  1 line) and `NCOD >> 8` its number (`cdbase.chm`, record NODE). That is
  `nodes_on_point`.
- **A line is stored in parts.** SOFiMSHC splits a line at every point on
  it; the heritage record `31/0` (`CGLN_MATC`) lists the parts, and each
  part lists its elements in `31/NR:121` (`CGLN_ELNR`) as a packed sequence,
  `1001, -1010` for 1001 to 1010. That is `beams_on_line`. Line 1 of the
  continuous beam is the parts 1001 and 1002; a line nothing splits is its
  own one part. In `wommelsdorf_beam.py` beam 1011 lies on line 1012,
  which is the case for taking the handle rather than a typed number. An area lists its quads the
  same way, in `32/NR:121` (`CGAR_ELNR`), and is not split: that is
  `quads_in_area`. An `Area` carries its `AreaRef` in `.ref`, and `_kind`
  looks through it.
- **An element handle is refused.** A `BeamRef` or `QuadRef` holds the
  number SOFiMSHA was given, and an element group offsets it, so `at=`
  takes the element's number in the database, never its handle. A case
  must be a load case: `beam_forces(span)`, the case left out, raises
  instead of reading case `span.no`.
- **`KFIX` holds the free degrees of freedom**, one bit each, so a node is
  supported when one of the seven low bits is clear. `reactions` with no
  `at=` reads those nodes, plus elastic supports (`NCOD` bit 4).

Three things from `cdbase.chm` that are easy to get wrong:

- **A record is as long as what was stored.** `sof_cdb_get` returns the
  length; a field past it was not stored and is left out, never read as
  zero. The ASE run of `continuous_beam.py` stores no beam deformations
  although the manual says ASE does.
- **A negative beam number is the left side of a jump**, not a different
  beam. `beam_forces` reports `abs(nr)` and a `jump` column.
- **One database at a time.** `sof_cdb_kexist` takes no index and asks the
  database the DLL opened last, so `Database` refuses a second while one is
  open, rather than let it answer for the first.
- **A read locks its key until the end of the key**, so `_read` always runs
  to the end. **And the read pointer stays there**: a second read of the
  key returns nothing unless it rewinds, which `_read` does with a length 0
  and `Pos` 0. Pass the buffer, not a null pointer; the DLL throws on null.
- **Text comes in two encodings.** A `[str]` field (a title, a
  designation) holds two Unicode characters per integer, `65536 * c2 + c1`
  (`cdbase.chm`, Environment): `text()`. A `[chr]` field (an action's
  letters in `CLC_CTRL.ITYP`) holds four ANSI characters, low byte first:
  `characters()`. `sofistik_daten.py` types both as `c_int`, so the chm's
  field type is the only way to tell; read it before decoding a new one.
- **Where MAXIMA stores superpositions.** `SUPP ... ETYP DSLN` stores under
  key 122 (`CDSLN_FTR`), so `design_forces(2125)` reads case 2125 of
  `quad_tbeam.py` while `beam_forces(2125)` is empty. `ETYP BEAM` stores
  under `102/LC` (`CBEAM_FOR`) and `ETYP QUAD` under `210/LC` (`CQUAD_FOR`),
  both with `CLC_CTRL.kind == 2`, so `beam_forces()` and `quad_forces()`
  read them directly (`ETYP QNOD` writes `211/LC` `CQUAD_NFO`, readable via
  `records()`). `cdbase.chm` gives 102, 112, 122, 142 and 219 one layout,
  which is `_sections`.
- **The chm's selector can be longer than `sofistik_daten.py`'s.**
  `126/DC:+:+` tells the reinforcement record (`NQ > 0`) from an info
  record (`NQ = 0`), and the comment in `sofistik_daten.py` stops at the
  first `+`. `design_reinforcement` applies the second itself. Read the
  record's `@Rec:` line in the chm before trusting `selects()` alone.
- **A documented field can still be wrong.** `CDSLN_RFC.asl` is "Area of
  layer 0:9" in the chm, and holds a factor on each layer's base area: the
  bars AQUA put in that layer of the cross-section `NQ` names, one
  `CSECT_PRF` record each (`9/NR:200`, layer `IR % 10`, area `AS`).
  `cdbtypesct.h` defines `PRF_IR_BITS = 10` and packs non-effective and
  outside flags into `IR // 10`, so `IR % 10` keeps the layer `0..9`.
  7.5495 x the 2.37 cm2 of layer 2 is the printed 17.89 cm2.
  `section_layers` sums the bars and `reinforcement_layers` multiplies out;
  layers 1 and 2 are checked against BEAM's `As,z+` and `As,z-`, and layer
  1 against WinGRAF. `asum` is not the sum of every layer: AQUA fixes an
  `SREC`'s side bars (layer 3) unless `RTYP` ends in `:F`, a fixed layer
  keeps its basic area, and `asum` leaves it out; even under `RTYP ...:F`
  with `CTRL AXIA BIAX` and horizontal loads, BEAM designs only layers 1
  and 2 (layer 3 drops to `0.0001` under `CTRL AMIN NO`, and `asum` still
  equals layer 1 plus layer 2). The basic area is the bars' (factor 1.0)
  only where the section gives `ASU`/`ASO`; without them it is nothing
  (0.0001). Four runs of the continuous beam showed it -- original, `ASYM`,
  `ASYM:F`, no areas -- and the fixed 3.16 cm2 lowers what BEAM puts in
  layers 1 and 2 by 1.38 cm2. AQUA expands `LineBars` (`9/NR:211`),
  `CircleBars` (`212`) and `PerimeterBars` (`210`) into `CSECT_PRF`
  alongside their descriptor records (which end in an `ir < 0` terminator),
  so `section_layers` sums them and raises `CdbError` if an active
  line, circular or peripheral record (`9/NR:201`, `202`, `210`, `211`,
  `212`) names a layer that has no bars in `CSECT_PRF` (a mixed layer
  that already holds point bars alongside an unexpanded descriptor is not
  distinguished by layer presence alone).
- **BEMESS quad reinforcement (`260/DC`).** Key `260/DC:0` (`CQUAD_RIC`)
  holds a max/min pair at `NR = 0`: `quad_design_cases` reads the first
  (maxima) record with its distribution `title`. Key `260/DC:+`
  (`CQUAD_REI`) holds one record per quad, returned by `quad_reinforcement`:
  `o` (*oben*) is BEMESS's printed `asu`/`asu2`/`asu3` and `u` (*unten*) is
  `asl`/`asl2`/`asl3`; `wk6[0..5]` maps to `wko..wkui`. BEMESS stores
  uncomputed fields as `-99999.0`, which `_finite()` maps to `NaN`, and
  `rio..riui` pack 4-byte `[chr]` direction labels into `c_float` fields
  in `sofistik_daten.py` (omitted from the frame; readable via `records()`).
- **`keys(kwh)` lists what is stored**, through `sof_cdb_kenq_ex`. That is
  how `load_cases()` finds the cases no script declared, such as MAXIMA's
  superpositions (2125, 2126, ... in `quad_tbeam.py`).
- **A trailing array is a buffer, not a count.** `CGLN_ELNR.m_nr` has room
  for 253 numbers and stores as many as there are. `_unpack` keeps the
  items the returned length covers.

Test a reader against the printout of the same run (`tests/test_cdb.py`):
two independent readers of one result agree to half a printed digit,
because SOFiSTiK rounds what it prints from what it stores.

### Slices through solids

`bearskin.slices` cuts the solid elements of a database with a plane and
draws the stresses on the cut. A solid prints no section forces and its
stresses are inside it, so a cut is how one is documented. It needs numpy,
and matplotlib for `plot()`; both are in the `results` extra.

```python
with Database(cdb) as db:
    slice_ = read(db, case, Plane.at(y=0.5, up=(0, 0, -1)))
plot(slice_, "s_uu")        # colour field, principal crosses on top
slice_.resultant()          # N, Vu, Vv, Mu, Mv, Mt on the cut
slice_.frame()              # one row per polygon
```

- **Three halves, data first.** `cut()` is pure geometry over node,
  element and stress mappings, and is tested without SOFiSTiK. `read()`
  feeds it from the database. `plot()` draws. The CDB gained `bricks()`,
  `brick_stresses()` and `nodal_stresses()` beside them.
- **One rule cuts every convex element.** Every pair of corners on either
  side of the plane is cut, and the outline is the convex hull. A face or
  body diagonal gives an inner point the hull drops, so a hexahedron, a
  tetrahedron and anything convex are the same code. A tetrahedron is
  stored in the eight slots of `CBRIC` as `n1 n2 n3 0 n4 n4 n4 n4`.
- **Nothing may depend on how the cut is drawn.** A polygon is
  integrated as a fan from the mean of its vertices, carrying their mean
  value, not from its first vertex: which vertex is first depends on
  `up`, and under a bilinear field the two diagonals of a quadrilateral
  integrate differently (N = 1/3 or 1/6 for 1/4, found in review of
  PR 7). And a drawing interpolates the six components and works the
  field out at each point (`_drawn`), because a principal value is not
  linear in them. Both have a regression test.
- **A plane through a layer of nodes cuts each face once**, from the
  element behind it. Without that, the face between two elements counts
  twice.
- **Two sources of stress, and neither is right everywhere.** Nodal stresses
  (`311/LC`) are continuous, and catch a bending moment: qL2/8 to 0.1 % in
  `volume_beam.py`. But a node is the mean of its elements, so under a
  nodal load a cut inside a layer reads the mean of two layers' shear:
  3712.5 kN of 3960 in `brick_compression.py`. Element stresses (`310/LC`)
  keep that equilibrium exactly, and lose `1 - 1/n2` of a moment over `n`
  elements, the midpoint rule. **Draw from the nodes; take section forces
  near a concentrated load from the elements.** The module docstring and
  `tests/test_slices.py` carry both numbers.
- **A slice with element stresses agrees with DECREATOR's shear to the
  stored digit.** DECREATOR integrates the same solids, from the Gauss
  points, so its moment is the exact one and the slice's is the midpoint
  rule. That is the independent check of the integration.
- **Strains are the same cut, from `read_strains()`.** The database stores
  them per element only (`313/LC`), so a strain slice is constant on each
  polygon. Its shear strains are **engineering** strains, `g_uv = 2 e_uv`:
  tau / gamma is the shear modulus of C 40 in every element of
  `brick_compression.py`, which is how that was settled, and the tensor is
  built from half of each. A `Quantity` (`STRESS`, `STRAIN`) carries the
  names, units and that factor, and `resultant()` refuses a strain slice.
  It is a separate reader, not `read(quantity=)`, because with no nodal
  strains the switch would change which `at=` is legal.
- **A `Resultant` acts on the part behind the plane**, as a section force
  does: `n` positive in tension. For a sagging beam cut at an x and drawn
  with z down, `mu` is negative; `force()` and `moment()` give the global
  vectors, which do not depend on how the plane is drawn.

### Shell forces from stacks of solids

`bearskin.stacks` integrates the hexahedra under each cell of the plan
through the depth into the forces of a shell at that cell: `nxx nyy nxy`,
`mxx myy mxy`, `vx vy`, local axes the global ones, `mxx > 0` tension on
the +Z face. BEMESS designs a shell and not a stack of bricks, so this is
how a solid slab or foundation reaches a design. Same three halves as
slices: `integrate()` pure, `read()` from the database, `plot()` in plan.

```python
with Database(cdb) as db:
    stacks = read(db, case)
stacks.force("mxx"); stacks.frame(); plot(stacks, "mxx")
high, low = envelope(read(db, c) for c in cases)
```

- **The integral runs over the Gauss points**, `CBRIC_STR.SG`, with their
  Jacobians: the element's own 2 x 2 x 2 rule. So it has neither cost of
  the slice stresses, and a cantilever's `mxx` and `vx` agree with the
  statics to the printed digit in every cell, the clamped one included.
- **The Gauss order was found, not read.** `cdbase.chm` does not give it.
  Fitting all 48 orders to the nodal stresses interpolated to the same
  points picks one, the same in four meshes and three runs:
  `GAUSS_POINTS`. Bit 2 is xi > 0, bit 1 eta > 0, bit 0 **zeta < 0**.
  The test repeats the fit. A wrong zeta sign costs `2/n2` of a moment
  over `n` layers, which a test with many layers barely sees, so the test
  that pins it uses one.
- **The order refers to the stored corners**, `CBRIC.NODE`, which are not
  always the deck's. SOFiSTiK stores every hexahedron turned the same way,
  `(1->2) x (1->4)` away from corner 5. `brick_cantilever.py` gives one
  slab right-handed and one left-handed, and both are stored alike.
- **The vertical of a brick is found, not assumed.** The volume beam
  stores its hexahedra with corner 1 to 5 across the beam. A stack takes
  the natural direction closest to Z.
- **What would be wrong in silence raises.** A brick that is not a
  vertical prism, two bricks of one stack that do not touch, and two
  stacks that overlap in plan, which is a plan grid that changes between
  layers. A tetrahedron is skipped and listed in `Stacks.skipped`.
  `read(elements=)` takes a slab off the soil it rests on.
- **Both checks were too weak at first, and a review found them.** Two
  faces of opposite slope have the same mean Z, so faces are compared
  corner by corner. Two cells offset by half a cell each have their centre
  on the other's edge, so the overlap test is a separating axis, not a
  centre in a polygon. Each has a test that reproduces it.
- **A shell model gives the same eight forces.** `shell_forces(db, case,
  stacks)` reads a shell model's QUAD forces at the centre of each stack.
  `examples/stack_shell.py` is two cantilever slabs, along x and along y,
  as solids and as shells, under bending, twisting and an in-plane load.
  Away from the clamp and the loaded end, every loaded force agrees in
  sign in every cell, and within 0.3 % (moments), 1 % (`mxy`, membrane)
  and 3 % (shear). The twisting case's shear is left out: a shell carries
  torsion as edge shear at a free edge, and a solid does not.
- **A quad's local axes are not the right-hand rule of its corners.**
  Corner 1 to 2 along +X and 1 to 4 along +Y gives local y = -Y and
  z = -Z; 1 to 2 along +Y and 1 to 4 along +X gives the global axes, and
  local x follows global X either way. Found from `CQUAD.t` and confirmed
  by the shell cantilever hogging. `shell_forces` reads `CQUAD.t` and
  refuses a quad in other axes rather than turning its forces.

## Running SOFiSTiK

`bearskin.run.run(dat)` shells out to `sps.exe`, in the `.dat` file's directory
because SOFiSTiK writes its output beside the input. Exit code 0 means success,
1 means the run aborted.

Diagnostics come from `<name>.error_positions`, one JSON object per line.
Two things about that file cost time to find, so do not undo them:

- **It is written with a UTF-8 BOM.** Read it with `utf-8-sig` or every first
  message is lost to a `JSONDecodeError`.
- **Use `position.line`, not the top-level `line`.** The top-level number counts
  the echoed listing, which includes lines SOFiSTiK inserts; `position.line` is
  the real `.dat` line.

A malformed line now raises rather than being skipped. That is deliberate: the
BOM bug hid behind a silent `continue`.

**SOFiSTiK writes no `.error_positions` on a clean run**, so the warnings of
a run that did not fail are only in the `.prt` protocol, and `_parse_protocol()`
reads them from there. Its `input line` is not the `.dat` line (it counts the
program's listing), and the program blocks it names do not count `+PROG`s,
because `+apply` runs a second deck's blocks in between. So a message from
the protocol carries `program` and no line. `_parse_console()` is the last
fallback. A run with no licence reports neither file nor a numbered error;
`_licence_problem()` turns that into error 0.

Tests that need a real installation are gated on `find_sofistik()` succeeding
(`needs_sofistik` in `tests/test_run.py`). Keep new runner tests split the same
way: parsing and traceability from fixtures, execution behind the marker.

### Traceability

This is the concept's promise, and it now works end to end. `Model.add()`
captures the first stack frame outside the package (`model._caller()`), stores
it on the `Entry`, and `Model.deck()` puts it on the block. `Deck(trace=True)`
writes it as `$ generated by ...`, and `run._attach_sources()` maps a reported
`.dat` line back to the nearest such comment above it.

If you change the trace comment format, change `TRACE_PREFIX` in `run.py` and
`Block.render()` in `emit.py` together.

## Working with `.err` files

`bearskin.errfile` implements the format documented in
[andreasniggl/sofistik-skills](https://github.com/andreasniggl/sofistik-skills)
(`sofistik-cadinp/ERR_FILE_FORMAT.md`). Three things that document leaves
implicit or that surprise, all confirmed against SOFiSTiK 2027:

- Unit codes on a `-*2` line align with the 4-character **name** field of each
  5-character block, not the block start, so they line up with the parameter
  names on the line above.
- A `-*0` line whose command-name slot (cols 4-7) is blank is always a
  continuation of the current command.
- **Some commands are registered by name only, with no parameter list.** AQUA's
  material records are the important case: `CONC`, `STEE`, `NORM`, `MAT`. For
  these `CommandSpec.declared` is `False`, nothing is validated, and every
  keyword argument is passed through. 18 of the 60 `.err` files in SOFiSTiK 2027
  carry no command section at all.

`tests/reference/mymod.err` is a hand-built fixture with exact column
alignment. If you edit it, keep the 5-character blocks aligned or the parser
tests become meaningless.

## Keeping the project open source

Two rules, both cheap to follow and expensive to undo:

1. **Nothing proprietary is committed.** See the layer-2 note above.
2. **No dependency on in-house or proprietary code.** An in-house CDB
   reader exists; bearskin must not use it, copy it or name it.
   `bearskin.cdb` is bearskin's own reader, written clean from what the
   installation ships -- the C interface and key catalogue in `cdbase.chm`,
   the record classes in `interfaces/examples/python/sofistik_daten.py`, and
   the Python examples beside it. Whoever extends it must not read the
   in-house one. `Result.open(reader)` still takes any other reader.
   What a run *prints* is read by `bearskin.printout`, which was the test
   harness's readers; `tests/conftest.py` and `tests/reference_run.py` still
   re-export them under their old names.

## Escape hatches

These are non-negotiable per `concept.md`. Every level keeps one:
`Kw`/`Str`/`Raw`/`Var` for a value, `Record(...)` for a record layer 2 does not
cover, `block.raw("...")` for verbatim text.

## Style

- Loops are unrolled in Python. Do not emit CADINP `LOOP`/`LET$` control flow.
  The exception is a value only known at SOFiSTiK runtime, which stays a `#`
  variable (`values.Var`); nothing in the codebase needs one yet.
- Output must be deterministic, so diffs between builds are meaningful.
- Layer 2 keeps the CADINP parameter names, lowercased, so the SOFiSTiK manual
  stays usable. Renaming is only allowed in layer 3, which is openly a different
  abstraction.

## Finished roadmap items

Moved here from `ROADMAP.md` when they were done, for the reasoning. The
numbers are the ones they had there.

### Item 3: Use the implicit unit codes we already parse

**Status:** done (November 2026).

`errfile.UNITS` now holds all implicit codes (`1000`–`1300`, CADINP Default
column of `cdbase.chm`'s "Implicit Units") and `errfile.EXPLICIT_UNITS` holds
explicit codes below 1000 (`1`–`426`); `errfile.unit_name()` normalises
leading-zero codes (`"0005"`, `"0117"`) and feeds both `generate.py` docstrings
and `bearskin.check`. `bearskin.cdb.STORED_UNITS` holds the CDB base units
for all implicit codes (`1000`–`1300`), kept strictly separate from
`errfile.UNITS` where the two differ (`1011` m/mm, `1020` m2/cm2, `1081`
`-/o/oo`, `1090` kN/m2 / N/mm2, `1200` rad/degree, `1029` m2 / cm2).

`bearskin.check.check()` now runs a `"unit"` check on every `Q(value, unit)`
value: it rejects unknown CADINP unit tokens (case-insensitively, rejecting
`deg`/`degree` in ASCII decks with a hint to use `rad`, `mrad`, or `gon`) and
checks dimension compatibility against `.err` implicit/explicit codes while
allowing documented AQUA bar counts (`[-]`), section property ratios (`[o/o]` /
`[%]`), and `1029` area-or-area-per-length slots.

### Item 7: Openings in a polygonal section

**Status:** done (November 2026), for item 19.

`polygon_section(openings=[...])` takes each hole as the vertices of a
polygon or as a `Circle`, and writes `POLY O MNO 0` or `CIRC ... MNO 0`.
The manual (`aqua_1.pdf` 3.39) says a true hole is a polygon or circle of
material 0, and that the older `POLY I` and the double-pass outline should
be avoided, so neither is written. `aqua33_bridge.dat`'s cell and three
ducts agree with the original to the printed digit.

`later_parts=[SectionPart(stage, ...)]` adds the parts of a section that are
cast later (December 2026, `CS`); see `examples/composite_beam.py`. Left out
until a model needs it: a part that is removed again (`ATIL`, which the manual
advises against), stiffness factors by stage (`SV`), and the outline of such a
section in the viewer.

### Item 8: State the unit of every layer-3 dimension

**Status:** done (November 2026).

Layer 3 takes its section dimensions in millimetres and its stations in
metres, and the docstrings state those units (`RebarLayer`, `Section`, `Bar`,
`PerimeterBars`, `Model.section`, `Model.reinforcement`). `_quantity()` and
`_millimetres()` in `model/core.py` pass through any value that renders
itself (`Q(...)`, `Var`, `Expr`) while adding the default CADINP suffix to
plain numbers across `RebarLayer`, `Vertex.radius` / `second_radius`,
`PerimeterBars.cover`, `PolygonSection.max_edge`, and `Model.reinforcement`;
fields that emit plain numbers (`Section.width`, `flange_width`,
`flange_height`, `Bar.diameter`, `LineBars.diameter`, `CircleBars.diameter`,
`PerimeterBars.diameter` / `spacing`) accept `Number` directly. Suffixes on
`Section` covers and `BEAM LRF` stay intact for the byte-exact test.

Positions remain settled the other way: every coordinate parameter in the
`.err` files carries unit code `1001` (metres), so nothing in layer 3 adds
`[m]` to a `Point`.

### Item 12: Ergonomics: what the examples ask of a reader new to SOFiSTiK

**Status:** done (November 2026); 12.14 was closed by items 3 and 8. Found by
reading every example in October 2026 as an
engineer who knows FEM and not CADINP. Each sub-item names the examples it was
seen in, so it can be checked again once it is done. Ordered by value.

#### 12.1 -- 12.13 Done

Supports and releases by degree of freedom, sub-records that take their
parent, one shape for every load method, and gravity stated in every example
that can state it. See *Supports, releases and loads, in an engineer's
words* above.

`model.lines(points, closed=False)` writes a chain or a closed loop of
structural lines, and replaced `_loop` in `quad_tbeam` and `quad_bridge`, the
modulo comprehension in `punching_check.py`, the four hand-written edges of
`plate_buckling.py` and the span comprehension of both Wommelsdorff examples.
`Sketch.loop` stays: it shares a line between two areas that touch, which
`lines()` does not.

`model.superposition(no, rule="fundamental", base_case=2100,
cases=[dead, left, right], title="ULS")` names the EN 1990 rule
(`settings.combination_rule`), writes each case under the action it was
declared with, and quotes its title. `actions=` stays for the numbered cases
CSM stores, and may be given beside `cases=`. `TYPE` is written only when
asked for, because it defaults to the rule; dropping it from every example
changed no result. `Model.envelope` is gone, so `Superposition.include` is
the one spelling of `SUPP`.

`model.combination(1001, "fundamental", parts)` names the BEAM kind with the
words of `rule=` (`settings.design_combination`), so `"(D)"` is not typed
anywhere. `model.combination("auto", forces=["My", "Vz"])` writes
`COMB LC AUTO FORC MYVZ` and lets BEAM generate the combinations from the
action factors; a run of `quad_tbeam` with it designs `1.35G(1)+1.5Q(2)`
and `G(1)`. The factors of a numbered combination stay at the call site.
Taking them off the actions needs a leading variable action and psi0, which
is EN 1990 logic; if a model wants it, it is a helper the script calls
(`factored(rule, cases)`), not a mode of `combination`.

`face_positions(supports, widths, depth)` is the support-face pattern beside
`design_positions`, and replaced `_design_positions` in both Wommelsdorff
examples. It takes the full width of each support. The original
`B7.9-Wommelsdorff_Rechteck.dat` names `#av` the support width and uses it as
half of it, so `wommelsdorf_beam.py` stores 0.40 where the original stores
0.20, and says why. Every design row still agrees. `face=` names `CFAC`,
`HFAC` and `IFAC` (`settings.support_face`).

`model.section(layout="asymmetric", design_side_bars=True,
shear_deformation=False)` writes `RTYP 'ASYM:F' AY 0[o/o] AZ 0[o/o]`
(`settings.reinforcement_layout`). The Wommelsdorff examples had grouped
`BCYZ '0'` with the shear areas; it is the buckling curve selector, and stays
in `**extra` with a comment that says so.

`stage.difference_cases` is the list of cases CSM stores what a stage changed
in, 5000 + n and one per creep step. `check.stage_cases` holds the rule once,
for the property and for `DERIVES`, and the bridge's `difference_cases`
helper is gone.

`plate_buckling.py` and `continuous_beam.py` use `model.sofimshc.control`;
the second keeps its bytes. The plate now asks for `"beams_and_shells"`
(`MESH 2`), where the original writes `MESH 1`, which the manual calls beams
only; every buckling factor still agrees. `analysis_group("all")` writes
`GRP -`. `CTRL OPTI` in `secondary_groups.py` stays an escape, because no
facade names it, and ASE and MAXIMA still have no facade (item 6).

Both Wommelsdorff examples declare their two groups with `model.group()` and
pass the handles. Every example's `build()` returns its `Model`, and none
inserts `src` into `sys.path`, so `pip install -e .` is now required to run
one. The two packages still put `examples/` on the path, to import
themselves.

#### 12.14 Units

Millimetres for sections and thicknesses, metres for positions, and
`section.height / 1000` at the call site. Items 3 and 8 cover it; listed here
so the review is complete.

### 16 (steel). Rolled profiles

`model.profile_section("HEA 200", material=s355)` writes `PROF`. What AQUA
2027 was measured to do:

- **Its default origin is not the centroid** of a channel, an angle or a tee,
  and nothing warns: `UPE 200` is 25.6 mm off the axis and `L 100 10` 28.2 mm.
  So layer 3 writes `REF C` unless told otherwise, as the manual advises for
  centric beams and as `section()` has it. On an `HEA` it changes nothing.
- **A `PROF` after a `SECT` joins it**, whatever its number: an `HEA 200`
  after a polygon section was added to the polygon, section 2 never existed,
  and the run succeeded. So `profile_section()` opens a `SECT` of its own,
  which changes none of the computed properties.
- **`REF Z-` is the middle of the upper edge, not of the box**: on an angle,
  the end of the standing leg.
- **A tube needs no table.** `CHS 1500 30` and `RHS 123 77 9` have the area
  of their dimensions. Adding `VD 1500 VT 30` to that `CHS` is an error
  (10474, a dimension of 99999 mm).
- **`SH` still works, with a warning** (209): `RHS` replaces it.
- **`SCIT` is not for steel** (`aqua_1.pdf` 3.34), though shipped decks use
  it so.

`bearskin.profiles` has the nominal dimensions of EN 10365, for the viewer.
They are typed, not read from SOFiSTiK, and a test compares the area, the
inertias and the centroid of every size with AQUA's.

### 16 (steel). Welded plate girders

`model.plate_girder()` writes `PLAT` and `WELD`. One girder (1200 mm high, web
12, flanges 300x20 and 400x30) was given to AQUA 2027 in seven ways:

- **Plates are joined at their ends only.** A web that meets the middle of a
  one-piece flange is not connected, with or without a weld: `Az` was
  1140 cm2 and not 137, the run succeeded, and warning 221 was the only sign.
  So is a clear web without a `WELD`. Each flange is therefore two plates.
- **A web drawn to the middle of the flanges counts twice** where it overlaps
  them: 0.9 % on the area, 1.3 % on `Iy`. The web is its clear height, and the
  welds bridge the half flanges.
- **`WELD T` is the whole throat**, 2 a for a pair of fillets. AQB's stress in
  both welds is then V S / (I 2a).
- **A web more than 1.25 times as thick as its welds loses its c/t check**
  (warnings 344 and 345), and AQB classes the girder by its flanges: class 1 for
  a web of class 4. `FIXB` and `FIXE` say where the clear web begins, and it is
  checked.
- **A plate named `T` unquoted is an error** (12108): it is also an item.
- AQUA picks the buckling curves b and c, those of a welded I-section.

`tests/test_plate_girder.py` holds the girder against a hand calculation.
