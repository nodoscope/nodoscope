"""The process that opens images and tables for the editor. The server starts it: python -m nodoscope.view.process

It gets questions as JSON over its pipe, works on four at a time, and answers with a line of JSON and the picture or
table. What was opened stays in memory for a while, because the next question is usually about the same image. It also
tries networks that somebody wants to add. The message `stop` says that nobody waits for an answer any more.
"""

from __future__ import annotations

import faulthandler
import json
import os
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from multiprocessing.connection import Client, Connection
from pathlib import Path
from typing import Any

import cv2
from PIL import UnidentifiedImageError

from nodoscope.core_nodes._gdal import RasterioIOError
from nodoscope.view import pictures, tables
from nodoscope_sdk import File, Image, NodeError, Table
from nodoscope_sdk.context import let_go, set_current
from nodoscope_sdk.raster import Raster
from nodoscope_sdk.worker import crash_quietly, end_with, load

KEEP = 400 * 2**20  # bytes of images and tables
THREADS = 4
#: These take long, so they are done one after the other, and pictures don't have to wait for them
SLOW = ("look_at_model", "try_model")
IDLE = 60  # seconds after which a network that nobody tries any more leaves the memory
LONG = 30  # seconds after which the log says what every thread is doing. A network may be slow, or never come back

Answer = tuple[str, bytes]


class Kept:
    """Opened images and tables by the id of their artifact. The oldest goes first."""

    def __init__(self, limit: int = KEEP) -> None:
        self._limit, self._lock = limit, threading.Lock()
        self._things: OrderedDict[str, tuple[Any, int]] = OrderedDict()
        self._doors: dict[str, threading.Lock] = {}

    def get(self, name: str, make: Callable[[], tuple[Any, int]]) -> Any:
        with self._lock:
            door = self._doors.setdefault(name, threading.Lock())
        with door:  # four questions about a new image open it once
            with self._lock:
                if name in self._things:
                    self._things.move_to_end(name)
                    return self._things[name][0]
            thing, size = make()
            with self._lock:
                self._things[name] = thing, size
                while len(self._things) > 1 and sum(size for _, size in self._things.values()) > self._limit:
                    old, _ = self._things.popitem(last=False)
                    self._doors.pop(old, None)
            return thing


class Viewer:
    """Answers questions. Doesn't know about pipes, so tests can use it directly."""

    def __init__(self) -> None:
        self._kept = Kept()
        #: Does nobody wait for the network that is working now?
        self.stopped: Callable[[], bool] = lambda: False

    def _sizes(self, artifact: dict[str, Any]) -> pictures.Sizes:
        def make() -> tuple[pictures.Sizes, int]:
            raster = load(artifact)
            if isinstance(raster, File):  # a picture that a node drew
                raster = Image.open(raster.path, name=raster.name)
            if not isinstance(raster, Raster):
                raise NodeError(f"{artifact['name']} isn't an image.")
            sizes = pictures.Sizes(raster)
            return sizes, sizes.bytes

        return self._kept.get(f"image {artifact['id']}", make)

    def _table(self, artifact: dict[str, Any]) -> Table:
        def make() -> tuple[Table, int]:
            table = tables.open_table(artifact)
            return table, table.table.nbytes

        return self._kept.get(f"table {artifact['id']}", make)

    def _outlines(self, artifact: dict[str, Any]) -> tables.Outlines:
        def make() -> tuple[tables.Outlines, int]:
            outlines = tables.Outlines(Path(artifact["path"]))
            return outlines, outlines.bytes

        return self._kept.get(f"outlines {artifact['id']}", make)

    def answer(self, question: dict[str, Any]) -> Answer:
        ask = dict(question)
        return getattr(self, f"do_{ask.pop('do')}")(**ask)

    def do_describe(self, artifact: dict[str, Any]) -> Answer:
        return _json(pictures.describe(self._sizes(artifact)))

    def do_tile(self, artifact: dict[str, Any], **place: Any) -> Answer:
        return pictures.tile(self._sizes(artifact), **place)

    def do_preview(self, artifact: dict[str, Any], size: int, part: list[float] | None = None) -> Answer:
        if artifact["type"] == "File" and part is None:
            return pictures.thumbnail(Path(artifact["path"]), size)
        return pictures.preview(self._sizes(artifact), size, part)

    def do_thumbnail(self, path: str, size: int) -> Answer:
        return pictures.thumbnail(Path(path), size)

    def do_rows(self, artifact: dict[str, Any], **which: Any) -> Answer:
        return _json(tables.rows(self._table(artifact), **which))

    def do_column(self, artifact: dict[str, Any], name: str) -> Answer:
        return _json(tables.column(self._table(artifact), name))

    def do_points(self, artifact: dict[str, Any]) -> Answer:
        found = tables.places(self._table(artifact))
        if found is None:
            found = self._outlines(artifact).centres
        else:  # whoever sees many objects soon looks at some of them closely, and the first outlines take a moment
            threading.Thread(target=self._outlines, args=(artifact,), daemon=True).start()
        return "application/octet-stream", found.tobytes()

    def do_shapes(self, artifact: dict[str, Any], box: list[float] | None, limit: int) -> Answer:
        return "application/octet-stream", self._outlines(artifact).part(box, limit)

    def do_look_at_model(self, path: str, folder: str, cards: list[dict[str, Any]]) -> Answer:
        return self._with_network("look", Path(path), Path(folder), cards)

    def do_try_model(self, path: str, **about: Any) -> Answer:
        return self._with_network("attempt", Path(path), stopped=self.stopped, **about)

    def _with_network(self, do: str, /, *about: Any, **more: Any) -> Answer:
        from nodoscope.view import models  # only now, because few people need it

        try:
            return _json(getattr(models, do)(*about, **more))
        finally:
            set_current(None)  # from now on, nobody uses the network


def _json(value: Any) -> Answer:
    return "application/json", json.dumps(value, ensure_ascii=False).encode()


def explain(error: Exception) -> dict[str, str]:
    """What the user reads when a picture is missing."""
    if isinstance(error, NodeError):
        return {"message": error.message, "hint": error.hint}
    if isinstance(error, MemoryError):
        return {"message": "There isn't enough memory to show this.", "hint": "Close other programs."}
    if isinstance(error, IndexError):
        return {"message": str(error), "hint": ""}
    if isinstance(error, FileNotFoundError):
        return {"message": "The file isn't there any more.", "hint": "It may have been moved or renamed."}
    if isinstance(error, UnidentifiedImageError | RasterioIOError):
        return {"message": "This file can't be shown as a picture.", "hint": ""}
    return {"message": f"This can't be shown: {type(error).__name__}: {error}", "hint": ""}


@contextmanager
def noted_if_long(seconds: float = LONG) -> Iterator[None]:
    """For one thread at a time."""
    faulthandler.dump_traceback_later(seconds, file=2)  # what a process prints ends up in its log
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


def main() -> None:
    crash_quietly()
    address, key = os.environ.pop("NODOSCOPE_ADDRESS"), bytes.fromhex(os.environ.pop("NODOSCOPE_KEY"))
    end_with(int(os.environ.pop("NODOSCOPE_SERVER")))
    cv2.setNumThreads(1)  # several questions are answered at the same time already
    pipe: Connection = Client(address, authkey=key)
    viewer, lock, stopped = Viewer(), threading.Lock(), set[int]()

    def send(head: dict[str, Any], body: bytes = b"") -> None:
        try:
            with lock:
                pipe.send_bytes(json.dumps(head).encode() + b"\n" + body)
        except OSError:  # the server is gone
            os._exit(3)

    def work(number: int, question: dict[str, Any]) -> None:
        try:
            if number not in stopped:
                kind, body = viewer.answer(question)
                send({"id": number, "type": kind}, body)
        except Exception as error:
            send({"id": number, "problem": explain(error)})
        finally:
            stopped.discard(number)

    def work_with_network(number: int, question: dict[str, Any]) -> None:
        viewer.stopped = lambda: number in stopped
        with noted_if_long():
            work(number, question)
        later = threading.Timer(IDLE + 1, networks.submit, (let_go, IDLE))
        later.daemon = True
        later.start()

    send({"ready": True})
    with ThreadPoolExecutor(THREADS) as threads, ThreadPoolExecutor(1) as networks:
        while True:
            try:
                question = json.loads(pipe.recv_bytes())
            except (EOFError, OSError):
                os._exit(3)
            if question["do"] == "stop":
                stopped.add(question["id"])
            elif question["do"] in SLOW:
                networks.submit(work_with_network, question.pop("id"), question)
            else:
                threads.submit(work, question.pop("id"), question)


if __name__ == "__main__":
    main()
