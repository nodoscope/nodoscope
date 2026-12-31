"""The process that runs nodes. The server starts it: python -m nodoscope_sdk.worker

It gets the address and key of its pipe in the environment, and then runs one task at a time. A second thread keeps
listening, so that "stop" arrives while a node works. The messages are described in documentation/spec/worker.md.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterable, Mapping
from functools import cache, partial
from multiprocessing.connection import Client, Connection
from pathlib import Path
from queue import Empty, Queue
from typing import Any

import nodoscope_sdk
from nodoscope_sdk.context import Cancelled, Context, NodeError, Program, let_go, set_current
from nodoscope_sdk.files import Collection, File, Model, Several, Wire
from nodoscope_sdk.inspect import PROTOCOL, describe, story_of
from nodoscope_sdk.raster import Image, Labels, Raster, RasterInfo
from nodoscope_sdk.rows import Objects, Regions, Table
from nodoscope_sdk.story import Story

KINDS = {kind.wire: kind for kind in (Image, Labels, Objects, Regions, Table, Model, File)}
PROGRESS_EVERY = 0.1  # seconds
KEEP = 60.0  # seconds that something large stays in memory although nobody uses it


class BadResult(Exception):
    """The node returned something else than it promised."""


# --- from messages to Python and back ---


def load(artifact: dict[str, Any]) -> Any:
    kind = KINDS[artifact["type"]]
    if issubclass(kind, Raster):
        return kind.open(artifact["path"], RasterInfo.from_json(artifact["raster"]), artifact["name"])
    if issubclass(kind, Table):
        return kind.open(artifact["path"], artifact["name"])
    if kind is Model:
        return kind(artifact["path"], artifact["model"])
    return kind(artifact["path"], artifact["name"])


def load_input(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, list) and value and "items" in value[0]:
        names = ("node", "output", "title", "label")
        return Several([Wire(_later(one["items"]), *(one.get(name, "") for name in names)) for one in value])
    if isinstance(value, list):
        return Collection(_later(value))
    return load(value["artifact"])


def _later(items: list[dict[str, Any]]) -> dict[str, Callable[[], Any]]:
    """Each is opened when the node asks for it."""
    return {item["key"]: partial(load, item["artifact"]) for item in items}


def save(value: Any, kind: str, folder: Path, name: str, identity: str) -> dict[str, Any]:
    if not isinstance(value, KINDS[kind]) or (type(value) is not KINDS[kind] and type(value) in KINDS.values()):
        got = "nothing" if value is None else type(value).__name__
        raise BadResult(f"This node should return {kind}, but it returned {got}.")
    if isinstance(value, File):
        if not value.path.is_file():
            raise BadResult(f"This node returned the file {value.name!r}, but never wrote it.")
        path = value.path
    else:
        path = value.save(folder, name)
    return {
        "id": identity,
        "type": kind,
        "path": str(Path(path).absolute()),
        "name": value.name,
        "raster": value.info.to_json() if isinstance(value, Raster) else None,
        "rows": value.describe() if isinstance(value, Table) else None,
    }


def save_outputs(
    result: Any, outputs: list[dict[str, Any]], folder: Path, task: str
) -> dict[str, list[dict[str, Any]]]:
    if len(outputs) == 1:
        values = [result]
    elif isinstance(result, tuple) and len(result) == len(outputs):
        values = list(result)
    else:
        raise BadResult(f"This node should return {len(outputs)} results: {', '.join(o['name'] for o in outputs)}.")
    saved: dict[str, list[dict[str, Any]]] = {}
    for output, value in zip(outputs, values, strict=True):
        name, kind = output["name"], output["type"]
        if not output["expands"]:
            saved[name] = [{"key": "", "artifact": save(value, kind, folder, name, f"{task}/{name}")}]
            continue
        if not isinstance(value, Iterable):
            raise BadResult(f"The result {name!r} should be several items, each with a name.")
        items: dict[str, Any] = {}
        for number, (key, one) in enumerate(value.items() if isinstance(value, Mapping) else value, 1):
            key = str(key)
            if not key or key in items:
                raise BadResult(
                    f"Each item of {name!r} needs its own name, but {key!r} is {'used twice' if key else 'empty'}."
                )
            items[key] = save(one, kind, folder, f"{name}_{number}", f"{task}/{name}/{number}")
        saved[name] = [{"key": key, "artifact": artifact} for key, artifact in items.items()]
    return saved


# --- running a task ---


@cache
def find(function: str) -> tuple[Callable[..., Any], list[dict[str, Any]], str]:
    """The function, what it returns, and the name of its argument for the story, if it has one."""
    module, _, name = function.partition(":")
    found = getattr(importlib.import_module(module), name)
    return found, describe(found)["outputs"], story_of(found)


def own_traceback(error: BaseException) -> str:
    """Without the lines of this file, which mean nothing to the author of a node."""
    frames = [frame for frame in traceback.extract_tb(error.__traceback__) if frame.filename != __file__]
    return "".join([*traceback.format_list(frames), *traceback.format_exception_only(type(error), error)])


def run(task: dict[str, Any], send: Callable[..., None], cancelled: Callable[[], bool]) -> None:
    """Run one task and send its result. Never raises."""
    name = task["task"]
    last = 0.0

    def tell(kind: str, /, **values: Any) -> None:
        nonlocal last
        if kind == "progress":
            now = time.monotonic()
            if now - last < PROGRESS_EVERY and values["done"] < values["total"]:
                return
            last = now
        send(kind, task=name, **values)

    def fail(kind: str, message: str, hint: str = "", details: str = "") -> None:
        send("failed", task=name, kind=kind, message=message, hint=hint, traceback=details)

    started = time.perf_counter()
    folder = Path(task["folder"])
    program = Program(**task["program"]) if task.get("program") else None
    context = Context(folder, task["key"], task["device"], task["threads"], tell, cancelled, program)
    set_current(context)
    try:
        function, outputs, story = find(task["function"])
        inputs = {port: load_input(value) for port, value in task["inputs"].items()}
        if story:
            inputs[story] = Story.from_json(task["story"])
        result = function(context, **inputs, **task["params"])
        saved = save_outputs(result, outputs, folder, name)
        context.check()
        send("done", task=name, outputs=saved, seconds=round(time.perf_counter() - started, 4))
    except Cancelled:
        fail("cancelled", "Stopped.")
    except NodeError as error:
        fail("error", error.message, error.hint, error.details)
    except BadResult as error:
        fail("result", str(error), "This is a mistake in the node. Tell its author.")
    except MemoryError as error:
        fail("memory", "There isn't enough memory for this step.", "Close other programs, or use smaller images.",
             own_traceback(error))  # fmt: skip
    except (Exception, SystemExit) as error:
        text = str(error).strip()
        fail("error", f"{type(error).__name__}: {text}" if text else type(error).__name__, "", own_traceback(error))
    finally:
        set_current(None)


def next_task(tasks: Queue[dict[str, Any] | None]) -> dict[str, Any]:
    """Wait for it. In the meantime, let go of what nodes keep, if nobody needs it. None means: all of it, now."""
    while True:
        try:
            task = tasks.get(timeout=KEEP if let_go(KEEP) else None)
        except Empty:
            continue
        if task is not None:
            return task
        let_go()


def end_with(server: int) -> None:
    """Linux: the kernel ends this process together with the server, even if a node never lets go of the interpreter.

    Windows does the same with a job object that the server makes. On macOS the closed pipe has to be enough.
    """
    if sys.platform == "linux":
        import ctypes
        import signal

        ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
        if os.getppid() != server:  # it ended before this line
            os._exit(3)


def crash_quietly() -> None:
    """Windows: a crash ends this process at once. Otherwise, it first writes a report, or shows a window and waits."""
    if sys.platform == "win32":
        import msvcrt

        msvcrt.SetErrorMode(
            msvcrt.SEM_FAILCRITICALERRORS | msvcrt.SEM_NOGPFAULTERRORBOX | msvcrt.SEM_NOOPENFILEERRORBOX
        )


def main() -> None:
    crash_quietly()
    address, key = os.environ.pop("NODOSCOPE_ADDRESS"), bytes.fromhex(os.environ.pop("NODOSCOPE_KEY"))
    end_with(int(os.environ.pop("NODOSCOPE_SERVER")))
    sys.path[:0] = filter(None, os.environ.pop("NODOSCOPE_FOLDERS", "").split(os.pathsep))
    pipe: Connection = Client(address, authkey=key)
    lock = threading.Lock()
    tasks: Queue[dict[str, Any] | None] = Queue()
    stopped: set[str] = set()

    def send(kind: str, /, **values: Any) -> None:  # positional, because `failed` has a field called kind
        data = json.dumps({"type": kind, **values}).encode()
        try:
            with lock:
                pipe.send_bytes(data)
        except OSError:  # the server is gone
            os._exit(3)

    def listen() -> None:
        while True:
            try:
                message = json.loads(pipe.recv_bytes())
            except (EOFError, OSError):
                os._exit(3)
            if message["type"] == "run":
                stopped.discard(message["task"])  # it may have been stopped in an earlier run
                tasks.put(message)
            elif message["type"] == "cancel":
                stopped.add(message["task"])
            elif message["type"] == "unload":
                tasks.put(None)
            elif message["type"] == "stop":
                os._exit(0)

    threading.Thread(target=listen, daemon=True).start()
    send("ready", protocol=PROTOCOL, sdk=nodoscope_sdk.__version__, python=sys.version.split()[0], pid=os.getpid())
    while True:
        task = next_task(tasks)
        send("started", task=task["task"])
        print(f"--- {task['function']} {task['key']} at {time.strftime('%H:%M:%S')}", flush=True)
        run(task, send, lambda name=task["task"]: name in stopped)


if __name__ == "__main__":
    main()
