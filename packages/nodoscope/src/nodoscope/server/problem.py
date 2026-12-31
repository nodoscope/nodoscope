"""A text for whoever helps with a problem: what went wrong, the workflow, the logs, and what kind of computer it is.

The user sends it to somebody else. Messages and logs can hold folders, and so the name of the user. That is why all of
the text goes through `Folders`, which leaves only the last part of every path.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from nodoscope import doctor, system
from nodoscope.contracts import write_workflow
from nodoscope.contracts.api import RunInfo
from nodoscope.engine import Run
from nodoscope.engine.results import plain_flow
from nodoscope.engine.scheduler import Task
from nodoscope.engine.share import Folders

RUNS, ITEMS = 10, 3  # the last runs, and items of each node with a problem
ENTRIES, FIRST, LAST = 6, 10, 30  # the last ones of a log, and lines of each
ENTRY = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")  # how one begins in the log of the server
RECENT = 2 * 24 * 3600  # seconds. What an older log says has nothing to do with the problem

INTRODUCTION = """\
A problem with Nodoscope

What did you want to do, and what happened instead? Please write it here:



This text is for whoever helps you. It says what went wrong, in which workflow, and what kind of computer you have.
It has no images and no folders, but the names of your files and what is written in the workflow. Read it before you
send it."""

SETTINGS = "The workflow as text. Copy it from the first bracket to the last one, and paste it on the canvas."


def problem_report(
    *, home: Path, started: Path, version: str, browser: str, runs: list[RunInfo], shown: Run | None, works: Run | None
) -> str:
    """`shown`: what the page knows about the workflow on the screen. `works`: the run that hasn't finished yet."""
    known = [run for run in (shown, works) if run]
    parts = [
        INTRODUCTION,
        _part("The workflow", lambda: _nodes(shown) if shown else ["There is none on the page."]),
        *([_part("The run that is working now", lambda: _nodes(works))] if works else []),
        _part("The last runs", lambda: _runs(runs[:RUNS])),
        _part("The computer", lambda: _computer(home, version, browser)),
        *(_part(path.name, lambda path=path: _end(path)) for path in sorted((home / "logs").glob("*.log"))),
    ]
    folders = Folders([home, started, Path.home(), *(folder for run in known for folder in run.folders)])
    text = folders.hide("\n\n\n".join(part for part in parts if part))
    # Its folders are hidden already, and a second time could change what the user has written in a note.
    return "\n\n\n".join([text, *([_part(SETTINGS, lambda: [write_workflow(plain_flow(shown))])] if shown else [])])


def _part(title: str, tell: Callable[[], Iterable[str]]) -> str:
    """Nothing if there is nothing to tell. A part that fails must not take the others with it: something is broken."""
    try:
        lines = list(tell())
    except Exception as problem:
        lines = [f"This part is missing: {type(problem).__name__}: {problem}"]
    return "\n".join([title, "-" * len(title), *lines]) if lines else ""


def _nodes(run: Run) -> Iterator[str]:
    checked = run.checked
    for problem in checked.problems:
        where = f" at {problem.node}" if problem.node else ""
        yield f"{problem.level}{where}: {problem.message} {problem.hint}".rstrip()
    for status in run.statuses():
        use = checked.workflow.nodes[status.node]
        numbers = {name: getattr(status, name) for name in ("done", "failed", "skipped", "warned")}
        told = [f"{number} {name}" for name, number in numbers.items() if number]
        yield f"{status.state:11} {status.node} ({use.type} {use.version}): {', '.join(told)}".rstrip(": ")
        node = run.nodes.get(status.node)
        tasks = list(node.tasks.values()) if node else []
        failed = [task for task in tasks if task.state == "failed"]
        if status.text and not failed:  # otherwise, it repeats one of these
            yield f"    {status.text}"
        for task in failed[:ITEMS]:
            yield from _failure(task)
        for task in [task for task in tasks if task.warns][:ITEMS]:
            yield from (f"    {task.name}: {text}" for level, text in task.said if level == "warning")


def _failure(task: Task) -> Iterator[str]:
    yield f"    {task.name}: {task.message} {task.hint}".rstrip()
    yield from (f"        {line}" for line in _shorter(task.log.splitlines()))


def _runs(runs: list[RunInfo]) -> Iterator[str]:
    for run in runs:
        seconds = "" if run.seconds is None else f", {run.seconds:.1f} s"
        quiet = ", to show chosen files" if run.quiet else ""
        name = run.name or "without a name"
        yield f"{_when(run.created)}  {name}: {run.state}{seconds}{quiet}. {run.message}".rstrip()


def _when(time: str) -> str:
    """As the logs write it: the time of this computer."""
    return f"{datetime.fromisoformat(time).astimezone():%Y-%m-%d %H:%M:%S}"


def _computer(home: Path, version: str, browser: str) -> Iterator[str]:
    now = datetime.now(UTC).astimezone()
    yield f"Time           {now:%Y-%m-%d %H:%M:%S}, UTC {now:%z}"
    yield f"Nodoscope      {version}"
    yield f"System         {system.system()}, {system.processor()}"
    yield f"Browser        {browser}"
    for check in doctor.run_checks(home):
        yield f"{check.name:14} {check.found}{'' if check.status == 'ok' else f' ({check.status})'}"


def _end(log: Path) -> Iterator[str]:
    """What the server wrote last, or the last lines of a process that writes what the nodes print."""
    if time.time() - log.stat().st_mtime > RECENT:
        return
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    begins = [n for n, line in enumerate(lines) if ENTRY.match(line)][-ENTRIES:]
    for begin, end in pairwise([*(begins or [max(0, len(lines) - LAST)]), len(lines)]):
        yield from _shorter(lines[begin:end])


def _shorter(lines: list[str]) -> list[str]:
    """What went wrong is in the first line or in the last one, and where it happened is near by."""
    return lines if len(lines) <= FIRST + LAST else [*lines[:FIRST], "    …", *lines[-LAST:]]
