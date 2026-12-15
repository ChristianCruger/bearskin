# bearskin

A Python library for generating SOFiSTiK CADINP input files ("Teddy code").

*A nice wrapper over something rougher underneath.*

---

## Problem

CADINP is a positional, four-letter-keyword input language. It is hard to read,
hard to review in diffs, and forces manual management of object numbers (`NO 1`,
`NO 2`, ...) across modules. Its built-in control flow (`LOOP`, `LET$`, `#`
variables, `STO#`) makes parametric models unreadable. There is no way to unit
test it.

## Concept

Write the model in Python; emit `.dat` as a build artifact.

```python
C30 = Concrete(name="C30/37", type="C", fck=30)
```

instead of

```
CONC NO 1 TYPE C FCN 30 TITL 'C30/37'
```

Python code runs first, so users can define their own helpers
(`generate_column()`, etc.) using real functions, data structures, and loops.

## Key framing decisions

**This is a code generator, not a transpiler.** One-way only. Never parse
CADINP. Python is the source of truth; `.dat` is build output. This removes the
hardest part of the problem before starting.

**Python over TypeScript.** TS has a genuinely better type system for this —
discriminated unions model CADINP's "valid parameters depend on an earlier enum
value" behaviour exactly, and template literal types could capture patterns like
the `"1.2"` section-interpolation syntax. But: the CDB result-reading side is
already Python (`ctypes` into the SOFiSTiK DLL), the surrounding EC2 /pandas code
is Python, and Python is far easier to get onto locked-down engineering
workstations. Mitigation: Pylance strict mode + generated `.pyi` stubs with
`Literal` unions recovers most of the day-to-day editor benefit.

**Unroll loops in Python; don't emit CADINP control flow.** Flat generated
output is much easier to debug, at the cost of longer `.dat` files. Exception:
values only known at SOFiSTiK runtime must stay as `LET$` / `#` variables —
decide where that boundary sits before writing code.

## Architecture: three layers

1. **Core emitter** — block structure (`+PROG AQUA` / `HEAD` / ... / `END`),
   parameter ordering, formatting, quoting, line-length and continuation rules.
   Deterministic output ordering so diffs are meaningful.

2. **Generated 1:1 bindings** — `aqua.conc(no=1, type="C", fcn=30)`. Ugly but
   complete and validated, so the user is never blocked. Generated from the
   SOFiSTiK module `.err` files, which contain the full command syntax,
   parameter lists and enum values. Keep parameter names identical to CADINP
   (lowercased) so the manual stays usable.

3. **Ergonomic layer** — hand-written, grown incrementally, only for the
   commands actually used. Named objects, automatic ID allocation, sensible
   defaults. This is the layer where renaming (`fck` for `FCN`) is justified,
   because it is deliberately a different abstraction.

## Non-negotiables

- **`raw("...")` escape hatch at every level.** The first time the library
  can't express something and there's no way out, it gets abandoned.
- **Traceability.** SOFiSTiK reports errors against `.dat` line numbers. Emit a
  comment above each generated block naming the Python function that produced it.
- **Tight scope.** CADINP is dozens of modules and hundreds of commands. Cover
  the ~5% actually used; layer 2 handles the rest.

## Why this is worth building

- Closes the loop with the existing `.cdb` reader: build model in Python → run →
  read results in Python, no context switch.
- Kills manual object-number management, a whole class of silent errors.
- Model geometry can be fed from pandas / Excel / IFC exports.
- `generate_column()` becomes unit testable.
- A typed library with docstrings is a *better* LLM generation target than raw
  CADINP — mistakes surface as Python exceptions rather than a cryptic SOFiSTiK
  error 200 lines in.

## Prior art / references

- `andreasniggl/sofistik-skills` — Claude skill for CADINP; includes
  `ERR_FILE_FORMAT.md` documenting the `.err` file structure. Primary reference
  for the layer-2 generator.
- `asiloisad-pulsar/language-sofistik` — already extracts keywords and enum
  values from `.err` files. Working proof the approach is viable.
- `SOFiSTiK/gh_sofistik` — SOFiSTiK's own Grasshopper plugin: object model →
  CADINP serialization. Same pattern, different front end.

## Suggested first step

Pick one real model already built by hand. Rebuild just that, end to end. If
layer 3 for that single workflow pays for itself, the pattern generalises. If it
feels like typing CADINP with extra steps, that's cheap to find out now.

## Open questions

The questions at the start of the project. `README.md`, "Design decisions",
and `ROADMAP.md` item 2 hold the answers.

- Which SOFiSTiK modules to target first (AQUA + SOFIMSHC is the likely minimum).
- Where exactly the static/runtime boundary sits for values.
- Whether ID allocation is global or per-module, and how named references resolve
  across module boundaries.
- Whether to vendor the `.err` files or read them from the local SOFiSTiK install
  (version-specific).