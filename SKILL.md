---
name: bearskin
description: Build, validate, run, and inspect SOFiSTiK structural finite-element models in Python using bearskin without having to look up CADINP manuals.
---

# Using bearskin as an AI Agent

Use `bearskin` to build SOFiSTiK models in Python, pre-validate them before calling `sps.exe`, run analyses, and read results back by handle.

## 1. Never guess — look up the API first

Before writing code or dropping down to raw CADINP, query bearskin's built-in lookup tool:

```bash
python -m bearskin.lookup                    # grouped overview of Layer 3, settings, CDB
python -m bearskin.lookup <topic>            # search by keyword (e.g. punching, creep, buckling, smoothing)
python -m bearskin.lookup -s Model.area      # full signature + docstring
python -m bearskin.lookup -s beam.control    # curated CTRL options with engineering meaning
python -m bearskin.lookup -s sofimshc.sln    # Layer-2 params, units, and valid enum keywords
```

Check `examples/` for the closest working template before building from scratch:
- Beams & CDB reading: `examples/beam_results.py`, `examples/wommelsdorf_beam.py`, `examples/wommelsdorf_tbeam.py`
- Slabs, shells & punching: `examples/quad_tbeam.py`, `examples/punching_check.py`, `examples/plate_buckling.py`, `examples/bedded_footing.py`
- Construction stages & creep: `examples/creep_two_span.py`, `examples/integral_bridge/`
- Sections cast in parts (composite beams, staged sections): `examples/composite_beam.py`
- Post-tensioning (tendons, stages, staged design): `examples/post_tensioned_bridge.py`
- Solids & cuts: `examples/brick_compression.py`, `examples/volume_beam.py`, `examples/brick_slices.py`, `examples/stack_shell.py`
- Alignments & varying sections: `examples/alignment.py`, `examples/varying_section.py`
- Nonlinear materials: `examples/smeared_girder.py`, `examples/steel_fibre_concrete.py`, `examples/mohr_cube.py`

## 2. Standard build → verify → run → check loop

Always follow this loop so mistakes are caught in milliseconds instead of after a SOFiSTiK run:

1. **Build with Layer 3 (`bearskin.model.Model`)** using typed handles (`c30`, `sec`, `pts`, `spans`, `dead`), never manual integer IDs or `+PROG` blocks.
2. **Inspect headlessly before running:**
   ```python
   print(model.summary())
   ```
   Verify:
   - All expected blocks are present (including `ASE` or `CSM`).
   - Gravity direction matches your coordinates (`Gravity: -z` when +Z is up).
   - `Bounds (m)` match the physical size of the structure.
   - `Supports:` are present and prevent rigid-body modes.
   - `Check:` is `ok (0 problems)` and `Advisories:` has no unintended unit or workflow warnings.
3. **Run via `model.run()`** (pre-validates with `check()`, writes the `.dat`, runs `sps.exe`, and maps errors to the exact Python source line + `.dat` snippet):
   ```python
   result = model.run("out.dat")
   if not result.ok:
       print(result.summary())   # shows exact Python line + ±2 .dat lines
   ```
   Also check `result.warnings` and `result.unconverged` (nonlinear ASE cases that did not reach equilibrium).
4. **Verify static equilibrium & sanity-check results before reporting numbers:**
   ```python
   with result.database() as db:
       print(db.summary())       # mesh counts, reaction sums R=(Rx, Ry, Rz) kN, max|u| mm
   ```
   Check that reaction sums `Rz` (or `Rx/Ry`) match hand-calculated total applied loads and that `max|u|` is physically plausible.
5. **Read detailed results by handle** (pandas DataFrames with `df.attrs["units"]`):
   - `db.beam_forces(case, at=span)`
   - `db.reactions(case, at=support_point)`
   - `db.displacements(case, at=point)`
   - `db.quad_forces(case, at=slab_area)`
   - `db.design_reinforcement(case, at=design_line)` / `db.quad_reinforcement(case, at=slab_area)`

## 3. Non-negotiable conventions & top pitfalls

- **Units (memorize this!):**
  - Cross-sections (`height`, `width`, `cover`, `diameter`, `spacing`) and slab `thickness`: **millimetres (`mm`)**. Never write `height=0.6` — write `height=600` (or `Q(0.6, "m")`).
  - Coordinates, `Point(x, y, z)`, stations, `element_size`: **metres (`m`)**.
  - Loads: **kN**, **kN/m**, **kN/m²** (override any value with `Q(val, "unit")`).
  - Tendon `wobble`: **rad/m**. Write `math.radians(0.3)` for 0.3 °/m.
  - CDB DataFrames: **base units** (`m`, `rad`, `kN`, `kNm`, `kN/m²`). Always inspect `df.attrs["units"]`.
- **Gravity:** Always pass `gravity="-z"` (or explicit direction) to `model.system("spatial", gravity="-z")`. Without `gravity=`, SOFiSTiK assumes `+Z` is down.
- **3D beam twist:** In a 3D frame/beam, restrain `"rx"` on at least one support (e.g. `fix=["ux", "uy", "uz", "rx"]` on the first support, `["uy", "uz"]` on others) or ASE will fail with a rigid-body mechanism.
- **Load positions:** Pass `Point(x, y, z)` to `start=`/`end=`/`at=`, never bare numbers. A free line load between two structural points takes the handles: `case.line_load(kind="global_x", value=12, start=p1, end=p2)`.
- **Materials:** `model.concrete(grade="C30/37")`, `model.steel(grade="B500B")` / `"S355"`. Stresses in `Lade`/`Mohr` are N/mm², like `material()`; use `Q(10, "kPa")` for a soil's cohesion.
- **Steel sections:** `model.profile_section("HEA 200", material=s355)`, also for tubes (`"CHS 323.9x10"`). `model.plate_girder(height=1200, web=12, top_flange=(300, 20), weld=5, material=s355)` is a welded I-girder; prefer it to `PLAT` records, which AQUA joins only at their ends. Turn a profile with the beam (`model.line(..., drot=90)`), not with the section.
- **A load case of no action:** `model.load_case(title="Unit axial", no=1)`. The stages of a post-tensioned bridge compute its prestress, so the tendon's load case is one of these.
- **Settings facades first:** Prefer `model.beam.control(...)`, `model.sofimshc.control(...)`, `model.ase.control(...)`, `model.bemess.control(...)`, etc. over raw `CTRL` records.
- **When dropping to Layer 2 (`model.add` or `**extra`):**
  1. Run `python -m bearskin.lookup -s <module>.<cmd>` to see every parameter, unit, max string length, and valid enum keyword.
  2. For `.err` commands registered by name only (`CONC`, `STEE`, `NORM`, `MAT`, `BMAT`), strings are quoted by default — wrap bare CADINP keywords in `Kw("...")`.
  3. Always re-run `model.check()` after using `model.add(...)` or `**extra`.
- **Direct FE elements (`SOFIMSHA`) with `GDIV`:** Element handles (`BeamRef`, `QuadRef`, `BrickRef`) store their pre-offset number. When `group_divisor` is set, pass explicit database element numbers where required (e.g. `brick_load`, `output_beam`).

## 4. Debugging failed runs

- **`CheckError` before SOFiSTiK runs:** fix the reported record/reference/unit directly in Python; no `.dat` was run.
- **SOFiSTiK error (`not result.ok`):** read `result.summary()` — each `Message` shows the error number, exact Python source location (`from fn in file.py:line`), and a `>`-marked `.dat` snippet.
- **Empty CDB DataFrame:** call `db.summary()` first to verify the load case exists in key `12/LC` and that the corresponding result family (`beam_forces`, `quad_forces`, etc.) was actually computed.
- **Type-check the model script:** run `mypy <script.py>` when available to catch handle mismatches (`MaterialRef` passed where `PointRef` is expected) statically.
