"""Tells all open pages what happens."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager, suppress

from nodoscope.contracts.base import Contract

WAITING = 2000  # messages that a page may have to read before it counts as lost

Queue = asyncio.Queue[str | None]


class Hub:
    """`tell` can be called from any thread, everything else belongs to the event loop."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queues: set[Queue] = set()

    @property
    def pages(self) -> int:
        """How many are open."""
        return len(self._queues)

    def open(self) -> None:
        self._loop = asyncio.get_running_loop()

    def close(self) -> None:
        self._loop = None
        for queue in list(self._queues):
            self._end(queue)

    def tell(self, message: Contract) -> None:
        loop = self._loop
        if loop is not None and self._queues:
            text = message.model_dump_json(by_alias=True)
            with suppress(RuntimeError):  # the loop has just been closed
                loop.call_soon_threadsafe(self._send, text)

    def _send(self, text: str) -> None:
        for queue in list(self._queues):
            if queue.qsize() < WAITING:
                queue.put_nowait(text)
            else:
                self._end(queue)

    def _end(self, queue: Queue) -> None:
        self._queues.discard(queue)
        while not queue.empty():
            queue.get_nowait()
        queue.put_nowait(None)

    @contextmanager
    def listen(self) -> Iterator[Queue]:
        """A queue with the messages from now on. None at the end means: come back later."""
        queue: Queue = asyncio.Queue()
        self._queues.add(queue)
        try:
            yield queue
        finally:
            self._queues.discard(queue)
