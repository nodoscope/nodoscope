"""What one call of a tool works with: the server, its nodes, and the workflow that the assistant means."""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from difflib import get_close_matches
from functools import cached_property
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from nodoscope.about import short
from nodoscope.assistant import added, texts, written
from nodoscope.contracts import NodeInfo, RunRecord, Workflow
from nodoscope.contracts.api import (
    CheckRequest,
    CheckResult,
    ItemList,
    ItemView,
    Library,
    ModelInfo,
    OpenedWorkflow,
    ProgramInfo,
    ResultItem,
    RowsPage,
    RunInfo,
    RunRequest,
    RunView,
    SavedResults,
    SaveRequest,
    TemplateInfo,
)
from nodoscope.engine.computers import Computers, FarAway
from nodoscope.engine.graph import listed
from nodoscope.engine.home import home
from nodoscope.engine.samples import PREFIX
from nodoscope.errors import Trouble
from nodoscope.server.client import Client, Refused
from nodoscope.settings import MODES, called, change, flat, settings_of
from nodoscope.templates import ENDING

RUN = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")
OWN = "own/"  # templates for somebody's own images
TRUTH = re.compile(r"\s*truth(\.(source|files?|path|labels))?\s*")  # a sample has a node with this name
MOST_FILES = 20

#: The server ends the older one of two checks with the same name, so they go one after the other.
_checking = threading.Lock()


@dataclass(frozen=True)
class Found:
    """A workflow, however the assistant has named it."""

    flow: Workflow
    folder: Path  # where relative paths in it begin
    name: str
    path: str | None = None  # its own file
    changed: bool = False  # not as it is there
    said: str = ""  # what the settings have done besides what they say


def _words(text: str) -> set[str]:
    return {*re.findall(r"[^\W_]+", text.casefold())}


def _apart(settings: dict[str, JsonValue], name: str, said: JsonValue) -> JsonValue:
    """This has a parameter of its own, but it often comes as a setting, such as scale.pixel_size."""
    found = [settings.pop(place) for place in [*settings] if place.rpartition(".")[2].strip() == name]
    return said or next(filter(None, found), "")


class Desk:
    def __init__(self, client: Client, here: Path) -> None:
        """`here`: where the assistant works, so where its relative paths begin."""
        self.client, self.here = client, here
        self._templates: dict[bool, list[TemplateInfo]] = {}
        self._computers = Computers(home())
        self._computers.name(here)  # the user works there

    def path(self, text: str) -> Path:
        """Raises `FarAway` for one on a computer that the user hasn't named, before anything looks there. A text that
        an assistant has read somewhere can ask it to use such a path, and the path itself could tell a secret."""
        path = self.here / Path(text.strip()).expanduser()
        self._computers.check(path)
        return path

    # --- nodes and workflows ---

    @cached_property
    def library(self) -> Library:
        return self.client.read(Library, "GET", "nodes")

    @cached_property
    def nodes(self) -> dict[str, NodeInfo]:
        return {info.id: info for info in self.library.nodes}

    def node(self, wanted: str) -> NodeInfo:
        """By its id, with or without the pack, or by its name in the editor."""
        text = wanted.strip().casefold()
        names = {name: info for info in self.library.nodes
                 for name in (info.id, info.id.partition(".")[2], info.name.casefold())}  # fmt: skip
        if text in names:
            return names[text]
        close = "".join(f'Do you mean "{name}"? ' for name in get_close_matches(text, names, 1))
        raise Trouble(f'There is no node "{wanted}".', f"{close}explain_node without a name lists all of them.")

    def similar(self, wanted: str) -> list[NodeInfo]:
        """Those with all these words in their names, or else in the sentence that says what they do. A workflow often
        calls Set scale only scale, and Draw regions by hand is where its plots come from."""
        words = _words(wanted)
        for text in (lambda info: info.name, short):
            if found := [info for info in self.library.nodes if words and words <= _words(text(info))]:
                return found
        return []

    def models(self) -> list[ModelInfo]:
        return self.client.read(list[ModelInfo], "GET", "models")

    def templates(self, own: bool) -> list[TemplateInfo]:
        if own not in self._templates:
            self._templates[own] = self.client.read(list[TemplateInfo], "GET", "templates", own=own)
        return self._templates[own]

    def files(self) -> list[str]:
        """Workflows in the folder where the assistant works."""
        try:
            return sorted(path.name for path in self.here.glob(f"*{ENDING}"))[:MOST_FILES]
        except OSError:
            return []

    def open(
        self,
        text: str,
        settings: Mapping[str, JsonValue] | None = None,
        pixel_size: JsonValue = "",
        ground_truth: JsonValue = "",
    ) -> Found:
        """What the assistant means by this text, with its changes."""
        found, settings = self._named(text.strip(), dict(settings or {}))
        find, settings = self.nodes.get, flat(settings)
        size = _apart(settings, "pixel_size", pixel_size)
        truth = _apart(settings, "ground_truth", ground_truth)
        if "truth" not in found.flow.nodes:
            named = [settings.pop(place) for place in [*settings] if TRUTH.fullmatch(place)]
            truth = truth or next((value for value in named if value not in MODES), "")
        # What is about the nodes that come with the ground truth has to wait for them.
        waits = [place for place in settings if truth and place.partition(".")[0].strip() in added.NAMES]
        later = {place: settings.pop(place) for place in waits}
        flow = change(found.flow, find, settings, self.here)
        said = texts.switched_on(found.flow, flow, self.nodes)
        if truth:
            for each in truth if isinstance(truth, list) else [truth]:
                self.path(str(each))
            flow = change(added.with_ground_truth(flow, truth, self.here, find), find, later, self.here)
        if size:
            flow = added.with_pixel_size(flow, str(size), find)
        return replace(found, flow=flow, changed=found.changed or flow != found.flow, said=said)

    def _named(self, text: str, settings: dict[str, JsonValue]) -> tuple[Found, dict[str, JsonValue]]:
        """The workflow as it is there, or as the assistant has written it, and the settings that are left to change."""
        if text.startswith("{"):
            new = written.read(text, self.node, self.nodes.get)
            base = self.open(new.start) if new.start else Found(Workflow(), self.here, new.flow.name or "this workflow")
            found, settings = self._join(base, new), new.settings | settings
        elif RUN.fullmatch(text):
            found = self._found(text, f"runs/{text}/workflow")
        elif text and (path := self.path(text)).is_file():
            found = self._found(text, "workflow", path=os.path.abspath(path))
        else:
            found = self._template(text)
        # Some models write a whole node here. It takes the place of the one with this name.
        others = {place: use for place, use in settings.items() if isinstance(use, dict) and "type" in use}
        if others:
            nodes = {called(found.flow, self.nodes.get, place) or place: use for place, use in others.items()}
            new = written.read(json.dumps({"nodes": nodes}), self.node, self.nodes.get)
            settings = new.settings | {place: value for place, value in settings.items() if place not in others}
            found = self._join(found, new)
        return found, settings

    def _join(self, found: Found, new: written.Written) -> Found:
        return replace(found, flow=written.join(found.flow, new, self.nodes.get), changed=True)

    def _found(self, name: str, route: str, **query: Any) -> Found:
        opened = self.client.read(OpenedWorkflow, "GET", route, **query)
        return Found(opened.workflow, Path(opened.folder) if opened.folder else self.here, name, opened.path)

    def _template(self, text: str) -> Found:
        own = text.startswith(OWN)
        known = [each.id for each in self.templates(own)]
        if (name := text.removeprefix(OWN)) in known:
            return self._found(text, f"templates/{name}", own=own)
        every = [f"{OWN if own else ''}{each}" for each in known]
        every += [f"{'' if own else OWN}{each.id}" for each in self.templates(not own)]
        raise Trouble(
            f'There is no file, no run and no template "{text}".' if text else "Which workflow?",
            f"Templates: {', '.join(every)}. Files are looked for in {self.here}.",
        )

    def to_choose(self, flow: Workflow) -> list[str]:
        """Settings with files and models that somebody has to choose, or nothing can run."""
        wired = {wire.to for wire in flow.wires}
        return [
            f"{name}.{port.name}"
            for name, use in flow.nodes.items()
            if use.mode == "run" and (info := self.nodes.get(use.type))
            for port in info.inputs
            if port in settings_of(info) and not port.optional
            if not use.params.get(port.name) and (name, port.name) not in wired
        ]

    def chosen(self, flow: Workflow) -> list[str]:
        """Settings in which files are chosen."""
        return [
            f"{name}.{port.name}"
            for name, use in flow.nodes.items()
            if (info := self.nodes.get(use.type))
            for port in info.inputs
            if port.picker and use.params.get(port.name)
        ]

    def nearby(self, wanted: JsonValue) -> str:
        """The end of a path that isn't there, if that is in the folder where the assistant works."""
        if not isinstance(wanted, str) or wanted.startswith(PREFIX):
            return ""
        with suppress(OSError, ValueError):
            if not self._is_there(wanted):
                parts = Path(wanted).parts
                ends = (Path(*parts[start:]) for start in range(1, len(parts)))
                return next((end.as_posix() for end in ends if (self.here / end).exists()), "")
        return ""

    def _is_there(self, path: str) -> bool:
        try:
            return self.path(path).exists()
        except FarAway:  # nobody has looked
            return False

    # --- checks and runs ---

    def check(self, found: Found, only: list[str] | None = None) -> CheckResult:
        request = CheckRequest(
            workflow=found.flow, folder=str(found.folder), only=only or None, client=f"assistant {os.getpid()}"
        )
        with _checking:
            return self.client.read(CheckResult, "POST", "check", request)

    def missing_programs(self, checked: CheckResult) -> Iterator[ProgramInfo]:
        for name in checked.programs:
            info = self.client.read(ProgramInfo, "GET", f"programs/{name}")
            if info.state != "here":
                yield info

    def start(self, found: Found, only: list[str] | None, without: bool) -> RunInfo:
        request = RunRequest(workflow=found.flow, folder=str(found.folder), only=only or None, continue_without=without)
        return self.client.read(RunInfo, "POST", "runs", request)

    def runs(self) -> list[RunInfo]:
        """Those that somebody has asked for, the newest first."""
        return [each for each in self.client.read(list[RunInfo], "GET", "runs") if not each.quiet]

    def run_name(self, wanted: str) -> str:
        """Without a name, the newest one. That may be one that the user has started in the editor."""
        if wanted.strip():
            return wanted.strip()
        runs = self.runs()
        if not runs:
            raise Trouble("Nothing has run yet.", "Start with run_workflow.")
        return runs[0].id

    def run(self, name: str) -> RunView:
        return self.client.read(RunView, "GET", f"runs/{name}")

    def stop(self, name: str) -> RunInfo:
        return self.client.read(RunInfo, "POST", f"runs/{name}/stop")

    def save(self, name: str, request: SaveRequest) -> SavedResults:
        return self._remembered(name, lambda: self.client.read(SavedResults, "POST", f"runs/{name}/save", request))

    # --- results ---

    def record(self, name: str) -> RunRecord:
        return self._remembered(name, lambda: self.client.read(RunRecord, "GET", f"runs/{name}/record"))

    def item(self, run: str, key: str = "") -> ItemView:
        """What every node made of one item. Without a key, of the first."""
        view = self._remembered(run, lambda: self.client.read(ItemView, "GET", f"results/{run}/item", key=key or None))
        if key and view.key != key:  # then it is about the first one
            names = max((self.items(run, node).keys for node in view.nodes), key=len, default=[])
            raise Trouble(f'There is no item "{key}".', f"There are: {listed(names, 40)}")
        return view

    def items(self, run: str, node: str) -> ItemList:
        return self._remembered(run, lambda: self.client.read(ItemList, "GET", f"results/{run}/nodes/{node}/items"))

    def rows(self, result: ResultItem, first: int = 0, limit: int = 10, sort: str = "", down: bool = False) -> RowsPage:
        query = {"offset": first, "limit": limit, "sort": sort or None, "down": down}
        return self.client.read(RowsPage, "GET", "artifact/rows", id=result.id, **query)

    def column(self, result: ResultItem, name: str) -> list[Any]:
        """All its values. None: an empty cell."""
        return json.loads(self.client.ask("GET", "artifact/column", id=result.id, name=name)[1])["values"]

    def _remembered[T](self, run: str, ask: Any) -> T:
        try:
            return ask()
        except Refused as problem:
            if problem.code != "gone" or not any(each.id == run for each in self.runs()):
                raise
            hint = f'Bring them back with run_workflow(workflow="{run}"). That takes seconds, because nothing is new.'
            raise Trouble("The results of this run aren't in memory any more.", hint) from None
