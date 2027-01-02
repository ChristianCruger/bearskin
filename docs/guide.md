# bearskin User Guide & API Map

> New to bearskin? The [tutorial](tutorial.md) builds, checks, runs and reads back one small model step by step.

`bearskin` lets you build, validate, inspect, run, and read back SOFiSTiK models from Python—without hand-writing CADINP block structure or managing object numbers.

## 1. The standard workflow

```python
from bearskin.model import Model, Point

model = Model(header="Two-span beam")
model.code("EN", "199X-200X")

# 1. Materials & sections (dimensions in mm)
c30 = model.concrete(grade="C30/37")      # or steel(grade="B500B"), steel(grade="S355")
sec = model.section(height=600, width=300, material=c30)

# 2. Structural geometry (coordinates in m; state gravity explicitly)
model.system("spatial", gravity="-z")
model.sofimshc.control(element_size=0.5)
supports = [
    model.point(x, fix=["ux", "uy", "uz", "rx"] if i == 0 else ["uy", "uz"])
    for i, x in enumerate([0.0, 6.0, 12.0])
]
spans = model.lines(supports, section=sec)

# 3. Actions & loads
dead = model.load_case(model.action("G"), "self weight", dead_load_factor=1.0)
live = model.load_case(model.action("Q"), "live, span 1")
live.line_load(spans[0], "gravity", 20.0)

# 4. Analysis
model.analyse()

# 5. Inspect & validate before running SOFiSTiK
print(model.summary())            # geometry bounds, supports, loads, checks, advisories
problems = model.check()          # raises CheckError automatically in model.run()

# 6. Run SOFiSTiK & read results back by handle
result = model.run("out.dat", check=True)
with result.database() as db:
    print(db.summary())           # mesh counts, reaction sums, max deflections
    forces = db.beam_forces(live, at=spans[0])
    reac = db.reactions(live, at=supports[1])
```

## 2. Units & coordinate conventions

| Quantity | Default unit in Layer 3 | Override with `Q(...)` |
| --- | --- | --- |
| Cross-section `height`, `width`, `flange_*`, `cover`, `diameter`, `spacing` | **mm** | `Q(0.6, "m")` |
| Slab/area `thickness` (`Model.area`, `Model.quad`) | **mm** | `Q(0.25, "m")` |
| Coordinates, stations, `Point(x, y, z)`, `element_size` | **m** | `Q(500, "mm")` |
| Forces / line loads / area loads | **kN**, **kN/m**, **kN/m²** | `Q(10, "MN")` |
| CDB results (`db.*` DataFrames) | Base units (**m**, **rad**, **kN**, **kNm**, **kN/m²**) | Check `df.attrs["units"]` |

> **Watch out for mm vs m:** passing `height=0.6` creates a `0.6 mm` section, not `600 mm`. `model.summary()` and `bearskin.check.advisories()` flag `< 5 mm` section/area dimensions automatically.

## 3. Common SOFiSTiK pitfalls handled by Layer 3

- **Always state `gravity=` on `model.system(...)`** (usually `gravity="-z"`). Without it, SOFiSTiK defaults gravity to `+Z` (downward) and `check()` flags any global-axis load (`PZZ`, etc.).
- **3D beam torsional stability:** a 3D beam on pin/roller supports (`ux, uy, uz` / `uy, uz`) can spin freely about its axis unless at least one support restrains `rx`.
- **Load positions use `Point(...)` or a point handle**, never bare floats: `start=Point(0), end=Point(5)` on a line, or `start=p1, end=p2` between two structural points (a free load, no line). `at_point(ref, kind)` spells the second explicitly.
- **Material law stresses are N/mm²**, like those of `concrete()`, `steel()` and `material()` (`bedding()` is the exception: moduli in kN/m³, stress limits in kN/m²): `Lade(tensile_strength=2.028)` writes `P3 2028`, the kN/m² AQUA reads. Give a soil's `cohesion=Q(10, "kPa")`.
- **Handles replace IDs:** pass `MaterialRef`, `SectionRef`, `PointRef`, `LineRef`, `Area`, `LoadCase`, etc. directly. Use `with model.numbers_from(point=1000, line=1000):` to give subsystems readable ID blocks in multi-file models (see `examples/quad_bridge/` and `examples/integral_bridge/`).
- **Direct FE elements (`SOFIMSHA`) and `GDIV`:** element handles (`BeamRef`, `QuadRef`, `BrickRef`) store their local number before SOFiMSHA's group offset (`group * divisor`). Where an offset applies (e.g. `brick_load`, `output_beam`), pass the final database element number explicitly.

## 4. Discovering the API from the terminal

You don't need to grep the source or open SOFiSTiK manuals to see what bearskin supports:

```bash
python -m bearskin.lookup                     # grouped overview of all Layer 3 & CDB methods
python -m bearskin.lookup punching            # search across Layer 3, settings, CDB, Layer 2
python -m bearskin.lookup -s Model.section    # full signature + docstring
python -m bearskin.lookup -s beam.control     # curated BEAM CTRL options & manual refs
python -m bearskin.lookup -s sofimshc.sln     # Layer-2 params, units, and valid enum keywords
python -m bearskin.view my_model.py --summary # headless geometry, load, and check summary
```

## 5. Layer-3 API Map (`bearskin.model.Model`)

### Core, layout & execution
- `Model(header=..., trace=True)` — create a model
- `model.deck()` — assemble the `Deck` (`+PROG` blocks in canonical order)
- `model.check(include_advisories=False)` — pre-flight validation
- `model.summary()` — headless text summary (blocks, gravity, bounds, supports, loads, checks, advisories)
- `model.run(dat, precheck=True, check=False, ...)` — validate, write, and run SOFiSTiK with exact record-level error traces
- `model.numbers_from(**spaces)` — offset ID allocation (supports `with` context manager)
- `model.store(name, value, note="", module="DECREATOR")` — `STO#` runtime constant
- `model.block(...)`, `model.control(...)`, `model.echo(...)`, `model.directive(...)` — low-level block/control hooks
- `model.add(module, *records, ...)` / `model.raw(module, text)` — escape hatches into Layer 2 or raw CADINP

### Materials & sections (`AQUA`)
- `model.code(dc, ndc)` — design code (`NORM`)
- `model.concrete(...)`, `model.steel(...)`, `model.material(...)`, `model.bedding(...)` — materials (`CONC`, `STEE`, `MAT`, `BMAT`)
- `model.material_law(...)`, `model.material_curves(...)`, `model.stress_strain(...)` — nonlinear constitutive laws (`SSLA`, `MEXT`, `SLAW`, Mohr/Lade/fibre concrete)
- `model.section(...)` — rectangular / T-beam section (`SREC`) with `RebarLayer`
- `model.polygon_section(...)` — general / hollow / varying master section (`SECT`, `POLY`, `VERT`, `CIRC`, `SectionVariable`, `ShearCut`, `LineBars`, `CircleBars`, `PerimeterBars`, `Bar`, `NonEffective`). `later_parts=[SectionPart(stage, outline, material)]` casts the rest of the section later (`CS`): a flange on a web, a slab on a precast girder. It stays one beam element; `stages.groups(in_situ=...)` puts the wet weight on the earlier part. See `examples/composite_beam.py`
- `model.profile_section("HEA 200", material=s355)` — rolled steel shape or tube by its designation (`PROF`): `"UPE 200"`, `"L 100x50x8"`, `"RHS 200x100x10"`, `"CHS 1500x30"`. `origin="top"` hangs it under its axis; the default is the centroid
- `model.plate_girder(height=1200, web=12, top_flange=(300, 20), bottom_flange=(400, 30), weld=5, material=s355)` — welded I-girder (`SECT`, `PLAT`, `WELD`). `weld` is the throat of one fillet, and `None` a full penetration weld; AQB prints the weld stresses. `origin=` as above
- Circular concrete and other sections have no method: write the record with `model.add("AQUA", aqua.scit(pile, d=900, mno=c30, mrf=b500))`, where `pile = SectionRef(model.ids.take("section"))`, and pass `section=pile` to `model.line`

### Structural geometry (`SOFiMSHC`)
- `model.system(kind, gravity=..., group_divisor=...)` — the one system of every model, structural geometry or elements (`SYST`, in the block that needs it). `CTRL MESH` is derived from the geometry; `model.sofimshc.control(meshing=...)` overrides it
- `model.coordinates(...)` — local/axis coordinate mode (`COOR`)
- `model.axis(name, ...)` — geometric axis (`GAX`, `GAXA`, `GAXH`, `GAXP`, `GAXV` via `Axis` methods: `straight`, `arc`, `transition`, `elevation`, `placement`, `vary`, `at`)
- `model.point(x, y=0, z=0, fix=..., ...)` — structural point (`SPT`), plus `model.point_spring(...)`, `model.point_coupling(...)`
- `model.line(start, end, ...)` / `model.lines(points, closed=False, ...)` — structural lines (`SLN`), plus `model.line_support(...)`
- `model.area(boundary, thickness=..., material=..., ...)` — structural area (`SAR`/`SARB`), plus `model.area_support(...)`
- `sketch = model.sketch()` — geometry by position for areas that touch: `sketch.loop([Point(...), ...])` is the `boundary=` of one polygon, and an edge two polygons share is one `SLN`. `sketch.line(a, b, fix=...)` sets the options of an edge, before the areas that use it
- `model.volume(areas, ...)` — structural volume (`SVO`/`SVOB`)
- `model.group(no=..., ...)` — element group (`GRP`)

### Direct FE elements (`SOFiMSHA`)
- `model.system(...)` as above, `model.element_group(...)` (returns `ElementGroup` context manager)
- `model.node(...)`, `model.beam_element(...)`, `model.spring(...)`, `model.quad(...)`, `model.brick(...)`
- `model.secondary_group(...)`, `model.result_set(...)`
- Structured meshes: `nodes = model.nodes(grid, fix=lambda x, y, z: ...)`, then `model.bricks(nodes, ...)` or `model.quads(nodes, x=(0, 2), ...)`; `nodes.select(x=..., y=(low, high))` finds the nodes to load
- Pure grid builders: `brick_box(start, end, divisions)`, `brick_grid(corners, divisions)`, `quad_grid(xs, ys, normal="+z")`, `graded_axis(...)`; and `selection_box(...)` for result sets

### Actions & loads (`SOFiLOAD`)
- `model.action(kind, ...)` — action with EN 1990 combination factors (`ACT`)
- `model.load_case(action, title, dead_load_factor=...)` — returns `LoadCase` handle with:
  - `line_load`, `point_load`, `area_load`, `quad_load`, `quad_patch_load`, `circular_load`, `node_load`, `brick_load`, `uniform_temperature`, `temperature_gradient`, `surface_pressure`, `copy`

### Prestressing (`TENDON`)
- `model.prestressing_system(material, area=, reference_force=, ...)` — strands, friction, slip (`SYSP`). `wobble` is in **rad/m**: write `math.radians(0.3)` for 0.3 °/m
- `model.tendon_axis(along)` — the line tendons are placed from: structural lines, an `Axis`, two nodes or points (`AXES`); `.spans(supports)` numbers its spans (`TOPP`)
- `model.duct(axis, system, shape, ...)` — the geometry: `DuctPoint`s (a smooth curve), `DuctCorner`s (a polygon) or an `Axis` (`TGEO`). With `stations="spans"`, 1.4 is 40 % along the first span. A section's `z` points down, so a larger `z` is lower
- `model.tendon(duct, stressing, count=, load_case=, installed=, grouted=, ...)` — stressed by `StressLimits` (`PSIG`), `ForceFactors` (`PFAC`) or `ManualStressing` of `JackSteps` (`PDEF`). It needs a load case. Give it one of **no action** when the stages compute the prestress, or it counts twice

### Construction stages (`CSM`)
- `model.construction_stages(...)` — returns `ConstructionStages` (`groups(...)`, `stage(...)`, `concrete_age(...)`, `output_beam(...)`); `python -m bearskin.view` draws the model stage by stage, with the tendons each stage stresses and grouts
- `model.stage_superposition({action: states})`, `model.stage_design(*checks)` — superpose the stages with the variable actions, and design the result (`DESI`; AQB and MAXIMA run from the files CSM writes); `model.stage_check_print(beam)` prints the whole design of one section. See `examples/post_tensioned_bridge.py`

### Analysis (`ASE`)
- `model.analyse(...)`, `model.analyse_case(...)`, `model.analysis(...)` (context manager for multi-run / nonlinear ASE blocks)
- `model.analyse_at_stage(stage)` — analyse on the structure as a stage left it, its groups and sections
- `model.analysis_system(...)`, `model.analysis_group(...)`, `model.group_stiffness_reduction(...)`
- `model.buckling_analysis(...)`, `model.load_steps(...)`, `model.push_iteration(...)`, `model.limit_load_iteration(...)`, `model.nonlinear_envelope(...)`

### Design elements, superposition & 1D design (`DECREATOR`, `MAXIMA`, `BEAM`, `AQB`)
- `model.design_line(...)`, `model.design_load_cases(...)` (`DECREATOR`), plus helpers `design_positions(...)`, `face_positions(...)`, `design_section(...)`
- `model.superposition(...)` (`MAXIMA`, returns `Superposition` with `.include(...)`)
- `model.combination(...)`, `model.reinforcement(...)`, `model.designed_reinforcement(...)`, `model.design(...)`, `model.crack_check(...)`, `model.deflection(...)`, `model.design_positions_report(...)` (`BEAM`)
- `model.section_design(...)` (`AQB`)

### Shell, punching & solid design (`BEMESS`)
- `model.shell_reinforcement(...)`, `model.shell_design_groups(...)`, `model.shell_design_load_cases(...)`
- `model.shell_crack_check(...)`, `model.shell_stress_check(...)`
- `model.punching_check(...)`
- `model.reinforcement_zone(...)`, `model.volume_reinforcement(...)`

### Curated module settings (`bearskin.settings`)
Accessible as attributes on `model`:
- `model.aqua`, `model.sofimshc`, `model.sofiload`, `model.decreator`, `model.maxima`, `model.beam`, `model.bemess`, `model.ase` — each exposing curated `.control(...)` and/or `.report(...)` with `Literal`-typed options and manual citations.

## 6. Reading results (`bearskin.cdb`, `bearskin.printout`, `bearskin.slices`, `bearskin.stacks`)

Open the results database with `with result.database() as db:` (install `pip install "bearskin[results]"` for pandas DataFrames):

- **Results of an earlier run:** `with model.database("out.dat") as db:` opens them without running again, and warns with `StaleResults` when the model has changed since. `python -m bearskin.view my_model.py` shows the same on the live page, for results in the script's folder or the current one (`--results path/out.dat` for any other). Both compare the deck with the `.cdb_stamp` a complete bearskin run leaves beside the database; a run started in SOFiSTiK itself leaves none, so its results read as not verified.
- **Overview & equilibrium:** `db.summary()` (no pandas required), `db.load_cases()` (reaction sums `rx, ry, rz`)
- **Mesh & topology:** `db.nodes()`, `db.bricks()`, `db.nodes_on_point(pt)`, `db.beams_on_line(ln)`, `db.quads_in_area(ar)`
- **Nodal results:** `db.displacements(case, at=...)`, `db.reactions(case, at=...)`, `db.nodal_stresses(case)`
- **1D beams & design:** `db.beam_forces(case, at=...)`, `db.design_forces(case, at=...)`, `db.design_cases()`, `db.design_reinforcement(case, at=...)`, `db.reinforcement_layers(case, at=...)`, `db.section_layers(section)`
- **2D quads & BEMESS:** `db.quad_forces(case, at=...)`, `db.bedding_pressures(case, at=...)`, `db.quad_states(case, at=...)`, `db.quad_gauss_states(case, at=...)`, `db.quad_design_cases()`, `db.quad_reinforcement(case, at=...)`
- **3D solids:** `db.brick_stresses(case)`, `bearskin.slices` (arbitrary cut-plane stress/strain plots & resultant integration), `bearskin.stacks` (shell forces from solid stacks)
- **Raw fallback:** `db.records(class_name, kwl)`, `db.keys(kwh)`, `db.has(kwh, kwl)`, `db.spec(class_name)`
- **Printed tables (no CDB DLL):** `bearskin.printout` (`load_sums`, `rows`, `node_table`, `by_position`)

## 7. Escape hatches (when Layer 3 does not cover a feature)

1. **Keyword/value wrappers:** `Kw("...")`, `Str("...")`, `Q(val, "unit")`, `Raw("...")`, `Var("name")`
2. **Extra kwargs on Layer-3 methods:** pass any Layer-2 CADINP parameter through `**extra`
3. **Module controls:** `model.control("ASE", Kw("SOLV"), 1)`
4. **Layer-2 bindings:** `from bearskin.modules import ase; model.add("ASE", ase.ctrl(...))` (inspect valid parameters/units/enums with `python -m bearskin.lookup -s ase.ctrl`)
5. **Verbatim CADINP:** `model.raw("AQUA", "...")`
