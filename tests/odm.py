"""A stand-in for OpenDroneMap for Windows, for tests without it. It prints what version 3.6.2 prints, but its map is
always the same. It runs on every system.

program = install(tmp_path / "ODM", monkeypatch)
program.plan(wrong="...")  # what it does next time

`program.calls` holds the words and the surroundings with which it was started. `Windows` stands for the installer, and
for the places where Windows says what is installed.
"""

from __future__ import annotations

import inspect
import json
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from nodoscope import installer, programs
from nodoscope.core_nodes import _opendronemap

from . import nodeodm

KINDS = {"bool": "action=StoreTrue, nargs=0", "enum": "choices=['ultra', 'high'], action=StoreValue"}
KINDS |= {"int": "action=StoreValue, type=int", "float": "action=StoreValue, type=float", "string": "default=''"}
#: Some that the service doesn't offer
MORE = "parser.add_argument('name', action=StoreValue)\nparser.add_argument('--project-path', action=StoreValue)\n"
MORE += "parser.add_argument('--gcp', metavar='<path string>', action=StoreValue)\n"

RUN = """
import itertools, json, os, shutil, subprocess, sys, time
from pathlib import Path

PRINTED

program = Path(__file__).parent
plan = json.loads((program / "plan.json").read_text(encoding="utf-8"))
words = sys.argv[1:]
project = Path(words[words.index("--project-path") + 1], words[-1])
photos = sorted(file.name for file in (project / "images").iterdir())
files = sorted(file.relative_to(project).as_posix() for file in project.rglob("*") if file.is_file())
call = {"words": words, "folder": str(project), "at": os.getcwd(), "environment": dict(os.environ), "files": files}
with (program / "calls.txt").open("a", encoding="utf-8") as calls:
    calls.write(json.dumps(call) + "\\n")

def say(line):
    print(line, flush=True)
    time.sleep(plan["pause"])

lines = printed(photos)
for line in lines[:12]:
    say(line)
if plan["holds"]:
    helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (program / "processes.txt").write_text(f"{os.getpid()} {helper.pid}", encoding="utf-8")
    time.sleep(60)
if plan["wrong"] or (plan["damaged"] and "--rerun-all" not in words):
    say(plan["wrong"] or "zipfile.BadZipFile: File is not a zip file")
    sys.exit(plan["code"])
for line in lines[12:]:
    say(line)
for name in ("odm_orthophoto", "odm_report"):
    (project / name).mkdir(exist_ok=True)
if plan["maps"]:
    shutil.copy(program / "map.tif", project / "odm_orthophoto" / "odm_orthophoto.tif")
shots = {"features": [{"properties": {"filename": photo}} for photo in photos[plan["left_out"]:]]}
(project / "odm_report" / "shots.geojson").write_text(json.dumps(shots), encoding="utf-8")
""".replace("PRINTED", inspect.getsource(nodeodm.printed))


class Program:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def plan(self, **changes: Any) -> None:
        usual = {"pause": 0, "holds": False, "wrong": "", "code": 1, "damaged": False, "maps": True, "left_out": 0}
        (self.folder / "plan.json").write_text(json.dumps(usual | changes), encoding="utf-8")

    @property
    def calls(self) -> list[dict[str, Any]]:
        """The last one is the latest. `files` are those that it found there."""
        lines = (self.folder / "calls.txt").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    @property
    def processes(self) -> list[int]:
        """Of a program that holds: its own number, and that of another one that it has started."""
        file = self.folder / "processes.txt"
        return [int(word) for word in file.read_text(encoding="utf-8").split()] if file.exists() else []


def install(folder: Path, monkeypatch: pytest.MonkeyPatch, placed: bool = True) -> Program:
    """It runs with the Python of the tests."""
    for name in ("opendm", "venv/Scripts"):
        (folder / name).mkdir(parents=True)
    options = "".join(f"parser.add_argument('--{name}', {KINDS[kind]})\n" for name, kind in nodeodm.OPTIONS.items())
    (folder / "opendm" / "config.py").write_text(MORE + options, encoding="utf-8")
    (folder / "venv" / "Scripts" / "python.exe").touch()
    (folder / "VERSION").write_text("3.6.2\n", encoding="utf-8")
    (folder / "run.py").write_text(RUN, encoding="utf-8")
    (folder / "map.tif").write_bytes(nodeodm.a_map(placed))
    monkeypatch.setattr(_opendronemap.Installed, "_python", lambda _: [sys.executable, "-X", "utf8"])
    program = Program(folder)
    program.plan()
    return program


class Windows:
    """OpenDroneMap isn't there yet, and Docker plays no role."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder, self._monkeypatch = folder, monkeypatch
        self.runtime = "v14.44.35211.00"  # of Visual C++. Empty if it isn't there
        self.code = 0  # with which the installer ends
        self.gate = threading.Event()  # the download stops in the middle until this is set
        self.gate.set()
        self.did: list[str] = []
        for name in ("DOCKER_HOST", programs.PLACE):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(programs, "USUAL", "http://127.0.0.1:9")  # nobody listens there
        monkeypatch.setattr(installer, "fits", lambda: True)
        monkeypatch.setattr(installer, "fetch", self._fetch)
        monkeypatch.setattr(installer, "_read", self._read)
        monkeypatch.setattr(installer, "_run", self._run)
        monkeypatch.setattr(installer, "_place", lambda: folder)

    def install(self) -> Program:
        return install(self.folder, self._monkeypatch)

    def _read(self, whose: str, entry: str, name: str) -> str:
        if entry == installer.RUNTIME:
            return self.runtime
        return str(self.folder) if whose == installer.USER and self.folder.exists() else ""

    def _fetch(self, url: str, path: Path, sha256: str, size: int, progress: Callable[[int], None]) -> None:
        assert (url, sha256, size) == (installer.SETUP, installer.CONTENT, installer.LARGE)
        self.did.append("download")
        progress(100_000_000)
        assert self.gate.wait(20)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"setup")
        progress(size)

    def _run(self, setup: Path, folder: Path) -> int:
        assert setup.read_bytes() == b"setup" and folder == self.folder
        self.did.append("install")
        if self.code == 0:
            self.install()
        return self.code
