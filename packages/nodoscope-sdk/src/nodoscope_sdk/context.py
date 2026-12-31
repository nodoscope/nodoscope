"""What a running node can say and ask."""

from __future__ import annotations

import atexit
import math
import shutil
import tempfile
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from time import monotonic as now
from typing import Any, TypeVar

T = TypeVar("T")
MOST_KEPT = 2  # things that a worker keeps in memory between its tasks


class Cancelled(Exception):
    """The user stopped the run. Let it pass, don't catch it."""


class NodeError(Exception):
    """Something the user can fix. The message is shown on the node, without a traceback.

    raise NodeError("This image has no pixel size.", hint="Add a Set scale node before this one.")

    `details` is for a long text, such as what another program printed. It opens with a click.
    """

    def __init__(self, message: str, hint: str = "", details: str = "") -> None:
        super().__init__(message)
        self.message, self.hint, self.details = message, hint, details


@dataclass(frozen=True)
class Program:
    """Where the program is that a node talks to: at an address, or in a folder of this computer."""

    address: str = ""  # of its service, for example http://127.0.0.1:3000
    folder: str = ""  # where it is installed. Then the node starts it itself
    work: str = ""  # a folder for what isn't finished, so that the next run can go on there
    missing: str = ""  # what to say if nobody answers at the address
    hint: str = ""  # what the user can do then


class Context:
    """The first argument of every node. Outside the app, `Context()` prints to the console."""

    def __init__(
        self,
        folder: str | Path | None = None,
        key: str = "",
        device: str = "cpu",
        threads: int = 1,
        send: Callable[..., None] | None = None,
        cancelled: Callable[[], bool] = lambda: False,
        program: Program | None = None,
    ) -> None:
        self._folder = Path(folder) if folder else None
        self.key, self.device, self.threads = key, device, threads
        self.program = program or Program()  # only for a node that names one: @node(..., program="opendronemap")
        self._send = send or (lambda kind, /, **values: print(kind, values))
        self._cancelled = cancelled

    @property
    def folder(self) -> Path:
        """Where the node can write. Outside the app, it is a temporary folder that goes away with the program."""
        if self._folder is None:
            self._folder = Path(tempfile.mkdtemp(prefix="nodoscope-"))
            atexit.register(_remove, self._folder)
        return self._folder

    def check(self) -> None:
        """Stop here if the user pressed Stop. `progress` and `each` do this for you."""
        if self._cancelled():
            raise Cancelled

    def progress(self, done: float, total: float, text: str = "") -> None:
        self.check()
        self._send("progress", done=done, total=total, text=text)

    def each(self, things: Iterable[T], total: int | None = None, text: str = "") -> Iterator[T]:
        """Loop over things, and report the progress."""
        if total is None:
            things = list(things)
            total = len(things)
        self.progress(0, total, text)
        for number, thing in enumerate(things, 1):
            yield thing
            self.progress(number, total, text)

    def warn(self, text: str) -> None:
        """Shown on the node, in the log and in the report."""
        self._send("say", level="warning", text=text)

    def log(self, text: str) -> None:
        self._send("say", level="info", text=text)

    def keep(self, key: Hashable, make: Callable[[], T]) -> T:
        """Something large that takes long to load, such as a network. The next task with the same key gets it at once.

        network = ctx.keep((model.path, ctx.threads), lambda: load(model.path, ctx.threads))

        If nobody asks for it for a minute, it is let go. The same happens if more than two things are kept.
        """
        if key not in _kept:
            while len(_kept) >= MOST_KEPT:  # first, because the memory may not be enough for one more
                _kept.popitem(last=False)
            _kept[key] = (math.inf, make())
        _kept[key] = (math.inf, _kept[key][1])  # in use, until the task ends
        _kept.move_to_end(key)
        return _kept[key][1]


def _remove(folder: Path) -> None:
    from nodoscope_sdk.tiff import let_go_of_files

    let_go_of_files()  # Windows can't delete a file that is open
    shutil.rmtree(folder, ignore_errors=True)


_current: Context | None = None
#: What nodes keep, and when it was last used. The one that was used last is at the end.
_kept: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()


def let_go(unused: float = 0) -> bool:
    """Forget what nobody has used for so many seconds. Is anything left?"""
    for key in [key for key, (used, _) in _kept.items() if not unused or now() - used >= unused]:
        del _kept[key]
    return bool(_kept)


def set_current(context: Context | None) -> None:
    global _current
    _current = context
    for key, (used, thing) in _kept.items():
        _kept[key] = (min(used, now()), thing)


def current() -> Context:
    """The context of the node that is running, or a temporary one outside the app."""
    global _current
    if _current is None:
        _current = Context()
    return _current
