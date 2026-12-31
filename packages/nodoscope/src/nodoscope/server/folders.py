"""Folders and files on this computer, for the dialogs of the editor. A browser doesn't tell a page where a file is."""

from __future__ import annotations

import os
import re
import secrets
import stat
import subprocess
import sys
from asyncio import to_thread
from collections import Counter
from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import datetime
from pathlib import Path

from nodoscope.contracts.api import FileEntry, FolderView, Place, Upload
from nodoscope.engine.computers import Computers
from nodoscope.engine.files import BadChoice, find_files, natural
from nodoscope.engine.results import plain_name
from nodoscope.engine.samples import BUNDLED, PREFIX, folder_of, on_this_computer
from nodoscope.errors import Trouble
from nodoscope.server.errors import Gone

MOST = 5000  # files that are listed
SIDEWAYS = ("Desktop", "Documents", "Downloads", "Pictures")


# --- places ---


def places(started: Path, samples: Path) -> list[Place]:
    """Where a dialog begins: the folder of the command, the usual folders, samples and drives."""
    found = [(started, started.name or str(started), "folder")] if started != Path.home() else []
    found += [(Path.home(), "Home", "home")]
    found += [(path, name, "folder") for name, path in _usual()]
    found += [(folder_of(name, samples), title, "sample") for name, title in on_this_computer(samples).items()]
    found += [(path, _drive_name(path), "drive") for path in drives()]
    kept: dict[Path, Place] = {}
    for path, name, kind in found:
        if path not in kept and path.is_dir():
            kept[path] = Place(name=name, path=str(path), kind=kind)
    return list(kept.values())


def _usual() -> Iterator[tuple[str, Path]]:
    """On Windows, OneDrive may have moved them, so their address is in the registry."""
    if os.name != "nt":
        yield from ((name, Path.home() / name) for name in SIDEWAYS)
        return
    import winreg

    keys = ("Desktop", "Personal", "{374DE290-123F-4565-9164-39C4925E467B}", "My Pictures")
    place = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, place) as folder:
        for name, key in zip(SIDEWAYS, keys, strict=True):
            try:
                yield name, Path(os.path.expandvars(winreg.QueryValueEx(folder, key)[0]))
            except OSError:
                yield name, Path.home() / name


def drives() -> list[Path]:
    if os.name == "nt":
        return [Path(drive) for drive in os.listdrives()]
    parents = [Path("/Volumes")] if sys.platform == "darwin" else [Path("/media") / Path.home().name, Path("/mnt")]
    mounted = [entry for parent in parents if parent.is_dir() for entry in sorted(parent.iterdir()) if entry.is_dir()]
    return [Path("/"), *mounted]


def _drive_name(path: Path) -> str:
    return f"Drive {path.drive}" if path.drive else path.name or "This computer"


# --- what is in a folder ---


def whole_path(path: str) -> Path:
    """Without `..`, so that it says where the file really is."""
    file = Path(path).expanduser()
    if not file.is_absolute():
        raise Trouble(f'"{path}" isn\'t a complete path.', "It should start with a drive or with a slash.")
    return Path(os.path.abspath(file))


def look_into(folder: str, endings: Sequence[str], samples: Path, computers: Computers, named: bool) -> FolderView:
    """`named`: the user has typed this path, and so has named the computer that it is on."""
    path = whole_path(folder)
    if not named:
        computers.check(path)
    folders, files, others = [], [], Counter[str]()
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                if _is_hidden(entry):
                    continue
                if entry.is_dir():
                    folders.append(Place(name=entry.name, path=entry.path, kind="folder"))
                elif endings and not entry.name.lower().endswith(tuple(endings)):
                    others[Path(entry.name).suffix.lower()] += 1
                elif about := _about(entry):
                    files.append(about)
    except OSError as problem:
        raise Trouble(f"{path} can't be opened: {problem.strerror or problem}.", "Choose another folder.") from None
    computers.name(path)
    files.sort(key=lambda file: natural(file.name))
    return FolderView(
        path=str(path),
        name=path.name or _drive_name(path),
        parents=[
            Place(name=parent.name or _drive_name(parent), path=str(parent), kind="folder" if parent.name else "drive")
            for parent in reversed(path.parents)
        ],
        folders=sorted(folders, key=lambda folder: natural(folder.name)),
        files=files[:MOST],
        more=max(0, len(files) - MOST),
        others=dict(others.most_common()),
        sample=_as_sample(path, samples),
    )


def first_of(
    choice: str, folder: Path, endings: Sequence[str], samples: Path, computers: Computers
) -> FileEntry | None:
    """The first file that a setting of a node means."""
    try:
        found = find_files(choice, folder=folder, samples=samples, endings=endings, many=True, computers=computers)
        path = Path(os.path.abspath(found[0][1]))
        about = path.stat()
    except (BadChoice, OSError):
        return None
    return FileEntry(name=path.name, path=str(path), bytes=about.st_size, changed=about.st_mtime)


def _as_sample(path: Path, samples: Path) -> str | None:
    """Written like this in a workflow, the files are found on every computer."""
    place = next((place for place in (BUNDLED, samples) if path != place and path.is_relative_to(place)), None)
    return PREFIX + path.relative_to(place).as_posix() if place else None


def _is_hidden(entry: os.DirEntry[str]) -> bool:
    if entry.name.startswith((".", "$")):
        return True
    try:
        attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def _about(entry: os.DirEntry[str]) -> FileEntry | None:
    try:
        about = entry.stat()
    except OSError:  # a link to nowhere
        return None
    return FileEntry(name=entry.name, path=entry.path, bytes=about.st_size, changed=about.st_mtime)


def show(folder: str, computers: Computers) -> None:
    """In the file manager. Only folders, because opening a file could start a program."""
    path = Path(folder)
    computers.check(path)
    if not path.is_absolute() or not path.is_dir():
        raise Gone(f"The folder {folder} doesn't exist.")
    if os.name == "nt":
        os.startfile(path)  # noqa: S606
    else:
        # On a Mac, a program is a folder. With -R, it is only shown, and never started.
        command = ["open", "-R"] if sys.platform == "darwin" else ["xdg-open"]
        subprocess.Popen([*command, str(path)], stderr=subprocess.DEVNULL)


# --- files that were dropped on the page ---


def new_upload(uploads: Path) -> Upload:
    name = f"{datetime.now():%Y-%m-%d %H.%M.%S} {secrets.token_hex(2)}"
    (uploads / name).mkdir(parents=True)
    return Upload(id=name, folder=str(uploads / name))


async def receive(places: Sequence[Path], upload: str, name: str, content: AsyncIterator[bytes]) -> Path:
    known = re.fullmatch(r"[0-9 .-]{19} [0-9a-f]{4}", upload)
    folder = next((place / upload for place in places if known and (place / upload).is_dir()), None)
    if folder is None:
        raise Gone("This upload is unknown.")
    path = first = folder / plain_name(name)
    number, complete = 1, False
    while path.exists():  # two files with the same name from different folders
        number += 1
        path = first.with_stem(f"{first.stem} {number}")
    try:
        with path.open("xb") as file:
            async for chunk in content:
                await to_thread(file.write, chunk)
        complete = True
    except OSError as problem:
        raise Trouble(f"{name} couldn't be copied: {problem.strerror or problem}.", "Is the disk full?") from None
    finally:
        if not complete:
            path.unlink(missing_ok=True)
    return path
