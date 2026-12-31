"""OpenDroneMap for Windows, which needs no Docker. Its makers offer an installer, and sign it.

It comes in exactly this version, and only after a click. Windows lists it among the installed programs, where the user
can remove it. If the user has installed it before, that one is used, and nothing is changed.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
import tempfile
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from nodoscope.engine.download import fetch
from nodoscope.engine.home import home
from nodoscope.errors import Trouble

VERSION = "3.6.2"
SETUP = f"https://github.com/OpenDroneMap/ODM/releases/download/v{VERSION}/ODM_Setup_{VERSION}.exe"
CONTENT = "c9dbfabf0d066529a7b6c753fd45bf3366a0314266160cd677373bab4caff294"
LARGE = 244_864_104  # bytes
NEEDED = ("VERSION", "run.py", "opendm/config.py", "venv/Scripts/python.exe")
USER, ALL = "HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"
#: Where its installer writes that it is there
ENTRY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{443998BA-9F8F-4A69-9A96-0D8FBC8C6393}_is1"
#: A part of Windows that it needs, by Microsoft. If it isn't there, the installer brings it, and Windows asks the user
RUNTIME = r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"
GET_RUNTIME = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
QUIET = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CURRENTUSER", "/NOICONS")
PATIENCE = 1800  # seconds. An antivirus program may look at all of its 12,000 files


def fits() -> bool:
    """Can it run here? Its makers build it only for these processors."""
    return os.name == "nt" and platform.machine().upper() == "AMD64"


def find() -> Path | None:
    """The folder of OpenDroneMap, if it is installed and complete."""
    for whose in (USER, ALL):
        folder = Path(_read(whose, ENTRY, "InstallLocation"))
        if folder.is_absolute() and all((folder / name).is_file() for name in NEEDED):
            return folder
    return None


def lacks() -> str:
    """What this computer needs as well, but doesn't have. Usually, the installer or another program has brought it."""
    if _read(ALL, RUNTIME, "Version"):
        return ""
    return (
        "It needs a part of Windows that isn't here: Microsoft Visual C++ Redistributable. "
        f"An administrator can install it from {GET_RUNTIME}"
    )


def _read(whose: str, entry: str, name: str) -> str:
    """From the registry of Windows. Empty if it isn't there."""
    import winreg

    try:
        with winreg.OpenKey(getattr(winreg, whose), entry) as key:
            return str(winreg.QueryValueEx(key, name)[0])
    except OSError:
        return ""


def install(say: Callable[..., object]) -> None:
    """Blocks until it is there. `say` hears each step, and how many bytes are there during the download."""
    say(step="download", done=0)
    setup = home() / "programs" / SETUP.rpartition("/")[2]
    fetch(SETUP, setup, CONTENT, LARGE, lambda done: say(done=done))
    say(step="install")
    folder = _place()
    code = _run(setup, folder)
    if not find():
        with suppress(OSError):  # it stays if there is something in it
            folder.rmdir()
        raise Trouble(
            f"OpenDroneMap couldn't be installed. Its installer ended with the code {code}.",
            f"Try again. Or install it yourself: {SETUP}",
        )
    setup.unlink(missing_ok=True)


def _place() -> Path:
    """Where nobody else at this computer can change it, unlike in C:\\ODM, which its installer would take. It can't lie
    in a folder with letters like é in its path, as in the names of many users."""
    folder = Path(os.environ.get("LOCALAPPDATA", ""), "Programs", "OpenDroneMap")
    try:
        if folder.is_absolute() and str(folder).isascii():
            folder.mkdir(parents=True, exist_ok=True)
            if not any(folder.iterdir()):
                return folder
        return private("OpenDroneMap-")
    except OSError as problem:  # this user may not write there
        raise Trouble("There is no place to install OpenDroneMap.", f"Install it yourself: {SETUP}") from problem


def private(name: str) -> Path:
    """A folder with plain letters in its path, which only this user can open. It is always a new one, because everybody
    can make folders beside it. One that is there already may belong to somebody else, who could change it later."""
    if os.name == "nt" and sys.version_info < (3, 12, 4):  # CVE-2024-4030: before, everybody could open it
        raise Trouble("Your Python is too old for this.", "Install Python 3.12.4 or a newer one.")
    return Path(tempfile.mkdtemp(prefix=name, dir=os.environ.get("PROGRAMDATA", r"C:\ProgramData")))


def _run(setup: Path, folder: Path) -> int:
    command = [str(setup), *QUIET, f"/DIR={folder}"]
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, timeout=PATIENCE, check=False).returncode
    except subprocess.TimeoutExpired:
        raise Trouble("The installer of OpenDroneMap doesn't come to an end.", "Start the computer anew.") from None
    except OSError as problem:  # for example a rule of whoever manages this computer
        raise Trouble(
            f"Windows doesn't start the installer of OpenDroneMap: {problem.strerror}",
            f"Maybe your organisation has to allow it: {SETUP}",
        ) from problem
