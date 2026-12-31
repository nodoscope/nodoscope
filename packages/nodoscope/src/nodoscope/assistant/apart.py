"""Starts a program that goes on when the assistant ends. A process of its own, `python -m nodoscope.assistant.apart`.

Some programs end the servers of their assistants together with everything that those have started. They find it from
parent to child. So the program gets this process as its parent, which is gone as soon as nobody needs it any more.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from typing import IO


def main() -> None:
    """Goes on until standard input is closed, or until the program has ended. All that the program says goes into a
    file."""
    log, *command = sys.argv[1:]
    with open(log, "wb") as said:
        program = _start(command, said)
    threading.Thread(target=lambda: os._exit(program.wait() or 1), daemon=True).start()
    sys.stdin.buffer.read()
    os._exit(0)


def _start(command: list[str], said: IO[bytes]) -> subprocess.Popen[bytes]:
    if sys.platform != "win32":
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=said, stderr=said, start_new_session=True)

    def start(flags: int) -> subprocess.Popen[bytes]:  # without a window
        flags |= subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=said, stderr=said, creationflags=flags)

    try:  # some programs put their servers into a group of processes that ends as a whole
        return start(subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except PermissionError:  # and don't let anything out of it
        return start(0)


if __name__ == "__main__":
    main()
