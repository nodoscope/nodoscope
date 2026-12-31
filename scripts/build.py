"""Build the packages as they are published.

    npm run build                                        # in frontend/
    uv run --no-sync python scripts/website.py           # the manual
    uv run --no-sync python scripts/build.py dist

The app names the exact version of every library from uv.lock. So everybody runs what was tested and gets the same
results, also in some years. The SDK keeps its wide limits, because it shares an environment with the libraries of a
node pack.

uv doesn't look at an upper limit for Python. Where some library doesn't exist, only uv itself is installed, and
nodoscope/launch.py gets a suitable Python.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK, APP = ROOT / "packages" / "nodoscope-sdk", ROOT / "packages" / "nodoscope"
USABLE = (
    "python_version < '3.15' and (sys_platform != 'win32' or platform_machine != 'ARM64')"
    " and (sys_platform != 'darwin' or platform_machine != 'x86_64' or python_version < '3.14')"
)
LISTED = "uv export --locked --no-annotate --no-header"
WITH_HASHES = f"{LISTED} --package nodoscope --no-default-groups --no-emit-workspace"
EXPORT = f"{WITH_HASHES} --no-hashes"
#: What makes the packages. It could put anything into them, so only the files that uv.lock knows are used
BUILDERS = f"{LISTED} --only-group build"


def export(command: str) -> str:
    return subprocess.run(command.split(), cwd=ROOT, check=True, capture_output=True, encoding="utf-8").stdout


def tested_versions() -> list[str]:
    """The app's libraries and theirs, each with one version."""
    sdk = tomllib.loads((SDK / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    found = []
    for line in [*export(EXPORT).splitlines(), f"nodoscope-sdk=={sdk}"]:
        library, _, only = (part.strip() for part in line.partition(";"))
        if library.startswith("uv=="):
            found.append(library)
        else:
            found.append(f"{library} ; {USABLE} and ({only})" if only else f"{library} ; {USABLE}")
    return sorted(found)


def with_tested_versions(text: str) -> str:
    """The app's pyproject.toml as it is published."""
    versions = "".join(f'  "{library}",\n' for library in tested_versions())
    for old, new in (
        (r"^dependencies = \[\n.*?^\]\n", f"dependencies = [\n{versions}]\n"),
        (r'^requires-python = "[^"\n]*"\n', 'requires-python = ">=3.12"\n'),
    ):
        text, times = re.subn(old, lambda _, new=new: new, text, flags=re.MULTILINE | re.DOTALL)
        if times != 1:
            raise SystemExit(f"{APP / 'pyproject.toml'} doesn't look as expected: {old}")
    return text


#: Git ignores them, and they belong in the package
BUILT = {
    "web/index.html": "The editor is missing. Build it first: npm run build in frontend/",
    "manual/manual.json": "The manual is missing. Build it first: uv run --no-sync python scripts/website.py",
}


def build(out: Path) -> None:
    for file, missing in BUILT.items():
        if not (APP / "src" / "nodoscope" / file).is_file():
            raise SystemExit(missing)
    with tempfile.TemporaryDirectory(prefix="nodoscope build ") as folder:
        copy = Path(folder) / "nodoscope"
        shutil.copytree(APP, copy, ignore=shutil.ignore_patterns("__pycache__", "tests"))
        project = copy / "pyproject.toml"
        project.write_text(with_tested_versions(project.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
        builders = Path(folder) / "builders.txt"
        builders.write_text(export(BUILDERS), encoding="utf-8")
        exact = ["--build-constraints", builders, "--require-hashes"]
        for package in (SDK, copy):
            subprocess.run(["uv", "build", "-q", *exact, "--out-dir", out.absolute(), package], check=True)


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "dist"))
