"""The engine runs workflows. It has no interface of its own: the command line and the server use it.

graph.py checks a workflow, scheduler.py runs it, workers.py keeps the processes that run nodes, and cache.py keeps
their results. The engine itself never imports a node.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Self

from nodoscope.contracts import Event, Workflow
from nodoscope.engine import graph
from nodoscope.engine.cache import LIMIT, Cache
from nodoscope.engine.computers import Computers
from nodoscope.engine.graph import Checked
from nodoscope.engine.models import Models
from nodoscope.engine.packs import Pack, Packs
from nodoscope.engine.scheduler import Run
from nodoscope.engine.workers import Pool

__all__ = ["Checked", "Engine", "Pack", "Run"]


class Engine:
    """Keeps the workers and the cache between runs. One run at a time."""

    def __init__(
        self,
        home: Path,
        packs: Iterable[Pack],
        *,
        workers: int | None = None,
        gpu: str | None = None,
        cache_limit: int = LIMIT,
        pool: Pool | None = None,
    ) -> None:
        self.packs, self.gpu = Packs(packs), gpu
        self.samples = home / "samples"
        self.models = Models(home / "models")
        self.computers = Computers(home)
        self.cache = Cache(home / "cache", cache_limit)
        self.pool = pool or Pool(home / "logs", workers)
        self._hashing = ThreadPoolExecutor(4, thread_name_prefix="hash")

    def check(self, workflow: Workflow, folder: Path, only: Collection[str] | None = None) -> Checked:
        """`folder` is where relative paths start. `only` limits the run to these items."""
        about = {"folder": folder, "samples": self.samples, "computers": self.computers}
        return graph.check(workflow, self.packs, self.models, **about, only=only)

    def run(
        self,
        checked: Checked,
        *,
        partial: bool = False,
        continue_without: bool | Collection[str] = False,
        first: str | None = None,
        listener: Callable[[Event], None] | None = None,
    ) -> Run:
        """A run that is ready to `execute()`, or only to `look_up()` what is there already.

        `partial`: leave out the nodes that have a problem, instead of refusing the whole workflow.
        """
        if not checked.ok and not partial:
            raise ValueError("This workflow has problems, so it can't run.")
        return Run(
            checked,
            self.cache,
            self.pool,
            self._hashing,
            gpu=self.gpu,
            continue_without=continue_without,
            first=first,
            listener=listener,
        )

    def close(self) -> None:
        self.pool.close()
        self._hashing.shutdown(cancel_futures=True)
        self.cache.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
