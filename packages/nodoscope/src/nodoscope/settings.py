"""Settings of a workflow, changed in words such as threshold.adjust = 0.9. For the command line and for assistants.

Nodes and settings have a name in the file and another one in the editor. Both are understood, and so is the type of a
node if there is only one of it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from nodoscope.contracts import Input, NodeInfo, NodeUse, Param, Workflow
from nodoscope.engine.samples import PREFIX
from nodoscope.errors import Trouble

MODES = ("run", "bypass", "mute")
WORDS = {"true": True, "yes": True, "on": True, "false": False, "no": False, "off": False}
#: Plots that are in a file don't have to be drawn. Both kinds of nodes have the same ports, so all wires fit.
#: The editor has the same list in graph/files.ts.
READERS = {"core.draw_regions": ("core.load_regions", "file")}

#: What a node says about itself, by its type, such as core.threshold. None: its pack isn't installed.
type Find = Callable[[str], NodeInfo | None]


def change(workflow: Workflow, find: Find, changes: Mapping[str, JsonValue], folder: Path) -> Workflow:
    """With these settings. A node without a setting behind it gets a mode: run, bypass or mute.

    New settings switch on a node that is switched off, because nobody changes them for nothing. An empty value stands
    for the usual one. `folder` is where relative paths in these changes begin.
    """
    nodes, modes = dict(workflow.nodes), dict[str, Any]()
    for place, value in flat(changes).items():
        name, setting = _place(workflow, find, place.strip())
        use, info = nodes[name], find(nodes[name].type)
        if isinstance(value, str):
            value = value.strip()
        if not setting:
            if value not in MODES:
                raise Trouble(
                    f'"{place}" is a node, so it can only be "run", "bypass" or "mute".',
                    "bypass: its input goes on unchanged. mute: neither it nor what needs it runs. "
                    f"For a setting, name that as well, such as {name}.{_first_setting(info)}.",
                )
            modes[name] = value
            continue
        kind = _setting(info, use.title or (info.name if info else name), setting)
        key = kind.name if kind else setting
        params = {name: old for name, old in use.params.items() if name != key}
        if value not in (None, ""):
            modes.setdefault(name, "run")
            if isinstance(kind, Param) and kind.kind == "areas" and isinstance(value, str) and use.type in READERS:
                nodes[name] = _reading(use, find, value, folder)
                continue
            params[key] = _value(kind, value, folder)
        nodes[name] = use.model_copy(update={"params": params})
    for name, mode in modes.items():
        nodes[name] = nodes[name].model_copy(update={"mode": mode})
    return workflow.model_copy(update={"nodes": nodes})


def _reading(use: NodeUse, find: Find, file: str, folder: Path) -> NodeUse:
    """Instead of what somebody would have drawn."""
    kind, port = READERS[use.type]
    info = find(kind)
    version = info.version if info else use.version
    return use.model_copy(update={"type": kind, "version": version, "params": {port: _path(file, folder)}})


def flat(changes: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """{"threshold": {"adjust": 0.9}} means the same as {"threshold.adjust": 0.9}. Assistants write both, and also
    {"threshold": {"params": {"adjust": 0.9}}}, as in the file of a workflow."""
    found: dict[str, JsonValue] = {}
    for place, value in changes.items():
        if not isinstance(value, dict):
            found[place] = value
            continue
        for name, each in value.items():
            if name in ("params", "settings") and isinstance(each, dict):
                found |= {f"{place}.{setting}": one for setting, one in each.items()}
            else:
                found[place if name in ("", "mode", "run") and each in MODES else f"{place}.{name}"] = each
    return found


def titles(workflow: Workflow, find: Find) -> dict[str, str]:
    """What the editor shows for each node."""
    return {name: use.title or (info.name if (info := find(use.type)) else use.type)
            for name, use in workflow.nodes.items()}  # fmt: skip


def settings_of(info: NodeInfo) -> list[Param | Input]:
    """All that somebody can set on the node itself: also files and models, which are inputs."""
    return [*(port for port in info.inputs if port.picker or port.models), *info.params]


def _place(workflow: Workflow, find: Find, wanted: str) -> tuple[str, str]:
    """The name of a node, and of its setting if there is one. A title can have a dot in it, too."""
    if name := called(workflow, find, wanted):
        return name, ""
    node, dot, setting = wanted.rpartition(".")
    if dot and (name := called(workflow, find, node.strip())):
        return name, setting.strip()
    if not dot and (nodes := [name for name, use in workflow.nodes.items() if _named(find(use.type), wanted)]):
        places = " or ".join(f"{name}.{wanted}" for name in nodes)
        raise Trouble(f'"{wanted}" is a setting, so name its node as well.', f"Write {places}.")
    known = ", ".join(f"{name} ({title})" for name, title in titles(workflow, find).items())
    advice = "" if dot else "Name the node and its setting, such as threshold.adjust. "
    raise Trouble(f'There is no node "{node if dot else wanted}".', f"{advice}The nodes are: {known}")


def called(workflow: Workflow, find: Find, wanted: str) -> str | None:
    """The node with this name, with this title in the editor, or of this type."""
    if wanted in workflow.nodes:
        return wanted
    word, shown = wanted.casefold(), titles(workflow, find)
    by_title = [name for name, title in shown.items() if title.casefold() == word]
    by_type = [name for name, use in workflow.nodes.items() if word in _types(use, find)]
    same = by_title or by_type
    if len(same) > 1:
        raise Trouble(f'There are {len(same)} nodes called "{wanted}".', f"Name one of them: {', '.join(same)}")
    return same[0] if same else None


def _types(use: NodeUse, find: Find) -> tuple[str, ...]:
    """With and without its pack, and as the list of nodes calls it."""
    info = find(use.type)
    return use.type, use.type.partition(".")[2], info.name.casefold() if info else ""


def _setting(info: NodeInfo | None, title: str, wanted: str) -> Param | Input | None:
    """None if nobody knows the settings of this node."""
    if info is None:
        return None
    if found := _named(info, wanted):
        return found
    known = ", ".join(map(_described, settings_of(info)))
    raise Trouble(f'{title} has no setting "{wanted}".', f"It has: {known}" if known else "It has none.")


def _described(setting: Param | Input) -> str:
    """Its name, what the editor calls it, and what one can choose. So the next try can be right."""
    about = [] if _alike(setting.name, setting.label) else [setting.label]
    if isinstance(setting, Param) and setting.choices:
        about.append(" | ".join(choice.value for choice in setting.choices))
    return f"{setting.name} ({', '.join(about)})" if about else setting.name


def _named(info: NodeInfo | None, wanted: str) -> Param | Input | None:
    """The setting with this name, or with this text in the editor."""
    known = settings_of(info) if info else []
    for same in (lambda each: each.name == wanted, lambda each: each.label.casefold() == wanted.casefold()):
        if found := next(filter(same, known), None):
            return found
    return None


def _alike(name: str, label: str) -> bool:
    return name.replace("_", " ") == label.casefold()


def _first_setting(info: NodeInfo | None) -> str:
    return next((each.name for each in settings_of(info)), "setting") if info else "setting"


def _value(kind: Param | Input | None, value: JsonValue, folder: Path) -> Any:
    """As the kind of value that the setting has. If it can't be that, it stays, and the check explains the problem."""
    if isinstance(kind, Input):
        return _path(value, folder) if kind.picker else value
    match kind and kind.kind:
        case "areas" | "points":  # numbers that count as a person's must come from a person
            file = " If they are in a file, write its name here." if kind.kind == "areas" else ""
            raise Trouble(f'"{kind.label}" is what a person draws on the image.', f"That needs the editor.{file}")
        case "number" | "whole":
            return _number(value)
        case "switch" if isinstance(value, str):
            return WORDS.get(value.lower(), value)
        case "columns" | "classes" if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        case "choice" if isinstance(value, str) and value not in [choice.value for choice in kind.choices]:
            labels = {choice.label.casefold(): choice.value for choice in kind.choices}
            return labels.get(value.casefold(), value)
        case "text" | "column" if isinstance(value, int | float) and not isinstance(value, bool):
            return str(value)
    return value


def _number(value: JsonValue) -> JsonValue:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return value
    try:
        number = float(value)
    except ValueError:
        return value
    return int(number) if number.is_integer() else number


def _path(value: JsonValue, folder: Path) -> JsonValue:
    if isinstance(value, list):
        return [_path(each, folder) for each in value]
    if not isinstance(value, str) or value.strip().startswith(PREFIX):
        return value
    return str(folder / Path(value.strip()).expanduser())
