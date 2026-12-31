"""Build the packages, install them in an empty environment and run a small workflow, as a new user would."""

from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from build import ROOT, build


def files(folder: Path) -> list[str]:
    found = [path for path in folder.rglob("*") if path.is_file() and "__pycache__" not in path.parts]
    return [path.relative_to(SOURCE).as_posix() for path in found]


TOO_NEW = "3.15"  # the first Python that launch.py replaces
SOURCE = ROOT / "packages/nodoscope/src"
DATA = ("models", "samples", "templates")  # folders of nodoscope. All of their files belong into the package
MUST_CONTAIN = {
    "nodoscope": [
        "nodoscope/web/index.html",
        "nodoscope/web/icon.svg",
        "nodoscope/web/licences.md",
        "nodoscope/manual/index.html",
        "nodoscope/manual/manual.json",
        "nodoscope/manual/search.json",
        "nodoscope/manual/nodes/threshold/index.html",
        "nodoscope/core_nodes/nodes.json",
        *(file for name in DATA for file in files(SOURCE / "nodoscope" / name)),
        "nodoscope/py.typed",
        "licenses/LICENSE",
        "licenses/NOTICE",
    ],
    "nodoscope_sdk": ["nodoscope_sdk/py.typed", "licenses/LICENSE"],
}
#: What comes along has to fit to our GPL-3.0, and these licences do. A library with another one needs a decision.
OURS = "GPL-3.0-only"
FREE = re.compile("MIT|ISC|BSD|Apache|Python Software|PSF|Mozilla|MPL")
NOT_FREE = re.compile("GPL|General Public|Affero|NonCommercial|Proprietary", re.IGNORECASE)
LICENCES = """
import json
from importlib.metadata import distributions
found = {}
for library in distributions():
    about = library.metadata
    kinds = [kind.rpartition(" :: ")[2] for kind in about.get_all("Classifier", []) if kind.startswith("License")]
    found[library.name] = about.get("License-Expression") or ", ".join(kinds) or (about.get("License") or "")[:100]
print(json.dumps(found))
"""
# As an AI assistant does it: it starts a program and talks to it. The program starts the server.
ASK = """
import sys
import anyio
import mcp

async def ask():
    program = mcp.StdioServerParameters(command=sys.argv[1], args=["mcp"], env={"NODOSCOPE_HOME": sys.argv[2]})
    async with mcp.Client(program) as client:
        tools = await client.list_tools()
        answer = await client.call_tool("list_workflows", {})
        print(len(tools.tools), "tools.", answer.content[0].text)

anyio.run(ask)
"""
# Two images with one and two squares. If a dependency is missing from the package, some node fails.
DRAW = """
import sys
from PIL import Image
for count in (1, 2):
    image = Image.new("L", (90, 60), 20)
    for number in range(count):
        image.paste(200, (10 + 40 * number, 20, 30 + 40 * number, 40))
    image.save(f"{sys.argv[1]}/photo_{count}.png")
"""
NODES = {
    "images": ("load_images", {"source": "photos"}),
    "find": ("threshold", {}),
    "split": ("split_objects", {}),
    "measure": ("measure_objects", {}),
    "summary": ("summarise", {}),
    "save": ("export_table", {"name": "counts", "kind": "csv"}),
    "draw": ("draw_objects", {}),
    "report": ("report", {}),
}
WIRES = (
    "images.image find.image", "find.labels split.labels", "split.labels measure.labels", "images.image measure.image",
    "measure.objects summary.objects", "summary.table save.table", "images.image draw.image",
    "measure.objects draw.objects", "summary.table report.tables", "draw.file report.pictures",
)  # fmt: skip


def run(*command: str | Path, **variables: str) -> str:
    done = subprocess.run(
        [str(part) for part in command],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, **variables},
    )
    if done.returncode:
        sys.exit(f"{' '.join(map(str, command))}\nfailed with exit code {done.returncode}\n{done.stdout}{done.stderr}")
    return done.stdout


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="nodoscope wheel. ", ignore_cleanup_errors=True) as folder:
        wheels, env = Path(folder) / "dist", Path(folder) / "env"
        build(wheels)
        found = sorted(wheels.glob("*.whl"))
        for package, needed in MUST_CONTAIN.items():
            wheel = next((w for w in found if w.name.startswith(f"{package}-")), None)
            if not wheel:
                sys.exit(f"No wheel for {package}. Found: {[w.name for w in found]}")
            names = zipfile.ZipFile(wheel).namelist()
            missing = [name for name in needed if not any(n.endswith(name) for n in names)]
            if missing:
                sys.exit(f"{wheel.name} lacks {missing}")
            print(f"{wheel.name}: {wheel.stat().st_size / 1e6:.2f} MB, {len(names)} files")
            if package == "nodoscope":
                text = zipfile.ZipFile(wheel).read("nodoscope/web/licences.md").decode()
                check_licences("the editor", dict(re.findall(r"^## (.+) - \S+ \((.+)\)$", text, re.MULTILINE)))
        run("uv", "venv", "-q", "--python", "3.12", env)
        scripts = env / ("Scripts" if os.name == "nt" else "bin")
        python = scripts / ("python.exe" if os.name == "nt" else "python")
        run("uv", "pip", "install", "-q", "--python", python, *found)
        command = scripts / ("nodoscope.exe" if os.name == "nt" else "nodoscope")
        print(run(command, "--version").strip())
        checks = json.loads(run(command, "doctor", "--json"))
        print(f"doctor: {', '.join(f'{c["name"]} {c["status"]}' for c in checks)}")
        size = sum(path.stat().st_size for path in env.rglob("*") if path.is_file())
        print(f"installed: {size / 1e6:.0f} MB")
        licences = json.loads(run(python, "-c", LICENCES))
        if wrong := [name for name in ("nodoscope", "nodoscope-sdk") if not licences.pop(name).startswith(OURS)]:
            sys.exit(f"{wrong} should be under {OURS}")
        check_licences("Python", licences)
        check_run(command, python, Path(folder))
        check_assistant(command, python, Path(folder))
        check_start_on_a_new_python(wheels)


def check_licences(where: str, found: dict[str, str]) -> None:
    strange = {name: about for name, about in found.items() if NOT_FREE.search(about) or not FREE.search(about)}
    if strange or not found:
        sys.exit(f"Look at the licences of these libraries for {where}: {strange or 'none found'}")
    print(f"licences: {len(found)} libraries for {where}, all of them permissive")


def check_start_on_a_new_python(wheels: Path) -> None:
    """uv takes the newest Python, although some libraries don't exist for it yet. Then ours gets another one."""
    (wheel,) = wheels.glob("nodoscope-*.whl")
    places = {"UV_FIND_LINKS": str(wheels), "UV_PYTHON_INSTALL_DIR": str(ROOT / ".cache" / "python")}
    print(run("uvx", "--python", TOO_NEW, "--from", wheel, "nodoscope", "--version", **places).strip(), f"on {TOO_NEW}")


def check_run(command: Path, python: Path, folder: Path) -> None:
    (folder / "photos").mkdir()
    described = json.loads((ROOT / "packages/nodoscope/src/nodoscope/core_nodes/nodes.json").read_text("utf-8"))
    version = {node["id"]: node["version"] for node in described["nodes"]}
    run(python, "-c", DRAW, folder / "photos")
    workflow = {
        "nodoscope": 1,
        "nodes": {
            name: {"type": f"core.{kind}", "version": version[f"core.{kind}"], "params": params}
            for name, (kind, params) in NODES.items()
        },
        "wires": [dict(zip(("from", "to"), (end.split(".") for end in wire.split()), strict=True)) for wire in WIRES],
    }
    (folder / "check.nodoscope.json").write_text(json.dumps(workflow), encoding="utf-8")
    out = folder / "results"
    run(command, "run", folder / "check.nodoscope.json", "--out", out, NODOSCOPE_HOME=str(folder / "home"))
    with (out / "counts.csv").open(encoding="utf-8", newline="") as stream:
        counts = [(row["item"], row["count"]) for row in csv.DictReader(stream)]
    if counts != [("photo_1", "1"), ("photo_2", "2")]:
        sys.exit(f"The workflow counted wrong: {counts}")
    print("run: a small workflow counts right")


def check_assistant(command: Path, python: Path, folder: Path) -> None:
    said = run(python, "-c", ASK, command, folder / "home")
    if "own/count-nuclei" not in said:
        sys.exit(f"An assistant gets a strange answer: {said}")
    print(f"assistant: {said.partition('.')[0]}, and it answers")


if __name__ == "__main__":
    main()
