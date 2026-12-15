"""Build both archives directly from source and check the layer-2 boundary."""

import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path


def check(archive: Path) -> None:
    if archive.suffix == ".whl":
        with zipfile.ZipFile(archive) as wheel:
            files = wheel.namelist()
    else:
        with tarfile.open(archive) as source:
            files = [entry.name for entry in source if entry.isfile()]
    prefix = "bearskin/modules/"
    modules = {name.split(prefix, 1)[1] for name in files if prefix in name}
    if modules != {"__init__.py"}:
        raise SystemExit(f"{archive.name}: unexpected layer-2 contents: {sorted(modules)}")
    if not any(name.endswith("bearskin/view.html") for name in files):
        raise SystemExit(f"{archive.name}: missing viewer")
    print(f"Checked {archive.name}")


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as temp:
        project = Path(temp)
        for name in ("pyproject.toml", "MANIFEST.in", "README.md", "LICENSE"):
            shutil.copy(root / name, project)
        shutil.copytree(root / "src/bearskin", project / "src/bearskin",
                        ignore=shutil.ignore_patterns("__pycache__"))
        # Exercise the same exclusions in CI, where no bindings are installed.
        for name in ("probe.py", "probe.pyi", "generated.txt"):
            (project / "src/bearskin/modules" / name).touch()
        subprocess.run(
            [sys.executable, "-m", "build", "--wheel", "--sdist", *sys.argv[1:]],
            cwd=project, check=True,
        )
        for pattern in ("*.whl", "*.tar.gz"):
            archive, = (project / "dist").glob(pattern)
            check(archive)


if __name__ == "__main__":
    main()
