<img src="https://raw.githubusercontent.com/ChristianCruger/bearskin/master/bearskin.png" align="right" width="100" alt="The bearskin mascot">

# bearskin

**Build SOFiSTiK models in Python.** Inspect geometry and loads in a live 3D
viewer, generate CADINP (Teddy) input, run SOFiSTiK and read results back
using the same Python objects that defined the model.

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-326891)](https://github.com/ChristianCruger/bearskin/blob/master/pyproject.toml)
[![MIT licence](https://img.shields.io/badge/licence-MIT-298364)](https://github.com/ChristianCruger/bearskin/blob/master/LICENSE)
[![SOFiSTiK 2027](https://img.shields.io/badge/tested_with-SOFiSTiK_2027-485766)](https://github.com/ChristianCruger/bearskin/blob/master/docs/verification.md)

[Start the tutorial](https://github.com/ChristianCruger/bearskin/blob/master/docs/tutorial.md) · [Browse examples](https://github.com/ChristianCruger/bearskin/blob/master/examples/README.md) · [API guide](https://github.com/ChristianCruger/bearskin/blob/master/docs/guide.md) · [Verification](https://github.com/ChristianCruger/bearskin/blob/master/docs/verification.md)

[![The integral bridge in the bearskin viewer with a 2.3 kN/m² pavement load on both spans](https://raw.githubusercontent.com/ChristianCruger/bearskin/master/docs/gallery/integral_bridge.png)](https://github.com/ChristianCruger/bearskin/tree/master/examples/integral_bridge)

*Explore the [integral bridge](https://github.com/ChristianCruger/bearskin/tree/master/examples/integral_bridge) with
`bearskin view examples/integral_bridge`. Switch construction stages, step
through load cases or click a member to find the Python line that created it.*

In the [two-span tutorial](https://github.com/ChristianCruger/bearskin/blob/master/examples/tutorial.py), the same span handle places
a load and selects the corresponding results after analysis.

```python
spans = model.lines([a, b, c], section=section)
live = model.load_case(model.action("Q"), "live load, span 1")
live.line_load(spans[0], "gravity", 20.0)  # kN/m
model.analyse()

with model.run("beam.dat").database() as db:
    forces = db.beam_forces(live, at=spans[0])
    print(forces["my"].min(), forces["my"].max())  # kNm
```

## Try your first model

You need Windows, Python 3.10 or later and a licensed SOFiSTiK installation.
The examples are in the repository, not in the package. In a virtual
environment, run

```powershell
git clone https://github.com/ChristianCruger/bearskin.git
cd bearskin
python -m pip install "bearskin[results]"
bearskin generate
bearskin view examples/tutorial.py
```

The viewer needs access to jsDelivr for Three.js. It opens a two-span concrete beam in your browser. Change `SPAN`
in [examples/tutorial.py](https://github.com/ChristianCruger/bearskin/blob/master/examples/tutorial.py) and save to see the geometry
update. Restore `SPAN = 6.0` to match the tutorial. Press Ctrl+C in the
terminal to stop the viewer, then run

```powershell
python examples/tutorial.py beam.dat
```

This writes the deck, runs SOFiSTiK and prints bending moments and support
reactions. The [20-minute tutorial](https://github.com/ChristianCruger/bearskin/blob/master/docs/tutorial.md) walks through the model
and checks the results by hand. [Without SOFiSTiK](#without-sofistik)
describes what you can try without an installation.

## Find a model

| [Design a post-tensioned bridge](https://github.com/ChristianCruger/bearskin/blob/master/examples/post_tensioned_bridge.py) | [Check punching shear](https://github.com/ChristianCruger/bearskin/blob/master/examples/punching_check.py) | [Mesh a solid block](https://github.com/ChristianCruger/bearskin/blob/master/examples/brick_compression.py) |
| --- | --- | --- |
| ![Bridge tendons](https://raw.githubusercontent.com/ChristianCruger/bearskin/master/docs/gallery/post_tensioned_bridge.png) | ![Flat slab and column](https://raw.githubusercontent.com/ChristianCruger/bearskin/master/docs/gallery/punching_check.png) | ![Hexahedral mesh](https://raw.githubusercontent.com/ChristianCruger/bearskin/master/docs/gallery/brick_compression.png) |

[Browse all 30 examples by engineering task](https://github.com/ChristianCruger/bearskin/blob/master/examples/README.md), from
a single section to a bridge split across Python modules.

## Command line

Run `bearskin --help` for the command list or `bearskin view --help` for
viewer options. `python -m bearskin` works with the same arguments.

| Command | What it does |
| --- | --- |
| `bearskin doctor` | Locate SPS, compare bindings and stubs, and check CDB and optional packages |
| `bearskin generate` | Generate bindings from local SOFiSTiK command definitions |
| `bearskin examples slab` | Find a model by task or filename |
| `bearskin lookup -s Model.area` | Show a signature and its documentation |
| `bearskin check examples/tutorial.py` | Run preflight without writing a deck or starting SPS |
| `bearskin view examples/tutorial.py` | Watch the model and redraw it on save |
| `bearskin run examples/tutorial.py beam.dat` | Write the deck, run SPS and report diagnostics |

The last three commands execute the Python file and call `build()`. Use
trusted scripts. A directory with `main.py` also works. To run a script's own
post-processing, invoke it directly as in the tutorial above.

`run` writes `<model>.dat` in the current directory by default and replaces
an existing deck there. Use `--no-run` to write only or `--force` to run
despite preflight problems. A failed check or blocked run returns exit code 1.

`doctor` checks the default binding set against the installation selected by
[the runner](#finding-sofistik). It returns 1 for missing SPS or incomplete,
unverifiable or stale bindings. CDB and optional package diagnostics are
informational. It never starts an analysis or checks licence availability.

## Verification and compatibility

The numerical reference tests use **SOFiSTiK 2027 on Windows**. They compare
computed results with vendor examples and independent hand calculations.
One reference deck is also checked byte for byte.
[See what the tests cover](https://github.com/ChristianCruger/bearskin/blob/master/docs/verification.md).

Version 0.2.1 supports Python 3.10 and later. The Layer 3 API may change
between minor versions. See the [changelog](https://github.com/ChristianCruger/bearskin/blob/master/CHANGELOG.md),
[design rationale](https://github.com/ChristianCruger/bearskin/blob/master/concept.md) and [guide for coding agents](https://github.com/ChristianCruger/bearskin/blob/master/SKILL.md).

## Disclaimer

bearskin is an independent project. It is not affiliated with, endorsed by
or supported by SOFiSTiK AG. SOFiSTiK is a trademark of SOFiSTiK AG, and the
name is used here only to say which software bearskin writes input for.

bearskin writes input files and reads results; it does not check a design.
The engineer who uses it stays responsible for the model, the input that
bearskin writes, and every result taken from it. The software is provided
"as is", without warranty of any kind; see [LICENSE](https://github.com/ChristianCruger/bearskin/blob/master/LICENSE).

The mascot, `bearskin.png`, was made with an image-generation model. It may
hold no copyright, and the MIT licence does not cover it.

## Development setup

```
python -m pip install -e ".[dev]"
python -m bearskin.generate                  # build layer 2 from your SOFiSTiK
pytest
mypy                                         # the handles are typed; check them
```

The core has no runtime dependencies. The `dev` extra includes the results
dependencies, pytest and mypy. Both checks need generated bindings for full
coverage. Skip the generation step if SOFiSTiK is unavailable.

### Without SOFiSTiK

You can clone bearskin and run `pytest` on a machine with no SOFiSTiK, and
nothing fails, but most of the suite does not run. Expect this:

- **Layer 1, the checker's tables, the `.err` parser, the station
  arithmetic and the readers of a printout run**, because they need nothing
  from SOFiSTiK.
- **Every test module that imports layer 2 is left out of collection.** The
  bindings are generated from the `.err` files of an installation, so
  without one there are none. The pytest header says how many modules it
  left out: `bearskin: layer-2 bindings unavailable, skipping N test
  modules`.
- **Every test that runs SOFiSTiK, or reads one of its example decks,
  skips.** That is every results test, so nothing here checks a computed
  number on such a machine.

`mypy` runs clean without layer 2, but checks less: every call into a
layer-2 module is then `Any`. Importing a layer-2 module without bindings
raises `BindingsNotGenerated`, which gives the command that generates them.
CI runs exactly this on Windows, and then `pytest` once more against stub
bindings, which reach most of layer 3:

```
python tools/stub_bindings.py install
pytest
python tools/stub_bindings.py remove
```

The stubs know the names of the commands and none of their parameters.
`tests/real_bindings.txt` lists the tests that need more, and they are
expected to fail.

### Why the second step

SOFiSTiK's command syntax — every command, parameter name and enum value —
lives in the `.err` files of a licensed installation. Extracting that into this
repository and publishing it would redistribute SOFiSTiK's data, so the layer-2
bindings are **generated, not shipped**. Each user builds them from their own
installation.

Anyone who can use bearskin has SOFiSTiK by definition, so nothing is lost, and
the bindings match the version actually being run. The same applies to
SOFiSTiK's example decks: the reference tests read them from the installation
rather than from a copy here, and skip when there is none.

## The three layers

### Layer 1 — the emitter (`bearskin.emit`, `bearskin.values`)

Knows CADINP text structure and nothing else: records, parameters, comments,
indentation, `+PROG` / `END` blocks, `urs:` numbering, CRLF line endings and
the `$$` continuation rule.

```python
from bearskin.emit import Deck

deck = Deck(header="my model")
block = deck.block("AQUA", "Materials")
block.raw("CONC NO 1 TYPE C FCN 30")
deck.write("out.dat")
```

Values map onto CADINP tokens by Python type:

| Python            | CADINP           |
|-------------------|------------------|
| `1`, `-1000`      | `1`, `-1000`     |
| `1.0`, `0.25`     | `1.0`, `0.25`    |
| `"C 30/37"`       | `"C 30/37"`      |
| `Kw("C")`         | `C`              |
| `Q(50, "mm")`     | `50[mm]`         |
| `Raw("(D)")`      | `(D)`            |
| `[1, 2]`          | `1,2`            |
| `Var("span")`     | `#span`          |
| `Var("d") / 2`    | `#d/2`           |

### Layer 2 — generated bindings (`bearskin.modules`)

One function per CADINP command, generated from the SOFiSTiK `.err` files by
`bearskin.generate`. Parameter names are the CADINP names,
lowercased, so the SOFiSTiK manual stays usable.

```python
from bearskin.modules import sofimshc

sofimshc.spt(1, x=0, y=0, z=0, fix="PPMX")   # SPT 1 X 0 Y 0 Z 0 FIX PPMX
```

* Leading arguments passed positionally are emitted without their parameter
  keyword, matching how SOFiSTiK's own decks are written.
* Keyword arguments are emitted in call order. CADINP does not fix the order
  of keyed parameters, and preserving the call order keeps a generated deck
  diffable against a hand-written one.
* Strings are quoted, except for parameters the `.err` file declares as
  keyword parameters, where they are emitted bare.
* An unknown parameter name raises `TypeError` naming the valid ones.
* `.pyi` stubs give the editor the full keyword list per command.

Regenerate after a SOFiSTiK version change:

```
python -m bearskin.generate --install "C:\Program Files\SOFiSTiK\2027\SOFiSTiK 2027"
```

The generated files are build artifacts. Edit the generator, not the output.

#### What the `.err` files do not say

Some commands are registered by name only, with no parameter declaration.
AQUA's material records are the important case: `CONC`, `STEE`, `NORM`, `MAT`
and their relatives. For those commands nothing is validated, every keyword
argument is passed through, and a string value is quoted unless wrapped in
`Kw(...)`.

18 of the 60 `.err` files in SOFiSTiK 2027 carry no command section at all.
They hold diagnostic messages only.

### Layer 3 — the model (`bearskin.model`)

Hand-written and grown on demand from real workflows. `Model` provides typed
methods covering materials and polygonal/varying sections (`AQUA`), structural
geometry and alignments (`SOFiMSHC`), direct FE elements (`SOFiMSHA`), actions
and loads (`SOFiLOAD`), prestressing (`TENDON`), construction stages (`CSM`), linear/nonlinear/buckling
analysis (`ASE`), design elements, superpositions and 1D design (`DECREATOR`,
`MAXIMA`, `BEAM`, `AQB`), and 2D/3D shell and punching design (`BEMESS`). See
[docs/guide.md](https://github.com/ChristianCruger/bearskin/blob/master/docs/guide.md) for the full map or run `python -m bearskin.lookup`.

**The deck assembles itself.** Nothing in a model script describes the `.dat`
layout: no `+PROG` blocks, no blank lines, no module ordering. Every
declaration records which SOFiSTiK module it belongs to and which section it
groups with, and `model.deck()` derives the rest.

```python
from bearskin.model import Model, Point, RebarLayer

model = Model(header="two-span beam")

model.code("EN", "199X-200X")
c30 = model.concrete(grade="C30/37")
b500 = model.steel(grade="B500B")
section = model.section(height=800, width=400, material=c30, rebar=b500,
                        bottom=RebarLayer(cover=50, area=9.43, diameter=20))

model.system("spatial", gravity="-z", group_divisor=-1000)
supports = [model.point(x, fix=["ux", "uy", "uz", "rx"] if i == 0 else ["uy", "uz"])
            for i, x in enumerate([0, 5, 10])]
span = model.line(supports[0], supports[-1], section=section)

permanent = model.action("G")
dead = model.load_case(permanent, "Dead load", dead_load_factor=1.0)
dead.line_load(span, "gravity", 70, start=Point(0), end=Point(5))

model.analyse()
model.deck().write("out.dat")
```

That produces `+PROG AQUA`, `+PROG SOFIMSHC`, `+PROG SOFILOAD` and `+PROG ASE`
in that order, each with its `HEAD` title, its records grouped into sections
under `$` captions, and `urs:` numbers assigned.

The layout rules are short:

* Blocks come out in canonical CADINP module order (`CANONICAL_ORDER`). An
  unrecognised module keeps its declared position, after the known ones.
* Consecutive declarations sharing a *group* form one section. A change of
  group starts a new section, separated by one blank line and introduced by a
  `$` caption if it has one.
* `model.block(module, title, pad_top=..., pad_bottom=...)` overrides one
  block. It is optional; defaults cover the usual case.
* `Model` writes what follows from the whole model: `CTRL MESH` for the highest
  kind of geometry declared, and `SYST` in SOFiMSHA instead of SOFiMSHC when
  the model is nodes and elements alone.
* `model.add(module, *records, group=..., caption=...)` puts any layer-2
  record into any block. This is how the model stays small: anything it does
  not cover goes through here and still lands in the right place.

Objects are referenced by handle, never by number:

```python
model.line(supports[0], supports[-1], section=section)   # SLN 1 NPA 1 NPE 3 SNO 1 GRP 1
```

Declarations are expanded when the deck is built, so a load added to a case, or
a section edited, after it was declared still comes out in the right place.

Areas that touch must share the line at their common edge. `model.sketch()`
declares each point and line once, so you give every area as a polygon:

```python
a, b, c, d = Point(0, 0), Point(5, 0), Point(5, 5), Point(0, 5)
e, f = Point(9, 0), Point(9, 5)

sketch = model.sketch()
model.area(boundary=sketch.loop([a, b, c, d]), thickness=300, material=c30)
model.area(boundary=sketch.loop([b, e, f, c]), thickness=300, material=c30)   # shares b-c
```

A structured mesh of solids or plane elements needs no loops, and its nodes
are found again by coordinate:

```python
from bearskin.model import brick_box

grid = brick_box(Point(0, 0, 0), Point(4, 1, 0.5), (8, 2, 4))
nodes = model.nodes(grid, fix=lambda x, y, z: "fixed" if x == 0 else None)
model.bricks(nodes, material=c30)
dead.node_load(nodes.select(x=4), "gravity", 10)
```

#### Readable names for the control records

`CTRL SMOO YES` says nothing without the manual open. [`bearskin.settings`](https://github.com/ChristianCruger/bearskin/blob/master/src/bearskin/settings.py)
gives the options an engineer actually sets a name, a type and a doc comment:

```python
model.beam.control(moment_smoothing=True, forces="uniaxial")
model.sofimshc.control(element_size=0.5)
model.beam.report(all="yes", deflection="full")
```

emits exactly

```
CTRL SMOO YES
CTRL AXIA UNIA
CTRL HMIN 0.5
ECHO FULL YES
ECHO DEFL FULL
```

The docstring gives the reason each option exists — the support-moment
reduction of EN 1992-1-1 5.3.2.2, what it needs to be present in the model,
and SOFiSTiK's own default — rather than the four letters. `forces` is
`Literal["uniaxial", "biaxial"]`, not a `str`. A misspelled option name is a
`TypeError`; a misspelled value is a `ValueError` that lists the valid ones.

Records come out in the order the options are *declared*, not the order they
are passed, so two models that set the same options produce the same deck.

This table is hand-written, and it has to be. The `.err` files carry every
command, parameter and enum value, but no meaning: nothing in `beam.err` says
that `SMOO` is a clause of EN 1992-1-1. So it grows one option at a time, and
anything absent stays one line away through `model.control(...)`.

`design_positions()` is the clearest payoff so far: it generates the 11 `DSLC`
design positions of the reference model from the support stations, the section
depth and the design step. It is a plain function, so it is unit tested.

## Pre-flight validation

`bearskin.check` reads a finished deck and reports what Python can already see
is wrong, in milliseconds instead of a SOFiSTiK run:

```python
problems = model.check()          # or check(deck)
print(report(problems))
```

```
AQUA SREC: MNO names material 7, which is never declared  (build in my_model.py:41)
SOFIMSHC SPT: structural point 3 is declared twice  (build in my_model.py:52)
BEAM CTRL: VAL UNIAX is not one of: YES NO AQB NONL I II TEST UNIA BIAX ...
```

Six checks:

* **Enum values.** Every keyword a declared parameter accepts is in the `.err`
  file, so `Kw("UNIAX")` is caught here.
* **Units.** Every `Q(value, unit)` must name a valid CADINP unit compatible
  with the parameter's `.err` unit code.
* **Duplicate object numbers.** A number must be unique per object type. A
  negative number is the exception: it modifies an object that exists already.
* **Unresolved references.** A material, section, point, line, group, load
  case, design line or superposition that is named but never declared.
* **Text lengths.** Titles longer than the `.err` character limit (e.g. 32
  characters on `LC TITL`).
* **Unstated gravity.** Global-axis loads (`PZZ`, etc.) when no `SYST` states
  `GDIR`.

`bearskin.check.advisories(deck)` (or `model.check(include_advisories=True)`)
adds soft guardrails for suspiciously small `< 5 mm` section/area dimensions
(metres passed where millimetres were expected), load cases that no analysis
computes, and an analysed model with no support. `model.summary()` (and `python -m bearskin.view <script> --summary`)
prints a headless digest of blocks, geometry bounds, supports, loads, checks,
and advisories.

Each problem carries the same trace comment the `.dat` gets, so it names the
Python that produced it.

The deck is the thing checked, not the model. `Model` hands out `Ref` handles,
so a model built from layer-3 methods alone can hardly get a reference wrong;
hand-typed numbers come in through the escape hatches, and those land in the
deck like any other record.

Two limits, both deliberate. Order is not checked: a point declared in a later
block still counts as declared, though SOFiSTiK would refuse it. And the
meaning of a reference is hand-written, in the tables at the top of
`bearskin/check.py` — the `.err` file says a parameter is a reference but not
what it refers to. A record named in none of those tables is checked for its
enum values and nothing else.

## Running the analysis

`bearskin.run` drives SOFiSTiK's batch runner, `sps.exe` — either directly or
through `model.run("out.dat")` (which pre-checks the deck, writes it, runs
SOFiSTiK, and attaches exact per-record Python source lines and `.dat` line
context to every diagnostic):

```python
result = model.run("out.dat")  # or: from bearskin.run import run; run("out.dat")
print(result.summary())        # out.dat: ok, 0 errors, 0 warnings (+ .dat snippet on failure)
result.cdb                     # the .cdb results database, for the CDB reader
result.listing                 # the .lst printed report
result.raise_for_status()      # or pass check=True to run()
```

A run that fails, or leaves the database alone, leaves in it what an earlier
run stored, so `result.database()` then warns with `StaleResults`. It does so
too when a later run has changed the database.

`run()` executes in the `.dat` file's directory, because that is where SOFiSTiK
writes its output: `.cdb`, `.lst` (report), `.prt` (protocol), `.plb` (plots)
and `.error_positions`.

Useful arguments: `urs=` runs a single program block, `cdb=` names the results
database, `continue_on_error=True` keeps going past an error (`sps -R`),
`timeout=` bounds the run, `version="2026"` picks an installed release.

### One command line for every model script

`bearskin.cli.main()` is the whole script tail: it builds the deck, checks it,
prints or writes it, runs SOFiSTiK, and reports. A model script ends with

```python
if __name__ == "__main__":
    raise SystemExit(main(build))
```

where `build` is a deck, a `Model`, or a callable returning either. That gives
the script the same command line as the tutorial.

```
python examples/tutorial.py                    # print the deck
python examples/tutorial.py beam.dat           # write, then run
python examples/tutorial.py beam.dat --no-run  # write only
```

Preflight problems block a requested run before the file is written. Printing
and `--no-run` still produce the deck and report problems on stderr. Use
`--force` to run after reviewing the problems. For example, the byte-exact
reference model deliberately keeps SOFiSTiK's implicit gravity direction.

```powershell
python examples/continuous_beam.py out.dat --force
```

The script exits 0 on success, 1 for a blocked run, missing solver or failed
analysis, and 2 for invalid arguments.

### Finding SOFiSTiK

`find_sofistik()` checks `$BEARSKIN_SOFISTIK` first — it may name `sps.exe` or
an installation directory — then `C:\Program Files\SOFiSTiK\*\SOFiSTiK *\sps.exe`,
newest version last, then `sps` on `PATH`. It raises `SofistikNotFound` with
that instruction if nothing is found.

### Errors come back as Python objects

SOFiSTiK writes `.error_positions`, one JSON object per line, giving the `.dat`
line number of each diagnostic that has one. `run()` adds those lines to the
messages of the run protocol, `.prt`. An error with no input line has `line`
`None` and names its `program`.

```python
for message in result.errors:
    print(message.number, message.line, message.text)
```

### Reading the results

`bearskin.printout` reads what the run printed, with no database reader:

```python
from bearskin import printout

result = run("out.dat")
sums = printout.load_sums(result.echo)              # {case: (x, y, z)} in kN
design = printout.rows(result.listing, "DESIGN OF BEAM")
moved = printout.node_table(result.echo, "Nodal Displacements  Loadcase    101", 6)
```

The readers return a number as it was printed, because the printed digits
decide whether two runs agree (`printout.within_one_printed_digit`);
`printout.number()` makes it a `float`. They read only what the deck asked
SOFiSTiK to print, so a table that is not there needs an `ECHO` in the deck.

`bearskin.cdb` reads the results database through SOFiSTiK's own DLL, which
it loads from your installation, with the record classes SOFiSTiK ships
beside it. Nothing of SOFiSTiK's is part of bearskin. The named readers
return pandas frames, so install the extra first:

```bash
pip install "bearskin[results]"
```

```python
result = model.run("out.dat", check=True)
with result.database() as db:
    print(db.summary())                       # mesh, reaction sums, max deflections (no pandas needed)
    forces = db.beam_forces(dead, at=span)    # the beams on a LineRef
    support = db.reactions(dead, at=left)     # the node on a PointRef
    moved = db.displacements(dead)            # every node, in m and rad
    db.load_cases()                           # titles, kinds, reaction sums
    db.design_forces(2125, at=girder)         # a MAXIMA case, on a DSLN
    forces.attrs["units"]                     # {"n": "kN", "my": "kNm", ...}
    db.records("CBEAM_FOC", 1)                # any record class, by name
```

`examples/beam_results.py` does all of it in sixty lines: a two-span beam is
built, run, and its moments and reactions read back through the same span and
support handles that built it.

`result.open(reader)` hands the path to any other reader you have.

### Traceability, end to end

SOFiSTiK reports against `.dat` line numbers. A deck written with `trace=True`
(the default) carries a `$ generated by ...` comment above each block, and a
`Model` fills that in with the calling Python function automatically. `run()`
reads it back:

```
broken.dat: failed (exit 1), 1 errors, 0 warnings
  broken.dat:18: error 12110 (from make_section() in my_library.py): Improper name of item at position 3
```

That is the loop the concept asks for: a SOFiSTiK error names the Python that
produced it, not just a line in a generated file.

## Escape hatches

At every level, in increasing order of bluntness:

* `Kw`, `Str`, `Raw`, `Var` for one parameter value;
* `Record("ANY", [("KEY", value)])` for one record layer 2 does not cover;
* `block.raw("...")` for verbatim CADINP text.

## Design decisions

**Python computes, SOFiSTiK reads numbers.** Geometry that Python knows is
folded to numbers at build time. Use a plain Python variable for a parameter:
it is typed, testable and visible in the source. Use `model.store()` only when
the value must stay editable in the `.dat`, or must reach the results
database, where `STO#` constants are readable afterwards:

```python
depth = model.store("d", 0.74, "effective depth")
design_section(7.0 - depth, "SHEA")     # emits 7.0-#d, SOFiSTiK evaluates it
```

**Object numbers are allocated per name space.** All AQUA materials share one
space; sections, points and lines each get their own. See `model.Ids`.

**A large model is a Python package, and bearskin writes one deck.** It does
not reproduce `#include`, because Python already has modules, namespaces and
dataclasses:

* Each module takes the `Model` as its first argument and adds to it.
* Each module returns a frozen dataclass of handles, not object numbers.
* Block order stays derived, whichever file declares what.
* `Model.numbers_from` gives a submodule its own block of object numbers,
  decided by the file that calls it.

See `examples/quad_bridge/` for a worked example.

**The bindings are generated, not shipped.** See
[Why the second step](#why-the-second-step).

[`ROADMAP.md`](https://github.com/ChristianCruger/bearskin/blob/master/ROADMAP.md) holds the ideas that are not yet built, with the
reasoning behind them.

## Reference material

The `.err` file format is documented in
[andreasniggl/sofistik-skills](https://github.com/andreasniggl/sofistik-skills),
in `sofistik-cadinp/ERR_FILE_FORMAT.md`. `src/bearskin/errfile.py` implements
it. Two details the document leaves implicit, confirmed against SOFiSTiK 2027:

* Unit codes on a `-*2` line are aligned with the 4-character *name* field of
  each 5-character block, not with the block start, so they line up with the
  parameter names on the line above.
* A `-*0` line whose command-name slot is blank is always a continuation of the
  current command.
