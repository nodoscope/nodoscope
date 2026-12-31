"""Run OpenDroneMap as a program of this computer: the version for Windows, which its makers offer as an installer.

It answers the same questions as the service in _nodeodm.py. But nobody listens at an address: the program is started
once for each map, and it ends with this process at the latest. What it has finished stays in its folder. So if the
computer is switched off in the middle, the next run goes on there.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any, BinaryIO

import psutil

from nodoscope.core_nodes._nodeodm import DONE, FAILED, PIECE, RUNNING, Refused, State

PYTHON = "venv/Scripts/python.exe"
PHOTOS, SETTINGS, LOG = "images", "nodoscope.json", "nodoscope.log"
#: Python keeps there what it has compiled, so that it starts more quickly. OpenDroneMap has a folder for this in which
#: all users of the computer can write, and Python runs what it finds
COMPILED = "compiled"
OLD = 2 * 24 * 3600  # seconds. What nobody wants any more is deleted then, as the service does it
#: These name files, or say which part of the work is done again. The service doesn't offer them either
OURS = {"help", "version", "project-path", "rerun", "rerun-all"}
OURS |= {"gcp", "geo", "align", "copy-to", "split-image-groups"}
#: What Nodoscope sets for its own processes. OpenDroneMap should use all processors, and its own Python
NOT_FOR_IT = ("PYTHON", "VIRTUAL_ENV", "CONDA", "NODOSCOPE", "GDAL", "PROJ")
#: A rule for Windows that some organisations set. With it, the batch files of OpenDroneMap don't find each other
RULE = "NODEFAULTCURRENTDIRECTORYINEXEPATH"
#: For each group of photos, version 3.6.2 starts itself with a command that Windows doesn't know: python3 "…\\run"
AGAIN = {
    "python3.bat": '@"%VIRTUAL_ENV%\\Scripts\\python.exe" -X utf8 "%~dp0again.py" %*\n',
    "again.py": "import subprocess, sys\n"
    'command = [sys.executable, "-X", "utf8", f"{sys.argv[1]}.py", *sys.argv[2:]]\n'
    "sys.exit(subprocess.call(command))\n",
}


class Installed:
    #: Bytes that it wants for each pixel of a map. Windows counts more than Docker does, but a part may lie on the disk
    for_map = 60
    more_memory = "Close other programs"

    def __init__(self, program: Path, work: Path) -> None:
        self._program, self._work = program, work
        self._options: dict[str, Any] = {}
        self._process: subprocess.Popen[bytes] | None = None
        self._read = 0  # bytes of what it has printed
        self._again = False  # it went on with what an earlier run had left

    # --- what it can do ---

    def about(self) -> dict[str, Any]:
        memory = psutil.virtual_memory()
        return {
            "engineVersion": (self._program / "VERSION").read_text(encoding="utf-8").strip(),
            "cpuCores": os.cpu_count(),
            "totalMemory": memory.total,
            "availableMemory": memory.available,
        }

    def options(self) -> dict[str, dict[str, Any]]:
        """The settings that this version has, by their names. They come from its source, which isn't run for this."""
        found = {}
        for call in ast.walk(ast.parse((self._program / "opendm" / "config.py").read_text(encoding="utf-8"))):
            if not isinstance(call, ast.Call) or getattr(call.func, "attr", "") != "add_argument":
                continue
            names = [str(word.value).lstrip("-") for word in call.args if isinstance(word, ast.Constant)]
            about = {word.arg: getattr(word.value, "id", "") for word in call.keywords}
            kind = {"int": "int", "float": "float"}.get(about.get("type", ""), "string")
            kind = "bool" if about.get("action") == "StoreTrue" else "enum" if "choices" in about else kind
            if names and names[0] not in OURS and str(call.args[0].value).startswith("--"):  # type: ignore[attr-defined]
                found[names[0]] = {"name": names[0], "type": kind}
        return found

    # --- a map ---

    def goes_on(self, task: str) -> bool:
        """An earlier run had all photos there, and was interrupted. What was finished isn't done again."""
        folder = self._work / task
        try:
            options = json.loads((folder / SETTINGS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        aside = folder.with_name(f"{task}.aside")
        try:  # Windows doesn't rename a folder in which a program has a file open
            folder.replace(aside).replace(folder)
        except PermissionError:
            raise Refused("another window of Nodoscope makes this map just now.") from None
        self._options, self._again = options, True
        self._launch(folder)
        return True

    def begin(self, task: str, options: Mapping[str, Any], wanted: Sequence[str]) -> None:
        self._options, self._again = dict(options), False
        for folder in self._work.iterdir():
            with suppress(OSError):
                if (
                    folder.name != COMPILED
                    and time.time() - max(each.stat().st_mtime for each in [folder, *folder.iterdir()]) > OLD
                ):
                    shutil.rmtree(folder)
        (self._work / task / PHOTOS).mkdir(parents=True)

    def add(self, task: str, name: str, file: BinaryIO, size: int) -> None:
        folder = self._work / task
        with (folder / name if name.endswith(".txt") else folder / PHOTOS / name).open("wb") as copy:
            shutil.copyfileobj(file, copy, PIECE)

    def start(self, task: str) -> None:
        folder = self._work / task
        (folder / SETTINGS).write_text(json.dumps(self._options), encoding="utf-8")
        self._launch(folder)

    def _launch(self, folder: Path, *words: str) -> None:
        words += tuple(f"--{name}={value}" for name, value in self._options.items() if not isinstance(value, bool))
        words += tuple(f"--{name}" for name, value in self._options.items() if value is True)
        command = [*self._python(), str(self._program / "run.py"), "--project-path", str(folder.parent), *words]
        quiet = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0
        with (folder / LOG).open("ab") as log:
            self._read = log.tell()
            self._process = subprocess.Popen(
                [*command, folder.name],
                cwd=self._program,
                env=self._environment(folder),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=quiet,  # people go on working meanwhile
            )

    def _python(self) -> list[str]:
        return [str(self._program / PYTHON), "-X", "utf8"]

    def _environment(self, folder: Path) -> dict[str, str]:
        """Mostly as win32env.bat of OpenDroneMap sets it. A batch file could take parts of a setting for a command."""
        programs = self._program / "SuperBuild" / "install" / "bin"
        kept = {
            name: value
            for name, value in os.environ.items()
            if not name.upper().startswith((*NOT_FOR_IT, RULE)) and not name.upper().endswith("_NUM_THREADS")
        }
        temporary = folder / "tmp"  # the usual one is in the user's folder, whose name may have letters like é
        temporary.mkdir(exist_ok=True)
        for name, text in AGAIN.items():
            (temporary / name).write_text(text, encoding="utf-8")
        places = {
            "ODMBASE": f"{self._program}{os.sep}",
            "GDALBASE": programs,
            "GDAL_DATA": programs / "data" / "gdal",
            "GDAL_DRIVER_PATH": programs / "gdalplugins",
            "PROJ_LIB": programs / "data" / "proj",
            "PDAL_DRIVER_PATH": programs,
            "SBBIN": programs,
            "OSFMBASE": programs / "opensfm" / "bin",
            "VIRTUAL_ENV": self._program / "venv",
            "PYTHONPATH": self._program / "venv",
            "PYENVCFG": self._program / "venv" / "pyvenv.cfg",
            "PYTHONPYCACHEPREFIX": self._work / COMPILED,
            "TEMP": temporary,
            "TMP": temporary,
        }
        path = [self._program / "venv" / "Scripts", programs, programs / "opensfm" / "bin", temporary]
        return kept | {name: str(place) for name, place in places.items()} | {"PATH": os.pathsep.join(map(str, path))}

    def state(self, task: str, line: int = 0) -> State | None:
        if self._process is None:
            return None
        code = self._process.poll()  # first, so that its last words are there
        with (self._work / task / LOG).open("rb") as log:
            log.seek(self._read)
            new = log.read()
        if code is None:
            new = new[: new.rfind(b"\n") + 1]  # it hasn't finished this line yet
        self._read += len(new)
        lines = new.decode("utf-8", "replace").splitlines()
        if code and self._again:  # maybe the computer went off in the middle of a file, so all of it is made anew
            self._again = False
            self._launch(self._work / task, "--rerun-all")
            code = None
        if code is None:
            return State(RUNNING, "", lines)
        return State(FAILED, f"It ended with the code {code}.", lines) if code else State(DONE, "", lines)

    def fetch(self, task: str, wanted: Mapping[str, Path]) -> Iterator[tuple[int, int]]:
        for number, (name, path) in enumerate(wanted.items(), 1):
            if (file := self._work / task / name).is_file():
                shutil.move(file, path)
            yield number, len(wanted)

    def forget(self, task: str) -> None:
        if self._process:
            _end(self._process)
            self._process = None
        shutil.rmtree(self._work / task, ignore_errors=True)


def _end(process: subprocess.Popen[bytes]) -> None:
    """With everything that it has started. First, all of them have to stand still, so that none starts another one."""
    family: list[psutil.Process] = []
    with suppress(psutil.NoSuchProcess):
        first = psutil.Process(process.pid)
        new = [first]
        while new:
            for each in new:
                with suppress(psutil.Error):
                    each.suspend()
            family += new
            new = [each for each in first.children(recursive=True) if each not in family]
    for each in family:
        with suppress(psutil.Error):
            each.kill()
    process.wait()
    psutil.wait_procs(family[1:], 5)
