r"""Files on other computers.

On Windows, one look at a path such as \\server\photos is enough: this computer introduces the user to that server, with
a proof of the password that a stranger can attack. A workflow can come from a stranger, and name any computer. So
Nodoscope asks one for nothing before the user has named it. See documentation/spec/http.md.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
from pathlib import Path, PurePath, PureWindowsPath

from nodoscope.engine.files import BadChoice

HINT = (
    "Nodoscope contacts another computer only after you have named it, because a file from somebody else can name any. "
    "If you know this one, open the folder in the editor: type its path into the dialog for files."
)


class FarAway(BadChoice):
    code = "another_computer"

    def __init__(self, path: object, computer: str) -> None:
        super().__init__(f'"{path}" is on another computer, {computer}.', HINT)
        self.computer = computer


def computer_of(path: PurePath) -> str | None:
    """The other computer that would be asked for it. None: it is on this one, or on a drive that the user connected."""
    text = str(path)
    if not isinstance(path, PureWindowsPath):  # there, /net/server can bring the files of any computer
        found = re.search(r"(?:^|/\.\.)/+net/+([^/]+)", text)
        return found[1].casefold() if found else None
    if not re.match(r"[\\/]{2}|[\\/]\?\?[\\/]", text):
        return None
    parts = [part for part in re.split(r"[\\/]+", text) if part]
    if not parts or parts[0] not in ("?", ".", "??"):
        return parts[0].casefold() if parts else None
    first, name, *rest = [*parts, ""]  # \\?\C:\photos, \\?\UNC\server\photos, or the name of a device
    if re.fullmatch(r"[A-Za-z]:", name):
        return None
    if name.upper() == "UNC":
        return rest[0].casefold() if rest and rest[0] else None
    return f"{first}{name}".casefold()


class Computers:
    """Those that the user has named. They are remembered in Nodoscope's folder."""

    def __init__(self, home: Path) -> None:
        self._file, self._lock = home / "computers.json", threading.Lock()
        # Where the user's own folder, Nodoscope's folder and the folder of the command are.
        self._near = {computer_of(each) for each in (home, Path.home(), Path.cwd())}
        self._known: set[str] = set()

    def check(self, path: Path, *near: Path) -> None:
        """Before anything looks at a path that came from outside. `near`: folders that the user has opened.

        Raises `FarAway` if it is on a computer that the user hasn't named."""
        name = computer_of(path)
        if name is None or name in self._near or name in self._known or name in map(computer_of, near):
            return
        self._known |= set(self._read())  # another program may have added it
        if name not in self._known:
            raise FarAway(path, name)

    def name(self, path: Path) -> None:
        """The user has typed this path, or opened this folder."""
        if name := computer_of(path):
            self.add(name)

    def add(self, name: str) -> None:
        with self._lock:
            name, names = name.casefold(), self._read()
            self._known.add(name)
            if name in names:
                return
            self._file.parent.mkdir(parents=True, exist_ok=True)
            part = self._file.with_name(f"{self._file.name}.{secrets.token_hex(3)}.part")
            part.write_text(json.dumps([*names, name], ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            part.replace(self._file)

    def _read(self) -> list[str]:
        try:
            names = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [name for name in names if isinstance(name, str)] if isinstance(names, list) else []
