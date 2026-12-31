"""Keep the computer awake while it works, although nobody touches it.

The screen may go dark, and whoever closes the lid still sends it to sleep. If a computer can't do it, nothing happens.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread

AFTER = 10.0  # seconds. Quick work isn't worth the trouble
CONTINUOUS, SYSTEM_REQUIRED = 0x80000000, 0x00000001  # of Windows
#: On other systems, a program keeps them awake as long as another one runs. That is `cat`, which ends as soon as nobody
#: can write to it any more. So nothing stays behind, not even if Nodoscope is killed.
KEEPERS = {
    "darwin": ["/usr/bin/caffeinate", "-i", "/bin/cat"],
    "linux": [
        "/usr/bin/systemd-inhibit", "--what=sleep:idle", "--who=Nodoscope", "--why=A workflow or a download is running",
        "/bin/cat",
    ],
}  # fmt: skip


@contextmanager
def awake(after: float | None = None) -> Iterator[None]:
    over = Event()
    keeper = Thread(target=_keep, args=(over, AFTER if after is None else after), name="awake", daemon=True)
    keeper.start()
    try:
        yield
    finally:
        over.set()
        keeper.join()


def _keep(over: Event, after: float) -> None:
    if over.wait(after):
        return
    if sys.platform == "win32":
        _tell_windows(CONTINUOUS | SYSTEM_REQUIRED)
        over.wait()
        _tell_windows(CONTINUOUS)
        return
    command, quiet = KEEPERS.get(sys.platform), subprocess.DEVNULL
    if command and Path(command[0]).is_file():
        try:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=quiet, stderr=quiet):
                over.wait()
        except OSError:
            pass  # then it may fall asleep, and the next run goes on where this one was


def _tell_windows(state: int) -> None:
    """It counts for this thread, until the thread says something else or ends."""
    import ctypes

    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint32(state))  # type: ignore[attr-defined]
