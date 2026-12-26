# Contributing to bearskin

Thank you for helping. Read this page before you open a pull request.

## Two rules that are not negotiable

**1. Never commit SOFiSTiK's data.** SOFiSTiK's command syntax lives in the
`.err` files of a licensed installation, and its example decks ship with it.
Neither may enter this repository, in any form:

- Do not commit the generated layer-2 bindings. `src/bearskin/modules/` is
  gitignored apart from the hand-written `__init__.py`; keep it that way.
  Check `git status` before every commit.
- Do not commit a `.err` file from an installation, or text copied from one.
  `tests/reference/mymod.err` is a synthetic fixture written for this
  project, and it is the only `.err` file here.
- Do not copy a SOFiSTiK example deck (`.dat`) into `tests/` or `examples/`.
  A test reads it from the installation through `example_deck()` in
  `tests/conftest.py`, and skips when there is none.
- Do not commit the DLL, `sofistik_daten.py`, a manual, or text copied from
  `cdbase.chm` or a module manual. Cite the manual section instead.
- Do not commit run output (`.cdb`, `.erg`, `.lst`, `.prt`, `.plb`,
  `.error_positions`).

**2. Never use proprietary or in-house code.** `bearskin.cdb` is written
clean from what the installation ships. Do not copy, depend on or name any
other CDB reader, or any code that belongs to an employer or a client.
Do not put a client, project name, structure number or project coordinate in
code, a docstring, a test, an example or a commit message.

## Set up

```bash
pip install -e ".[dev]"
python -m bearskin.generate        # needs a SOFiSTiK installation
pytest
mypy
```

Without SOFiSTiK, `pytest` and `mypy` still run, and most of the suite is
skipped. The README's *Without SOFiSTiK* section says what runs. CI runs that
configuration, and the suite again against stub bindings. Neither runs
SOFiSTiK, so a change that needs layer 2 must also be tested on a machine
with an installation.

## Before you open a pull request

- Run `pytest` and `mypy`. Both must pass. While you work,
  `pytest -m "not slow"` leaves out the tests that run SOFiSTiK. `mypy` covers `src`, `tests` and
  `examples`.
- After a change to layer 1 or layer 2, run `tests/test_continuous_beam.py`
  (byte-exact). After a change to `bearskin.model`, also run
  `tests/test_quad_tbeam.py` and `tests/test_wommelsdorf.py`.
- When layer 3 or an example calls a new layer-2 command, add it to
  `tools/stub_bindings.py`. `tests/test_generate.py` checks this.
- A new test that needs a parameter name, type or unit fails against the stub
  bindings. Add its id to `tests/real_bindings.txt`.
- Edit the generator (`src/bearskin/generate.py`), never its output.

## Where things go

`AGENTS.md` is the maintainer guide: the three layers, the rules for
growing layer 3 and `bearskin.settings`, and the escape hatches. Read it
before you add an API. The short version:

- Put new code in the lowest layer that can hold it.
- Grow layer 3 when a real workflow needs it, not in anticipation.
- A new option in `bearskin.settings` needs the module manual. Cite the
  section in the docstring. Do not guess what a keyword means.
- A model script never writes block structure. If it has to, the missing
  piece belongs in `Model`.

`ROADMAP.md` lists the ideas that are raised and not built. Read it before
you propose work, and update it when you finish or drop an idea.

## Releasing

1. Set the version in `pyproject.toml`, `src/bearskin/__init__.py` and
   `README.md`, and describe the change in `CHANGELOG.md`. Merge to `master`.
2. Publish a GitHub release with the tag `v<version>`.
   `.github/workflows/release.yml` builds from a clean checkout and uploads
   to PyPI by trusted publishing, so no token is stored anywhere.

PyPI never accepts the same version twice: fix a bad release with a new one.

## Reporting a bug

Give the SOFiSTiK version, the Python version, a model script that is as
small as possible, and the message SOFiSTiK or bearskin printed. Do not
attach a project model or a SOFiSTiK example deck; name the example by its
path in the installation instead.
