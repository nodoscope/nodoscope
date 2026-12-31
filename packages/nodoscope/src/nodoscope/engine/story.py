"""How results came about, in the words of a methods section. For reports and the run record.

See documentation/spec/nodes.md.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable, Mapping
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from pydantic import JsonValue

from nodoscope import __version__, system
from nodoscope.contracts import (
    FileRecord,
    Input,
    ModelCard,
    PackRecord,
    Param,
    Reference,
    Story,
    StoryStep,
    WaitingCheck,
)
from nodoscope.engine.graph import Checked, Files, Link, Step, listed
from nodoscope.engine.samples import cited
from nodoscope.engine.share import Folders

if TYPE_CHECKING:
    from nodoscope.engine.scheduler import Node, Run

OURSELVES = Reference(
    text=f"Ohagwu, C. P. (2026). Nodoscope (version {__version__}) [Computer software].",
    link="https://github.com/nodoscope/nodoscope",
)
#: "[method=otsu] [!value] Some text": it only counts with these settings
CONDITION = re.compile(r"\[(!?)(\w+)(?:(!?=)([^\]]*))?\] *")
#: How a unit is written for people. The same ones are in nodoscope_sdk/units.py
UNITS = {"um": "µm", "pct": "%", **{f"{unit}2": f"{unit}²".replace("u", "µ") for unit in ("nm", "um", "mm", "cm", "m")}}


def before(steps: Mapping[str, Step], name: str) -> list[str]:
    """All nodes that this one needs, directly or not."""
    return in_order(steps, [name])[:-1]


def in_order(steps: Mapping[str, Step], ends: Iterable[str]) -> list[str]:
    """These nodes and all that they need, in an order in which one can tell it: each branch from its beginning to its
    end, and not a step of one after a step of another."""
    told: dict[str, None] = {}
    waiting = [(name, False) for name in reversed([*ends])]
    while waiting:
        name, ready = waiting.pop()
        if name in told:
            continue
        if ready:
            told[name] = None
            continue
        waiting.append((name, True))
        sources = [source.node for source in steps[name].sources.values() if isinstance(source, Link)]
        waiting += [(each, False) for each in reversed(sources)]
    return [*told]


def ends_of(steps: Mapping[str, Step]) -> list[str]:
    """Those that no other node needs."""
    used = {source.node for step in steps.values() for source in step.sources.values() if isinstance(source, Link)}
    return [name for name in steps if name not in used]


def tell(run: Run, name: str) -> Story:
    """What happened before this node. All of it is finished by now."""
    nodes = [run.nodes[each] for each in before(run.checked.steps, name)]
    folders = folders_of(run)
    text = Method(run, nodes, folders)
    return Story(
        workflow=folders.hide(run.checked.workflow.name),
        steps=[_step(run, node, text.parts[node.name], folders) for node in nodes],
        files=files_of(run, {node.name for node in nodes}),
        method=text.whole,
        references=text.references,
        system=system.describe(run.gpu),
        packs=packs_of(nodes),
        only=run.checked.only,
        waiting=waiting(run.checked, name, folders),
    )


def waiting(checked: Checked, name: str, folders: Folders) -> list[WaitingCheck]:
    """The checks whose results this node would get, if somebody had drawn or counted."""

    def title(node: str) -> str:
        return folders.hide(checked.workflow.nodes[node].title or checked.known[node][1].name)

    found = []
    for start in dict.fromkeys(wire.from_[0] for wire in checked.workflow.wires if wire.to[0] == name):
        first = checked.to_draw.get(start, {})
        if first and start not in first and checked.known[start][1].category == "Check":
            pressed = [(button, title(node)) for node, button in first.items()]
            found.append(WaitingCheck(title=title(start), first=pressed))
    return found


def folders_of(run: Run) -> Folders:
    return Folders([*run.folders, Path.home(), Path.cwd()])


def files_of(run: Run, nodes: Iterable[str]) -> list[FileRecord]:
    """What these nodes read. The models aren't here, because the workflow has them with their cards."""
    return [
        FileRecord(node=node, key=task.name, name=name, sha256=content, bytes=size)
        for (node, _), files in run.files.items()
        if not files.model and node in nodes
        for task in files.tasks.values()
        for name, content, size in task.files
    ]


def packs_of(nodes: Iterable[Node]) -> dict[str, PackRecord]:
    return {
        pack.name: PackRecord(version=pack.catalog.version, sdk=pack.catalog.sdk, libraries=pack.libraries)
        for pack in (node.step.pack for node in nodes)
    }


def model_of(step: Step) -> ModelCard | None:
    return next((source.model for source in step.sources.values() if isinstance(source, Files) and source.model), None)


def _step(run: Run, node: Node, method: str, folders: Folders) -> StoryStep:
    step, tasks = node.step, list(node.tasks.values())
    said = [(task.name, level, folders.hide(text)) for task in tasks for level, text in task.said]
    warnings: dict[str, list[str]] = {}
    for name, level, text in said:
        if level == "warning":
            warnings.setdefault(name, []).append(text)
    return StoryStep(
        node=node.name,
        type=step.info.id,
        version=step.info.version,
        title=step.title,
        category=step.info.category,
        settings=[(name, folders.hide(text)) for name, text in _settings(node)],
        method=method,
        device=run.device(step),
        items=len(tasks),
        failed={task.name: folders.hide(task.message) for task in tasks if task.state == "failed"},
        skipped=[task.name for task in tasks if task.state in ("skipped", "incomplete")],
        left_out=[item for task in tasks for item in task.left_out],
        warnings=warnings,
        notes=[text for _, level, text in said if level != "warning"] if len(tasks) == 1 else [],
        model=model_of(step),
        used_by=run.checked.used_by.get(node.name),
    )


def _settings(node: Node) -> Iterable[tuple[str, str]]:
    """With the names that the user sees on the node."""
    step, card = node.step, model_of(node.step)
    for port in step.info.inputs:
        source = step.sources.get(port.name)
        if isinstance(source, Files):
            chosen = [path.name for path in source.items.values()]
            yield port.label, card.name if card and source.model else listed(chosen, most=3)
    for param in step.info.params:
        yield param.label, written(param, value_of(param, step.params[param.name], card)) or "not set"


# --- words ---


def value_of(param: Param, value: JsonValue, card: ModelCard | None) -> JsonValue:
    """What counts: if the user hasn't set it, that can be an entry of the card of the model."""
    return getattr(card, param.usual, None) if value is None and param.usual and card else value


def written(param: Param, value: JsonValue) -> str:
    """A setting as people read it. Empty if it isn't set."""
    if value is None or value in ("", []):
        return ""
    match param.kind:
        case "switch":
            return "yes" if value else "no"
        case "number" | "whole":
            unit = UNITS.get(param.unit or "", param.unit or "")
            return f"{value:,.10g} {unit}".strip()
        case "choice":
            return next((choice.label for choice in param.choices if choice.value == value), str(value))
        case "column":
            return column_name(str(value))
        case "columns":
            return ", ".join(map(column_name, value))
        case "classes":
            return ", ".join(map(str, value))
        case "areas":
            return f"{sum(len(sheet.get('areas', [])) for sheet in value)} drawn"
        case "points":
            return f"{sum(len(sheet.get('points', [])) for sheet in value):,} on {len(value)} images"
    return " ".join(str(value).split())


def column_name(name: str) -> str:
    """ "area_um2" is "area (µm²)" for people."""
    text, _, unit = name.rpartition("_")
    if not text or unit not in ("nm", "mm", "cm", "m", "px", "deg", *UNITS):
        return name.replace("_", " ")
    per = text.endswith("_per")
    text = (text.removesuffix("_per") if per else text).replace("_", " ")
    unit = {"deg": "°"}.get(unit, UNITS.get(unit, unit))
    return f"{text} ({'per ' if per else ''}{unit})"


class _Values(NamedTuple):
    """What a sentence can depend on, and what it can show."""

    plain: dict[str, JsonValue]
    shown: dict[str, str]


def _values(node: Node) -> _Values:
    step, card = node.step, model_of(node.step)
    count = len(node.tasks)
    plain: dict[str, JsonValue] = {"count": count}
    shown = {"count": f"{count:,}"}
    for port in step.info.inputs:
        plain[port.name] = any(source for name, source in step.sources.items() if name.partition("#")[0] == port.name)
        if port.type == "Model" and card:
            shown[port.name] = card.name
        if items := _items(node, port):
            plain[port.name], shown[port.name] = items, f"{items:,}"
    for param in step.info.params:
        plain[param.name] = value = value_of(param, step.params[param.name], card)
        shown[param.name] = written(param, value)
    return _Values(plain, shown)


def _items(node: Node, port: Input) -> int:
    """How many items an input that takes all of them at once has got. 0 as long as nobody knows it."""
    task = next(iter(node.tasks.values()), None)
    items = task.inputs.get(port.name) if task and port.all and not port.several else None
    lost = ("failed", "skipped", "incomplete")
    return sum(maker.state not in lost for maker, _ in items) if isinstance(items, list) else 0


def needs_program(node: Node) -> bool:
    return bool(node.step.info.program) and applies(node.step.info.program_when, _values(node).plain) is not None


def applies(text: str, values: Mapping[str, JsonValue]) -> str | None:
    """The text without its conditions, or None if one of them isn't true."""
    while found := CONDITION.match(text):
        wrong, name, sign, wanted = found.groups()
        value = values.get(name)
        is_set = value is not None and value is not False and value not in ("", [])
        true = is_set if sign is None else _same(value, wanted) is (sign == "=")
        if true is bool(wrong):
            return None
        text = text[found.end() :]
    return text


def split(text: str) -> tuple[str, str]:
    """The conditions of a text in words, such as "method=otsu", and the text itself."""
    when = []
    while found := CONDITION.match(text):
        when.append(found[0].strip(" []"))
        text = text[found.end() :]
    return ", ".join(when), text


def _same(value: JsonValue, text: str) -> bool:
    if isinstance(value, bool) or value is None:
        return text == {True: "true", False: "false", None: ""}[value]
    if isinstance(value, int | float):
        return float(text) == value
    return text == str(value)


def sentences(texts: Iterable[str], values: _Values) -> list[str]:
    """Those that fit the settings. One that shows a setting that isn't set is left out, too."""
    found = []
    for text in texts:
        text = applies(text, values.plain)
        if text is not None and all(values.shown.get(name) for name in re.findall(r"\{(\w+)\}", text)):
            found.append(re.sub(r"\{(\w+)\}", lambda place: values.shown[place[1]], text))
    return found


class Method:
    """The methods section of a paper: what each node did, with numbers that stand for the references."""

    def __init__(self, run: Run, nodes: Collection[Node], folders: Folders) -> None:
        self.references = [OURSELVES]
        self._uses = run.checked.workflow.nodes
        self.parts = {node.name: folders.hide(self._part(node)) for node in nodes}
        lost = dict.fromkeys(item for node in nodes for task in node.tasks.values() for item in task.left_out)
        end = [f"The results were made without {listed(lost)}, because of errors."] if lost else []
        start = f"The analysis was done with Nodoscope {__version__} [1]."
        self.whole = " ".join([start, *filter(None, self.parts.values()), *end])

    def _part(self, node: Node) -> str:
        info, values = node.step.info, _values(node)
        found = sentences(info.method, values)
        if not info.method and info.category != "Output" and not info.id.startswith("core."):
            found = [f"{info.name} ({info.id} {info.version}) was used."]
        card = model_of(node.step)
        chosen = [self._uses[node.name].params.get(port.name) for port in info.inputs if port.picker]
        to_cite = [Reference(text=text, link=page) for each in chosen for text, page in cited(each)]
        to_cite += [reference(doi) for doi in sentences(info.cite, values)]
        to_cite += [reference(doi) for doi in (card.cite if card else [])]
        if found and to_cite:
            numbers = ", ".join(str(self._number(each)) for each in to_cite)
            found[0] = f"{found[0].rstrip('.')} [{numbers}]."
        return " ".join(found)

    def _number(self, wanted: Reference) -> int:
        if wanted not in self.references:
            self.references.append(wanted)
        return self.references.index(wanted) + 1


def reference(entry: str) -> Reference:
    """`entry`: a DOI, or the address of a page."""
    link = entry if entry.startswith("https://") else f"https://doi.org/{entry}"
    return Reference(text=_texts().get(entry, ""), link=link)


@cache
def _texts() -> dict[str, str]:
    return json.loads(Path(__file__).with_name("references.json").read_text(encoding="utf-8"))
