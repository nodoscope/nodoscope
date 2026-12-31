"""On which computer something ran. Without anything that says whose computer it is."""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from functools import cache
from pathlib import Path

import psutil

from nodoscope import __version__
from nodoscope.contracts import SystemRecord


def describe(gpu: str | None = None) -> SystemRecord:
    return SystemRecord(
        app=__version__,
        python=platform.python_version(),
        system=f"{system()}, {platform.machine()}",
        processor=processor(),
        memory_gb=round(psutil.virtual_memory().total / 2**30, 1),
        gpu=gpu,
    )


def system() -> str:
    if sys.platform == "darwin":
        return f"macOS {platform.mac_ver()[0]}"
    try:
        return platform.freedesktop_os_release()["PRETTY_NAME"]
    except (OSError, KeyError):
        return f"{platform.system()} {platform.release()}"


@cache
def processor() -> str:
    """The name that people know, for example "AMD Ryzen 7 5800H"."""
    name = ""
    if os.name == "nt":
        import winreg

        place = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, place) as key:
                name = winreg.QueryValueEx(key, "ProcessorNameString")[0]
        except OSError:
            pass
    elif sys.platform == "darwin":
        command = ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]
        name = subprocess.run(command, capture_output=True, text=True).stdout
    elif Path("/proc/cpuinfo").is_file():
        lines = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines()
        name = next((line.partition(":")[2] for line in lines if line.startswith("model name")), "")
    return " ".join(name.split()) or platform.processor() or platform.machine()
