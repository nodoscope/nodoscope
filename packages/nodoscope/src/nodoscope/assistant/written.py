"""Workflows as an assistant writes them: short, or only with what is new in one that is there already."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from pydantic import JsonValue

from nodoscope.contracts import NodeInfo, NodeUse, Workflow, read_workflow
from nodoscope.contracts.workflow import FORMAT, Look, plain_workflow
from nodoscope.engine.graph import listed
from nodoscope.errors import Trouble
from nodoscope.settings import Find

END = re.compile(r"\s*([\w-]+)\.(\w+)\s*")
WIRE = re.compile(rf"{END.pattern}(?:->|→|>){END.pattern}")
COLUMN, ROW = 300, 520  # pixels of the canvas that a new node needs
EXAMPLE = """{"name": "Count seeds",
 "nodes": {"images": {"type": "core.load_images", "params": {"source": "photos"}},
           "find": {"type": "core.threshold", "params": {"objects": "dark"}},
           "measure": {"type": "core.measure_objects"},
           "counts": {"type": "core.summarise"}},
 "wires": ["images.image > find.image", "find.labels > measure.labels", "measure.objects > counts.objects"]}"""
MORE = """{"from": "own/count-nuclei",
 "nodes": {"smooth": {"type": "core.smooth", "params": {"size": 2}}},
 "wires": ["background.image > smooth.image", "smooth.image > threshold.image"],
 "remove": ["sizes"]}"""


@dataclass(frozen=True)
class Written:
    start: str  # the workflow that it changes. Empty: none
    flow: Workflow
    settings: dict[str, JsonValue]  # of the new nodes, by node.setting
    remove: list[str]


def read(text: str, node: Callable[[str], NodeInfo], find: Find) -> Written:
    """The settings aren't in the workflow that comes back. They are looked at like all others, and so a person's points
    can't come from here. The pack may be missing in front of the type of a node, and so may versions. `node` complains
    if there is none with this name, and `find` doesn't."""
    try:
        data = {key: value for key, value in json.loads(text).items() if value is not None}
    except ValueError as problem:
        raise _unreadable(f"This workflow isn't valid JSON: {problem}.") from None
    start, remove = data.pop("from", ""), data.pop("remove", [])
    nodes, wires = data.get("nodes", {}), data.get("wires", [])
    if not isinstance(nodes, dict) or not all(isinstance(each, dict) for each in nodes.values()):
        raise _unreadable("The nodes of this workflow can't be read.")
    if not isinstance(wires, list):
        raise _unreadable("The wires of this workflow can't be read.")
    settings: dict[str, JsonValue] = {}
    data["nodes"] = {}
    for name, use in nodes.items():
        settings |= {f"{name}.{key}": value for key, value in _params(use)}
        kind = str(use.get("type", ""))
        info = find(kind) if "." in kind else node(kind)
        data["nodes"][name] = use | ({"type": info.id, "version": info.version} if info else {"version": "0.0.0"})
    data["wires"] = [_wire(each) for each in wires]
    flow = read_workflow(json.dumps({"nodoscope": FORMAT} | data))
    return Written(str(start), flow, settings, [*map(str, remove if isinstance(remove, list) else [remove])])


def _params(use: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    """Takes the settings out of a node, wherever the assistant has put them: in params, in settings or beside them."""
    for name in ("params", "settings"):
        if isinstance(params := use.pop(name, None) or {}, dict):
            yield from params.items()
    for name in {*use} - {*NodeUse.model_fields}:
        yield name, use.pop(name)


def _unreadable(message: str) -> Trouble:
    return Trouble(message, f"It should look like this: {EXAMPLE}")


def _wire(wire: Any) -> Any:
    """Also in the short form: images.image > find.image."""
    if isinstance(wire, dict):
        return {key: end.group(1, 2) if isinstance(value, str) and (end := END.fullmatch(value)) else value
                for key, value in wire.items()}  # fmt: skip
    if isinstance(wire, str) and (ends := WIRE.fullmatch(wire)):
        return {"from": ends.group(1, 2), "to": ends.group(3, 4)}
    raise Trouble(f"This wire can't be read: {json.dumps(wire)}.", "Write it like this: images.image > find.image")


def join(old: Workflow, new: Written, find: Find) -> Workflow:
    """A new node takes the place of an old one with the same name. So does a new wire, unless several can end there."""
    if strangers := [name for name in new.remove if name not in old.nodes]:
        raise Trouble(f"There is no node {listed(strangers)} to remove.", f"There are: {', '.join(old.nodes)}")
    nodes = {name: use for name, use in old.nodes.items() if name not in new.remove}
    left = min((use.ui.x for use in nodes.values()), default=0)
    below = max((use.ui.y for use in nodes.values()), default=0) + ROW
    for name, use in new.flow.nodes.items():
        if before := nodes.get(name):  # what the user calls it stays as well
            nodes[name] = use.model_copy(update={"ui": before.ui, "title": use.title or before.title})
            continue
        # New ones stand in a row below the others, where they cover nothing. If all are new, the editor finds places.
        nodes[name] = use.model_copy(update={"ui": Look(x=left, y=below) if old.nodes else Look()})
        left += COLUMN
    several = {(name, port.name) for name, use in nodes.items() if (info := find(use.type))
               for port in info.inputs if port.several}  # fmt: skip
    taken = {wire.to for wire in new.flow.wires} - several
    stay = [wire for wire in old.wires if wire.from_[0] in nodes and wire.to[0] in nodes and wire.to not in taken]
    wires = stay + [wire for wire in new.flow.wires if wire not in stay]
    said = {"name": new.flow.name or old.name, "description": new.flow.description or old.description}
    return old.model_copy(update={"nodes": nodes, "wires": wires, **said})


def write(flow: Workflow, find: Find) -> str:
    """Only what `read` understands, so without what a person has drawn, and without places on the canvas."""
    nodes = plain_workflow(flow).get("nodes", {})
    for use in nodes.values():
        info = find(use["type"])
        drawn = {param.name for param in info.params if param.kind in ("areas", "points")} if info else set()
        if params := {name: value for name, value in use.pop("params", {}).items() if name not in drawn}:
            use["params"] = params
        use.pop("ui", None)
        use.pop("version", None)
    wires = [f"{'.'.join(wire.from_)} > {'.'.join(wire.to)}" for wire in flow.wires]
    return json.dumps({"name": flow.name, "nodes": nodes, "wires": wires}, ensure_ascii=False)
