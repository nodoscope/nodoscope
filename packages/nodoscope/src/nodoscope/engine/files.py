"""From what the user typed or chose to a list of files, each with a name for its item."""

from __future__ import annotations

import glob
import os
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from nodoscope.engine.samples import PREFIX as SAMPLE
from nodoscope.engine.samples import folder_of
from nodoscope.errors import Trouble

if TYPE_CHECKING:
    from nodoscope.engine.computers import Computers

#: Files that are read together with another one: the names in a shapefile, or the place of a map. They have the same
#: name with another ending, or with one more.
WITH_A_MAP = (".tfw", ".tifw", ".wld"), (".aux.xml", ".msk")
BESIDE = {
    ".shp": ((".shx", ".dbf", ".prj", ".cpg"), ()),
    **dict.fromkeys((".tif", ".tiff", ".btf", ".tf8"), WITH_A_MAP),
}


class BadChoice(Trouble):
    code = "files"  # of the problem


class NoSample(BadChoice):
    code = "missing_sample"


def natural(name: str) -> list[tuple[int, int, str]]:
    """photo_2 comes before photo_10."""
    return [
        (0, int(part), "") if part.isdigit() else (1, 0, part.casefold()) for part in re.split(r"(\d+)", name) if part
    ]


def find_files(
    value: object, *, folder: Path, samples: Path, endings: Sequence[str], many: bool, computers: Computers
) -> list[tuple[str, Path]]:
    """`value` is a file, a folder, a pattern such as flight/*.tif, sample:<name>/..., or a list of them.

    `computers`: those that may be asked. Raises `FarAway` for another one, before anything has looked there."""
    texts = value if isinstance(value, list) else [value]
    texts = [text.strip() for text in texts if isinstance(text, str) and text.strip()]
    if not texts:
        raise BadChoice("No files are chosen.", "Choose files on the node.")
    found: dict[Path, None] = {}
    for text in texts:
        found |= dict.fromkeys(_one(text, folder, samples, tuple(endings), computers))
    paths = list(found)
    if len(paths) > 1 and not many:
        raise BadChoice(f"Only one file is possible here, but {len(paths)} are chosen.")
    return list(zip(name_items(paths), paths, strict=True))


def _one(text: str, folder: Path, samples: Path, endings: tuple[str, ...], computers: Computers) -> list[Path]:
    kinds = ", ".join(endings)
    if text.startswith(SAMPLE):
        path = _sample(text.removeprefix(SAMPLE), samples)
    else:
        path = folder / Path(text).expanduser()
        computers.check(path, folder)
    if path.is_file():
        if endings and not path.name.lower().endswith(endings):
            raise BadChoice(f"{path.name} can't be used here.", f"Possible are {kinds}.")
        return [path]
    if path.is_dir():
        candidates = [entry for entry in path.iterdir() if entry.is_file()]
    elif glob.has_magic(text):
        candidates = _matching(path)
    else:
        raise BadChoice(f'"{text}" doesn\'t exist.', "It may have been moved or renamed. Choose it again.")
    chosen = [
        entry
        for entry in candidates
        if not entry.name.startswith(".") and entry.name.lower().endswith(endings or ("",))
    ]
    if not chosen:
        raise BadChoice(f'"{text}" has no files that can be used here.', f"Possible are {kinds}." if endings else "")
    return sorted(chosen, key=lambda entry: (natural(entry.parent.as_posix()), natural(entry.name)))


def _matching(path: Path) -> list[Path]:
    """The files that a pattern means. "flight [2]" is a part of a pattern only where no folder has this name."""
    place: Path | None = Path(path.anchor)
    parts = [glob.escape(path.anchor)] if path.anchor else []
    for part in path.parts[len(parts) :]:
        named = not glob.has_magic(part) or (place is not None and os.path.lexists(place / part))
        parts.append(glob.escape(part) if named else _any_case(part))
        place = place / part if place and named else None
    return [Path(entry) for entry in glob.iglob(os.path.join(*parts), recursive=True) if os.path.isfile(entry)]


def _any_case(part: str) -> str:
    """*.jpg as *.[jJ][pP][gG]. Drones write DJI_0001.JPG, and only Windows takes the two for the same."""

    def both(text: str) -> str:
        other = text.swapcase()
        return text + other if other != text and len(other) == len(text) else text  # "ß" has no single capital letter

    def widen(found: re.Match[str]) -> str:
        if found[1] is None:
            return f"[{letters}]" if (letters := both(found[0])) != found[0] else found[0]
        return "[" + re.sub(r"\w-\w|\w", lambda each: both(each[0]), found[1]) + "]"

    return re.sub(r"\[(!?\]?[^\]]*)\]|\w", widen, part)


def files_beside(paths: Iterable[Path]) -> dict[Path, list[Path]]:
    """What is read together with each of these files, if there is something. A change there is a change of the file."""
    folders: dict[Path, dict[str, str]] = {}
    found = {}
    for path in paths:
        other, more = BESIDE.get(path.suffix.lower(), ((), ()))
        if not other:
            continue
        if path.parent not in folders:  # thousands of files are found with one question
            try:
                folders[path.parent] = {name.casefold(): name for name in os.listdir(path.parent)}
            except OSError:
                folders[path.parent] = {}
        names = [path.stem + ending for ending in other] + [path.name + ending for ending in more]
        here = [folders[path.parent][name.casefold()] for name in names if name.casefold() in folders[path.parent]]
        if here:
            found[path] = [path.with_name(name) for name in here]
    return found


def _sample(text: str, samples: Path) -> Path:
    name = text.partition("/")[0]
    if not re.fullmatch(r"[a-z0-9_-]+", name) or ".." in Path(text).parts:
        raise BadChoice(f'"{SAMPLE}{text}" isn\'t the name of sample data.')
    folder = folder_of(name, samples)
    if folder is None:
        raise NoSample(
            f'The sample data "{name}" isn\'t on this computer yet.', f"Get it with: nodoscope sample {name}"
        )
    return folder.parent / text


def name_items(paths: Sequence[Path]) -> list[str]:
    """The file name without its ending. With the ending or with folders where that isn't unique."""
    stems = Counter((path.parent, path.stem) for path in paths)
    parts = [[*path.parent.parts, path.stem if stems[path.parent, path.stem] == 1 else path.name] for path in paths]
    names, depth = [part[-1] for part in parts], 1
    while len(count := Counter(names)) < len(names):
        depth += 1
        names = ["/".join(part[-depth:]) if count[name] > 1 else name for name, part in zip(names, parts, strict=True)]
    return names
