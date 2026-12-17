"""Command-line entry point for bearskin and python -m bearskin."""

from __future__ import annotations

import argparse
import platform
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import (
    SofistikNotFound,
    __version__,
    check,
    cli,
    find_sofistik,
    generate,
    lookup,
    report,
    view,
)
from .errfile import find_err_files


def doctor() -> int:
    """Compare local bindings with fresh output in memory. Never start SPS."""
    from . import cdb

    print(f"bearskin {__version__} on Python {platform.python_version()} ({sys.executable})")
    modules = generate.DEFAULT_MODULES
    missing = [
        m
        for m in modules
        if not all((generate.OUT_DIR / f"{m}.{ext}").is_file() for ext in ("py", "pyi"))
    ]
    print(f"Bindings: {len(modules) - len(missing)}/{len(modules)} complete")
    if missing:
        print("Missing bindings or stubs:", ", ".join(missing))
    ok = not missing
    try:
        install = find_sofistik().parent
    except SofistikNotFound as exc:
        print(f"SPS unavailable: {exc}")
        print("CDB and binding comparison skipped")
        ok = False
    else:
        print(f"SPS: {install / 'sps.exe'}")
        files = find_err_files(install)
        for module in modules:
            if module in missing:
                continue
            path = files.get(module.upper())
            if path is None:
                print(f"Cannot verify {module}: no {module}.err in {install}")
                ok = False
                continue
            try:
                pair = generate.generate(module, path)
                for ext, expected in zip(("py", "pyi"), pair):
                    binding = generate.OUT_DIR / f"{module}.{ext}"
                    if binding.read_text(encoding="utf-8") != expected:
                        print(f"Out of date: {binding.name}")
                        ok = False
            except (OSError, ValueError) as exc:
                print(f"Cannot verify {module}: {exc}")
                ok = False
        if ok:
            print("Bindings match the detected installation")
        else:
            print(f'Try bearskin generate --install "{install}"')
        try:
            cdb.interface(install)
            print("CDB reader loaded")
        except (cdb.CdbError, OSError, ImportError, AttributeError) as exc:
            print(f"CDB reader unavailable: {exc}")
    for package in ("pandas", "matplotlib"):
        try:
            print(f"{package} {version(package)}")
        except PackageNotFoundError:
            print(f"{package} missing (optional, install the results extra)")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    # Forward arguments intact so the existing tools own their flags and help.
    tools = {"generate": generate.main, "view": view.main, "lookup": lookup.main}
    if args and args[0] in tools:
        return tools[args[0]](args[1:], prog=f"bearskin {args[0]}")

    parser = argparse.ArgumentParser(prog="bearskin", allow_abbrev=False)
    parser.add_argument("--version", action="version", version=f"bearskin {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="check the installation and generated bindings")
    commands.add_parser("generate", help="generate bindings from SOFiSTiK")
    commands.add_parser("view", help="inspect a model in the live viewer")
    commands.add_parser("lookup", help="search the Python API")
    examples = commands.add_parser("examples", help="find examples by task or filename")
    examples.add_argument("query", nargs="?", default="")
    validate = commands.add_parser("check", help="check a model without writing or running")
    run = commands.add_parser("run", allow_abbrev=False, help="write a deck and run SOFiSTiK")
    for command in (validate, run):
        command.add_argument("script", type=Path, help="Python file or folder with main.py")
    run.add_argument("target", type=Path, nargs="?", help="default: <model>.dat in this folder")
    mode = run.add_mutually_exclusive_group()
    mode.add_argument("--force", action="store_true", help="run despite preflight problems")
    mode.add_argument("--no-run", action="store_true", help="write the deck only")
    if not args:
        parser.print_help()
        return 0
    opts = parser.parse_args(args)
    if opts.command == "doctor":
        return doctor()
    if opts.command == "examples":
        from .catalogue import examples_for

        return examples_for(opts.query)

    script = opts.script
    source = script / "main.py" if script.is_dir() else script
    if not source.is_file():
        parser.error(f"model file not found: {source}")
    if opts.command == "check":
        problems = check(view.load(script))
        if problems:
            print(report(problems), file=sys.stderr)
            return 1
        print(f"{script}: preflight passed")
        return 0

    name = script.resolve().name if script.is_dir() else script.stem
    target = opts.target or Path(f"{name}.dat")
    if target.suffix.lower() != ".dat" or target.resolve() == source.resolve():
        run.error("choose a separate .dat file for output")
    return cli.execute(view.load(script), target, no_run=opts.no_run, force=opts.force,
                       script=source)


if __name__ == "__main__":
    raise SystemExit(main())
