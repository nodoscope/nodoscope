"""Everything that a bad node can do to the program around it."""

from __future__ import annotations

import ctypes
import faulthandler
import os
import subprocess
import sys
import time
from pathlib import Path

from nodoscope_sdk import Context, File, Table, node


@node(id="evil_pack.crash", version="1.0.0", name="Crash", category="Test")
def crash(ctx: Context, table: Table) -> Table:
    """Ends the whole process with a memory error in native code."""
    print("about to crash")
    faulthandler._sigsegv()


@node(id="evil_pack.library", version="1.0.0", name="Library", category="Test")
def library(ctx: Context, table: Table) -> Table:
    """Ends the whole process with a memory error on a thread that a library started. Python can't notice in time."""
    if os.name == "nt":
        ctypes.windll.kernel32.CreateThread(None, 0, ctypes.c_void_p(1), None, 0, None)  # there is no code at 1
    else:
        ctypes.string_at(0)
    time.sleep(600)


@node(id="evil_pack.quit", version="1.0.0", name="Quit", category="Test")
def quit_now(ctx: Context, table: Table) -> Table:
    """Ends the process without a word."""
    os._exit(0)


@node(id="evil_pack.hang", version="1.0.0", name="Hang", category="Test")
def hang(ctx: Context, table: Table) -> Table:
    """Never ends and never listens."""
    ctx.progress(1, 100)
    while True:
        time.sleep(0.01)


@node(id="evil_pack.stuck", version="1.0.0", name="Stuck", category="Test")
def stuck(ctx: Context, table: Table) -> Table:
    """Sleeps in native code and keeps the interpreter locked, so no other thread can run."""
    ctx.progress(1, 100)
    time.sleep(0.1)  # let the message leave
    if os.name == "nt":
        ctypes.PyDLL("kernel32").Sleep(600_000)
    else:
        ctypes.PyDLL(None).sleep(600)


@node(id="evil_pack.flood", version="1.0.0", name="Flood", category="Test")
def flood(ctx: Context, table: Table, lines: int = 200_000, ends: bool = True) -> Table:
    """Prints without end."""
    for number in range(lines):
        print(f"line {number} of a node that talks too much", end="\n" if ends else "")
    return table


@node(id="evil_pack.wander", version="1.0.0", name="Wander", category="Test")
def wander(ctx: Context, table: Table) -> File:
    """Returns a file that it neither wrote into its folder nor got."""
    return File(__file__)


@node(id="evil_pack.child", version="1.0.0", name="Child", category="Test")
def child(ctx: Context, table: Table, note: str = "") -> Table:
    """Starts another program, writes down its number, and hangs."""
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    Path(note).write_text(str(process.pid), encoding="utf-8")
    ctx.progress(1, 100)
    while True:
        time.sleep(0.01)


@node(id="evil_pack.wrong", version="1.0.0", name="Wrong", category="Test")
def wrong(ctx: Context, table: Table) -> Table:
    """Returns something else than it promised."""
    return 42
