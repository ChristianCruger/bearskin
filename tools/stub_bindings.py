"""Fake layer-2 bindings, for working on layer 3 with no SOFiSTiK to hand.

**This does not verify a parameter name.** Only a real `.err` file can say
whether `QEMX` is a parameter of `GRP2`; these stubs register the command
names and nothing else, which is the `CommandSpec.declared = False` path that
AQUA's `CONC` already takes, so every keyword argument passes straight
through. Read what it gives you as "this is the shape of the record layer 3
builds", never as "SOFiSTiK would accept this".

What it does check is everything between layer 3 and the text: call order,
`Kw` against `Str` against a bare number, comma lists, indentation, which
block a record lands in, how sections are separated, and whether a handle
renders as its number. That is most of what a layer-3 method decides, and it
is otherwise unreachable on a machine without a licence -- `bearskin.model`
imports fine there, but every record it builds raises.

    python tools/stub_bindings.py install
    pytest tests/test_csm.py -q          # or render a deck by hand
    python tools/stub_bindings.py remove

CI runs the suite against these stubs. Three things fail there and are not
bugs, all of them because an undeclared command has no parameter types to work
from:

* **A plain `str` comes out quoted.** Where a real .err declares a parameter
  `kw`, `var` or `ref`, layer 2 emits it bare. `model.control("BEAM", "SMOO",
  ...)` gives `CTRL "SMOO" YES` here and `CTRL SMOO YES` for real. Writing
  `Kw(...)` where a value is a keyword makes a test true under both, which is
  a good habit anyway.
* **`bearskin.check` finds less.** It reports enum values the .err file does
  not list, and these files list none. A number given without its parameter
  name is known only where it comes first in a record that declares it.
* **The reference decks do not match.** Byte-exactness is a statement about
  real bindings.

`tests/real_bindings.txt` lists the tests this makes fail, and
`tests/conftest.py` expects exactly those to fail while the stubs are in
place. Everything else passes.

`install` refuses to overwrite real bindings, because they take a licensed
installation to rebuild and these are worthless by comparison. `remove` only
deletes what it wrote. Either way, `python -m bearskin.generate` puts the real
ones back.

The command list below is not SOFiSTiK's -- it is the set of commands
`bearskin.model` and the examples call, which is already written out in their
source. `tests/test_generate.py` checks that it stays complete, per module,
and names what to add when it does not.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bearskin.generate import OUT_DIR, STUB_MARKER, main as generate  # noqa: E402

#: Written beside the stubs so `remove` can tell them from the real thing.
MARKER = OUT_DIR / STUB_MARKER

COMMANDS = {
    "aqua": "HEAD END NORM CONC STEE BMAT MAT MATE NMAT SREC SECT POLY VERT CTRL ECHO SSLA CURF CUT RF TVAR SPT CS INTE LAY CIRC NEFF LRF CRF PROF SCIT SCIR SVAL EDGB CABL TIMB MASO",
    "sofimshc": "HEAD END SYST CTRL ECHO GRP SPT SPTP SLN SLNS SAR SARB SARN SARS SVO SVOB STOR GAX GAXA GAXV GAXH GAXP COOR SPTS",
    "sofimsha": "HEAD END SYST CTRL ECHO GRP NODE QUAD BEAM SPRI BRIC RSET SBOX",
    "sofiload": "HEAD END LC ACT LINE POIN NODE QUAD BRIC AREA LANE TRAI TRPL COPY CTRL ECHO",
    "tendon": "HEAD END CTRL ECHO SYSP AXES TOPP GRP TGEO PTUV PTSV CS PSIG PFAC PDEF TEND TDEL PLOT",
    "csm": "HEAD END CTRL ECHO CS CREP GRP LC SELE ACT DESI GRPD",
    "ase": "HEAD END CTRL ECHO SYST GRP GRP2 LC LCC EIGE ULTI PUSH NSTR REIQ",
    "decreator": "HEAD END CTRL ECHO DSLN DGEO DSLC DSEL LC",
    "maxima": "HEAD END CTRL ECHO COMB ADD ADA SUPP ACT LC",
    "beam": "HEAD END CTRL ECHO COMB COPY DESI STRE CRAC CRCK DEFL SLN LINE "
            "REIN LPOS LRF POS DSLN PAGE",
    "bemess": "HEAD END CTRL ECHO GEOM DIRE THRE DI3D PARA NSTR CRAC PUNC LC GRP",
    "aqb": "HEAD END CTRL ECHO BEAM COMB STRE LC DESI",
}


def write_err_files(directory: Path) -> None:
    """One .err file per module, registering command names and no parameters.

    `-10=` and `-20=` are the German and English alias lines of the format
    `bearskin.errfile` reads; a command registered that way has no parameter
    section, which is exactly what is wanted here. See
    `tests/reference/mymod.err` for the declared form.
    """
    directory.mkdir(parents=True, exist_ok=True)
    for module, commands in COMMANDS.items():
        lines = [f"0000{module.upper():<10}SOFiSTiK AG", "0000VERSION  STUB ANSI"]
        for command in dict.fromkeys(commands.split()):
            lines += [f"-10={command}", f"-20={command}"]
        lines.append("999 ('--- NO MESSAGE ---')")
        (directory / f"{module}.err").write_text("\n".join(lines) + "\n", "utf-8")


def real_bindings_present() -> bool:
    generated = [p for p in OUT_DIR.glob("*.py") if p.stem != "__init__"]
    return bool(generated) and not MARKER.exists()


def install(force: bool) -> int:
    if real_bindings_present() and not force:
        print(
            "real bindings are generated here; refusing to replace them with "
            "stubs.\nRegenerating them needs a licensed installation. "
            "Use --force if you meant it.",
            file=sys.stderr,
        )
        return 1
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        write_err_files(Path(tmp))
        generate(["--install", tmp])
    MARKER.write_text(
        "Stub bindings, written by tools/stub_bindings.py. They validate no\n"
        "parameter name. Run python -m bearskin.generate for the real ones.\n",
        "utf-8",
    )
    print("\nSTUB bindings installed. They check the shape of a record, not")
    print("whether SOFiSTiK would accept it. python -m bearskin.generate")
    print("replaces them; python tools/stub_bindings.py remove deletes them.")
    return 0


def remove() -> int:
    if not MARKER.exists():
        print("no stub bindings here; nothing removed.", file=sys.stderr)
        return 1
    for path in [*OUT_DIR.glob("*.py"), *OUT_DIR.glob("*.pyi")]:
        if path.stem != "__init__":
            path.unlink()
    MARKER.unlink()
    print("stub bindings removed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "remove"])
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    return install(args.force) if args.action == "install" else remove()


if __name__ == "__main__":
    raise SystemExit(main())
