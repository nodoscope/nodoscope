"""One run of a workflow: which item of which node runs when, and on which worker.

A node has one task for each of its items. A task waits for the tasks that make its inputs, and not for whole nodes, so
the first image can be measured while the last one is still being read. Everything happens on one thread. It sleeps
until a worker, a finished hash or a stop request wakes it up.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import os
import secrets
import time
from collections import Counter, deque
from collections.abc import Callable, Collection, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty
from typing import Any

from pydantic import JsonValue

from nodoscope import programs
from nodoscope.contracts import (
    Artifact,
    Event,
    Item,
    ModelCard,
    NodeChanged,
    NodeState,
    RunFinished,
    RunStarted,
    RunState,
    Story,
    TaskFailed,
    TaskPreview,
    TaskProgress,
    TaskSays,
)
from nodoscope.contracts.base import Device
from nodoscope.contracts.messages import (
    PROTOCOL,
    Bundle,
    Cancel,
    Done,
    Failed,
    Preview,
    Progress,
    Ready,
    RunTask,
    Say,
    Started,
    Unload,
)
from nodoscope.engine.awake import awake
from nodoscope.engine.cache import Cache, Stored, Stranger
from nodoscope.engine.files import files_beside
from nodoscope.engine.graph import (
    ALL,
    Checked,
    Files,
    Link,
    Step,
    listed,
    match_step,
    port_of,
    settings_for,
    unused_points,
)
from nodoscope.engine.pace import Pace
from nodoscope.engine.packs import Pack
from nodoscope.engine.story import before, tell
from nodoscope.engine.workers import Gone, Pool, Worker
from nodoscope.errors import Trouble

GRACE = 3.0  # seconds that a node has to stop by itself
TELL_EVERY = 0.1  # seconds between two messages about the same node
LOOK_EVERY = 0.9  # seconds after which a node that works says again how far it is
MOST_TRIES = 3  # for a task whose worker ends before the task begins
MOST_STARTS = 2  # that fail, before a pack has to do with the workers that it has
MOST_LINES = 100  # that one task can say

MOST_EVENTS = 20_000  # that a run remembers

FINISHED = ("done", "cached", "failed", "skipped", "incomplete", "stale")
LOST = ("failed", "skipped", "incomplete", "stale")
OUT_OF_MEMORY = (-9, 0xC0000017, 0xC000012D)  # how Linux, macOS and Windows end a process that needs too much


class Task:
    """One item of one node."""

    __slots__ = (
        "accepted", "because", "began", "files", "folder", "followers", "hint", "index", "inputs", "key", "left_out",
        "log", "message", "name", "node", "outputs", "part", "said", "seconds", "state", "story", "tries", "waiting",
    )  # fmt: skip

    def __init__(self, node: Node, name: str, index: int) -> None:
        self.node, self.name, self.index = node, name, index
        self.state = "waiting"
        self.waiting = 0  # how many tasks have to finish first
        self.followers: list[Task] = []
        #: For each source: a task and the name of the item that it makes, a list of such pairs, or None.
        self.inputs: dict[str, tuple[Task, str] | list[tuple[Task, str]] | None] = {}
        self.outputs: dict[str, dict[str, Item]] = {}
        self.key = ""  # in the cache
        self.folder: Path | None = None
        #: A file that the user chose and those that belong to it, each with its hash and size
        self.files: list[tuple[str, str, int]] = []
        self.began, self.tries = False, 0
        self.part = 0.0  # of its work that is done, as far as the node says it
        self.seconds = 0.0
        self.said: list[tuple[str, str]] = []  # level and text
        self.message = self.hint = self.log = ""  # why it failed
        self.because: Task | None = None  # if it was skipped: the task with which the trouble began
        self.left_out: list[str] = []  # items that the user agreed to leave out
        self.accepted = False  # the user agreed to go on without this one
        self.story: Story | None = None  # for nodes that ask for it

    @property
    def warns(self) -> bool:
        return any(level == "warning" for level, _ in list(self.said))

    def makers(self) -> Iterator[Task]:
        for value in self.inputs.values():
            for maker, _ in value if isinstance(value, list) else [value] if value else []:
                yield maker


class Node:
    """A node during a run. The files that the user chose on a node are a node of their own, without a step."""

    def __init__(self, name: str, step: Step | None, order: int = 0, model: ModelCard | None = None) -> None:
        self.name, self.step, self.order, self.model = name, step, order, model  # model: the files are one
        self.tasks: dict[str, Task] = {}
        self.planned = False  # are its items known?
        self.running = 0
        self.count: Counter[str] = Counter()  # of finished tasks, by state
        self.warned = 0  # tasks that have a result and a warning
        self.why: dict[str, str] = {}  # what to say about a state
        self.missing: dict[str, None] = {}  # items that the user may give up, in their order
        self.pace, self.left = Pace(), None  # how many seconds it will still need
        self.parts = 0.0  # what is done of the tasks that are running, together
        self.told: NodeChanged | None = None

    @property
    def finished(self) -> bool:
        return self.planned and self.count.total() == len(self.tasks)

    @property
    def state(self) -> NodeState:
        if not self.finished:
            return "running" if self.running or self.count else "waiting"
        for state in ("stale", "incomplete", "failed", "done", "cached", "skipped"):
            if self.count[state]:
                return state  # type: ignore[return-value]
        return "done"  # there was nothing to do


class Run:
    def __init__(
        self,
        checked: Checked,
        cache: Cache,
        pool: Pool,
        hashing: ThreadPoolExecutor,
        *,
        gpu: str | None = None,
        continue_without: bool | Collection[str] = False,
        first: str | None = None,
        listener: Callable[[Event], None] | None = None,
    ) -> None:
        """`continue_without`: the items that the user gave up, so nodes that need all items go on without them. Or
        True, for whatever is missing.

        `first`: the item that somebody is looking at, so it should be ready before the others.
        """
        self.id = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
        self.state: RunState = "running"
        self.checked, self.gpu, self.continue_without = checked, gpu, continue_without
        self.events: deque[Event] = deque(maxlen=MOST_EVENTS)
        self.last_event = 0
        self.nodes = {name: Node(name, step, order) for order, (name, step) in enumerate(checked.steps.items())}
        self.files: dict[tuple[str, str], Node] = {}  # by node and input
        self.started = self.finished = ""
        self.seconds = 0.0
        self._cache, self._pool, self._hashing, self._listener = cache, pool, hashing, listener
        self._first, self._only_look = first, False
        self._known_failures: Mapping[str, Task] = {}
        self._todo: deque[Task] = deque()  # their inputs are finished
        #: Tasks that wait for a worker, the most urgent first: by pack, by device, and whether each uses all processors
        self._lanes: dict[tuple[str, Device, bool], list[tuple[bool, int, int, int, Task]]] = {}
        self._same: dict[str, list[Task]] = {}  # by cache key: tasks that wait for an equal one
        self._bad_starts: Counter[str] = Counter()  # by pack, since a working one ended
        self._broken: dict[str, tuple[str, str]] = {}  # packs that don't start
        self._changed: set[Node] = set()
        self._told = self._looked = 0.0
        self._stop_at: float | None = None  # when to end those that didn't stop by themselves

    # --- from outside ---

    def stop(self) -> None:
        """Can be called from any thread. What is finished stays in the cache, so the next run continues from there."""
        self._pool.inbox.put((self, "stop"))

    def statuses(self) -> list[NodeChanged]:
        """How far every node is. Can be called from any thread."""
        return self._left_out() + [self._status(node, node.state) for node in self.nodes.values()]

    def _left_out(self) -> list[NodeChanged]:
        found = [NodeChanged(node=name, state="muted") for name in self.checked.muted]
        found += [NodeChanged(node=name, state="open", text=why) for name, why in self.checked.open.items()]
        return found + [NodeChanged(node=name, state="blocked", text=why) for name, why in self.checked.blocked.items()]

    @property
    def folders(self) -> set[Path]:
        """All folders that this run reads from or writes to."""
        inputs = {Path(item.artifact.path).parent for files in self.files.values() for item in _made(files, "file")}
        return {self.checked.folder.absolute(), self._cache.folder.absolute()} | inputs

    def execute(self) -> None:
        """Work until everything is done. Blocks."""
        begin = time.perf_counter()
        self.started = _now()
        self._emit(RunStarted(nodes=list(self.nodes)))
        for status in self._left_out():
            self._emit(status)
        try:
            with self._cache.in_use(), awake():
                self._listen(wait=0)  # what happened to the workers since the last run
                self._bad_starts.clear()  # maybe the reason is gone by now
                self._broken.clear()
                self._plan()
                while not self._is_over():
                    self._work()
                    self._listen(wait=0 if self._todo else TELL_EVERY if self._changed or self._stop_at else 1.0)
                    self._tell()
                self._cache.used([task.key for node in self.nodes.values() for task in node.tasks.values() if task.key])
        finally:
            for worker in self._pool.busy:  # only after an error in this file
                worker.kill()
                worker.task = None
        self._changed |= {node for node in self.nodes.values() if not node.finished}
        self._tell(last=True)
        self.state = self._result()
        self.seconds = round(time.perf_counter() - begin, 3)
        self.finished = _now()
        self._emit(RunFinished(state=self.state, seconds=self.seconds))

    def look_up(self, outdated: Callable[[], bool] = lambda: False, failed: Mapping[str, Task] | None = None) -> bool:
        """Instead of `execute()`: find the results that exist already. What would have to run is stale.

        `failed` holds the failures of earlier runs, because the cache keeps only results. A run tries them again.
        Returns False if nobody needs the answer any more.
        """
        self._only_look, self._known_failures = True, failed or {}
        self._plan()
        while self._todo:
            if outdated():
                return False
            self._decide(self._todo.popleft())
        return True

    def failures(self) -> dict[str, Task]:
        """By their key in the cache. Can be called from any thread."""
        nodes = [node for node in self.nodes.values() if node.count["failed"]]
        tasks = [task for node in nodes for task in list(node.tasks.values())]
        return {task.key: task for task in tasks if task.state == "failed" and task.key}

    def _is_over(self) -> bool:
        if self._stop_at is not None:
            return not self._pool.busy
        return not self._todo and all(node.finished for node in self.nodes.values())

    def _result(self) -> RunState:
        tasks = [task for node in self.nodes.values() for task in node.tasks.values()]
        if self._stop_at is not None:
            return "stopped"
        if any(task.state == "incomplete" for task in tasks):
            return "incomplete"
        return "failed" if any(task.state == "failed" and not task.accepted for task in tasks) else "done"

    # --- which tasks there are ---

    def _plan(self) -> None:
        """Make the tasks of every node whose items are known by now."""
        for node in self.nodes.values():
            if node.planned:
                continue
            for port, source in node.step.sources.items():
                if isinstance(source, Files) and (node.name, port) not in self.files:
                    self._plan_files(node.name, port, source)
            makers = {port: self._makers(node, port) for all in (False, True) for port in node.step.ports(all=all)}
            if None in makers.values():
                continue
            matched = match_step(node.step, makers.__getitem__, self.checked.several)
            known = self.checked.only is not None or self.checked.says("points_unused", node.name)
            if not known and (unused := unused_points(node.step, makers.__getitem__)):
                node.why |= dict.fromkeys(("done", "cached"), unused)
            everything = {
                port: [(maker, name) for name, maker in makers[port].items()] for port in node.step.ports(all=True)
            }
            for name in [*matched.items, *matched.alone]:
                node.tasks[name] = Task(node, name, len(node.tasks))
            node.planned = True
            self._changed.add(node)
            for name, partners in matched.items.items():
                task = node.tasks[name]
                task.inputs = dict.fromkeys(node.step.sources) | everything
                task.inputs |= {port: (makers[port][partner], partner) for port, partner in partners.items()}
                everyone = self._before(node) if node.step.info.story else ()  # also those that failed
                for maker in dict.fromkeys([*task.makers(), *everyone]):
                    if maker.state not in FINISHED:
                        maker.followers.append(task)
                        task.waiting += 1
                if not task.waiting:
                    self._todo.append(task)
            labels = {port.name: port.label for port in node.step.info.inputs}
            for name, ports in matched.alone.items():
                lacking = " and ".join(f'"{labels[port]}"' for port in ports)
                self._fail(node.tasks[name], f"{lacking} has no item called {name}.", "Items are matched by name.")

    def _plan_files(self, name: str, port: str, source: Files) -> None:
        node = self.files[name, port] = Node(name, None, model=source.model)
        for item in source.items:
            node.tasks[item] = Task(node, item, len(node.tasks))
        node.planned = True
        beside = files_beside(source.items.values())
        for item, path in sorted(source.items.items(), key=lambda entry: entry[0] != self._first):
            task, together = node.tasks[item], [path, *beside.get(path, [])]
            try:
                known = [self._cache.known_hash(each, read_again=self._only_look) for each in together]
                if all(known):
                    task.files = _files(together, known)
            except OSError as problem:
                self._hear((task, path, problem))
                continue
            if task.files:
                self._hear((task, path, None))
            elif self._only_look:  # a new file, so nothing was ever made from it
                self._finish(task, "stale")
            else:
                self._hashing.submit(self._hash, task, together)

    def _hash(self, task: Task, together: list[Path]) -> None:
        """On another thread, so whatever goes wrong here has to travel with the answer."""
        problem = None
        try:
            hashes = [self._cache.hash(each, cancelled=lambda: self._stop_at is not None) for each in together]
            task.files = _files(together, hashes)
        except Exception as error:
            problem = error
        self._pool.inbox.put((self, (task, together[0], problem)))

    def _before(self, node: Node) -> Iterator[Task]:
        """Every task of every node before this one. They are known when the items of this one are."""
        for name in before(self.checked.steps, node.name):
            yield from self.nodes[name].tasks.values()

    def _makers(self, node: Node, port: str) -> dict[str, Task] | None:
        """The names of the items that an input gets, and the task that makes each. None while they aren't known."""
        source = node.step.sources[port]
        if isinstance(source, Files):
            return self.files[node.name, port].tasks
        start = self.nodes[source.node]
        if not next(output.expands for output in start.step.info.outputs if output.name == source.output):
            return start.tasks if start.planned else None
        if not start.finished:
            return None
        makers: dict[str, Task] = {}
        for task in start.tasks.values():  # a lost task counts as one item, so that the nodes after it know about it
            makers |= dict.fromkeys(task.outputs[source.output] if task.outputs else [task.name], task)
        return makers

    # --- a task moves on ---

    def _work(self) -> None:
        """Look at the tasks whose inputs are there. Not for too long, so that a stop request is heard."""
        until = time.monotonic() + 0.05
        while self._todo and time.monotonic() < until:
            self._decide(self._todo.popleft())
        if self._stop_at is None:
            self._assign()
        elif time.monotonic() > self._stop_at:
            for worker in self._pool.busy:
                worker.kill()

    def _decide(self, task: Task) -> None:
        """All its inputs are finished: skip it, take the result from the cache, or let it wait for a worker."""
        step = task.node.step
        unread = next((maker for maker in task.makers() if maker.state == "failed" and maker.node.step is None), None)
        if unread:  # a file that can't be read is the fault of the node on which it was chosen
            self._fail(task, unread.message, unread.hint)
            return
        lost = [value[0] for value in task.inputs.values() if isinstance(value, tuple) and value[0].state in LOST]
        if lost:
            self._skip(task, lost)
            return
        for port, value in task.inputs.items():
            if isinstance(value, list) and not self._complete(task, port, value):
                return
        inputs = self._items(task)
        task.story = tell(self, task.node.name) if step.info.story else None
        task.key = key_of(step, settings_for(step, _names(task)), task.name, inputs, self.device(step), task.story)
        stored = self._cache.get(task.key, _artifacts(inputs))
        if stored:
            for level, text in stored.said:
                self._say(task, level, text)
            self._keep(task, stored, "cached")
        elif task.key in self._same:
            self._same[task.key].append(task)
        elif self._only_look:
            if known := self._known_failures.get(task.key):
                self._fail(task, known.message, known.hint, known.log)
            else:
                self._finish(task, "stale")
        elif step.pack.name in self._broken:
            self._fail(task, *self._broken[step.pack.name])
        elif self._stop_at is None:
            self._same[task.key] = []
            self._queue(task)

    def _complete(self, task: Task, port: str, items: list[tuple[Task, str]]) -> bool:
        """Is every item there? If not, did the user give up the others?"""
        missing = [(maker, name) for maker, name in items if maker.state in LOST]
        if not missing:
            return True
        if any(maker.state == "stale" for maker, _ in missing):
            self._finish(task, "stale")
            return False
        if len(missing) == len(items):
            self._skip(task, [maker for maker, _ in missing])
            return False
        names, given_up = [name for _, name in missing], self.continue_without
        if given_up is False or (given_up is not True and not set(names) <= set(given_up)):
            task.node.missing |= dict.fromkeys(names)
            verb = "is" if len(missing) == 1 else "are"
            self._finish(task, "incomplete", f"{len(missing)} of {len(items)} items {verb} missing: {listed(names)}.")
            return False
        task.inputs[port] = [pair for pair in items if pair[0].state not in LOST]
        task.left_out += names
        task.node.why |= dict.fromkeys(("done", "cached"), f"Made without {listed(names)}.")
        accepted = [maker for maker, _ in missing]
        while accepted:
            maker = accepted.pop()
            maker.accepted = True
            accepted += [before for before in maker.makers() if before.state in LOST and not before.accepted]
        return True

    def _skip(self, task: Task, lost: list[Task]) -> None:
        """Nothing can be made without these. Say where the trouble began, which may be several nodes before."""
        causes = [maker.because or maker for maker in lost if maker.state != "stale"]
        if not causes:
            self._finish(task, "stale")
            return
        task.because = next((cause for cause in causes if cause.state == "incomplete"), causes[0])
        title = task.because.node.step.title
        waits = task.because.state == "incomplete"
        self._finish(task, "skipped", f"Waits for {title}." if waits else f"Nothing arrived, because {title} failed.")

    def _keep(self, task: Task, stored: Stored, state: str) -> None:
        prefix = "" if task.name == ALL and not task.node.step.ports(all=False) else f"{task.name}/"
        for output in task.node.step.info.outputs:
            items = stored.outputs[output.name]
            names = [prefix + item.key for item in items] if output.expands else [task.name]
            task.outputs[output.name] = {
                name: Item(key=name, artifact=item.artifact) for name, item in zip(names, items, strict=True)
            }
        task.seconds = stored.seconds
        task.node.warned += task.warns
        self._finish(task, state)

    def _fail(self, task: Task, message: str, hint: str = "", log: str = "") -> None:
        task.message, task.hint, task.log = message, hint, log
        if task.node.step:
            self._emit(TaskFailed(node=task.node.name, key=task.name, message=message, hint=hint, log=log))
        self._finish(task, "failed", message if task.name in (ALL, *message.split()) else f"{task.name}: {message}")

    def _finish(self, task: Task, state: str, why: str = "") -> None:
        """`why` explains the state of the node. The first task that has something to say wins."""
        task.state = state
        task.node.count[state] += 1
        if why:
            task.node.why.setdefault(state, why)
        self._changed.add(task.node)
        for follower in task.followers:
            follower.waiting -= 1
            if not follower.waiting:
                self._todo.append(follower)
        task.followers = []
        self._todo += self._same.pop(task.key, ())
        step = task.node.step
        if step and task.node.finished and any(output.expands for output in step.info.outputs):
            self._plan()

    def _items(self, task: Task) -> dict[str, Item | list[Item] | list[Bundle] | None]:
        """What each input gets."""
        found: dict[str, Any] = {port.name: None for port in task.node.step.info.inputs}
        for name, value in task.inputs.items():
            if value is None:  # nothing is connected, or a muted node. Another wire may end at the same input
                continue
            source, port = task.node.step.sources[name], port_of(name)
            output = source.output if isinstance(source, Link) else "file"
            if not isinstance(value, list):
                found[port] = value[0].outputs[output][value[1]]
                continue
            items = [maker.outputs[output][item] for maker, item in value]
            if port == name:
                found[port] = items
            else:
                before = self.checked.steps[source.node]
                labels = {each.name: each.label for each in before.info.outputs}
                label = labels[output] if len(labels) > 1 else ""
                bundle = Bundle(node=source.node, output=output, title=before.title, label=label, items=items)
                found[port] = [*(found[port] or []), bundle]
        return found

    # --- workers ---

    def device(self, step: Step) -> Device:
        return "gpu" if step.info.device == "gpu" and self.gpu else "cpu"

    def _queue(self, task: Task) -> None:
        step = task.node.step
        lane = self._lanes.setdefault((step.pack.name, self.device(step), step.info.at_once > 0), [])
        watched = self._first is not None and f"{task.name}/".startswith(f"{self._first}/")
        # The deepest node first, so that the first results come early.
        heapq.heappush(lane, (not watched, -step.depth, task.index, task.node.order, task))

    def _assign(self) -> None:
        """Give waiting tasks to workers, the most urgent first."""
        while len(self._pool.busy) < self._pool.limit:
            lanes = sorted((lane for lane in self._lanes.items() if lane[1]), key=lambda lane: lane[1][0][:-1])
            for (_, device, large), lane in lanes:
                step = lane[0][-1].node.step
                most = min(self._pool.limit, step.info.at_once or self._pool.limit)
                if device == "gpu" and any(self.device(worker.task.node.step) == "gpu" for worker in self._pool.busy):
                    continue  # one at a time
                if large and self._large() >= most:
                    continue
                more = self._bad_starts[step.pack.name] < MOST_STARTS  # otherwise those that work have to be enough
                wanted = min(len(lane), most) if more else 0
                worker = self._pool.free(step.pack, step.info, wanted, on_gpu=device == "gpu")
                if worker:
                    self._start(heapq.heappop(lane)[-1], worker, on_gpu=device == "gpu")
                    break
            else:
                return

    def _large(self) -> int:
        """How many tasks are running that use all processors."""
        return sum(worker.task.node.step.info.at_once > 0 for worker in self._pool.busy)

    def _threads(self, step: Step) -> int:
        """For one more task of this node. The processors are divided among those that will run beside it."""
        waiting = {True: 0, False: 0}
        for (_, _, large), lane in self._lanes.items():
            waiting[large] += len(lane)
        if step.info.at_once:
            together = min(self._pool.limit, step.info.at_once, self._large() + 1 + waiting[True])
        else:
            together = min(self._pool.limit, len(self._pool.busy) + 1 + waiting[False])
        return max(1, (os.cpu_count() or 1) // together)

    def _start(self, task: Task, worker: Worker, on_gpu: bool) -> None:
        if on_gpu:
            if self._pool.on_gpu not in (None, worker):
                self._pool.on_gpu.send(Unload())
            self._pool.on_gpu = worker
        step, threads = task.node.step, self._threads(task.node.step)
        try:
            program = programs.place() if step.info.program else None
        except Trouble as problem:  # a wrong address in the settings of the computer
            self._fail(task, problem.message, problem.hint)
            return
        if step.info.at_once:
            worker.holds.add(step.info.id)
        task.state, task.folder, task.began, task.part = "running", self._cache.new_folder(task.key), False, 0.0
        task.said.clear()
        task.node.running += 1
        self._changed.add(task.node)
        worker.task = task
        worker.send(
            RunTask(
                task=task.key,
                function=step.info.function,
                key=task.name,
                params=settings_for(step, _names(task)),
                inputs=self._items(task),
                folder=str(task.folder),
                device=self.gpu if on_gpu else "cpu",
                threads=threads,
                story=task.story,
                program=program,
            )
        )

    def _listen(self, wait: float) -> None:
        """Wait for news, and handle everything that has arrived."""
        while True:
            try:
                sender, news = self._pool.inbox.get(timeout=wait) if wait else self._pool.inbox.get_nowait()
            except Empty:
                return
            wait = 0
            if sender is self:
                self._hear(news)
            elif sender in self._pool.workers:
                self._handle(sender, news)

    def _hear(self, news: Any) -> None:
        """A stop request, or a file whose hash is known now."""
        if news == "stop":
            if self._stop_at is None:
                self._stop_at = time.monotonic() + GRACE
                for worker in self._pool.busy:
                    worker.send(Cancel(task=worker.task.key))
            return
        task, path, problem = news
        if isinstance(problem, OSError):
            self._fail(task, f"Couldn't read {path.name}: {problem.strerror or problem}.")
            return
        if problem:  # not the fault of the file
            raise problem
        (_, content, _), *others = task.files
        card, place = task.node.model, str(path.absolute())
        if card:
            if content != card.file.sha256:
                message = f"The file of the model {card.name} is damaged, so it isn't used."
                self._fail(task, message, "Remove the model, and get it again.")
                return
            artifact = Artifact(id=f"model:{card.fingerprint}", type="Model", path=place, name=card.name, model=card)
        else:
            if others:
                content += "+" + hashlib.sha256(json.dumps(others).encode()).hexdigest()[:16]
            artifact = Artifact(id=f"file:{content}/{path.name}", type="File", path=place, name=path.name)
        task.outputs["file"] = {task.name: Item(key=task.name, artifact=artifact)}
        self._finish(task, "done")

    def _handle(self, worker: Worker, news: Any) -> None:
        task: Task | None = worker.task
        if isinstance(news, Ready):
            if news.protocol != PROTOCOL:
                self._give_up(worker.pack, "This pack was made for another version of Nodoscope.", "Update the pack.")
                worker.kill()
            worker.ready = True
        elif isinstance(news, Gone):
            self._pool.remove(worker)
            name = worker.pack.name
            self._bad_starts[name] = 0 if worker.ready else self._bad_starts[name] + 1
            if task:
                self._gone(task, news)
            elif self._bad_starts[name] >= MOST_STARTS and all(name != each.pack.name for each in self._pool.workers):
                self._give_up(worker.pack, f"The nodes of {name} don't start.", news.log)
        elif task is None or news.task != task.key:  # from a run that was stopped
            return
        elif isinstance(news, Started):
            task.began = True
        elif isinstance(news, Progress):
            task.part = min(1.0, max(0.0, news.done / news.total)) if news.total else 0.0
            self._emit(
                TaskProgress(node=task.node.name, key=task.name, done=news.done, total=news.total, text=news.text)
            )
        elif isinstance(news, Preview):
            self._emit(TaskPreview(node=task.node.name, key=task.name, path=news.path))
        elif isinstance(news, Say):
            self._say(task, news.level, news.text)
        else:
            worker.task = None
            task.node.running -= 1
            self._answer(task, news)

    def _answer(self, task: Task, news: Done | Failed) -> None:
        if isinstance(news, Failed):
            self._cache.discard(task.folder)
            if news.kind == "cancelled" and self._stop_at is not None:
                task.state = "waiting"
            else:
                self._fail(task, news.message, news.hint, news.traceback)
            return
        if set(news.outputs) != {output.name for output in task.node.step.info.outputs}:
            self._fail(task, "This node returned other results than it promised.", "Tell its author.")
            return
        inputs = _artifacts(self._items(task))
        try:
            stored = self._cache.put(
                task.key, task.node.step.info.id, task.folder, news.outputs, inputs, news.seconds, task.said
            )
        except Stranger as problem:
            name = Path(str(problem)).name
            hint = "Nodes write new files with File.new(). Tell the author of the node."
            self._fail(task, f"This node returned a file outside its folder: {name}.", hint)
            return
        except OSError as problem:
            self._fail(task, f"Couldn't keep the result: {problem.strerror or problem}.", "Is the disk full?")
            return
        if stored:
            self._keep(task, stored, "done")
        else:
            self._fail(task, "The result disappeared right after it was written.", "Is something cleaning the cache?")

    def _gone(self, task: Task, news: Gone) -> None:
        """The worker ended during a task."""
        task.node.running -= 1
        self._cache.discard(task.folder)
        task.tries += 1
        if self._stop_at is not None:
            task.state = "waiting"
        elif not task.began and task.tries < MOST_TRIES:
            task.state = "waiting"
            self._queue(task)
        else:
            log = news.log.rpartition("--- ")[2]  # its first line is the name of the task
            if news.code in OUT_OF_MEMORY:
                hint = "Most likely the memory ran out. Close other programs, or use smaller images."
            elif log.partition("\n")[2].strip():
                hint = "This is a mistake in the node. The other nodes go on. The log says where it happened."
            else:
                hint = "It gave no reason. Maybe another program ended it. If it happens again, tell the node's author."
            self._fail(task, f"{task.node.step.info.name} crashed.", hint, log)

    def _give_up(self, pack: Pack, message: str, hint: str) -> None:
        """No task of this pack can run."""
        self._broken[pack.name] = (message, hint)
        for (name, *_), lane in self._lanes.items():
            if name == pack.name:
                waiting = [entry[-1] for entry in lane]
                lane.clear()
                for task in waiting:
                    self._fail(task, message, hint)

    # --- telling others ---

    def _emit(self, event: Any) -> None:
        """It counts as the last one only when the listener is done. Until then, nobody may think that they know it."""
        news = Event(run=self.id, n=self.last_event + 1, at=_now(), event=event)
        self.events.append(news)
        if self._listener:
            self._listener(news)
        self.last_event = news.n

    def _say(self, task: Task, level: Any, text: str) -> None:
        if len(task.said) < MOST_LINES:
            task.said.append((level, text))
            self._emit(TaskSays(node=task.node.name, key=task.name, level=level, text=text))

    def _tell(self, last: bool = False) -> None:
        """Say how far each node is, but not for every single item."""
        now = time.monotonic()
        if now - self._looked >= LOOK_EVERY:
            self._looked = now
            self._changed |= {worker.task.node for worker in self._pool.busy}
        if not self._changed or (now - self._told < TELL_EVERY and not last):
            return
        self._told = now
        for node in sorted((node for node in self._changed if node.step), key=lambda node: node.order):
            self._measure(node, now)
            status = self._status(node, "waiting" if last and not node.finished else node.state)
            if status != node.told:
                node.told = status
                self._emit(status)
        self._changed.clear()

    def _measure(self, node: Node, now: float) -> None:
        """How much of the running tasks is done, and how long the node will still need."""
        node.parts = sum(worker.task.part for worker in self._pool.busy if worker.task.node is node)
        quick = sum(node.count[state] for state in ("cached", "skipped", "incomplete"))  # they need no time
        work = len(node.tasks) - quick
        node.left = None
        if node.planned and work and node.state == "running":
            left = node.pace.left((node.count.total() - quick + node.parts) / work, now)
            node.left = None if left is None else round(left)

    def _status(self, node: Node, state: NodeState) -> NodeChanged:
        count = node.count
        over = count.total() - count["stale"]
        return NodeChanged(
            node=node.name,
            state=state,
            done=count["done"] + count["cached"],
            total=len(node.tasks) if node.planned else None,
            cached=count["cached"],
            failed=count["failed"],
            skipped=count["skipped"] + count["incomplete"],
            warned=node.warned,
            share=round((over + node.parts) / len(node.tasks), 4) if node.tasks else float(node.planned),
            left=node.left if state == "running" else None,
            text=node.why.get(state, ""),
            missing=list(node.missing) if state == "incomplete" else [],
        )


def _files(together: list[Path], hashes: list[str]) -> list[tuple[str, str, int]]:
    return [(path.name, found, path.stat().st_size) for path, found in zip(together, hashes, strict=True)]


def _names(task: Task) -> dict[str, str]:
    """Which item each input gets."""
    return {port: value[1] for port, value in task.inputs.items() if isinstance(value, tuple)}


def _made(node: Node, output: str) -> Iterator[Item]:
    for task in node.tasks.values():
        yield from task.outputs.get(output, {}).values()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _artifacts(inputs: Mapping[str, Item | list[Item] | list[Bundle] | None]) -> list[Artifact]:
    found: list[Artifact] = []
    for value in inputs.values():
        for each in value if isinstance(value, list) else [value] if value else []:
            found += [item.artifact for item in (each.items if isinstance(each, Bundle) else [each])]
    return found


def key_of(
    step: Step,
    settings: dict[str, JsonValue],
    name: str,
    inputs: Mapping[str, Item | list[Item] | list[Bundle] | None],
    device: str,
    story: Story | None = None,
) -> str:
    """The name of a result in the cache. It covers everything that can change the result."""

    def short(value: Item | list[Item] | list[Bundle] | None) -> JsonValue:
        if not isinstance(value, list):
            return value and value.artifact.id
        if value and isinstance(value[0], Bundle):
            return [[each.title, each.node, each.output, short(each.items)] for each in value]
        return [[item.key, item.artifact.id] for item in value]

    parts = {
        "node": step.info.id,
        "version": step.info.version,
        "code": step.info.code,
        "libraries": step.pack.libraries,
        "params": settings,
        "item": name,
        "device": device,
        "inputs": {port: short(value) for port, value in inputs.items()},
    }
    if story:
        parts["story"] = story.model_dump(mode="json")
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
