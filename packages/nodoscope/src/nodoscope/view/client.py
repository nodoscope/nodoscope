"""The server's side of the view process: ask, and wait for the answer without blocking anything else."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from nodoscope.engine.workers import Gone, Process
from nodoscope.errors import Trouble


def drawing_version() -> str:
    """Browsers keep pictures for good. This changes with the code that draws them, so nobody sees an old one."""
    package = Path(__file__).parents[1]
    files = [*sorted((package / "view").glob("*.py")), package / "core_nodes" / "_look.py"]
    return hashlib.sha256(b"".join(file.read_bytes() for file in files)).hexdigest()[:12]


class Stopped(Trouble):
    """The process ended while it was working on this."""


class ViewProcess(Process):
    module = "nodoscope.view.process"

    def __init__(self, folder: Path) -> None:
        super().__init__("view", folder, threads=1)
        self.ready, self.ended = threading.Event(), False
        self.waiting: dict[int, Future[tuple[str, bytes]]] = {}

    def received(self, data: bytes) -> None:
        head, _, body = data.partition(b"\n")
        news = json.loads(head)
        if "ready" in news:
            self.ready.set()
            return
        future = self.waiting.pop(news["id"], None)
        if future is None or not future.set_running_or_notify_cancel():
            return
        if "problem" in news:
            future.set_exception(Trouble(**news["problem"]))
        else:
            future.set_result((news["type"], body))

    def gone(self, news: Gone) -> None:
        self.ended = True
        self.ready.set()
        while self.waiting:
            _, future = self.waiting.popitem()
            if future.set_running_or_notify_cancel():
                future.set_exception(Stopped("The viewer stopped while it opened this.", "Try again."))


class View:
    """Starts the process when somebody asks, and again after a crash."""

    def __init__(self, folder: Path) -> None:
        self._folder, self._process, self._number = folder, None, 0
        self._starter = ThreadPoolExecutor(1, thread_name_prefix="start-view")

    def _start(self) -> ViewProcess:
        """On its own thread, which lives as long as the server."""
        if self._process is None or self._process.ended:
            self._process = ViewProcess(self._folder)
            self._process.start()
        if not self._process.ready.wait(60) or self._process.ended:
            raise Trouble("The viewer doesn't start.", f"The log is in {self._folder / 'view.log'}.")
        return self._process

    def warm_up(self) -> None:
        """Start it before the first question, because that takes a second."""
        self._starter.submit(self._start)

    async def ask(self, do: str, /, **values: Any) -> tuple[str, bytes]:
        """Media type and content. Raises `Trouble` if there is nothing to show."""
        process = self._process
        if process is None or process.ended or not process.ready.is_set():
            process = await asyncio.wrap_future(self._starter.submit(self._start))
        self._number += 1
        number, future = self._number, Future[tuple[str, bytes]]()
        process.waiting[number] = future
        process.write(json.dumps({"id": number, "do": do, **values}).encode())
        if process.ended:  # it ended between the check and the question
            process.gone(Gone(None, ""))
        try:
            return await asyncio.wrap_future(future)
        except asyncio.CancelledError:  # nobody waits for the answer any more
            if process.waiting.pop(number, None):
                process.write(json.dumps({"id": number, "do": "stop"}).encode())
            raise

    def close(self) -> None:
        if self._process:
            self._process.kill()
        self._starter.shutdown(cancel_futures=True)
