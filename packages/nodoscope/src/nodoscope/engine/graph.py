"""Check a workflow, and turn it into steps that can run.

Everything that can be known before the first image is opened is reported here: missing nodes, wrong wires, settings out
of range, files that aren't there, and names that don't match. A node with such a problem is blocked, together with
everything that needs it. The rest can still run, because a workflow that somebody is building is never complete.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, get_args

from pydantic import JsonValue, TypeAdapter, ValidationError

from nodoscope.contracts import Input, ModelCard, NodeInfo, NodeUse, Param, Problem, Sheet, Workflow
from nodoscope.contracts.base import WireType
from nodoscope.engine.computers import Computers, FarAway
from nodoscope.engine.files import BadChoice, find_files
from nodoscope.engine.models import Models, used
from nodoscope.engine.packs import Pack, Packs

#: The name of the only item of a node that runs once.
ALL = "all"
#: Which types an input takes, by its own type.
ACCEPTS: dict[WireType, list[WireType]] = {
    **{kind: [kind] for kind in get_args(WireType.__value__)},
    "Table": ["Table", "Objects", "Regions"],
    "Objects": ["Objects", "Regions"],
    "File": ["File", "Model"],
}
#: What can be about many images, although it is one file: a table, or the plots of a field.
SHARED = ("Table", "Regions", "File", "Model")
#: What a model does, for sentences.
DOES = {"detect": "finds objects", "segment": "says of every pixel what it is"}
#: Kinds of settings that the user draws on an image. Their value is a list of sheets. And what to say before that
DRAWN = {"areas": ("nothing is drawn", "Draw"), "points": ("no points are set", "Set points")}
SHEETS = TypeAdapter(list[Sheet])


@dataclass(frozen=True)
class Link:
    """The output of another node."""

    node: str
    output: str


@dataclass(frozen=True)
class Files:
    """Files that the user chose on the node itself."""

    items: dict[str, Path]
    model: ModelCard | None = None  # if this is the file of a model
    several: bool = False  # the user chose more than one, although only one of them may be wanted now


Source = Link | Files | None


def port_of(source: str) -> str:
    """The input behind the name of a source. If several wires end at one input, they are called tables#0, tables#1 …"""
    return source.partition("#")[0]


@dataclass(frozen=True)
class Step:
    """A node that will run, with everything resolved."""

    name: str
    title: str
    pack: Pack
    info: NodeInfo
    params: dict[str, JsonValue]
    sources: dict[str, Source]  # by input, or by input and wire (see `port_of`)
    depth: int
    free: frozenset[str]  # inputs with a single item that belongs to all the others, whatever its name is
    alone: bool  # everything comes from single files, each of which was chosen for itself

    def ports(self, *, all: bool) -> list[str]:
        """The connected sources that give one item at a time, or those that give all of them."""
        wanted = {port.name for port in self.info.inputs if port.all is all}
        return [name for name, source in self.sources.items() if source and port_of(name) in wanted]

    @property
    def for_all(self) -> bool:
        """The name of its only item says nothing. A table may have the name of the first image and be about all."""
        return self.alone and all(output.type in SHARED for output in self.info.outputs)


@dataclass
class Checked:
    workflow: Workflow
    folder: Path  # where relative paths start
    only: list[str] | None = None
    known: dict[str, tuple[Pack, NodeInfo]] = field(default_factory=dict)  # every node, also if it doesn't run
    steps: dict[str, Step] = field(default_factory=dict)  # in the order in which they can run
    muted: list[str] = field(default_factory=list)
    open: dict[str, str] = field(default_factory=dict)  # nodes that wait for somebody who draws, and what they lack
    to_draw: dict[str, dict[str, str]] = field(default_factory=dict)  # for each: where to draw, and what to press there
    blocked: dict[str, str] = field(default_factory=dict)  # nodes that can't run, and why
    used_by: dict[str, str] = field(default_factory=dict)  # checks, and the node before that learned from the same data
    several: set[str] = field(default_factory=set)  # names of files, wherever the user chose more than one
    problems: list[Problem] = field(default_factory=list)
    models: dict[str, ModelCard] = field(default_factory=dict)  # that the nodes name, also if they don't run
    missing_models: list[str] = field(default_factory=list)  # those that aren't on this computer
    computers: list[str] = field(default_factory=list)  # others that it names, and the user hasn't yet

    @property
    def ok(self) -> bool:
        return not any(problem.level == "error" for problem in self.problems)

    def says(self, code: str, node: str) -> bool:
        return any((problem.code, problem.node) == (code, node) for problem in self.problems)


# --- which items meet ---


@dataclass(frozen=True)
class Matched:
    items: dict[str, dict[str, str]]  # for each item of the node: which item of each input
    alone: dict[str, list[str]]  # items without a partner, and the inputs that lack them


def match(ports: Mapping[str, Collection[str]], several: Collection[str] = (), free: Collection[str] = ()) -> Matched:
    """Items meet by name. A single item meets all the others, unless it is one of several: then only what has its name.

    `several`: names that are known to be one of several, although only one of them may be left. The single item of a
    `free` input belongs to all, whatever its name is."""
    if not ports:
        return Matched({ALL: {}}, {})
    others = {name for names in ports.values() if len(names) > 1 for name in names}
    own, single = {}, {}
    for port, names in ports.items():
        only = next(iter(names)) if len(names) == 1 else None
        if only is None or (port not in free and (is_one_of(only, others) or is_one_of(only, several))):
            own[port] = dict.fromkeys(names)
        else:
            single[port] = only
    if not own:
        return Matched({next(iter(single.values())): single}, {})
    items, alone = {}, {}
    for name in dict.fromkeys(itertools.chain.from_iterable(own.values())):
        lacking = [port for port, names in own.items() if name not in names]
        if lacking:
            alone[name] = lacking
        else:
            items[name] = {port: single.get(port, name) for port in ports}
    return Matched(items, alone)


def is_one_of(name: str, names: Collection[str]) -> bool:
    """Is this one of these items, or a piece of one?"""
    while name and name not in names:
        name = name.rpartition("/")[0]
    return bool(name)


def match_step(
    step: Step, names_of: Callable[[str], Collection[str] | None], several: Collection[str]
) -> Matched | None:
    """The items of a node, or None while the names of an input aren't known yet. `names_of` gets the input's name."""
    ports = {port: names_of(port) for port in step.ports(all=False)}
    if any(names is None for names in ports.values()):
        return None
    matched = match(ports, several, step.free)
    helpers = {port.name for port in step.info.inputs if port.optional and port.picker}
    if ports and ports.keys() <= helpers and step.ports(all=True) and len(matched.items) == 1:
        matched = Matched(dict(zip([ALL], matched.items.values(), strict=True)), matched.alone)
    for param in step.info.params:
        images = images_with(step.params[param.name]) if param.kind == "points" else None
        if images is not None:  # nobody has looked at the others
            items = {name: partners for name, partners in matched.items.items() if partners[param.of] in images}
            matched = Matched(items, {name: lacking for name, lacking in matched.alone.items() if name in images})
    return matched


def images_with(sheets: JsonValue) -> list[str] | None:
    """The images that the user has drawn on. None means all of them."""
    names = [sheet.get("item") for sheet in sheets or []]
    return None if not names or None in names else list(dict.fromkeys(names))


def unused_points(step: Step, names_of: Callable[[str], Collection[str] | None]) -> str:
    """What to say about points on images that this node doesn't get any more. Empty if there are none."""
    gone: list[str] = []
    for param in step.info.params:
        images = images_with(step.params[param.name]) if param.kind == "points" else None
        found = names_of(param.of) if images else None
        if images and found is not None:
            gone += [image for image in images if image not in found]
    these = "this image isn't" if len(gone) == 1 else "these images aren't"
    return f"The points on {listed(gone)} aren't used, because {these} here any more." if gone else ""


def settings_for(step: Step, items: Mapping[str, str]) -> dict[str, JsonValue]:
    """The settings for one item. Of what the user drew, only what belongs to its image. `items`: by input."""
    settings = dict(step.params)
    for param in step.info.params:
        if param.kind in DRAWN and settings[param.name]:
            own = (None, items.get(param.of))
            settings[param.name] = [sheet for sheet in settings[param.name] if sheet.get("item") in own]
    return settings


def is_drawn(kind: str, value: JsonValue) -> bool:
    """Or damaged, which `drawing` says. A sheet without points means that somebody has looked and found nothing."""
    if kind == "areas" and isinstance(value, list):
        return any(not isinstance(sheet, dict) or sheet.get("areas") for sheet in value)
    return bool(value)


# --- the check ---


def check(
    workflow: Workflow,
    packs: Packs,
    models: Models,
    *,
    folder: Path,
    samples: Path,
    computers: Computers,
    only: Collection[str] | None = None,
) -> Checked:
    """`folder` is where relative paths start. `only` limits every input with several files to these items."""
    return _Check(workflow, packs, models, folder, samples, computers, only).run()


class _Check:
    def __init__(
        self,
        workflow: Workflow,
        packs: Packs,
        models: Models,
        folder: Path,
        samples: Path,
        computers: Computers,
        only: Collection[str] | None,
    ) -> None:
        self.workflow, self.packs, self.models = workflow, packs, models
        self.folder, self.samples, self.computers, self.only = folder, samples, computers, only
        self.result = Checked(workflow, folder, None if only is None else list(only))
        self.result.models = used(workflow, packs, models)
        self.known, self.blocked = self.result.known, self.result.blocked
        self.wires: dict[tuple[str, str], tuple[str, str]] = {}
        self.items: dict[str, None] = {}  # names of all files that the user chose
        self.passing: set[str] = set()  # nodes that hand on their input, although they aren't bypassed

    def run(self) -> Checked:
        if not self.workflow.nodes:
            self.error("empty", "This workflow has no nodes.")
        if self.workflow.python_nodes:
            self.error("python_node", "This workflow brings its own Python nodes. This version can't run them yet.")
        self.find_nodes()
        self.find_wires()
        order = self.sort()
        idle = self.find_idle(order)
        self.result.muted = [name for name in order if idle.get(name) == ""]
        self.result.open = {name: idle[name] for name in order if idle.get(name)}
        depths: dict[str, int] = {}
        for name in order:
            if name in idle or name in self.blocked or self.use(name).mode == "bypass":
                continue
            sources = self.sources(name, idle)
            params = self.settings(name, sources)
            if name in self.blocked or self.waits(name, sources):
                continue
            depths[name] = 1 + max((depths.get(s.node, 0) for s in sources.values() if isinstance(s, Link)), default=0)
            pack, info = self.known[name]
            singles = {
                port.name: self.is_single(source)
                for port in info.inputs
                if not port.all and (source := sources.get(port.name))
            }
            free = frozenset(port for port, (_, for_all) in singles.items() if for_all)
            alone = bool(singles) and all(alone for alone, _ in singles.values())
            title = self.title(name)
            self.result.steps[name] = Step(name, title, pack, info, params, sources, depths[name], free, alone)
        if self.only is not None:
            self.leave_out_single()
        if self.workflow.nodes and not self.result.steps and not self.blocked:
            self.error("nothing_to_do", "Every node is muted or bypassed, so there is nothing to run.")
        self.compare_names()
        self.find_used_twice()
        unknown = [item for item in self.only or [] if item not in self.items]
        if unknown and self.items:
            self.error(
                "unknown_item", f"There is no item called {listed(unknown)}.", f"The items are {listed(self.items)}."
            )
            self.result.steps.clear()
        return self.result

    # --- helpers ---

    def error(self, code: str, message: str, hint: str = "", node: str | None = None, port: str | None = None) -> None:
        self.result.problems.append(Problem(level="error", code=code, message=message, hint=hint, node=node, port=port))
        if node is not None:
            self.blocked.setdefault(node, message)

    def waits(self, name: str, sources: Mapping[str, Source]) -> bool:
        """Block a node that needs a blocked one. That is no new problem, so it isn't reported as one."""
        starts = [source.node for source in sources.values() if isinstance(source, Link)]
        needed = next((start for start in starts if start in self.blocked), None)
        if needed is not None:
            self.blocked[name] = f"Waits for {self.title(needed)}."
        return needed is not None

    def warn(self, code: str, message: str, hint: str = "", node: str | None = None, port: str | None = None) -> None:
        self.result.problems.append(
            Problem(level="warning", code=code, message=message, hint=hint, node=node, port=port)
        )

    def use(self, name: str) -> NodeUse:
        return self.workflow.nodes[name]

    def info(self, name: str) -> NodeInfo:
        return self.known[name][1]

    def title(self, name: str) -> str:
        return self.use(name).title or (self.info(name).name if name in self.known else self.use(name).type)

    def output_type(self, name: str, output: str) -> str | None:
        return next((port.type for port in self.info(name).outputs if port.name == output), None)

    # --- nodes and wires ---

    def find_nodes(self) -> None:
        missing: dict[str, list[str]] = {}
        for name, use in self.workflow.nodes.items():
            found = self.packs.find(use.type)
            if found:
                self.known[name] = found
                if use.version != found[1].version:
                    self.warn(
                        "other_version",
                        f"{self.title(name)} has changed since this workflow was saved ({use.version}, now "
                        f"{found[1].version}). Results may differ.",
                        node=name,
                    )
                continue
            pack = use.type.partition(".")[0]
            if self.packs.get(pack):
                self.error(
                    "unknown_node",
                    f'There is no node "{use.type}" in your version of {pack}.',
                    "Update it, or replace the node.",
                    node=name,
                )
            else:
                missing.setdefault(pack, []).append(name)
        for pack, names in missing.items():
            message = f'This workflow needs the pack "{pack}", which isn\'t installed.'
            self.error("missing_pack", message, node=names[0])
            self.blocked |= dict.fromkeys(names, message)

    def find_wires(self) -> None:
        for wire in self.workflow.wires:
            (start, output), (end, port) = wire.from_, wire.to
            for name, other in ((start, end), (end, start)):
                if name not in self.workflow.nodes:
                    hurt = other if other == end and other in self.known else None
                    self.error("unknown_port", f'A wire leads to a node "{name}", which doesn\'t exist.', node=hurt)
            if end in self.known and start in self.blocked and start not in self.known:
                self.blocked.setdefault(end, f"Waits for {self.title(start)}.")
            if start not in self.known or end not in self.known:
                continue
            wanted = next((entry for entry in self.info(end).inputs if entry.name == port), None)
            if self.output_type(start, output) is None:
                hint = f"It has: {listed([entry.name for entry in self.info(start).outputs])}"
                self.error("unknown_port", f'{self.title(start)} has no output "{output}".', hint, node=end, port=port)
            elif wanted is None:
                hint = f"It has: {listed([entry.name for entry in self.info(end).inputs])}"
                self.error("unknown_port", f'{self.title(end)} has no input "{port}".', hint, node=end)
            elif wanted.several:
                there = {self.wires[end, each] for each in self.wires_to(end, port)}
                if (start, output) not in there:  # twice the same says nothing new
                    self.wires[end, f"{port}#{len(there)}"] = (start, output)
            elif (end, port) in self.wires:
                self.error("two_wires", f'Two wires lead to "{port}" of {self.title(end)}.', node=end, port=port)
            else:
                self.wires[end, port] = (start, output)

    def wires_to(self, name: str, port: str) -> list[str]:
        """The names of the sources of an input that takes several wires."""
        return [source for end, source in self.wires if end == name and source.startswith(f"{port}#")]

    def sort(self) -> list[str]:
        """Every node after the ones that it needs. The order in the file decides between equals."""
        needs = {name: {start for (end, _), (start, _) in self.wires.items() if end == name} for name in self.known}
        order: list[str] = []
        while needs:
            free = [name for name, before in needs.items() if not before]
            if not free:
                circle = dict.fromkeys(needs)
                while ends := [name for name in circle if not any(name in needs[other] for other in circle)]:
                    for name in ends:  # it only comes after the circle
                        del circle[name]
                titles = ", ".join(self.title(name) for name in circle)
                message = f"These nodes wait for each other in a circle: {titles}."
                self.error("loop", message, "Remove one of the wires.", node=next(iter(circle)))
                self.blocked |= dict.fromkeys(circle, message)
                for name in needs:
                    self.blocked.setdefault(name, f"Waits for {self.title(next(iter(circle)))}.")
                break
            for name in free:
                del needs[name]
            for before in needs.values():
                before.difference_update(free)
            order += free
        return order

    def find_idle(self, order: list[str]) -> dict[str, str]:
        """Nodes that don't run although nothing is wrong, and what they wait for: muted ones, which wait for nothing,
        those for which somebody still has to draw, and everything that can't work without one of them."""
        idle: dict[str, str] = {}
        for name in order:
            if self.use(name).mode == "mute":
                idle[name] = ""
            elif self.use(name).mode == "run" and (lacks := self.lacks(name, idle)) is not None:
                idle[name] = lacks
                if self.info(name).passes:
                    self.passing.add(name)
        return idle

    def lacks(self, name: str, idle: Mapping[str, str]) -> str | None:
        """What a node waits for. Empty if it needs a muted one, and None if it can run or if something is wrong."""
        waits, connected = None, True
        for port in self.info(name).inputs:
            wires = self.wires_to(name, port.name) if port.several else [port.name]
            starts = [start.node for wire in wires if (start := self.origin(name, wire))]
            if port.optional:
                continue
            if not starts:
                connected = connected and bool(port.picker or port.models)
            elif all(start in idle for start in starts):
                first = next((start for start in starts if idle[start]), None)
                if first is None:
                    return ""
                waits = waits or f"Waits for {self.title(first)}."
                self.result.to_draw.setdefault(name, {}).update(self.result.to_draw.get(first, {}))
        # Nobody can draw before the image is connected, so that is worth saying first.
        return waits or (self.to_draw(name) if connected else None)

    def to_draw(self, name: str) -> str | None:
        """What the user hasn't drawn yet. That is no error, because the rest is worth having without it: a map without
        plots, or counts that nobody has checked."""
        given = self.use(name).params
        for param in self.info(name).params:
            if param.kind in DRAWN and not param.optional and not is_drawn(param.kind, given.get(param.name)):
                what, button = DRAWN[param.kind]
                self.result.to_draw[name] = {name: button}
                hint = f'Press "{button}" on the node.'
                self.warn("nothing_drawn", f"{self.title(name)}: {what} yet.", hint, name, param.name)
                return f"{what.capitalize()} yet."
        return None

    def origin(self, name: str, port: str) -> Link | None:
        """Where an input really comes from: a bypassed node passes on its first input of the same type. So does one
        that only makes its input better, as long as somebody still has to draw or count for it."""
        wire = self.wires.get((name, port))
        while wire and (self.use(wire[0]).mode == "bypass" or wire[0] in self.passing):
            node, output = wire
            kind = self.output_type(node, output)
            same = (
                entry.name
                for entry in self.info(node).inputs
                if entry.type == kind and (node, entry.name) in self.wires
            )
            wire = self.wires.get((node, next(same, "")))
        return Link(*wire) if wire else None

    def sources(self, name: str, idle: Collection[str]) -> dict[str, Source]:
        found: dict[str, Source] = {}
        for port in self.info(name).inputs:
            wires = self.wires_to(name, port.name) if port.several else [port.name]
            mine = {wire: self.source(name, port, wire, idle) for wire in wires}
            found |= mine
            if port.several and not port.optional and not any(mine.values()) and name not in self.blocked:
                message = f'Nothing is connected to "{port.label}" of {self.title(name)}.'
                self.error("missing_input", message, "Drag a wire to it.", name, port.name)
        return found

    def source(self, name: str, port: Input, end: str, idle: Collection[str]) -> Source:
        """`end`: the name of the wire's end, which isn't that of the input if several can end there."""
        title = self.title(name)
        wire, start = self.wires.get((name, end)), self.origin(name, end)
        if start:
            if start.node in idle:  # only optional inputs get here
                return None
            kind = self.output_type(start.node, start.output)
            if kind not in ACCEPTS[port.type]:
                self.error(
                    "wrong_type",
                    f'"{port.label}" of {title} needs {port.type}, but {self.title(start.node)} gives {kind}.',
                    node=name,
                    port=port.name,
                )
                return None
            return start
        if port.models and not wire:
            return self.model(name, port)
        if port.picker and not wire:
            chosen = self.use(name).params.get(port.name)
            if port.optional and not chosen:
                return None
            try:
                found = dict(
                    find_files(
                        chosen,
                        folder=self.folder,
                        samples=self.samples,
                        endings=port.picker.endings,
                        many=port.picker.many,
                        computers=self.computers,
                    )
                )
            except BadChoice as problem:
                if isinstance(problem, FarAway) and problem.computer not in self.result.computers:
                    self.result.computers.append(problem.computer)
                self.error(problem.code, f"{title}: {problem.message}", problem.hint, node=name, port=port.name)
                return None
            except OSError as problem:
                self.error("files", f"{title}: {problem.strerror or problem}", node=name, port=port.name)
                return None
            return Files(self.limit(found), several=len(found) > 1)
        if not port.optional and not port.several:
            hint = "The node before it is bypassed and can't pass this on." if wire else "Drag a wire to it."
            self.error("missing_input", f'Nothing is connected to "{port.label}" of {title}.', hint, name, port.name)
        return None

    def model(self, name: str, port: Input) -> Files | None:
        """The model that the user chose on the node."""
        title, chosen = self.title(name), self.use(name).params.get(port.name)
        if not chosen:
            if not port.optional:
                self.error("no_model", f"{title}: no model is chosen.", "Choose one on the node.", name, port.name)
            return None
        found = self.models.look_up(str(chosen), self.workflow.requires.models.get(str(chosen)))
        if found is None:
            message = f'{title}: there is no model "{chosen}" on this computer.'
            self.error("unknown_model", message, "Choose another one on the node.", name, port.name)
            return None
        card = found.card
        if card.task not in port.models:
            message = f"{title} can't use {card.name}, because this model {DOES[card.task]}."
            hint = f"Choose a model that {' or '.join(DOES[task] for task in port.models)}."
            self.error("wrong_model", message, hint, name, port.name)
            return None
        if found.path is None:
            if chosen not in self.result.missing_models:
                self.result.missing_models.append(chosen)
            message = f"{title}: the model {card.name} isn't on this computer yet."
            if card.file.url:
                hint = f"Get it with: nodoscope model {card.id}"
            else:
                hint = f"Ask whoever gave you this workflow for {card.file.name}, and add it."
            self.error("missing_model", message, hint, name, port.name)
            return None
        if found.changed:
            message = f"The description of the model {card.name} has changed since this workflow was saved."
            self.warn("other_model", f"{message} Results may differ.", node=name)
        return Files({card.id: found.path}, card)

    def limit(self, found: dict[str, Path]) -> dict[str, Path]:
        """An input may have none of the chosen items. For example, not every image has a ground truth."""
        self.items |= dict.fromkeys(found)
        if len(found) > 1:
            self.result.several |= found.keys()
        if self.only is None or len(found) == 1:
            return found
        return {item: path for item, path in found.items() if item in self.only}

    def is_single(self, source: Link | Files) -> tuple[bool, bool]:
        """Does it come from files that were chosen one by one? And if so, does its single item belong to all others?"""
        if isinstance(source, Files):
            return not source.several, not source.several
        step = self.result.steps[source.node]
        return step.alone, step.for_all

    def leave_out_single(self) -> None:
        """The only mask isn't wanted if it is about another image than the chosen one."""
        others = self.result.several - set(self.only or [])
        for step in self.result.steps.values():
            for end, source in step.sources.items() if step.alone and not step.for_all else ():
                if isinstance(source, Files) and is_one_of(*source.items, others):
                    step.sources[end] = Files({})

    # --- settings ---

    def settings(self, name: str, sources: Mapping[str, Source]) -> dict[str, JsonValue]:
        """All settings of a node, with the defaults."""
        info, given = self.info(name), dict(self.use(name).params)
        for port in info.inputs:
            if port.picker or port.models:
                given.pop(port.name, None)
        settings: dict[str, JsonValue] = {}
        for param in info.params:
            value = given.pop(param.name, param.default)
            if param.kind in DRAWN:
                settings[param.name] = self.drawing(name, param, value)
                continue
            wrong = what_is_wrong(param, value)
            if wrong:
                self.error("bad_setting", f'{self.title(name)}: "{param.label}" {wrong}.', node=name, port=param.name)
            elif value is not None and param.kind in ("number", "whole"):  # 2 and 2.0 are the same setting
                value = float(value) if param.kind == "number" else int(value)
            elif param.kind == "classes":
                self.compare_classes(name, param, value, sources[param.of])
            settings[param.name] = value
        for left in given:
            self.error("unknown_setting", f'{self.title(name)} has no setting "{left}".', node=name, port=left)
        return settings

    def compare_classes(self, name: str, param: Param, chosen: list[str], source: Source) -> None:
        """Otherwise a node would find nothing, and nobody would know why."""
        model = source.model if isinstance(source, Files) else None
        unknown = [entry for entry in chosen or [] if entry not in model.classes] if model else []
        if unknown:
            message = f'{self.title(name)}: {model.name} doesn\'t know "{listed(unknown)}".'
            hint = f"It knows {listed([entry for entry in model.classes if entry], most=10)}."
            self.error("bad_setting", message, hint, node=name, port=param.name)

    def drawing(self, name: str, param: Param, value: JsonValue) -> JsonValue:
        """What the user drew, always written in the same way, because it is part of the cache key."""
        try:
            sheets = SHEETS.validate_python(value or [])
        except ValidationError as error:
            first = error.errors()[0]
            place = " → ".join(str(part) for part in first["loc"])
            message = f'"{param.label}" is damaged at {place}: {first["msg"].removeprefix("Value error, ")}.'
            self.error("bad_setting", f"{self.title(name)}: {message}", node=name, port=param.name)
            return []
        return [sheet.model_dump(mode="json", exclude_defaults=True) for sheet in sheets]

    # --- names ---

    def compare_names(self) -> None:
        """Say it now if nothing will match, and not after an hour of work."""
        known: dict[Link, list[str] | None] = {}

        def names_of(step: Step, port: str) -> Collection[str] | None:
            source = step.sources[port]
            return known[source] if isinstance(source, Link) else source.items

        for step in list(self.result.steps.values()):
            if self.waits(step.name, step.sources):
                del self.result.steps[step.name]
                continue
            if self.only is None and self.drawn_elsewhere(step, partial(names_of, step)):
                del self.result.steps[step.name]
                continue
            if self.only is None and (unused := unused_points(step, partial(names_of, step))):
                port = next(param.name for param in step.info.params if param.kind == "points")
                hint = "Open them in the viewer, to delete them or to use them on another image."
                self.warn("points_unused", f"{step.title}: {unused}", hint, step.name, port)
            matched = match_step(step, partial(names_of, step), self.result.several)
            for output in step.info.outputs:
                names = None if matched is None or output.expands else [*matched.items, *matched.alone]
                known[Link(step.name, output.name)] = names
            if matched and matched.alone and not matched.items:
                labels = {port.name: port.label for port in step.info.inputs}
                examples = {
                    labels[port]: listed(
                        [item for item, lacking in matched.alone.items() if port not in lacking], most=2, other="…"
                    )
                    for port in step.ports(all=False)
                    if any(port not in lacking for lacking in matched.alone.values())
                }
                self.error(
                    "names_dont_match",
                    f"{step.title}: no names match. "
                    + ". ".join(f'"{label}" has {names}' for label, names in examples.items())
                    + ".",
                    "Items are matched by name. Rename the files so that partners have the same name.",
                    node=step.name,
                )
                del self.result.steps[step.name]

    def find_used_twice(self) -> None:
        """A node that learns from counts gets just these counts right. So a check behind it needs others, or it says
        that all is well."""
        steps = self.result.steps
        lessons = {step.name: self.lesson(step) for step in steps.values() if step.info.learns}
        for step in steps.values():
            if not lessons or step.info.category != "Check":
                continue
            inputs = [self.behind([source]) for source in step.sources.values()]
            for name, lesson in lessons.items():
                other = [needed for needed in inputs if name not in needed]  # what its result is compared with
                if len(other) == len(inputs) or not lesson & set().union(*other):
                    continue
                self.result.used_by[step.name] = name
                pupil = steps[name].title
                own = f"Use the numbers of {pupil} instead, or compare" if steps[name].info.category == "Check" else ""
                self.warn(
                    "used_twice",
                    f"{step.title}: {pupil} has learned from the same data, so this comparison looks better than the "
                    "result is.",
                    f"{own or 'Compare'} with other images.",
                    node=step.name,
                )
                break

    def lesson(self, step: Step) -> set[str]:
        """The nodes with what this one learns from. Not their images, which it needs for its other inputs as well."""
        learned, others = [], []
        for end, source in step.sources.items():
            (learned if port_of(end) in step.info.learns else others).append(source)
        return self.behind(learned) - self.behind(others)

    def behind(self, sources: Iterable[Source]) -> set[str]:
        """The nodes that these inputs come from, and all that those need."""
        found: set[str] = set()
        waiting = [*sources]
        while waiting:
            source = waiting.pop()
            if isinstance(source, Link) and source.node not in found:
                found.add(source.node)
                waiting += self.result.steps[source.node].sources.values()
        return found

    def drawn_elsewhere(self, step: Step, names_of: Callable[[str], Collection[str] | None]) -> bool:
        """Points on images that aren't there any more, for example because the files have other names now."""
        for param in step.info.params:
            images = images_with(step.params[param.name]) if param.kind == "points" else None
            found = names_of(param.of) if images else None
            if images and found and not set(images) & set(found):
                message = f"the points are on {listed(images)}, but the images are called {listed(found)}."
                hint = "Give the images their old names, or use the points on the image that you look at in the viewer."
                self.error("drawn_elsewhere", f"{step.title}: {message}", hint, node=step.name, port=param.name)
                return True
        return False


def listed(names: Collection[str], most: int = 5, other: str = "and {} more") -> str:
    shown = list(itertools.islice(names, most))
    rest = len(names) - len(shown)
    return ", ".join(shown) + (f" {other.format(rest)}" if rest else "")


def what_is_wrong(param: Param, value: Any) -> str:
    """The end of a sentence that starts with the name of the setting. Empty if nothing is wrong."""
    if value is None:
        return "" if param.optional else "is missing"
    match param.kind:
        case "number" | "whole":
            if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
                return f"should be a number, but it is {value!r}"
            if param.kind == "whole" and value != int(value):
                return f"should be a whole number, but it is {value!r}"
            unit = f" {param.unit}" if param.unit else ""
            if param.min is not None and value < param.min:
                return f"can't be below {param.min:g}{unit}, but it is {value:g}"
            if param.max is not None and value > param.max:
                return f"can't be above {param.max:g}{unit}, but it is {value:g}"
        case "switch" if not isinstance(value, bool):
            return f"should be true or false, but it is {value!r}"
        case "choice" if value not in [choice.value for choice in param.choices]:
            return f"should be one of {', '.join(choice.value for choice in param.choices)}, but it is {value!r}"
        case "text" | "column" if not isinstance(value, str):
            return f"should be a text, but it is {value!r}"
        case "columns" | "classes" if not isinstance(value, list | tuple) or not all(
            isinstance(entry, str) for entry in value
        ):
            return f"should be a list of names, but it is {value!r}"
    return ""
