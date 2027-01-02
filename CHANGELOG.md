# Changelog

All notable changes to bearskin are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/). Before 1.0, a minor
version may change the layer-3 API.

## [Unreleased]

### Added

- `model.profile_section("HEA 200", material=s355)` writes a rolled steel
  shape or a tube (`PROF`) from its designation. It sits on its centroid
  unless `origin=` says otherwise; AQUA's own default puts a channel, an
  angle or a tee off the axis.
- `model.plate_girder(...)` writes a welded I-girder from its height, web,
  flanges and weld throat (`PLAT`, `WELD`), so that AQUA connects the plates,
  classes the web and finds the stress in the welds.
- The viewer draws a section of plates that stand on each other, as an I or a
  T, and names what stops it from drawing another.
- The viewer draws the outline of the common European profiles, tubes, angles
  and bars, and names a profile it cannot draw. `bearskin.profiles` has their
  dimensions, which also give a `profile_section()` its `height`.
- `model.beam_element(section=...)` is typed to take every section handle.

## [0.2.1]

### Added

- A complete run that succeeds leaves a `.cdb_stamp` beside the database, and
  `bearskin.stamp` tells from it whether the results are still those of the
  model.
- `bearskin view model.py` shows on the page when the results of the last run
  are out of date. It finds them in the script's folder or the current one;
  `--results out.dat` names them anywhere else.
- `model.database("out.dat")` opens the results of an earlier run, and warns
  with `StaleResults` when the model has changed since.
- `model.line(section=...)` and `lines()` take the handle or number of a
  section written through layer 2, such as a rolled profile (`PROF`).
- `advisories()` reports the load cases no analysis computes, and an analysed
  model with no support.
- A NumPy scalar is accepted wherever a number is.

### Changed

- The `.dat` is written in UTF-8, so a title may hold any letter.
- `result.database()` and `result.open()` warn with `StaleResults` after a run
  that failed or left the database alone, and when a later run has changed
  the database: it may hold the results of another run.
- A database named more than once, by `cdb=` and `-cdb:` in `extra_args`, is
  refused. SOFiSTiK would take the first.

### Fixed

- `result.cdb` and `result.database()` follow `cdb=`, and `-cdb:` in
  `extra_args`. They named the database called after the deck, and so could
  read the results of another run.
- A deck that cannot be encoded no longer empties the file it replaces.
- `check()` leaves a number to SOFiSTiK when raw text declares objects of its
  kind, and reads `aqua.conc(1, ...)` as it does `aqua.conc(no=1, ...)`.
- `check()` knows the sections `PROF`, `SCIT`, `SVAL`, `EDGB` and `CABL` and
  the materials `TIMB` and `MASO`. It called them undeclared and blocked the
  run.

## [0.2.0]

### Added

- `Model` derives `CTRL MESH` from the geometry: volumes, then areas, then
  lines and points. `model.sofimshc.control(meshing=...)` still overrides it,
  and `element_shape` no longer needs it.
- Structured meshes without loops: `brick_box()` divides a box along the
  global axes, `model.nodes()` defines the nodes of a grid, and
  `model.bricks()` and `model.quads()` the elements on them.
  `nodes.select(x=..., y=..., z=...)` finds nodes by coordinate, and raises
  when there are none.
- `quad_grid(normal="-z")` turns the local z of every quad.
- `model.sketch()` declares one structural point per position and one line
  per edge, so areas given as polygons of `Point`s share their edges.

### Changed

- `model.system()` serves every model. A model of nodes and elements alone
  gets its `SYST` in SOFiMSHA.
- A model with structural geometry that never stated `meshing` is now
  meshed. Pass `meshing="off"` for the old result.
- The SOFiMSHA block of a model that defines elements is titled "Elements".
- A second call to `model.system()`, `element_system()` included, raises
  `ValueError`.
- `SYST` goes ahead of geometry declared before it.
- An `element_shape` that no mesh can take raises `ValueError` when the deck
  is built, not `TypeError` at the call.
- `model.directive(after=...)` raises `ValueError` when the model writes no
  such block, instead of dropping the line.

### Deprecated

- `model.element_system()`: call `model.system()`. 0.3 removes it.

### Fixed

- `SYST REST` is written also when the elements are declared before the
  system, and in every later SOFiMSHA block of a model that has several.
- The layer-3 example in the README runs again; it used old parameter names.
- The docstring of `model.bedding()` states the unit of `yield_stress`, kN/m2.

## [0.1.1]

The first release on PyPI. It behaves as 0.1.0 does.

### Changed

- `pip install bearskin` installs the package; a clone is needed only for
  the examples and for development.
- The README uses absolute links, so that they also work on PyPI.

## [0.1.0]

The first public release.

### Added

- **Layer 1** (`bearskin.emit`, `bearskin.values`): records, blocks and
  decks of CADINP text, written deterministically with CRLF line ends, and
  `Deck.source_map()` from each `.dat` line to the Python that wrote it.
- **Layer 2** (`bearskin.modules`): typed bindings generated from the
  `.err` files of the local SOFiSTiK installation for AQUA, SOFiMSHC,
  SOFiMSHA, SOFiLOAD, ASE, CSM, MAXIMA, DECREATOR, BEAM, BEMESS, COLUMN and
  AQB. The bindings are not distributed; run `python -m bearskin.generate`.
- **Layer 3** (`bearskin.model`, `bearskin.settings`): `Model`, which
  derives the whole deck from declarations, with typed handles for every
  object; beams, slabs, solids, construction stages, buckling, non-linear
  analysis, superposition and design; sections that vary along an
  alignment; and curated, documented settings for each module.
- **Validation** (`bearskin.check`): enum values, units, duplicate and
  unresolved object numbers, text lengths and unstated gravity, before a
  run.
- **Running** (`bearskin.run`, `bearskin.cli`): runs SOFiSTiK and maps each
  error and warning back to the line of Python that caused it.
- **Results** (`bearskin.cdb`, `bearskin.printout`, `bearskin.slices`,
  `bearskin.stacks`): reads the results database through SOFiSTiK's own
  DLL into pandas frames, reads printed tables, cuts solids with a plane,
  and integrates stacks of solids into shell forces.
- **Discovery** (`bearskin.view`, `bearskin.lookup`): a 3D viewer of the
  structural geometry and loads that redraws on save, a text summary, and
  a search of the API from the terminal.
- A tutorial, `docs/tutorial.md`, that takes one small model from a script
  to a result checked by hand, and a user guide, `docs/guide.md`.
- Over twenty-five example models. Most rebuild a SOFiSTiK example deck and
  are compared with it by results.

[Unreleased]: https://github.com/ChristianCruger/bearskin/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/ChristianCruger/bearskin/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/ChristianCruger/bearskin/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/ChristianCruger/bearskin/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/ChristianCruger/bearskin/releases/tag/v0.1.0
