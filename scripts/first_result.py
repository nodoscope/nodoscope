"""How long does a new user wait for the first result? Needs a network, and about 1 GB of disk space for a moment.

    npm run build                                                 # in frontend/
    uv run --no-sync python scripts/website.py
    uv run --no-sync python scripts/first_result.py               # with uvx, for people who know the command line
    uv run --no-sync python scripts/first_result.py --start-file  # with the file that others double-click
        --kit "dist/Nodoscope 0.1.0.zip"                          # from this zip file
        --packages dist                                           # or with uvx, from the packages in this folder

Starts Nodoscope from the packages of this folder. Python and all libraries are downloaded, and with the start file also
uv. Then it runs the first template, as the editor does. What the user adds is the time to read and to click twice.
With the last two options, it needs only Python and psutil.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import psutil

TEMPLATE = "count-nuclei"
STRANGE = "Zoé & Søn (100% new!)"  # what people call their folders
NO_NETWORK = dict.fromkeys(("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"), "http://127.0.0.1:9")


def size(folder: Path) -> str:
    """What it takes on the disk. uv keeps every file once, even if it appears in several places."""
    files = {about.st_ino: about.st_size for path in folder.rglob("*") if path.is_file() for about in [path.stat()]}
    return f"{sum(files.values()) / 1e6:.0f} MB"


def ask(address: str, key: str, body: Any = None) -> Any:
    head = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(address, data, head), timeout=60) as answer:  # noqa: S310
        return json.loads(answer.read())


def run(place: str, key: str) -> list[dict[str, Any]]:
    """Run the template, and return its nodes when it has finished."""
    workflow = ask(f"{place}/api/templates/{TEMPLATE}", key)["workflow"]
    started = ask(f"{place}/api/runs", key, {"workflow": workflow})["id"]
    while True:
        view = ask(f"{place}/api/runs/{started}", key)
        if view["info"]["seconds"] is not None:
            if view["info"]["state"] != "done":
                raise SystemExit(json.dumps(view, indent=2))
            return view["nodes"]
        time.sleep(0.05)


def look_for_models(place: str, key: str, kit: Path) -> None:
    """Those that came along have been added."""
    brought = {file.stem for file in kit.glob("*/files/models/*.onnx")}
    here = {model["card"]["id"] for model in ask(f"{place}/api/models", key) if model["state"] == "here"}
    if brought - here:
        raise SystemExit(f"It hasn't added these models: {', '.join(sorted(brought - here))}")
    if brought:
        print(f"  with the models {', '.join(sorted(brought))}")


@contextmanager
def started(command: list[str | Path], environment: dict[str, str], folder: Path) -> Iterator[tuple[str, str]]:
    """Its address and its key, as soon as it is ready. In the end, nothing of it runs any more."""
    process = subprocess.Popen(
        command,
        cwd=folder,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    try:
        said = ""
        while not (link := re.search(r"(http://127\.0\.0\.1:\d+)/\?key=(\S+)\s", said)):
            line = process.stdout.readline()  # type: ignore[union-attr]
            if not line:
                raise SystemExit(f"It ended too early:\n{said}")
            said += line
        yield link[1], link[2]
    finally:
        with suppress(psutil.NoSuchProcess):  # it ended by itself
            for each in psutil.Process(process.pid).children(recursive=True):
                each.kill()
        process.kill()
        process.wait()


def with_uvx(
    folder: Path, wanted: str | None, packages: Path | None
) -> tuple[list[str | Path], dict[str, str], list[Path]]:
    if not packages:
        from build import build

        build(packages := folder / "dist")
    (wheel,) = packages.absolute().glob("nodoscope-*.whl")
    environment = {
        "UV_FIND_LINKS": str(wheel.parent),
        "UV_CACHE_DIR": str(folder / "cache"),
        "UV_TOOL_DIR": str(folder / "tools"),
        "UV_PYTHON_INSTALL_DIR": str(folder / "python"),
        "UV_PYTHON_PREFERENCE": "only-managed" if not wanted or re.fullmatch(r"[\d.]+", wanted) else "system",
        "NODOSCOPE_HOME": str(folder / "home"),
    }
    python = ["--python", wanted] if wanted else []
    return ["uvx", *python, "--from", wheel, "nodoscope"], environment, [folder / "python", folder / "cache"]


def with_start_file(folder: Path, packed: Path | None) -> tuple[list[str | Path], dict[str, str], list[Path]]:
    """With names that people give their folders, and without any program that Windows or macOS doesn't bring."""
    windows, kit, home = os.name == "nt", folder / STRANGE, folder / f"home of {STRANGE}"
    if not packed:
        from kit import make

        packed = make(folder / "dist")
    with zipfile.ZipFile(packed) as file:
        file.extractall(kit)
    (start,) = kit.glob("*/*.cmd" if windows else "*/*.command")
    system = str(Path(os.environ["SYSTEMROOT"]) / "System32") if windows else "/usr/bin:/bin:/usr/sbin:/sbin"
    environment = {"NODOSCOPE_HOME": str(home), "PATH": system}
    return (
        [start] if windows else ["sh", start],
        environment,
        [home / "program" / name for name in ("python", "downloads")],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="How long does a new user wait for the first result?")
    parser.add_argument("--python", help="a version, or the path of an installed one. Otherwise uv chooses")
    parser.add_argument("--start-file", action="store_true", help="for people without a terminal. It brings uv, too")
    parser.add_argument("--kit", type=Path, help="the zip file with the start file. Otherwise it is made now")
    parser.add_argument("--packages", type=Path, help="the folder with both packages. Otherwise they are built now")
    given = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nodoscope first. ", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        work = folder / "work"
        work.mkdir()
        command, extra, (python, libraries) = (
            with_start_file(folder, given.kit) if given.start_file else with_uvx(folder, given.python, given.packages)
        )
        command += ["edit", "--no-browser"]
        environment = {name: value for name, value in os.environ.items() if not name.startswith(("UV_", "PYTHON"))}
        environment.pop("VIRTUAL_ENV", None)
        environment |= {**extra, "PYTHONUNBUFFERED": "1"}
        began = time.perf_counter()
        with started(command, environment, work) as link:
            ready = time.perf_counter() - began
            pythons = [found.name for found in python.glob("cpython-*") if found.is_dir()]
            print(f"ready after {ready:.0f} s with {', '.join(pythons) or given.python}")
            print(f"  downloaded and unpacked: {size(python)} of Python, {size(libraries)} of libraries")
            look_for_models(*link, folder / STRANGE)
            times = []
            for _ in range(2):
                began = time.perf_counter()
                nodes = run(*link)
                times.append(time.perf_counter() - began)
            if {node["state"] for node in nodes} != {"cached"}:
                raise SystemExit("The second run didn't take everything from the cache.")
            print(
                f"first result after {times[0]:.0f} s more: {len(nodes)} nodes. Again, from the cache: {times[1]:.1f} s"
            )
            print(f"together {ready + times[0]:.0f} s")
        if given.start_file:
            began = time.perf_counter()
            with started(command, {**environment, **NO_NETWORK}, work):
                print(f"started again, without a network: {time.perf_counter() - began:.1f} s")


if __name__ == "__main__":
    main()
