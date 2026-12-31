"""Short ways to write workflows, and workers that run inside the test process."""

from __future__ import annotations

import hashlib
import json
import random
import threading
import time
from contextlib import nullcontext
from functools import cache
from pathlib import Path
from typing import Any

from nodoscope.contracts import Catalog, ModelCard, Workflow
from nodoscope.contracts.messages import RunTask, from_worker
from nodoscope.engine import Engine, Pack
from nodoscope.engine.packs import core_pack
from nodoscope.engine.workers import Pool
from nodoscope_sdk import Table
from nodoscope_sdk.inspect import catalog

FIXTURES = Path(__file__).parents[1] / "fixtures"


@cache
def pack(name: str) -> Pack:
    return Pack(Catalog.model_validate(catalog(name)), {"numpy": "1"}, folders=(FIXTURES,))


@cache
def version(kind: str) -> str:
    """Of a core node, its version today. The nodes of the test packs don't change."""
    return core_pack().nodes[kind].version if kind.startswith("core.") else "1.0.0"


def flow(nodes: dict[str, Any], *wires: str, pack: str = "fake_pack") -> Workflow:
    """flow({"a": ("load", {"file": "x.txt"}), "b": "add"}, "a.table > b.table")"""
    uses = {}
    for name, use in nodes.items():
        kind, params, *more = use if isinstance(use, tuple) else (use, {})
        kind = kind if "." in kind else f"{pack}.{kind}"
        uses[name] = {"type": kind, "version": version(kind), "params": params, **(more[0] if more else {})}
    ends = [[tuple(end.strip().split(".")) for end in wire.split(">")] for wire in wires]
    return Workflow.model_validate({"nodes": uses, "wires": [{"from": start, "to": end} for start, end in ends]})


def card(name: str = "wheat", content: bytes = b"100", **more: Any) -> ModelCard:
    """Of a model whose file has this content."""
    about = {"id": name, "name": name.capitalize(), "task": "detect", "classes": ["head", "", "leaf"]}
    file = {"name": f"{name}.onnx", "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
    network = {
        "input": {"width": 64, "height": 64},
        "output": {"layout": "boxes", "boxes": "boxes", "scores": "scores"},
    }
    return ModelCard.model_validate({**about, "file": file, **network, **more})


def numbers(folder: Path, **values: object) -> Path:
    """Text files with one number each."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, value in values.items():
        (folder / f"{name}.txt").write_text(str(value), encoding="utf-8")
    return folder


ONE_AT_A_TIME = threading.Lock()


class LocalWorker:
    """Looks like a worker process, but runs the node on a thread of the test, after a short random pause."""

    def __init__(self, pack: Pack, number: int, inbox: Any, folder: Path, threads: int) -> None:
        self.pack, self.number, self.inbox = pack, number, inbox
        self.ready, self.task, self.stopped, self.holds = False, None, set(), set()

    def tell(self, kind: str, /, **values: Any) -> None:
        self.inbox.put((self, from_worker.validate_json(json.dumps({"type": kind, **values}))))

    def start(self) -> None:
        self.tell("ready", protocol=1, sdk="0", python="3", pid=1)

    def send(self, message: Any) -> None:
        if isinstance(message, RunTask):
            self.stopped.discard(message.task)
            threading.Thread(target=self.work, args=(message,), daemon=True).start()
        elif message.type == "cancel":
            self.stopped.add(message.task)

    def work(self, message: RunTask) -> None:
        from nodoscope_sdk.worker import run

        time.sleep(random.random() * 0.002)  # noqa: S311
        self.tell("started", task=message.task)
        with ONE_AT_A_TIME:  # a node may ask for "the current task"
            run(json.loads(message.model_dump_json()), self.tell, lambda: message.task in self.stopped)

    def kill(self) -> None:
        self.stopped.add(self.task.key if self.task else "")


def local_engine(home: Path, *packs: str, workers: int = 3, **options: Any) -> Engine:
    pool = Pool(home / "logs", workers, make=LocalWorker)
    return Engine(home, [pack(name) for name in packs or ("fake_pack",)], pool=pool, **options)


def execute(
    engine: Engine, workflow: Workflow, folder: Path, only: Any = None, during: Any = None, **options: Any
) -> Any:
    checked = engine.check(workflow, folder, only)
    assert checked.ok, checked.problems
    run = engine.run(checked, **options)
    with during(run) if during else nullcontext():
        run.execute()
    return run


def values(run: Any, node: str, output: str = "table") -> dict[str, float]:
    """What a node made, by item."""
    found = {}
    for task in run.nodes[node].tasks.values():
        for name, item in task.outputs.get(output, {}).items():
            found[name] = float(Table.open(item.artifact.path)["value"].sum())
    return found


def states(run: Any) -> dict[str, str]:
    return {name: node.state for name, node in run.nodes.items()}


def events(run: Any, kind: str) -> list[Any]:
    return [event.event for event in list(run.events) if event.event.type == kind]  # a run may still add some
