"""What the routes do: looks at workflows, the queue of runs, and their results.

Runs wait in a queue and work one after the other on a thread of their own. A look asks the cache what is there already.
The editor sends one after every change, so a newer look ends the older one of the same page.
"""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from queue import SimpleQueue

from pydantic import ValidationError

from nodoscope import system
from nodoscope.contracts import Artifact, Event, NodeChanged, RunFinished, RunRecord, TaskPreview, Workflow
from nodoscope.contracts.api import (
    CheckRequest,
    CheckResult,
    FlowRequest,
    Handover,
    Hello,
    ItemList,
    ItemView,
    Library,
    ModelTrial,
    OpenedWorkflow,
    RunInfo,
    RunNews,
    RunRequest,
    RunsChanged,
    RunView,
    SavedResults,
    SaveRequest,
    SystemInfo,
    TryModel,
)
from nodoscope.contracts.base import Contract
from nodoscope.engine import Engine, Run
from nodoscope.engine.carry import copy_with_workflow
from nodoscope.engine.graph import ACCEPTS
from nodoscope.engine.results import describe, file_name, new_folder, save
from nodoscope.engine.samples import SAMPLES, is_there, needed
from nodoscope.engine.scheduler import Task
from nodoscope.engine.story import needs_program
from nodoscope.errors import Trouble
from nodoscope.server.errors import Busy, CannotRun, Gone, Outdated
from nodoscope.server.flows import write_whole
from nodoscope.server.hub import Hub
from nodoscope.server.items import Results, Shelf, list_items, view_item
from nodoscope.server.problem import problem_report
from nodoscope.server.stock import Stock
from nodoscope.view.client import View, drawing_version

IN_MEMORY = 4  # finished runs whose results can be shown at once. The cache has the others
LOOKS = 24  # of all pages. One of 1,000 images and 7 nodes takes 6 MB
REPLACED = 2  # looks of a page that stay after a newer one: it may have asked about them already
HISTORY = 100
HANDOVERS = 20

log = logging.getLogger("nodoscope.server")


class Remembered(Contract):
    """A run in the history. It stays on this computer, so it may hold folders."""

    info: RunInfo
    workflow: Workflow
    folder: str


@dataclass
class Job:
    """A run, from the moment when the user asked for it."""

    info: RunInfo
    workflow: Workflow
    folder: Path
    run: Run | None = None  # None: forgotten, or from an earlier start of the server

    @property
    def open(self) -> bool:
        return self.info.state in ("queued", "running")


class Service:
    def __init__(self, engine: Engine, view: View, hub: Hub, home: Path, started: Path, version: str) -> None:
        self.engine, self.view, self.hub, self.home, self.started = engine, view, hub, home, started
        self.version, self.pictures = version, drawing_version()
        self._lock = threading.RLock()
        self._jobs: OrderedDict[str, Job] = OrderedDict()  # oldest first
        self._queue: SimpleQueue[Job | None] = SimpleQueue()
        self._current: Job | None = None
        self._looks: OrderedDict[str, Results] = OrderedDict()
        self._newest: OrderedDict[str, int] = OrderedDict()  # by client, the number of its newest check
        self._shelf = Shelf()
        self._handovers: OrderedDict[str, Handover] = OrderedDict()
        #: Ends the server. Only if it has no window, because nobody else could end that one.
        self.leave: Callable[[], None] | None = None
        self.stock = Stock(engine, hub, view, home / "incoming")
        self._worker = threading.Thread(target=self._work, name="runs", daemon=True)
        self._recall()

    def start(self) -> None:
        shutil.rmtree(self.home / "incoming", ignore_errors=True)  # what nobody has finished before the last stop
        self._worker.start()
        self.view.warm_up()

    def close(self) -> None:
        """Stops the run that works now. What is finished stays in the cache."""
        with self._lock:
            jobs = [job for job in self._jobs.values() if job.open]
        for job in jobs:
            self._stop(job)
        self._queue.put(None)
        if self._worker.is_alive():
            self._worker.join(8)
        self.view.close()
        self.engine.close()

    def needed(self) -> str:
        """Why the server has to go on. Empty if nobody would miss it."""
        with self._lock:
            works = any(job.open for job in self._jobs.values())
        if works:
            return "It is still running a workflow."
        if self.stock.busy:
            return "It is still downloading or installing something."
        return "The editor is open in a browser." if self.hub.pages else ""

    def end(self) -> None:
        """For the program that has started the server. A person ends it in its window."""
        why = self.needed() if self.leave else "It has a window. Whoever has opened that can end it there."
        if why or self.leave is None:
            raise Busy(f"Nodoscope goes on. {why}")
        self.leave()

    # --- looks ---

    def library(self, manual: dict[str, str]) -> Library:
        groups = self.engine.packs.by_category()
        nodes = [info for group in groups.values() for info in group]
        return Library(categories=list(groups), nodes=nodes, accepts=ACCEPTS, manual=manual)

    def folder_of(self, request: FlowRequest) -> Path:
        return Path(request.folder) if request.folder else self.started

    def check(self, request: CheckRequest) -> CheckResult:
        client, number = request.client, request.number
        with self._lock:
            newest = self._newest.pop(client, 0)
            number = number or newest + 1
            self._newest[client] = max(newest, number)
            if len(self._newest) > 100:
                self._newest.popitem(last=False)

        def outdated() -> bool:
            return bool(client) and self._newest.get(client, number) > number

        checked = self.engine.check(request.workflow, self.folder_of(request), request.only)
        look = self.engine.run(checked, partial=True, continue_without=request.continue_without)
        if outdated() or not look.look_up(outdated, self._failures()):
            raise Outdated("There is a newer check.")
        name = f"look-{secrets.token_hex(6)}"
        results = Results(look, client, [found for each in request.after if (found := self._find(each))])
        with self._lock:
            if outdated():  # it would remove the results of the newer one
                raise Outdated("There is a newer check.")
            old = [key for key, each in self._looks.items() if client and each.client == client]
            for key in set(old[:-REPLACED]) - set(request.after):
                del self._looks[key]
            self._looks[name] = results
            while len(self._looks) > LOOKS:
                self._looks.popitem(last=False)
        nodes = look.statuses()
        samples = [name for name in needed(request.workflow) if name in SAMPLES]
        return CheckResult(
            results=name,
            problems=checked.problems,
            nodes=nodes,
            samples=[name for name in samples if not is_there(name, self.engine.samples)],
            models=checked.missing_models,
            computers=checked.computers,
            programs=_programs(look, nodes),
        )

    def _failures(self) -> dict[str, Task]:
        """Of the runs in memory. A newer one wins."""
        with self._lock:
            runs = [job.run for job in self._jobs.values() if job.run]
        return {key: task for run in runs for key, task in run.failures().items()}

    # --- runs ---

    def run(self, request: RunRequest) -> RunInfo:
        folder = self.folder_of(request)
        checked = self.engine.check(request.workflow, folder, request.only)
        if not checked.steps:
            first = next(problem for problem in checked.problems if problem.level == "error")
            raise CannotRun(first.message, first.hint)
        run = self.engine.run(
            checked,
            partial=True,
            continue_without=request.continue_without,
            first=request.first,
            listener=self._hear,
        )
        flow, quiet = request.workflow, request.quiet
        info = RunInfo(id=run.id, name=flow.name, state="queued", created=_now(), only=request.only, quiet=quiet)
        job = Job(info, flow, folder, run)
        with self._lock:
            self._jobs[run.id] = job
        self._queue.put(job)
        self._tell_runs()
        return info

    def stop(self, name: str) -> RunInfo:
        job = self._job(name)
        if job.open:
            self._stop(job)
        return job.info

    def _stop(self, job: Job) -> None:
        with self._lock:
            waiting = job.info.state == "queued"
            if waiting:  # nothing has happened yet, so nobody needs to remember it
                self._change(job, state="stopped")
                del self._jobs[job.info.id]
        if waiting:
            self._tell_runs()
        elif job.run:
            job.run.stop()

    def _work(self) -> None:
        """The thread of the runs."""
        try:  # starting a worker takes a second, so do it before the first run
            for pack in list(self.engine.packs)[:1]:
                self.engine.pool.free(pack)
        except Exception:  # without this thread, no run would ever begin
            log.exception("No worker could be started early")
        while (job := self._queue.get()) is not None:
            with self._lock:
                if job.info.state != "queued":  # stopped while it was waiting
                    continue
                self._current = job
                self._change(job, state="running")
            self._tell_runs()
            try:
                job.run.execute()
            except Exception as problem:
                log.exception("The run %s ended with a mistake in Nodoscope", job.info.id)
                text = f"A mistake in Nodoscope ended this run: {type(problem).__name__}: {problem}"
                self._finish(job, state="failed", message=text)
            self._tell_runs()

    def _finish(self, job: Job, **changes: object) -> None:
        """Before any page hears of it, because a page may save the results at once."""
        info = job.info.model_copy(update=changes)
        if not info.quiet:
            self._remember(job, info)
        with self._lock:
            job.info = info
            over = [each for each in self._jobs.values() if each.run and not each.open]
            for old in [each for each in over if each.info.quiet == info.quiet][:-IN_MEMORY]:
                old.run = None
                if old.info.quiet:  # nobody can open it again, so without its results it is of no use
                    del self._jobs[old.info.id]
            for old in [each for each in self._jobs.values() if not each.open][:-HISTORY]:
                del self._jobs[old.info.id]

    def _change(self, job: Job, **changes: object) -> None:
        job.info = job.info.model_copy(update=changes)

    def _hear(self, event: Event) -> None:
        """On the thread of the runs."""
        about = event.event
        if isinstance(about, RunFinished) and self._current:
            self._finish(self._current, state=about.state, seconds=about.seconds)
        if isinstance(about, TaskPreview):  # a page gets an id instead of a path
            picture = Artifact(id=f"preview:{secrets.token_hex(8)}", type="File", path=about.path, name="preview")
            about = about.model_copy(update={"path": self._shelf.put(picture)})
            event = event.model_copy(update={"event": about})
        self.hub.tell(RunNews(event=event))

    def _tell_runs(self) -> None:
        with self._lock:  # otherwise a slow thread could be the last one, with an older list
            self.hub.tell(RunsChanged(runs=self.runs()))

    def runs(self) -> list[RunInfo]:
        """The newest first."""
        with self._lock:
            return [job.info for job in reversed(self._jobs.values())]

    def hello(self) -> Hello:
        with self._lock:
            current = self._current
        view = self._view(current) if current and current.run else None
        return Hello(version=self.version, pictures=self.pictures, runs=self.runs(), current=view)

    def view_run(self, name: str) -> RunView:
        return self._view(self._job(name))

    def _view(self, job: Job) -> RunView:
        run = job.run
        # First the number, then the states: an event that arrives in between is told twice, but never lost.
        last = run.last_event if run else 0
        return RunView(info=job.info, nodes=run.statuses() if run else [], n=last)

    def events(self, name: str, after: int) -> list[Event]:
        run = self._job(name).run
        return [event for event in list(run.events) if event.n > after] if run else []

    def _job(self, name: str) -> Job:
        with self._lock:
            job = self._jobs.get(name)
        if job is None:
            raise Gone("This run isn't in the history any more.")
        return job

    # --- the history ---

    def _file(self, name: str) -> Path:
        return self.home / "history" / f"{name}.json"

    def _remember(self, job: Job, info: RunInfo) -> None:
        entry = Remembered(info=info, workflow=job.workflow, folder=str(job.folder))
        path = self._file(info.id)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_whole(path, entry.model_dump_json(by_alias=True, exclude_defaults=True))
            for old in sorted(path.parent.glob("*.json"))[:-HISTORY]:
                old.unlink(missing_ok=True)
        except OSError:
            log.exception("The history couldn't be written")

    def _recall(self) -> None:
        for path in sorted((self.home / "history").glob("*.json"))[-HISTORY:]:
            try:
                entry = Remembered.model_validate_json(path.read_bytes())
            except (OSError, ValidationError):  # from another version
                continue
            self._jobs[entry.info.id] = Job(entry.info, entry.workflow, Path(entry.folder))

    def record(self, name: str) -> RunRecord:
        """What the results folder would say about it. Without the files, which nobody has saved yet."""
        if self._job(name).open:
            raise Trouble("This run is still working.", "Ask again when it has finished.")
        return describe(self.results(name).run)

    def workflow_of(self, name: str) -> OpenedWorkflow:
        job = self._job(name)
        return OpenedWorkflow(workflow=job.workflow, path=None, folder=str(job.folder))

    # --- what other programs have ready for a page ---

    def hand_over(self, handover: Handover) -> str:
        name = secrets.token_hex(8)
        with self._lock:
            self._handovers[name] = handover
            while len(self._handovers) > HANDOVERS:
                self._handovers.popitem(last=False)
        return name

    def handover(self, name: str) -> Handover:
        with self._lock:
            found = self._handovers.get(name)
        if found is None:
            raise Gone("This workflow isn't in memory any more.", "Ask for it again where the link came from.")
        return found

    # --- results ---

    def _find(self, name: str) -> Results | None:
        """A look, or a run."""
        with self._lock:
            look, job = self._looks.get(name), self._jobs.get(name)
        return look or (Results(job.run) if job and job.run else None)

    def results(self, name: str) -> Results:
        found = self._find(name)
        if found is None:
            raise Gone("These results aren't in memory any more.", "Check or run the workflow again.")
        return found

    def view_item(self, name: str, key: str | None) -> ItemView:
        return view_item(self.results(name), key, self._shelf)

    def list_items(self, name: str, node: str) -> ItemList:
        run = self.results(name).run
        if node not in run.nodes:
            raise Gone(f'These results have no node "{node}".')
        return list_items(run, run.nodes[node])

    def artifact(self, name: str) -> Artifact:
        found = self._shelf.get(name)
        if found is None:
            raise Gone("This result isn't in memory any more.", "Check or run the workflow again.")
        return found

    def page(self, name: str) -> Path:
        """A web page that a node has made. guard.py says what it may do in the browser."""
        found = self.artifact(name)
        path = Path(found.path)
        if found.type != "File" or path.suffix.lower() not in (".html", ".htm"):
            raise Trouble(f"{found.name or 'This result'} is no web page.")
        if not path.is_file():
            raise Gone(f"{found.name} isn't in the cache any more.", "Run it again.")
        return path

    def export(self, name: str, node: str, artifact: str) -> Path:
        """A copy of one file that carries its workflow, in a folder of its own. Whoever sends it deletes the folder."""
        results = self.results(name)
        found = results.find(node, artifact)
        if found is None:
            raise Gone("This result isn't in memory any more.", "Check or run the workflow again.")
        item, flow = found
        folder = self.home / "outgoing" / secrets.token_hex(8)
        folder.mkdir(parents=True)
        target = folder / file_name(results.run.nodes[node], item).name
        try:
            copy_with_workflow(Path(item.artifact.path), target, flow)
        except OSError as problem:
            shutil.rmtree(folder, ignore_errors=True)
            raise Gone(f"{item.artifact.name} can't be read: {problem.strerror or problem}.", "Run it again.") from None
        return target

    def save(self, name: str, request: SaveRequest) -> SavedResults:
        job = self._job(name)
        if job.open:
            raise Trouble("This run is still working.", "Save its results when it has finished.")
        if job.info.state in ("stopped", "incomplete"):
            raise Trouble("This run isn't complete, so there is nothing to save yet.", "Run it to the end first.")
        run = self.results(name).run
        name = job.info.name or "workflow"
        folder = job.folder / Path(request.folder).expanduser() if request.folder else new_folder(job.folder, name)
        self.engine.computers.check(folder, job.folder)
        record = save(run, folder, replace=request.replace)
        self._change(job, saved=str(folder), quiet=False)  # from now on, it is worth remembering
        self._remember(job, job.info)
        self._tell_runs()
        return SavedResults(folder=str(folder), files=[file.name for file in record.outputs])

    # --- this computer ---

    def system(self) -> SystemInfo:
        return SystemInfo(
            system=system.describe(self.engine.gpu),
            workers=self.engine.pool.limit,
            cache_bytes=self.engine.cache.size(),
            cache_limit=self.engine.cache.limit,
            folder=str(self.started),
        )

    def problem_report(self, results: str, browser: str) -> str:
        """For whoever helps the user. `results`: the check or the run that the page shows. Otherwise the newest."""
        with self._lock:
            newest = next(reversed(self._looks.values()), None)
            works = self._current.run if self._current and self._current.open else None
        shown = self._find(results) or newest
        return problem_report(
            home=self.home,
            started=self.started,
            version=self.version,
            browser=browser,
            runs=self.runs(),
            shown=shown and shown.run,
            works=works,
        )

    async def show(self, do: str, artifact: str, /, **values: object) -> tuple[str, bytes]:
        """Something for the eye, made by the view process."""
        return await self.view.ask(do, artifact=self.artifact(artifact).model_dump(mode="json"), **values)

    async def try_model(self, request: TryModel) -> ModelTrial:
        """What a network finds in a file of the user, or in an image that a node has made."""
        image = self.artifact(request.artifact) if request.artifact else request.file
        if not image:
            raise Trouble("There is no image to look at.", "Choose one.")
        if isinstance(image, str):
            self.engine.computers.check(Path(image))
        return await self.stock.try_model(request, image)


def _programs(look: Run, nodes: list[NodeChanged]) -> list[str]:
    """What the nodes that have something to do will need. None of them is bypassed."""
    checked, found = look.checked, set()
    waiting = {problem.node for problem in checked.problems if problem.code == "files"}  # nothing is chosen there
    waiting = {wire.to[0] for wire in checked.workflow.wires if wire.from_[0] in waiting}
    for node in nodes:
        if node.state in ("cached", "muted", "open") or node.node not in checked.known:
            continue
        program = checked.known[node.node][1].program
        if program and (needs_program(look.nodes[node.node]) if node.node in look.nodes else node.node not in waiting):
            found.add(program)
    return sorted(found)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")
