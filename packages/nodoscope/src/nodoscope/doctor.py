"""`nodoscope doctor`: check this computer and say what to do about each problem."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

import psutil

from nodoscope import docker, programs
from nodoscope.errors import Trouble

GIB = 1024**3
MIN_PYTHON = (3, 12)
MAX_PYTHON = (3, 14)


class Status(StrEnum):
    OK = "ok"
    NOTE = "note"  # optional feature is missing
    WARN = "warn"  # works, but may be slow or fail on large images
    FAIL = "fail"  # Nodoscope can't work


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    found: str
    advice: str = ""

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def _run(command: list[str], timeout_s: float = 8) -> str | None:
    """Output of a command, or None when it is missing, fails or takes too long."""
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _program(name: str) -> str | None:
    """Where it is. Windows would look in the current folder first, where the files of a stranger may lie."""
    name += ".exe" if os.name == "nt" else ""
    places = (Path(folder, name) for folder in os.get_exec_path() if os.path.isabs(folder))
    return next((str(place) for place in places if place.is_file()), None)


def check_python(version: tuple[int, int] | None = None) -> Check:
    major_minor = version or (sys.version_info.major, sys.version_info.minor)
    found = f"{platform.python_version() if version is None else '.'.join(map(str, version))} on {platform.system()}"
    if MIN_PYTHON <= major_minor <= MAX_PYTHON:
        return Check("Python", Status.OK, found)
    return Check(
        "Python", Status.FAIL, found, "Use Python 3.12, 3.13 or 3.14, for example: uvx --python 3.12 nodoscope"
    )


def check_memory(available: int | None = None, total: int | None = None) -> Check:
    memory = psutil.virtual_memory()
    available = memory.available if available is None else available
    total = memory.total if total is None else total
    found = f"{available / GIB:.1f} GB free of {total / GIB:.1f} GB"
    if available >= 2 * GIB:
        return Check("Memory", Status.OK, found)
    return Check("Memory", Status.WARN, found, "Close other programs before you process large images.")


def check_disk(folder: Path, free: int | None = None) -> Check:
    free = shutil.disk_usage(folder).free if free is None else free
    found = f"{free / GIB:.0f} GB free"
    if free >= 20 * GIB:
        return Check("Disk", Status.OK, found)
    return Check("Disk", Status.WARN, found, "The cache can grow to 20 GB. Free some space or lower the cache limit.")


def check_uv() -> Check:
    try:
        from uv import find_uv_bin

        version = _run([find_uv_bin(), "--version"])
    except (ImportError, FileNotFoundError):
        version = None
    if version:
        return Check("uv", Status.OK, version.split(" (")[0])
    return Check(
        "uv", Status.FAIL, "not found", "Reinstall Nodoscope. It uses uv to give each node pack its own packages."
    )


def check_gpu() -> Check:
    program = _program("nvidia-smi")
    output = program and _run([program, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    if not output:
        return Check("GPU", Status.NOTE, "no NVIDIA GPU found", "Not needed. Detection runs on the processor.")
    name, _, megabytes = output.splitlines()[0].rpartition(",")
    return Check("GPU", Status.OK, f"{name.strip()}, {int(megabytes) / 1024:.0f} GB")


def check_docker() -> Check:
    if not docker.is_installed():
        return Check("Docker", Status.NOTE, "not installed", f"Needed only to stitch drone photos: {docker.GET}")
    try:
        engine = docker.find()
        version = engine and engine.ask("GET", "/version")["Version"]
    except (Trouble, OSError, LookupError) as problem:
        return Check("Docker", Status.NOTE, "doesn't answer", str(problem))
    if not version:
        return Check("Docker", Status.NOTE, "installed, not running", "It starts when you need it.")
    return Check("Docker", Status.OK, f"{version}, running")


def check_opendronemap() -> Check:
    found = programs.look()
    if found.state == "here":
        return Check("OpenDroneMap", Status.OK, "ready")
    state, does = ("not installed", "installs") if found.installs else ("not running", "starts")
    advice = f"Needed only to stitch drone photos. The editor {does} it when a workflow needs it."
    return Check("OpenDroneMap", Status.NOTE, state, found.message or advice)


def run_checks(folder: Path) -> list[Check]:
    checks: list[Callable[[], Check]] = [
        check_python,
        check_memory,
        lambda: check_disk(folder),
        check_uv,
        check_gpu,
        *([] if programs.installs() else [check_docker]),
        check_opendronemap,
    ]
    return [check() for check in checks]
