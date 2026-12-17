# Roadmap

> **This is the one planning file.** The lessons of finished work are in
> `AGENTS.md` and `docs/devlog.md`.

Ideas raised and not yet built, with the reasoning that produced them. This is
a parking place, not a commitment. Delete an entry when it is done or when it
stops making sense.

Ordered by expected value.

---

## 0. After the first release

**Status:** open.

More documentation pages would help: a shell, a construction stage sequence,
a model split over modules.

---

## 1. Close the loop to the results database

**Status:** 2 is built, the printout half is built beside it, and 3 is
started.
**Constraint: bearskin is intended to be open source, so it must not depend
on anything in-house or proprietary.**

`bearskin.printout` reads the tables SOFiSTiK prints to `.lst` and `.erg`:
design rows, per-node tables, load sums. It was the test harness's, and is
public now, because a parametric study needs "run, then read a number" as
much as a results test does. It is text, so it reads only what a deck asks
SOFiSTiK to print; anything else still wants the database.

`bearskin.run.Result.cdb` gives the path to the results database and stops
there. Reading it is a separate concern from generating input, and the reader
is where the licensing question sits.

Three ways to finish the loop, least committal first:

1. **Stop where we are and document the handoff.** `result.cdb` is a path; any
   reader takes it from there. Zero dependency, nothing to license. This is
   probably enough.

2. **Accept an injected reader.** bearskin defines the small interface it wants
   and ships no implementation, so a private reader can be plugged in without
   bearskin knowing anything about it:

   ```python
   result = run("out.dat")
   with result.open(MyReader) as cdb:
       forces = cdb.get_beam_sections()
   ```

   Still zero dependency; keeps any in-house reader private.

3. **Ship a reader of our own.** Decided in November 2026, and started as a
   spike on branch `cdb-reader`. An in-house reader exists and must not be
   used or copied; this one is written clean. The ideas -- a named function
   per kind of result, a pandas frame back -- are common to every reader and
   free to use. The code, the names and the structure of the in-house one are
   not, so whoever writes this one has not read it.

   **Sources, all shipped with the installation, none committed:**
   `interfaces/64bit/sof_cdb_w-<version>.dll`; `cdbase.chm`, which documents
   the C functions and every key; and
   `interfaces/examples/python/sofistik_daten.py`, the ctypes record classes
   SOFiSTiK generates per version, each with its key and the unit code of
   every field. bearskin loads both the DLL and `sofistik_daten.py` from the
   installation at run time, exactly as layer 2 reads the `.err` files, so
   nothing of SOFiSTiK's is redistributed.

   **Two layers, as layers 2 and 3 are:**

   - `bearskin.cdb` -- open read-only (`sof_cdb_init` with index 95), read
     every record of one key into the record class the caller names, close.
     Generic; no name in it is bearskin's choice.
   - Named readers on top, one per kind of result, that **take bearskin's
     handles** and return a long-format frame (one row per element, station
     and case; units in `frame.attrs`, not in the column names):

     ```python
     with result.database() as db:
         db.beam_forces(case=dead)
         db.reactions(at=support)
         db.line_forces(span, case=fund)
     ```

     Addressing a result by the handle that made it is what no reader
     without the model can do, and is the reason this API differs from any
     other: because it is better here, not only because it must differ.

   **pandas is optional**: `pip install bearskin[results]`. The core keeps no
   runtime dependency; a named reader imports pandas when called and says
   how to install it when it is missing.

   **Tested against the printout.** Run a reference deck, read the database,
   and compare with what `bearskin.printout` reads from the same run: two
   independent readers of one result must agree.

   **Built on `cdb-reader`:** `bearskin.cdb` with `records()`, and the
   named readers `load_cases`, `nodes`, `displacements`, `reactions`,
   `beam_forces`, `quad_forces`, `bedding_pressures`, `quad_states`,
   `quad_gauss_states`, `design_forces`, `design_cases`,
   `design_reinforcement`, `reinforcement_layers`, `section_layers`,
   `quad_design_cases`, `quad_reinforcement`, `bricks`, `brick_stresses`
   and `nodal_stresses`, whose `at=` takes a `PointRef`, `LineRef`, `Area`,
   node, a beam or quad *number* (an element handle holds the number before
   a group offsets it, and is refused) or a list. All are tested against
   the printout of the same run: the continuous beam, and `quad_tbeam.py`
   with `ECHO FORC FULL` added to its ASE block; `design_forces` reads a
   MAXIMA superposition too (case 2125, key 122), and `beam_forces` /
   `quad_forces` read MAXIMA `ETYP BEAM` (`102/LC`) and `ETYP QUAD`
   (`210/LC`) superpositions directly; `design_reinforcement` reads BEAM's
   total longitudinal and largest shear reinforcement (key 126), checked
   against its printed summary; `reinforcement_layers` the area of each
   layer, which the database stores as a factor on the layer's bars
   (checked against `As,z+`, `As,z-` and WinGRAF). A fixed layer (`SREC`
   side bars without `RTYP ...:F`) keeps its basic area and is not in
   `asum`; even under `RTYP ...:F` with `CTRL AXIA BIAX`, BEAM still
   designs only layers 1 and 2 (layer 3 drops to `0.0001` under `CTRL AMIN
   NO`, and `asum` remains layer 1 plus layer 2). `section_layers` decodes
   `IR % 10` (`PRF_IR_BITS = 10` in `cdbtypesct.h`), sums `LineBars`,
   `CircleBars` and `PerimeterBars` expanded by AQUA into `CSECT_PRF`,
   and raises `CdbError` if an active descriptor record (`9/NR:201`,
   `202`, `210`, `211`, `212`) names a layer with no bars in `CSECT_PRF`. `quad_design_cases` and
   `quad_reinforcement` read BEMESS quad reinforcement (`260/DC:0` and
   `260/DC:+`, replacing `-99999.0` sentinels with `NaN`). The line map is
   tested on `wommelsdorf_beam.py`, five lines, where beam 1011 lies on
   line 1012.

Note that SOFiSTiK stores `STO#` constants in the database, so a reader can
recover the run-time constants a deck declared. That is the main reason
`model.store()` exists.

## 2. Models split over several files

**Status:** built. A model split across many `.dat` files in Teddy becomes a
Python package, and bearskin writes **one** resolved deck; it does not
reproduce `#include`.
`examples/quad_bridge/` is the worked example, and `tests/test_quad_bridge.py`
asserts that it writes the same deck as the single-file `quad_tbeam.py`, line
for line. The pattern is three rules -- one `Model` passed in, a frozen
dataclass of handles back, and block order still derived -- and
`Model.numbers_from` is what scales it, by letting the file that assembles the
model decide where each submodule's object numbers land. See `README.md`,
"Design decisions".

Still open: how named references should resolve across module boundaries.

---

## 3. Use the implicit unit codes we already parse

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

---

## 4. Precedence-aware expression bracketing

**Status:** correct but noisy.

`_operand` in `bearskin/values.py` parenthesises every compound operand, so

```python
7.0 - Var("av") - Var("d")     ->  (7.0-#av)-#d
```

where a person writes `7.0-#av-#d`. Both are valid and evaluate the same.
Tracking operator precedence would drop the brackets that add nothing. Low
value, easy to get subtly wrong; do it only if the output starts to grate.

---

## 5. Layer 2 breadth, on demand

**Status:** ongoing, as intended.

Thirteen modules are generated. Adding another is one entry in `DEFAULT_MODULES`
in `bearskin/generate.py` plus a regeneration. There is no reason to
add modules speculatively; add one when a model needs it.

BEMESS, AQB, CSM and SOFIMSHA were added for a bridge model, the first
thing here to need 2D shell design,
section stress checks, construction stages and secondary groups.
TENDON came with
`Model.prestressing_system()`, `tendon_axis()`, `duct()` and `tendon()`, and
CSM's `DESI` with `stage_superposition()` and `stage_design()`; see
`examples/post_tensioned_bridge.py`. Left out until a model needs it:

* the tendon layout of a flat slab (`SLAB`, `SLBS`);
* the less common stressing and friction records (`SYSS`, `FRIC`, `PAAS`,
  `PDAT`) and tendon geometry in global coordinates (`GEOX`);
* the plots (`PLOT`);
* a reader for tendon forces in `bearskin.cdb`.

An installation that lacks one of the default modules now gets the others,
with a note, instead of failing the lot.

---

## 6. Grow the curated settings table

**Status:** started. `bearskin.settings` covers the control and report options
of AQUA, SOFIMSHC, DECREATOR, BEAM, BEMESS and ASE, and the report options of
SOFILOAD and MAXIMA, named and documented from the module PDFs. Beside them
sit the single-keyword encoders: `element_position` for `SAR QREF` and
`QUAD POSI`, `element_stiffness` for the `NRA` bitmask, `punching_type` for
BEMESS's `PUNC TYPE`, `system_type`,
`gravity_direction`, `group_selection`, `limit_state`, `loading_duration` and
`superposition_rule` for SOFiLOAD's `ACT SUP`, `element_type` and
`extreme_value` for MAXIMA's `SUPP ETYP` and `SUPP EXTR`,
`combination_rule` for `COMB EXTR`, `design_combination` for BEAM's
`COMB TYPE`, `support_face` for DECREATOR's `DSLC TYPM`, and
`reinforcement_layout` for AQUA's `SREC RTYP`.

SOFILOAD and MAXIMA have no `control()` facade yet, and BEAM's `CTRL`
list is longer than what is curated. `ResultComponent` names the `SUPP TYPE`
components of five element types for the editor and checks none of them;
the manual's tables (`maxima_1.pdf` 3.10.1) also give each component its
result load case suffix, which a model could use instead of typing
`BASE + 18`. SOFILOAD's `ACT` is curated as
`Model.action`, which is the same discipline in a different record.

Known gaps waiting on a manual: CSM's
stage `TYPE` vocabulary, the `part` and `superposition` values of `ACT`, and
the parameters of `SARB`/`SARN` and of `LANE`/`TRAI`/`TRPL`. Add an option when a model needs it, with the manual section
in the docstring; a curated name is a promise about meaning, and a guess is
worse than `model.control(...)`.

Two open questions:

- **Units.** `element_size=0.5` is metres because SOFiSTiK's default unit set
  says so. Item 3 above would let the table state the unit instead.
- **Comments.** The reference deck writes `$ Smoothing of support moments`
  beside each `CTRL`. The table already holds that sentence, so it could emit
  one. It would break the byte-exact test, so it needs its own decision.

---

## 7. Openings in a polygonal section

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

---

## 8. State the unit of every layer-3 dimension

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

---

## 9. The rest of a position given by name

**Status:** the `GPT` half is done. `S` and `SX` are open.

`at_point(ref)` gives a load a position by naming an object rather than by
three coordinates:

```python
case.line_load(None, "PXX", 12.0,
               start=at_point(left), end=at_point(right))
```

which writes `LINE TYPE PXX P1 12.0 X1 GPT Y1 1 X2 GPT Y2 2`. The spelling is
odd and the manual explains it: the keyword fills the `X` parameter and the
object number fills `Y`, so a keyword where a coordinate was expected says the
next value is a number of something. `AtPoint` is its own type, not a `Point`
subclass, for the reason this item always gave -- a subclass would be accepted
everywhere a `Point` is while rendering as something else, so every method
taking a position would have to guess which it had.

It was built because `tests/test_plate_buckling.py` needs it. A line load on a
structural line and the same load between the two structural points at its
ends distribute to the mesh differently, and the first buckling factor of that
deck moves by 0.003 between them.

What is left is the other two enum values of the same slot:

```
SOFILOAD LINE  X1   enums: GPT, SPT, S, SX
```

`SPT` is a finite-element node, and `at_point(ref, "SPT")` reaches it already.
`S` and `SX` are not objects at all: on a structural line they choose whether
the station is measured along the line or projected on global X. Read
`sofiload_1.pdf` before naming them, and give them their own spelling rather
than a third meaning for `at_point`.

---

## 10. A handle on an element, when the number is not knowable yet

**Status:** open. The workaround is a plain number, and it is documented.

Every other object in layer 3 is reached by a handle. An element is not:
`ConstructionStages.output_beam` takes `1004`, and so would `RSET` and
anything else reading a result back.

The reason is real. A SOFiMSHA group offsets its elements by its base, so
`BEAM 4` written inside group 1 under `group_divisor=1000` is element **1004**
in the database. Measured: the deck writes `BEAM 4` and the results print
`1 1004`. So the number on the record is not the number to ask for afterwards.

Resolving it at build time works for `group_divisor > 0`, where the base is
`group * divisor`. It does **not** work for a negative divisor -- `-1000`, the
usual bridge choice -- because SOFiSTiK chooses the bases once the whole mesh
exists, which is after the deck has been written. `GDIV 0` has the same
problem from the other side: the base is whatever the first element of the
group happened to be.

So a `BeamRef` that reported a database number would be right under one
setting and silently wrong under another, which is worse than a plain number
the reader can check. Three shapes worth weighing when this comes up again:

1. **Resolve where it can be resolved, and raise where it cannot.** `int(beam)`
   returns `group * divisor + no` for a positive divisor, and raises for the
   other two, naming the divisor. Honest, and it makes the common bridge case
   an error rather than an answer.
2. **Let the deck do the arithmetic.** CADINP can hold the base in a `#`
   variable, so the reference could be an `Expr` SOFiSTiK evaluates. This is
   the only shape that can be right under a negative divisor, and it is the
   first thing in this codebase that would need `values.Var` for real.
3. **Number the elements explicitly.** A model that writes `BEAM 1004` itself
   -- which SOFiMSHA accepts, treating a number above the base as final --
   has no offset to undo. That makes the handle correct by construction and
   moves the bookkeeping into the model script.

Note while doing this: nodes are not affected. Only elements carry a group.

`LoadCase.brick_load` is the second method that met this, and it **refuses**
a `BrickRef` rather than write its number. A review found `brick_load(brick)`
in group 2 under `GDIV 1000` writing `BRIC 1`: SOFiSTiK reports error 2019,
and `check()` passes, because `BRIC 1` is declared in SOFiMSHA. Measured, the
same deck with `BRIC 2001` runs clean. `check()` cannot see the offset either;
shape 1 would fix both.

---

## 11. Four small things the bridge found

**Status:** one left, `Sketch`. Found while `examples/integral_bridge/` was
brought to a clean run; none blocked it.

- ~~**The runner misses warnings on a clean run.**~~ Done: with no
  `.error_positions` file, `bearskin.run` reads the `.prt`. A message from
  there names its program block and no `.dat` line, because the protocol's
  *input line* counts the program's own listing. A run stopped by a missing
  licence now says so, as error 0, where it said *0 errors*.
- ~~**`check()` could catch a title SOFiSTiK will cut.**~~ Done: a `"length"`
  problem. The limit is read from the `.err` file, where a text parameter's
  `XXXX` slots are the items it runs on into: seven of them after `LC TITL`
  give 32 characters.
- ~~**`Model.superposition()` passes every string bare.**~~ Done in 12.6:
  `title=` quotes.
- **`Sketch` may belong in layer 3.** The bridge's geometry is polygons of
  coordinates, and areas that touch must share one structural line per edge.
  `examples/integral_bridge/geometry.py` hands out one point per coordinate
  and one line per pair of points. Move it when a second model wants it.
  `model.lines()` (12.5) covers the loop that every other example wrote; what
  is left in `Sketch` is the sharing of an edge, and no second model needs
  that yet.

---

## 12. Ergonomics: what the examples ask of a reader new to SOFiSTiK

**Status:** done (November 2026); 12.14 was closed by items 3 and 8. Found by
reading every example in October 2026 as an
engineer who knows FEM and not CADINP. Each sub-item names the examples it was
seen in, so it can be checked again once it is done. Ordered by value.

### 12.1 -- 12.13 Done

Supports and releases by degree of freedom, sub-records that take their
parent, one shape for every load method, and gravity stated in every example
that can state it. See `AGENTS.md`, *Supports, releases and loads, in an
engineer's words*.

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

### 12.14 Units

Millimetres for sections and thicknesses, metres for positions, and
`section.height / 1000` at the call site. Items 3 and 8 cover it; listed here
so the review is complete.

---

## 13. A geometry viewer that follows the script as it is edited

**Status:** first cut, watch loop and `--run` built. Raised in October 2026.
`python -m bearskin.view <script> --once page.html` writes one page that draws
points, lines, areas, nodes, beams, springs, supports, bedding, couplings and
groups, with the `check()` problems and the records left out on a Notes
drawer. A tap names the Python line, which needed `Record.source`: the deck
traced one source per block, and `Model` now copies each entry's onto its
records. Loads followed: one load case at a time. Python merges coplanar
adjacent `QUAD` elements into unified outer loops (capped at `MOST_POLYGONS`),
joins `AREA TYPE CONT` continuations such as `circular_load`, and works out
every patch border, line ribbon, arrow station and label anchor; the page
projects and draws them on a 2D overlay on top of the structure (without depth
occlusion, SOFiSTiK-style) while muting the structure to shaded slate. Area and
`QUAD` loads draw lifted translucent load surfaces with solid top outlines,
dashed footprints, corner/kink arrows and collision-free boxed value labels;
`LINE` loads draw filled ribbons; moments (`MXX`/`MYY`/`MZZ`, `NODE MM`/`VV`)
draw double-headed right-hand-rule arrows; uniform temperature loads (`DT`,
`DTXY`) tint warm/cool and through-thickness gradients (`DTZ`) use their own
gradient tint. A `QUAD` gradient (`DPZ`) draws as its wedge with corner values.
`AREA` records with partial `P` values (which SOFiLOAD fits by least squares)
and `NODE` eccentricity moments are counted in `skipped`, never guessed. The
header includes `◀`/`▶` (and `[`/`]`) case stepping, a live scale slider, a
labels toggle, and self-weight (`FACD` / `DLX..DLZ`) notes. Loads on a named
group (`BGRP`, `QGRP`) are counted, not drawn. Without `--once`
it serves the page on 127.0.0.1 and redraws on every save: `Live` polls the
`.py` files of the script's folder and of bearskin, rebuilds in a fresh
process, and sends the scene as a Server-Sent Event. The page keeps its
camera, its layer toggles and the load case it shows. A build that fails
sends its traceback, trimmed to start at the script, and the page shows it
over the last drawing that built. `--run out.dat` writes each deck that
builds there and runs it; a save before the run ends cancels it, through
`run.start()` and `Running.cancel()`, which stops `sps.exe` and the program
it started. The verdict arrives on the page as its own event, so a run that
ends does not redraw the scene. A build that fails cancels nothing.
SOFiMSHA elements given directly are drawn as well: `QUAD` as faces, `BRIC`
as the outer faces of each group, their group read off the `GRP` mode or the
element number over `GDIV`. A spring is a zigzag along its axis, coloured by
`CP` on a log scale. A bedded quad (`BMAT C`) or area (`SARS CA`) has a copy
of itself below it, coloured by that modulus; the Layers drawer carries both
scales. `NODE` loads and a
`BRIC` load on a group are drawn too, the latter with at most 200 arrows.
Construction stages are drawn too (December 2026): a picker in the header,
stepped with `◀`/`▶` or `,`/`.`, reads the `CS`, `GRP` and `LC` records of the
CSM block. What enters at a stage is highlighted, what is not there is a faint
outline, and "Acting at stage n" shows every load on the structure at once,
the ones from earlier stages in grey. A group no stage activates is a note.
Tendons are drawn too, as the spline TENDON fits (`bearskin.duct`): an empty
duct dashed, a tendon highlighted in the stage that stresses it, a cone out
of each stressed end and a plate on a dead one. Counted and not drawn: a duct
point measured from a section point (`CSP`) or given by node or beam, and a
reference axis along nodes the mesh makes.
Open: in a stage, hinges that close (`HFIX`), bedding later than its group
(`BEDD`) and partial sections (`SITU`); a stage's card names the line of
`construction_stages()`, not its own; and sections (13.1).

Seeing a change today means: edit the script, write the `.dat`, run SOFiSTiK,
open the CDB in a viewer. That is 5-10 seconds for one moved point, nearly all
of it SOFiSTiK, and nothing on our side can shorten it. But the geometry is
known before SOFiSTiK starts. Every `SPT` record holds its `X Y Z`, every
`SLN` its `NPA NPE`, every `SAR`/`SARB` its boundary, every `NODE`/`BEAM`
its nodes, as `Record` objects in the `Deck`. Reading those is walking our
own data structure, as `check.py` does, not parsing CADINP.

**The shape: `vite` / `tsc -w`, not a one-off export.**

```
python -m bearskin.view examples/integral_bridge     # serve, watch, rebuild
python -m bearskin.view examples/quad_tbeam.py --once scene.html
```

- **Load the script, call `build`.** Every example ends in
  `if __name__ == "__main__": raise SystemExit(main(build))`, so importing it
  runs nothing, and `cli.resolve(build)` already turns a `Deck`, a `Model` or a
  callable into a `Deck`. A package (`examples/integral_bridge/`) is loaded
  through its `main.py`.
- **Rebuild in a fresh subprocess, every time.** `importlib.reload` does not
  reload the modules a script imports, and a model split over six modules is
  the case that matters. A cold process cost 0.8-1.0 s, nearly all of it
  Python's start and bearskin's imports, so the watch loop keeps one `Worker`
  warm: started after each rebuild, bearskin and layer 2 imported, waiting on
  stdin for the script. A save then costs the build alone: 0.03 s for
  `continuous_beam.py`, 0.35 s for the integral bridge (November 2026). A
  change to bearskin itself makes the worker stale, and a cold one builds.
- **Watch by polling `mtime`, standard library only.** Every 50 ms over the
  `.py` files of the script's directory and of `src/bearskin`, a few
  milliseconds a poll, with a 50 ms debounce so an editor's save-then-format
  counts once. No `watchdog`; the project has no runtime dependencies and
  this does not justify the first.
- **Push with Server-Sent Events from `http.server`.** The page holds one
  `EventSource` and swaps the scene in place, keeping the camera. SSE is one
  direction, which is all this needs, and it needs no websocket library.
- **Errors go to the page, like vite's overlay.** A syntax error or an
  exception in `build` shows the traceback over the last good scene rather
  than blanking it. `check()` problems are listed beside the scene, each with
  its `$ generated by` source line.
- **Optionally run SOFiSTiK behind it.** `--run` writes the `.dat` and starts
  `sps.exe` after each rebuild, cancelling a run still going when the next save
  arrives. The geometry stays instant; the run's verdict arrives later in the
  same panel.

**The scene.** `bearskin.view` maps the deck to a small JSON document:
points, lines, areas, nodes, beams, springs, supports and load arrows, each
with its object number, group and source line. One HTML page draws it with
three.js from a CDN: orbit, a toggle per group, the number on hover, and a
click that names the Python line that made the object. `--once` writes the
same page with the scene inlined, as a file anyone can open.

**What it cannot show, and must say so:**

- **The mesh.** SOFiMSHC makes the elements. The viewer shows structural
  geometry, which answers "is the model I described the one I meant", and
  not "did it mesh well". Elements a model gives itself, in SOFiMSHA, are
  drawn.
- **Results.** Those live in the CDB; see item 1.
- **Symbolic values.** A coordinate that is a `Var` or an `Expr` has no value
  in Python. Draw nothing for it and count it.
- **Escape hatches.** `raw()` text and records `view` does not know are
  skipped. The page reports how many, so a missing object is never silent.

**First cut:** points, lines, areas, supports and groups, with the watch loop
and the error overlay. Test the scene extraction against `quad_tbeam.py`,
which has all four kinds of object, and leave the server untested beyond a
smoke test. Construction stages (built since) and
extruded sections come after, if the first cut earns them.

### 13.1 Cross sections

**Status:** built, except the 2D outline on a tap (an SVG of the section in
the details panel). Every line and beam element is drawn with its section, as
a layer the **Sections** button shows or hides: `SREC`, `SECT`/`POLY`/`VERT`
with `TYPE TP` fillets, and the parts a section gains at later stages. The
local axes and the point on the beam's axis were measured, and
`tests/test_view_sections.py` compares both with the database. SOFiMSHC puts
the section's origin on the line and SOFiMSHA its centroid, and they turn a
section on a vertical beam a quarter turn apart.

Counted, not drawn: `SCIT`, `TUBE` and rolled profiles, a `VERT` radius that
is not a fillet, `KR` towards another element, `CTRL LOCA`, and a section of
several parts on a SOFiMSHA beam. Two section numbers on one beam are not
drawn, and not counted either.

**Done: axes and sections along them** (November 2026). `bearskin.alignment`
works out the plan (straights, arcs, clothoids), the elevation (vertical
curves) and the frames of an axis, and agrees with every node SOFiSTiK
stores for `examples/alignment.py` to 0.01 mm. `bearskin.outline` resolves a
master section and interpolates its variables, and agrees with the area of
every section AQUA prints for `aqua33_bridge.dat`. The viewer draws axes,
placements, points on them and in their frames, lines that follow them, and
a section's outline station by station. Still open: an axis in the
tangent-polygon form of `GAXA` or with another transition curve, a `-PT`
reference, `GAXV` `SPLI`/`FUNC` rows, and point springs (`SPTS`). The section's y axis is
placed level and to the left of the axis, the standard beam frame; every
section drawn so far is symmetric about z, so no run has checked that sign.

## 14. What the two solid-element models left open

**Status:** not started. `examples/brick_compression.py` and
`examples/volume_beam.py` built the first solids; see `AGENTS.md`, "The tenth
and eleventh reference models". Five things they found and did not do:

- **The reinforcement BEMESS designs for a solid is never compared.** It is
  stored in the database and plotted by WINGRAF, and no `ECHO` option prints
  it. A results test can reach it only through a CDB reader, which is item 1.
- **SOFiMSHA's tetrahedral mesher is not written.** The original builds its
  tetrahedra with `UMSH TYPE TRI` over helper surfaces and `UMSH TYPE TET`
  over those. Layer 3 writes the SOFiMSHC structural volume instead, which is
  why the tetrahedral beam can only be checked against the statics. Writing
  `UMSH`/`UBND` would allow the same mesh and an exact comparison; it is only
  worth it if a model needs the SOFiMSHA route for some other reason.
- **`brick_grid` divides straight edges evenly.** SOFiMSHA's generator also
  takes curved edges (a Coons patch), a graded division and an edge given as
  a node sequence (`FIT`). Add them when a model needs one, in the grid
  function, so the nodes stay handles.
- **Done: the viewer draws `BRIC` elements**, as the outer faces of each
  group with their edges. `SVO` is still counted as skipped: SOFiMSHC meshes
  it, after the viewer has drawn. Item 13.
- **`DI3D` angles are written in radians.** BEMESS reads radians, and the
  original writes `0[°]`, which an ASCII deck cannot carry. A non-zero angle
  therefore prints as `0.5235987755982988`. If SOFiSTiK accepts an ASCII unit
  for degrees, write that instead; the manual does not name one.

## 15. What a parametric foundation study still needs

**Status:** not started. A gap list drawn up against a real project's
foundation decks gave the layer-3 methods in `AGENTS.md`, "The twelfth and
thirteenth models". Rebuilding that project in Python needs four more things,
none of them layer 3:

- **Loads read from another model's results.** The second model of the
  study loads its slab with the first model's support reactions, read from
  the first model's database at SOFiSTiK run time (`@KEY N_DISP`). bearskin
  writes no run-time `#` loops, by rule. The Python answer is two decks:
  run the first, read its reactions with a reader the caller supplies, and
  write them into the second as `node_load`s. That is item 1.
- **Tables made after the run.** The decks compute patch resultants, mean
  settlements and an Excel export in `TEMPLATE` blocks. In Python those are
  a post-processing step over the same results, and also item 1.
- **WINGRAF plots.** `+PROG WING` has no bindings here; `model.raw()` reaches
  it if a model must carry its plots.
- **Done: the viewer draws `QUAD` elements**, and the bedding a material
  gives them (AQUA `BMAT`) as a layer of its own. Item 13.

## 16. What the cracked girder left open

**Status:** not started. `examples/smeared_girder.py` rebuilt the first
cracked solid model; see `AGENTS.md`, "The fourteenth model". Three things
it found and did not do:

- **Other `NMAT` laws.** `Lade` and `Mohr` are dataclasses. `DRUC`, `VMIS`
  and the other soil laws go through `model.add("AQUA", aqua.nmat(...))`
  until a model needs one; each is one more dataclass beside them. **Done
  for `MOHR`**: `examples/mohr_cube.py`. No shipped ASE deck with `MOHR` is
  small enough to rebuild, so `Mohr` is checked against a closed form.
- **The smeared reinforcement is not derived.** The areas per group are
  typed from the original's comments, and two of them do not follow from the
  bars the comments name (7 bars of 28 mm over 0.112 m2 is 384, not 402
  cm2/m2). A helper that turns bars and a band into cm2/m2 would make the
  table readable, at the price of not matching the original's numbers.
- **Circular sections (`SCIT`)** are not in layer 3. The original declares
  three and uses none.

## 17. Slices through solids

**Status:** built. `bearskin.slices` cuts the solid elements of a database
with a plane and draws the stresses or strains on the cut; see `AGENTS.md`, "Slices
through solids". `examples/brick_slices.py` uses it. Four things it left
open:

- **Gauss-point stresses, unsmoothed and linear.** The nodal stresses blend
  the elements at a node, and lose equilibrium under a nodal load; the
  centre values are constant, and lose 1/n2 of a moment. Each element's own
  eight Gauss-point values (`CBRIC_STR.SG`), extrapolated to its corners,
  would give both. The order of the Gauss points is now known --
  `bearskin.stacks.GAUSS_POINTS`, found from three runs (item 18) -- so
  what is left is the extrapolation to the corners and the slice that uses
  it.
- **A slice by group.** `read(groups=)` filters the nodal stresses only.
  An element's group is its number over the group divisor, which the
  database stores somewhere layer 3 has not looked yet.
- **A slice in the viewer.** `bearskin.view` draws the geometry before the
  run; a plane dragged through it, drawing a slice after the run, is the
  obvious next step and a large one.
- **Nodal strains.** Strains are sliced from the element centres
  (`313/LC`), because the database stores none per node. Smoothing them
  to the nodes in Python, as SOFiSTiK does for stresses, would give the
  continuous field the stress slice has. The Gauss-point item above would
  serve strains as well.
- **Design results on a slice.** BEMESS stores the reinforcement of a solid
  per element and per node (`360/DC`, `361/DC`), which is item 14's
  missing comparison. The same cut would draw it.

## 18. Shell forces from stacks of solids

**Status:** built. `bearskin.stacks` integrates the hexahedra under each
cell of the plan through the depth into `nxx nyy nxy mxx myy mxy vx vy`;
see `AGENTS.md`, "Shell forces from stacks of solids".
`examples/brick_cantilever.py` checks it against statics, and
`examples/stack_shell.py` against a shell model of the same slabs, all
eight forces sign for sign (`stacks.shell_forces`). It began as a project
tool that read a structured mesh by its element numbers; the module finds
the stacks from the geometry instead. Three things it left open:

- **Local z against global -Z.** The forces are those of a shell whose
  local z is global +Z. A model with Z up wants the other, which is a
  sign on `mxx myy mxy vx vy` and a turned y axis, and nothing has asked
  for it yet.
- **A stack along another axis.** A wall of bricks integrated through its
  thickness, horizontally. The vertical is picked as the natural
  direction closest to Z; an `axis=` would generalise it.
- **Many cases at once.** `read()` takes one case and rebuilds the
  geometry each time. An envelope over a hundred combinations reads the
  mesh a hundred times; it is fast enough for the meshes tried, and a
  reader for several cases would remove it.

## 19. A section that varies along an axis

**Status:** built (November 2026). `examples/varying_section.py` rebuilds
`aqua.dat/english/aqua33_bridge.dat`, and `tests/test_varying_section.py`
compares the 33 interpolated sections and the master section with a run of
the original, to the last printed digit. See `AGENTS.md`, "The eighteenth
model". The shape that was built:

- `SectionVariable("HEIGHT", Q(4, "m"))` renders as `'=#HEIGHT'`, and
  arithmetic on it gives a `values.Formula`, so a model script types no
  formula string. It is data, not a `Model` method: a section writes the
  `TVAR` of every variable its points, vertices and bars use.
- `SectionPoint` (`SPT ... MNO 0`), and `reference=`/`direction=` on
  `Vertex` and `Bar` (`REFP`/`REFD`), with `along()` and `scaled()` for the
  `+PT` and `*PT` prefixes.
- `model.axis("AXIS")` returns an `Axis`; `axis.straight(40)` is `GAXA L`,
  `axis.vary(variable, {station: value})` is `GAXV`, `axis.at(40)` is a
  `Station` that `model.point` takes, and `line(axis=)` is `SLN REF`.
- **`D+`/`D-`/`D*` are not an interpolation mode.** The roadmap planned
  `interpolation="parabolic"`. The manual (`sofimshc_1.pdf` 4.10) gives
  each point its own type, a slope behind it, before it or on both sides,
  so it is `Sloped(value, slope=0, side="after")` on one point.
- **A function is a table at every node.** Rebuilt both ways, the original
  and the original with its three `TYPE FUNC` rows replaced by tables print
  the same 33 sections, because AQUA builds a section at each node and
  nowhere else.
- `Model` writes `ECHO SECT` and `INTE ALL` in an AQUA block of its own,
  after the mesh and ahead of the BEMESS parameters, when a line with a
  section is on an axis (`INTERPOLATION_RUN`).

Still open:

1. **Done: curves and elevation.** `straight`, `arc`, `transition` and
   `elevation`, with placements and `model.coordinates()`; see `AGENTS.md`,
   "The nineteenth model". Not written: the tangent-polygon form of `GAXA`
   (`X Y` per point with `R`, `LA`, `LE`), transition curves other than the
   clothoid (`TYPS`), `GAXH` with `T`/`TYPH`, secondary axes (`GAXS`), and
   the generation of points and lines from placements (`CTRL TOPO GAXP`),
   which layer 3 declares itself.
2. **The rest of the reference grammar.** `~`, `+`, `*`, `-` and a bare
   point are `towards`, `along`, `scaled`, `mirrored` and `z_from`. The
   prefixes `>PT` and `^PT` (one ordinate only), the three-point
   constructional references (`REFS`) and an axis as a reference (`:AX`)
   are not curated and go through `Kw(...)`. What `-PT` does in a polar
   slot is not settled: the manual describes it for a Cartesian reference.
3. **Done: openings, `CIRC`, `NEFF`, `LRF`, `CRF`, `LAY` and multi-part
   `CUT`** are layer 3, and `examples/varying_section.py` writes no escape.
   A `Circle` of material, `NEFF TYPE SIG` (stresses) and `LRF` on an arc
   (`R`, `PHI`) are not.
4. **A section variable as a table of its own.** `AQUA` and `GAXV` both
   accept a variable with a unit factor (`[-]`, `[%]`) for a relative
   distance (`aqua_1.pdf` 3.36.1). Not used yet.

## 20. What the fibre concrete slab left open

**Status:** the eight features of the FRC slab-on-grade study are built
(November 2026; `AGENTS.md`, "Fibre concrete, load steps and a slab on
grade"). Five things were found and not done:

1. **`LCC ... ULTI YES|OFF`.** Done: `analyse_case(of=..., held=...)`
   writes `ULTI OFF` on the held cases. `ULTI ALL`, which raises prestress
   and temperature as well, is not named.
2. **A convergence flag in the database.** `CLC_CTRL` has `cri1` to `cri3`,
   which `cdbase.chm` calls only "evaluation criteria". In one push-over run
   `cri1` was -100 for the case with warning 191 and for one other.
   `Result.unconverged` reads warning 191 instead. Settle `cri1` with a run
   that has several known unconverged steps before reading it.
3. **A circular patch load.** Done: `LoadCase.circular_load`, a polygon of
   the circle's area in `AREA` and `TYPE CONT` records, and a sector for a
   symmetric model. The slab example uses it.
4. **Edge and corner loads.** `fibre_slab_on_grade.py` is the interior case.
   An edge case is a half model, symmetric about one axis; nothing new is
   needed, but nothing tests it.
5. **Where each Gauss point of a quad lies.** `quad_gauss_states` numbers
   the points 1 to 4, as the database does, and `cdbase.chm` does not say
   which corner each is next to. Find it as `GAUSS_POINTS` was found for
   bricks: a load whose strain varies along x only, then along y only. The
   layers through the thickness are not stored for a layered quad at all
   (`220/LC` is empty).
6. **The steps of a stepped load are written in full.** Each step repeats
   `SYST`, `NSTR` and `CTRL`. A non-linear analysis is one load case per
   block, so that is required; the `each=` callable of `load_steps` is the
   price, and a different shape has not suggested itself.

---

## 21. What a road bridge still needs

**Status:** open. Related open items are 9, 10, 14 and 19 here, and the CSM
`TYPE` vocabulary in item 6.

1. **Traffic lanes, load trains and train stepping.** `Model.traffic_lane()`
   for `LANE`, `Model.load_train()` for `TRAI` and `TRPL`, and
   `Model.step_train()`, which unrolls the stepping in Python instead of a
   CADINP `LOOP`. That unrolling is the project's style rule, so the work
   fits bearskin well. Reference deck:
   `sofiload.dat/english/loadtrains.dat`. It needs the SOFILOAD manual: a
   load train with a guessed axle spacing gives a deck that runs and is
   wrong. This was WP12 of the first-release plan.
2. **Combinations with a leading action.** MAXIMA's `ADD` and `ADA` build
   the EN 1990 pre-combinations, a leading variable action with its
   accompanying ones. `examples/integral_bridge/` uses the plain
   fundamental, characteristic and quasi-permanent envelopes instead. Item
   12 says where the factor logic belongs if a model needs it: a helper the
   script calls, not a mode of `superposition`.
3. **Stresses in a column during the stages.** AQB checks the stresses of
   a beam section for each construction stage (`BEAM`, `COMB`, `STRE`).
   `ConstructionStages.output_beam` already writes `SELE` for one;
   nothing writes the AQB block that reads it.

---

## 22. Reference decks not yet rebuilt

**Status:** open. Moved here in November 2026 from `REFERENCE_TARGETS.md`,
when that file was deleted. Its other targets are rebuilt: the Wommelsdorff
T-beam, the punching check, the quad T-beam and the polygon section. Each
path is under the installation's examples; read it through
`conftest.example_deck()`, never copy it.

| Deck | What it would add |
| :--- | :--- |
| `column.dat/column_ncm_1_simple.dat` | The first `COLUMN` workflow: nominal curvature, design groups (`DGRP`). Layer 2 is generated already |
| `verification.dat/dcbenchmarks.dat/dce-en33/column_din_en_1992_nkv.dat` | The same, against benchmark values |
| `verification.dat/benchmarks.dat/be55/designElements_tbeamphilosophy.dat` | A slab of shells and a beam of beam elements in one design element (`DSEL QSEC`) |
| `decreator.dat/decreator_01_beams_continuous.dat` | Design element variants: stations, support faces, smoothing |
| `bemess.dat/english/a1_single_span_girder.dat` | A slab design with crack width checks (`CRAC WK`) |
| `verification.dat/dcbenchmarks.dat/dce-en31/punching_din_en1992-1-1.dat` | Punching against benchmark values |
| `verification.dat/dcbenchmarks.dat/dce-en3/t-beam_bending.dat`, `dce-en7/t-beam_shear.dat`, `dce-en5/rectangular_double_bending_axial.dat` | AQB section design, against closed forms |
| `aqua.dat/english/aqua5_composite.dat`, `aqb.dat/english/composite_neff.dat` | Steel-concrete composite sections |
| `footing.dat/english/dbv-example-11.dat` | `FOOTING`, with soil profiles. Needs new bindings |
| `shearwall.dat/english/design_ct_method.dat` | `SHEARWALL`. Needs new bindings |

Pick by need, not by order: a module joins layer 3 when a model uses it.

---

## 23. Ergonomics: second pass over the examples

**Status:** started (November 2026); 23.1, 23.2, 23.4, 23.5, 23.6, 23.8, 23.12 and the meshes of 23.7 done, the rest open. Found by re-reading all 25 examples after items 12–20 landed, again from the perspective of an engineer who knows FEM and not CADINP. Ordered by impact.

### Done (23.1, 23.2, 23.4, 23.5, 23.6, 23.7 meshes, 23.8, 23.12)

- **23.1 Load directions, force vectors, uniform temperature, and linear load gradients.** `settings.load_kind()` maps FEM words (`"gravity"`, `"global_x/y/z"`, `"projected_x/y/z"`, `"local_x/y/z"`, `"global_moment_x/y/z"`, `"local_moment_x/y/z"`, `"temperature"`, `"temperature_gradient"`) onto SOFiLOAD `TYPE` tokens while passing raw 1–4 letter CADINP literals through (emitting `DTXY` on areas/quads and `DT` on lines/bricks for `"temperature"`). `LoadCase.uniform_temperature()` mirrors `temperature_gradient()` for `DTXY`; `LoadCase.node_load(force=..., moment=...)` writes `PP`/`MM`/`VV` without remembering SOFiLOAD's vector type codes; and `LoadCase.quad_load()` / `brick_load()` accept `reference=Point(...)` and `gradient=(dpx, dpy, dpz)`. Adopted across all examples (except byte-exact `continuous_beam.py`).
- **23.2 Kinematic point couplings by DOF.** `settings.coupling()` gives `Model.point_coupling()` the same DOF vocabulary as `support()`, plus `"rigid"` (`KF`) and `"pinned"` (`KP`), while keeping raw literals as passthroughs (`alignment.py`, `integral_bridge/geometry.py`).
- **23.6 Pass `Stage` handles directly to `Model.superposition()`.** `cases=` now accepts `Stage` handles alongside `LoadCase` handles, expanding each stage's `difference_cases` under `stage.action` and removing the manual `actions=` flattening in `integral_bridge/analysis.py`. (Auto-allocating `no` / `base_case` away from CSM's 4000–7999 range remains open.)
- **23.12 Consistency cleanups & CLI post-processing.** Added `Stage.activate_groups(creep_factor=...)` (`PHIF`), `Model.area(reinforcement=...)` (`MRF`), `Model.shell_design_load_cases(factor=...)` (`FACT`), `Model.shell_crack_check(width="from_zone" | "table")` (`PARA`/`TAB`), `Model.analysis_group(hinges="active" | "fixed")` (`HING`), switched `plate_buckling.py` to `model.ase.control(silence_warnings=[42])`, and added `cli.main(..., after=...)` so `beam_results.py`, `brick_cantilever.py`, `brick_slices.py`, and `stack_shell.py` drop their duplicated `sys.argv` post-processing tails. (`SOFIMSHA SYST XREF/T11..T33` stayed in `**extra` because `sofimsha_1.pdf` does not document it and a SOFiSTiK 2027 run showed `NODE` coordinates and `QUAD` local axes are unaffected by it.)

- **23.4 One `system()`, and a derived mesh.** `ModelCore._placed` works out, each time a deck is built, which mesher's block holds `SYST`, whether SOFiMSHA needs `SYST REST`, and the value of `CTRL MESH`. Two models with areas stated `"beams"` (`MESH 1`), as their originals do; they now get `MESH 2`, and their results still agree. Nothing is derived under `system("keep")`. `element_system()` is deprecated; remove it in 0.3.
- **23.5 Design codes, material grades, and MPa vs kPa.** `model.concrete(grade="C30/37")` writes `TYPE C FCN 30`, because `FCN` is always the cylinder strength (`aqua_1.pdf` 3.14.1), and a normal concrete's cube strength is checked against EN 1992-1-1 table 3.1, so `"C30/35"` raises; `"LC25/28"` is light-weight. `model.steel(grade="B500B")`, `"S355"`, `"Y1860"` split the kind from the class (`aqua_1.pdf` 3.15). `kind=` is now only needed with a number, and a kind that contradicts the designation raises. The old docstring claimed `grade="C25/30"` reached the deck bare, which would have written `FCN C25/30`, which the manual does not allow. `Lade` and `Mohr` take stresses in N/mm2, as `material()` does, and write the kN/m2 AQUA reads; the `NMAT` parameters carry no unit, so SOFiSTiK cannot convert a suffix and Python does (`_kn_per_m2`). A `Q` in kPa, Pa or MPa is converted from its unit, so a soil is `cohesion=Q(10, "kPa")`. Every example dropped its `Str`/`Kw` in `model.code()` and its numeric grades, except `continuous_beam.py`, for its bytes. **Not done: code presets.** The designation is the name of an INI file (`<family>_<designation>.INI`), so a preset table would be a guess at which files an installation has; no workflow has asked for one. **Still open: `Model.bedding()`** takes `tension_limit`, `yield_stress` and `cohesion` in kN/m2, the unit `BMAT` reads; a bedding is a soil property and kN/m2 is its usual unit, but it is the one material stress not in N/mm2.
- **23.8 Load-method ergonomics.** `line_load(group=...)` writes `REF BGRP`, as `area_load(group=)` writes `QGRP`, and refuses a line as well. `line` defaults to `None`, so a free load is `case.line_load(kind="global_x", value=12, start=p1, end=p2)`, and `start=`/`end=` take a `PointRef` (`GPT`) or `NodeRef` (`SPT`) without `at_point()`. That is not the `RefPoint(Point)` subclass rejected earlier: the handle says what kind of object it names, so nothing is guessed. `load_case(action=None, title="")` are defaults, so a case of no action is `model.load_case(title="Unit axial", no=1)`. `point_load(at=)` still takes only a `Point`; no model has wanted a point load at a named object.
- **23.7 (meshes) Structured mesh builders.** `model.nodes(grid, fix=)`, `model.bricks(nodes)` and `model.quads(nodes, x=, y=)` replace the loops of the seven direct-mesh examples, and `brick_box()` their eight corners. Nodes and elements are separate calls, rather than the one `brick_box` / `quad_mesh` method first proposed, because `bedded_footing.py` puts two groups on one set of nodes. `NodeGrid.select()` raises when it finds nothing, and a `quads()` range that cuts an element raises. `quad_grid(normal=)` states the direction of local z. Five of the seven examples write the same records as before; `bedded_footing.py` and the shells of `stack_shell.py` number their nodes in another order.

### Open

- **23.3 3D solid reinforcement & typed BEMESS distribution handles.** `brick_compression.py` currently passes 3D solid `(x, y, z)` rebar directions through `reinforcement_zone(top=[ShellLayer(...), ...])` and calls `shell_design_load_cases()`. Multi-step BEMESS workflows (`steel_fibre_design.py`) pass raw storage integers (`distribution=1`, `maximum_of=1`, `designed_reinforcement(1)`). Add a solid-specific zone/design spelling and typed distribution handles.
- **23.7 Promote `Sketch`.** `integral_bridge/geometry.py` and `volume_beam.py` both deduplicate the edges that areas share (`Sketch`, item 11). The mesh builders that were part of this item are done, above.
- **23.9 Atomic nonlinear & stiffness helpers.** Wrap the two-record `thickness_factors` + `bedding_factor=1.0` pattern (`bedded_footing.py`) in a single helper (e.g. `scale_thickness(..., keep_bedding=True)`), and let `model.load_steps()` accept a single `LoadCase` in `of=` plus direct `material_curve=` / `layers=` kwargs without requiring a nested `each=` closure (`fibre_slab_on_grade.py`).
- **23.10 Cross-section & reinforcement CADINP codes.** Give FEM names to `Bar(count=1)` (for `area=Q(1, "-")`), `ShearCut(y="centroid", kind="flange")` (for `"S"`, `"FLAN"`), `Vertex(fillet=r)` (for `kind="TP"`), `LineBars(distribution="align_start" | "align_end" | ...)` (for `"ADJA"`/`"ADJE"`), and `Section(origin=..., title=...)` (for `ref=Kw("UM")`, `titl=...`) across `polygon_section.py`, `varying_section.py`, and `wommelsdorf_tbeam.py`.
- **23.11 DECREATOR design elements.** Replace empty `IntegrationBox()` meaning "integrate everything", raw `"SECT"`/`"MID"` literals, and the mandatory follow-up `model.design_load_cases()` call with explicit readable spellings (`quad_tbeam.py`, `volume_beam.py`).

---

## Settled, kept here for the reasoning

**Both results tests are written, and what they cost.** `tests/test_plate_buckling.py`
and `tests/test_creep_two_span.py` close WP8 and WP9 of the first-release plan. Five
buckling factors and twenty rows of a staged stress report, each compared
against a run of the SOFiSTiK deck the rebuild came from, all agreeing to the
last printed digit.

The reference deck for the buckling test is not one of the two the plan named:
the first does not buckle at all and the second meshes with SOFiMSHA quad
input inside a limit-load iteration. Reading both is what settled it, and the
test docstring says so.

Two spellings came out of it that a reader would not guess, and both moved a
number:

- `SAR T 12.00` and `SAR T 12.0[mm]` are the same 12 mm and not the same deck.
  Two stiffness entries differ and the fifth buckling factor moves by 0.04.
  `examples/plate_buckling.py` therefore writes the thickness bare, and says
  why -- the escape hatch `AGENTS.md` describes, in the model script rather
  than in `Model`.
- A load on a structural line is not a load between the two structural points
  at its ends. See item 9 above.


**A module writes one block per analysis, and `+apply` is a directive.**
Settled, and both halves have run. `Model.analysis()` is a context manager
that opens a second block of one module; `emit.Directive` is a line between
blocks, and `Model.construction_stages()` writes the `+apply` itself. The
reasoning is in `AGENTS.md`, under *One module, more than one block, and a
directive between two*.

The short of it: a model script must never write block structure, so the
script says *this is a separate analysis* and `Model` derives the block. The
two rejected shapes were an explicit `model.block()` boundary, which is block
structure in the script under another name, and a `run=` argument, which is a
block number in a parameter that every call must agree on with nothing
checking that they do.

Both faults were silent in their own way. Buckling in one block reported
*Primary loadcase 1 group 0 not stored or incompatible*; a stage table with no
`+apply` reported nothing, ran clean, and analysed no stage.

**A type checker, and what it found.** Settled: `mypy` is in the `dev` extra
and configured over `src`, `tests` and `examples`, and it is clean. It earns
its place because `Ref` now has nine subclasses whose only purpose is to be
checked, and `settings.py` has `Literal` types for the editor.

Getting there took six fixes, and every one was an annotation that was too
narrow rather than a bug:

- Four dicts built from mixed CADINP values inferred as `dict[str, object]`
  or `dict[str, Str]`, and unpacking one into a binding was checked against
  `_comment: str | None`. They are `dict[str, Any]` now.
- `Model.control`, `Model.code`, `Model.concrete` and `Model.rebar` typed a
  keyword parameter as `str` while their own docstrings offered `Kw(...)` or
  `Str(...)`. `values.Keyword` is the name for that union now.

The examples needed one rename: `base` was a `PointRef` at the top of
`wommelsdorf_tbeam.py` and a MAXIMA base number at the bottom.

It needs the generated layer 2, so a machine without SOFiSTiK cannot run it,
the same limit `pytest` has.

**Pre-flight validation, and why SOFiSTiK cannot do it.** Built, as
`bearskin.check`: enum values, duplicate object numbers and unresolved
references, reported from the finished deck with the trace comment that names
the Python behind each one. README.md and AGENTS.md describe it.

`sps.exe -Q` looked like the answer and is not. It runs the CADINP
preprocessor and stops before any module starts, in about 0.12s against 10s
for a full run, but all it does is split the deck into one `.#00n` file per
block. Measured against the T-beam deck it accepts an undeclared parameter, a
missing value, an unknown record name, an unbalanced expression and a
reference to an undefined `#variable`; it fails only on structural damage such
as a block with no `END`. Record and parameter errors are each module's own
business, and the module has to run to find them. So validation in Python is
the only place this can happen.

Two decisions inside it. Enum values are **not** enforced in `cadinp.coerce`,
which was the first plan: run against the three examples, a strict `coerce`
rejected two spellings that SOFiSTiK accepts, and layer 2 is a formatter, not
a judge. And **order is not checked** — a reference resolves against the whole
deck, so a point declared in a later block still counts, though SOFiSTiK would
refuse it. That one is worth doing if a real model ever trips over it.

**Where the static/runtime boundary sits.** Settled by the Wommelsdorff model.
Anything Python knows is folded to a number at build time. `Var` is the narrow
exception, and it is **not** the default way to parametrise a model — a plain
Python variable is better for that, because it is typed, testable and visible
in the source.

`Var` earns its place for values that must survive into the `.dat` and the
results database:

- someone will edit the number in Teddy without rebuilding from Python;
- the value must reach the CDB, where `STO#` constants are readable afterwards.

Outside those two cases, use a Python variable.

**Byte-exactness is a means, not a goal.** It pins layer 1 and layer 2 hard,
which is worth having for one machine-generated file. It is the wrong target
for hand-written input, where the results test in
`tests/test_wommelsdorf.py` is the honest one.
