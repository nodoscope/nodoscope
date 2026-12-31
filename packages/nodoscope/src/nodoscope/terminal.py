"""What the commands print. Words instead of symbols, because not every terminal can show symbols."""

from __future__ import annotations

import csv
import errno
import os
import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, DownloadColumn, Progress, TaskID, TextColumn
from rich.text import Text

from nodoscope.contracts import Event, NodeChanged, Problem, RunRecord
from nodoscope.contracts.run import TaskProgress
from nodoscope.engine.awake import awake
from nodoscope.engine.graph import ALL
from nodoscope.engine.scheduler import Run
from nodoscope.errors import Trouble

COLOURS = {"failed": "red", "incomplete": "red", "running": "cyan", "done": "green", "cached": "green"}
MOST = 5  # of one kind that are listed
#: They could move the cursor and write over other lines, and a title can come from a stranger
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def console() -> Console:
    """A new one each time, because tests replace the output. A file gets plain text, even if FORCE_COLOR is set."""
    screen = sys.stdout.isatty()
    if not screen and hasattr(sys.stdout, "reconfigure"):  # Windows gives files an encoding without ≥
        sys.stdout.reconfigure(encoding="utf-8")
    return Console(highlight=False, soft_wrap=True, force_terminal=screen)


def plain(text: str) -> str:
    return CONTROLS.sub("", text)


def say(text: str = "", style: str = "") -> None:
    out = console()
    try:
        out.print(Text(plain(text), style))
    except OSError as problem:
        if problem.errno != errno.EINVAL:
            raise
        out.on_broken_pipe()  # as with `| head`. Windows has another number for it, which rich doesn't know


def interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


@contextmanager
def explained() -> Iterator[None]:
    """Problems that the user can solve are shown without a traceback."""
    try:
        yield
    except Trouble as problem:
        say(problem.message, "red")
        if problem.hint:
            say(problem.hint)
        raise typer.Exit(2) from None


def several(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def show_problems(problems: Iterable[Problem]) -> None:
    for problem in problems:
        style = "red" if problem.level == "error" else "yellow"
        console().print(Text.assemble((f"{problem.level:<8}", style), plain(problem.message)))
        if problem.hint:
            say(f"        {problem.hint}")


class Board:
    """One line for each node. In a file, only the last state is written."""

    def __init__(self, titles: dict[str, str]) -> None:
        self._titles = titles
        self._lines: dict[str, TaskID] = {}
        self._states: dict[str, NodeChanged] = {}
        self._steps: dict[str, str] = {}  # what each node says about the item that it works on
        screen = console()
        self._progress = Progress(
            TextColumn("{task.description}", markup=False),
            *([BarColumn(bar_width=24)] if screen.is_terminal else []),
            TextColumn("{task.fields[count]}", justify="right", markup=False),
            TextColumn(" [{task.fields[colour]}]{task.fields[text]}"),
            console=screen,
        )

    def __enter__(self) -> Board:
        for name, title in self._titles.items():
            about = {"count": "", "text": "", "colour": "dim"}
            self._lines[name] = self._progress.add_task(plain(title), total=None, start=False, **about)
        self._progress.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._progress.stop()

    def hear(self, event: Event) -> None:
        news = event.event
        if isinstance(news, TaskProgress) and news.text != self._steps.get(news.node):
            self._steps[news.node] = news.text
        elif isinstance(news, NodeChanged):
            self._states[news.node] = news
        else:
            return
        if news.node in self._lines and news.node in self._states:
            self._draw(self._states[news.node], self._steps.get(news.node, ""))

    def _draw(self, news: NodeChanged, step: str) -> None:
        self._progress.start_task(self._lines[news.node])
        self._progress.update(
            self._lines[news.node],
            completed=news.share,
            total=1 if news.total is not None else None,
            count=f"{news.done} of {news.total}" if news.total is not None else "",
            text=escape(plain(_state(news, step))),
            colour=COLOURS.get(news.state, "dim"),
        )


def _state(news: NodeChanged, step: str) -> str:
    parts = [news.state] if news.state in ("running", "waiting", "muted") else []
    if news.state == "running" and news.total == 1 and step:
        parts = [step]
    if news.left is not None:
        parts.append(time_left(news.left))
    if news.cached:
        parts.append("from the cache" if news.cached == news.total else f"{news.cached} from the cache")
    if news.failed:
        parts.append(f"{news.failed} failed")
    if news.skipped:
        parts.append(f"{news.skipped} skipped")
    return ", ".join(parts) or "done"


def time_left(seconds: float) -> str:
    """Nobody can know it exactly, so it is rounded."""
    minutes = round(seconds / 60)
    if seconds < 60:
        return "less than a minute left"
    if minutes < 60:
        return f"about {minutes} min left"
    hours, minutes = divmod(5 * round(minutes / 5), 60)
    return f"about {hours} h {minutes} min left" if minutes else f"about {hours} h left"


def show_messages(run: Run) -> None:
    """Failures with what to do about them, and warnings. A few of each node."""
    for node in run.nodes.values():
        tasks = list(node.tasks.values())
        failed = [(_about(task.name, task.message), task.hint) for task in tasks if task.state == "failed"]
        said = [(_about(task.name, text), "") for task in tasks for level, text in task.said if level == "warning"]
        for texts, title, style in (
            (failed, f"{len(failed)} failed", "red"),
            (said, several(len(said), "warning"), "yellow"),
        ):
            if texts:
                say(f"\n{node.step.title}, {title}", style)
                shown = texts[:MOST]
                for (text, hint), (_, following) in zip(shown, [*shown[1:], ("", "")], strict=True):
                    say(f"  {text}")
                    if hint and hint != following:  # several with the same hint share it
                        say(f"    {hint}")
                if len(texts) > MOST:
                    say(f"  and {len(texts) - MOST} more")
        if node.state != "failed" and (why := node.why.get(node.state)):
            say(f"\n{node.step.title}", "yellow" if node.state in ("done", "cached") else "red")
            say(f"  {why}")


def _about(item: str, text: str) -> str:
    return text if item in text or item == ALL else f"{item}: {text}"


def show_results(record: RunRecord, folder: Path) -> None:
    single = [file for file in record.outputs if "/" not in file.name]
    for file in single:
        if file.name.endswith(".csv"):
            _show_one_row(folder / file.name)
    here = Path.cwd()
    say(f"\nResults in {os.path.relpath(folder, here) if folder.absolute().is_relative_to(here) else folder}")
    folders = Counter(file.name.partition("/")[0] for file in record.outputs if "/" in file.name)
    lines = {file.name: "" for file in single}
    lines |= {f"{name}/": several(count, "file") for name, count in folders.items()}
    lines["run.json"] = "how they were made"
    width = max(map(len, lines)) + 2
    for name, text in lines.items():
        say(f"  {name:<{width}}{text}".rstrip())


def _show_one_row(path: Path) -> None:
    """A table with a single row is a summary, so people want to see it at once. What isn't known is left out."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [row for _, row in zip(range(3), csv.reader(stream), strict=False)]
    if len(rows) == 2:
        say(f"\n{path.stem}", "bold")
        known = [(name, value) for name, value in zip(*rows, strict=True) if value]
        width = max((len(name) for name, _ in known), default=0) + 2
        for name, value in known:
            say(f"  {name:<{width}}{_short(value)}")


def _short(value: str) -> str:
    try:
        return value if value.lstrip("-").isdigit() else f"{float(value):.4g}"
    except ValueError:
        return value


@contextmanager
def download_bar(total: int) -> Iterator[Progress]:
    with awake(), Progress(BarColumn(), DownloadColumn(), console=console()) as progress:
        progress.add_task("", total=total)
        yield progress
