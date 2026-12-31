"""Describe the nodes of a pack, so that the server never has to import it.

    python -m nodoscope_sdk.inspect mypack --out nodes.json

Run it with the Python of the pack's own environment.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import inspect
import json
import os
import pkgutil
import re
import sys
import time
import types
import typing
from collections.abc import Callable, Iterator
from importlib import metadata
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin

import nodoscope_sdk
from nodoscope_sdk.context import Context
from nodoscope_sdk.decorator import (
    CONDITION,
    Advanced,
    Choices,
    Classes,
    Column,
    Draw,
    Label,
    Models,
    Number,
    OnCard,
    Picker,
    Slider,
    Text,
)
from nodoscope_sdk.files import Collection, Expand, File, Model, Several
from nodoscope_sdk.raster import Image, Labels
from nodoscope_sdk.rows import Objects, Regions, Table
from nodoscope_sdk.story import Story

PROTOCOL = 1
WIRES: tuple[type, ...] = (Image, Labels, Objects, Regions, Table, Model, File)


class BadNode(TypeError):
    """The function can't become a node. The message says what to change."""


def label_of(name: str) -> str:
    return name.replace("_", " ").capitalize()


def split_annotation(annotation: Any) -> tuple[Any, tuple[Any, ...], bool]:
    """The type itself, the notes attached with Annotated, and whether None is allowed."""
    notes: tuple[Any, ...] = ()
    optional = False
    while True:
        if get_origin(annotation) is typing.Annotated:
            annotation, *more = get_args(annotation)
            notes = (*more, *notes)
        elif get_origin(annotation) in (Union, types.UnionType) and type(None) in get_args(annotation):
            rest = [option for option in get_args(annotation) if option is not type(None)]
            if len(rest) != 1:
                return annotation, notes, True
            annotation, optional = rest[0], True
        else:
            return annotation, notes, optional


def find(notes: tuple[Any, ...], kind: type) -> Any:
    return next((note for note in notes if isinstance(note, kind) or note is kind), None)


def is_wire(kind: Any) -> bool:
    return isinstance(kind, type) and issubclass(kind, WIRES)


def help_of(function: Callable[..., Any]) -> tuple[str, dict[str, str]]:
    """The docstring without its Args, and the text of each argument."""
    doc = inspect.getdoc(function) or ""
    text, _, rest = doc.partition("\nArgs:\n")
    described: dict[str, str] = {}
    name = ""
    for line in inspect.cleandoc(rest).splitlines():
        if found := re.match(r"(\w+): *(.*)", line):
            name = found[1]
            described[name] = found[2]
        elif name and line.startswith(" "):
            described[name] += " " + line.strip()
        elif line.strip():
            break
    return text.strip(), described


def describe_setting(where: str, name: str, annotation: Any, default: Any, text: str) -> dict[str, Any]:
    kind, notes, optional = split_annotation(annotation)
    required = default is inspect.Parameter.empty
    if required:  # the user has to set it
        default = None
    found: dict[str, Any] = {
        "name": name,
        "label": label_of(name),
        "default": list(default) if isinstance(default, tuple) else default,  # as it is in JSON
        "help": text,
        "optional": optional,
    }
    if note := find(notes, Label):
        found["label"] = note.text
    if find(notes, Advanced):
        found["advanced"] = True
    if limits := find(notes, Slider) or find(notes, Number):
        found |= {"min": limits.min, "max": limits.max, "step": limits.step, "unit": limits.unit}
        found["slider"] = isinstance(limits, Slider)
    if card := find(notes, OnCard):
        if kind not in (int, float) or not optional or default is not None:
            raise BadNode(f"{where}: {name!r} is on a card, so it should be a number that is empty at the beginning.")
        found |= {"of": card.of, "usual": card.entry}
    column = find(notes, Column)
    if drawn := find(notes, Draw):
        found |= {"kind": drawn.what, "of": drawn.on}
    elif known := find(notes, Classes):
        found |= {"kind": "classes", "of": known.of}
    elif column:
        found |= {"kind": "columns" if get_origin(kind) is list else "column", "of": column.of}
        found["numbers"] = column.numbers
    elif get_origin(kind) is Literal:
        options = get_args(kind)
        if not all(isinstance(option, str) for option in options):
            raise BadNode(f"{where}: the choices of {name!r} must be texts.")
        names = getattr(find(notes, Choices), "labels", {})
        found |= {"kind": "choice", "choices": [{"value": o, "label": names.get(o, label_of(o))} for o in options]}
        if default is not None and default not in options:
            raise BadNode(f"{where}: the default of {name!r} isn't one of its choices.")
    elif kind in (bool, int, float, str):
        found["kind"] = {bool: "switch", int: "whole", float: "number", str: "text"}[kind]
        if note := find(notes, Text):
            found["lines"] = note.lines
        if default is not None and not isinstance(default, (int, float) if kind is float else kind):
            raise BadNode(f"{where}: the default of {name!r} should be of type {kind.__name__}.")
        if kind is float and default is not None:
            found["default"] = float(default)
    else:
        raise BadNode(
            f"{where}: {name!r} has the type {kind}. A setting is bool, int, float, str or Literal. An input is "
            f"{', '.join(wire.__name__ for wire in WIRES)}, or a Collection of one of them."
        )
    if default is None and not optional and not required:
        raise BadNode(f"{where}: {name!r} has the default None, so its type should be `... | None`.")
    return found


def describe_output(where: str, name: str, annotation: Any) -> dict[str, Any]:
    kind, notes, _ = split_annotation(annotation)
    expands = get_origin(kind) is Expand
    if expands:
        kind = get_args(kind)[0]
    if not is_wire(kind):
        raise BadNode(
            f"{where}: the result {name!r} has the type {kind}. It should be one of the types that wires carry."
        )
    if kind is Model:
        raise BadNode(f"{where}: the result {name!r} is a model. Nodes can use models, but not make them yet.")
    label = find(notes, Label)
    return {"name": name, "label": label.text if label else label_of(name), "type": kind.wire, "expands": expands}


def story_of(function: Callable[..., Any]) -> str:
    """The name of the argument that gets the story of the inputs. Empty if there is none."""
    return next((name for name, kind in typing.get_type_hints(function).items() if kind is Story), "")


def check_sentences(where: str, texts: list[str], inputs: list[dict[str, Any]], params: list[dict[str, Any]]) -> None:
    """A sentence with a wrong name would never appear, and nobody would notice."""
    choices = {param["name"]: [option["value"] for option in param.get("choices", [])] for param in params}
    known = {*choices, *(port["name"] for port in inputs), "count"}
    counted = [port["name"] for port in inputs if port["all"] and not port["several"]]
    shown = {*choices, *(port["name"] for port in inputs if port["type"] == "Model"), *counted, "count"}
    for text in texts:
        rest = text
        while found := CONDITION.match(rest):
            _, name, _, value = found.groups()
            if name not in known:
                raise BadNode(f"{where}: {text!r} depends on {name!r}, but there is no such setting or input.")
            if value is not None and choices.get(name) and value not in choices[name]:
                raise BadNode(f"{where}: {text!r} depends on the choice {value!r}, which {name!r} doesn't have.")
            rest = rest[found.end() :]
        for name in re.findall(r"\{(.*?)\}", rest):
            if name not in shown:
                raise BadNode(f"{where}: {text!r} shows {name!r}, but there is no such setting.")


def describe(function: Callable[..., Any]) -> dict[str, Any]:
    """Everything the editor and the server need to know about one node."""
    basics = function.__nodoscope__  # type: ignore[attr-defined]
    where = basics["id"]
    hints = typing.get_type_hints(function, include_extras=True)
    text, described = help_of(function)
    if not text:
        raise BadNode(f"{where}: needs a docstring. It is the help that people see.")
    names = list(inspect.signature(function).parameters.values())
    if not names or hints.get(names[0].name) is not Context:
        raise BadNode(f"{where}: the first argument should be `ctx: Context`.")
    inputs, params = [], []
    for argument in names[1:]:
        if argument.name not in hints:
            raise BadNode(f"{where}: the argument {argument.name!r} has no type.")
        kind, notes, optional = split_annotation(hints[argument.name])
        if kind is Story:
            continue
        several = get_origin(kind) is Several
        everything = several or get_origin(kind) is Collection
        if everything:
            kind = get_args(kind)[0]
        about = described.pop(argument.name, "")
        if not is_wire(kind):
            params.append(describe_setting(where, argument.name, hints[argument.name], argument.default, about))
            continue
        label, picker, models = find(notes, Label), find(notes, Picker), find(notes, Models)
        if picker and kind is Model:
            raise BadNode(f"{where}: {argument.name!r} is a model, so it needs Models(...) and not Picker(...).")
        if models and (kind is not Model or everything):
            raise BadNode(f"{where}: {argument.name!r} has Models(...), so it should be one Model.")
        if several and picker:
            raise BadNode(f"{where}: {argument.name!r} gets several wires, so nobody can choose files for it.")
        if optional and argument.default is not None:
            raise BadNode(f"{where}: the optional input {argument.name!r} needs `= None`.")
        inputs.append(
            {
                "name": argument.name,
                "label": label.text if label else label_of(argument.name),
                "type": kind.wire,
                "all": everything,
                "several": several,
                "optional": optional,
                "picker": picker and {"endings": list(picker.endings), "many": picker.many},
                "models": list(models.tasks) if models else [],
                "help": about,
            }
        )
    if described:
        raise BadNode(f"{where}: the docstring describes {', '.join(described)}, but there is no such argument.")
    known = {entry["name"]: entry for entry in inputs}
    for setting in params:
        if not setting.get("of"):
            continue
        if setting["of"] not in known:
            raise BadNode(f"{where}: {setting['name']!r} refers to the input {setting['of']!r}, which doesn't exist.")
        target = known[setting["of"]]
        if setting["kind"] in ("areas", "points") and (target["type"] != "Image" or target["all"]):
            raise BadNode(f"{where}: {setting['name']!r} is drawn on {setting['of']!r}, so that should be an Image.")
        if (setting["kind"] == "classes" or setting.get("usual")) and target["type"] != "Model":
            raise BadNode(f"{where}: {setting['name']!r} belongs to {setting['of']!r}, so that should be a Model.")
        if target["several"]:
            raise BadNode(f"{where}: {setting['name']!r} belongs to {setting['of']!r}, but that gets several wires.")
    if unknown := [name for name in basics["learns"] if name not in known]:
        raise BadNode(f"{where}: it learns from {unknown[0]!r}, but there is no such input.")
    check_sentences(where, [*basics["cite"], *basics["method"], basics["program_when"]], inputs, params)
    returns = hints.get("return")
    if returns in (None, type(None)):
        raise BadNode(f"{where}: needs a return type, for example `-> Image`.")
    if isinstance(returns, type) and issubclass(returns, tuple) and hasattr(returns, "_fields"):
        fields = typing.get_type_hints(returns, include_extras=True)
        outputs = [describe_output(where, name, fields[name]) for name in returns._fields]
    else:
        kind = split_annotation(returns)[0]
        inner = get_args(kind)[0] if get_origin(kind) is Expand else kind
        outputs = [describe_output(where, getattr(inner, "wire", "result").lower(), returns)]
    story = bool(story_of(function))
    return {**basics, "help": text, "inputs": inputs, "params": params, "outputs": outputs, "story": story}


# --- a whole pack ---


def own_sources(module: types.ModuleType, package: str) -> tuple[set[Path], set[str]]:
    """The file of a module and the files of the same pack that it imports, directly or not. Then the other modules."""
    found: set[Path] = set()
    others: set[str] = set()
    waiting = [module.__name__]
    while waiting:
        name = waiting.pop()
        loaded = sys.modules.get(name)
        path = Path(loaded.__file__) if loaded and getattr(loaded, "__file__", None) else None
        if path is None or path in found:
            continue
        found.add(path)
        home = name if path.name == "__init__.py" else name.rpartition(".")[0]
        for line in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(line, ast.Import):
                targets = [alias.name for alias in line.names]
            elif isinstance(line, ast.ImportFrom):
                base = line.module or ""
                if line.level:
                    start = home.split(".")[: len(home.split(".")) - line.level + 1]
                    base = ".".join([*start, *([line.module] if line.module else [])])
                targets = [base, *(f"{base}.{alias.name}" for alias in line.names)]
            else:
                continue
            for target in targets:
                if target == package or target.startswith(package + "."):
                    waiting.append(target)
                elif target:
                    others.add(target.partition(".")[0])
    return found, others


def hash_of(files: set[Path]) -> str:
    """Independent of the order of files and of the line endings that Git chose."""
    parts = sorted(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() for path in files)
    return hashlib.sha256("".join(parts).encode()).hexdigest()


def modules_of(package: str) -> Iterator[types.ModuleType]:
    root = importlib.import_module(package)
    yield root
    for entry in pkgutil.walk_packages(getattr(root, "__path__", []), package + "."):
        yield importlib.import_module(entry.name)


def packages_of(modules: set[str]) -> list[str]:
    """The names to install for these modules: skimage comes from scikit-image."""
    installed = metadata.packages_distributions()
    names = {name for module in modules - set(sys.stdlib_module_names) for name in installed.get(module, [])}
    return sorted({re.sub(r"[-_.]+", "-", name).lower() for name in names} - {"nodoscope", "nodoscope-sdk"})


def catalog(package: str, pack: str = "", version: str = "", distribution: str = "") -> dict[str, Any]:
    nodes: dict[str, dict[str, Any]] = {}
    imported: set[str] = set()
    for module in list(modules_of(package)):  # load all of them first, because a node may import another one later
        for function in vars(module).values():
            if not hasattr(function, "__nodoscope__") or function.__module__ != module.__name__:
                continue
            described = describe(function)
            if described["id"] in nodes:
                raise BadNode(f"Two nodes have the id {described['id']}.")
            files, others = own_sources(module, package)
            imported |= others
            described["function"] = f"{module.__name__}:{function.__name__}"
            described["code"] = hash_of(files)
            nodes[described["id"]] = described
    pack = pack or package.rpartition(".")[2]
    strangers = [name for name in nodes if name.split(".")[0] != pack]
    if strangers:
        raise BadNode(f"The nodes of the pack {pack!r} need ids that start with {pack!r}: {', '.join(strangers)}.")
    if distribution:
        version = version or metadata.version(distribution)
    return {
        "protocol": PROTOCOL,
        "pack": pack,
        "version": version or "0.0.0",
        "sdk": nodoscope_sdk.__version__,
        "uses": packages_of(imported),
        "nodes": list(nodes.values()),
    }


def write(path: Path, text: str) -> None:
    """In one step, so that nobody reads half of it."""
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(text, encoding="utf-8", newline="\n")
    for _ in range(50):
        try:
            part.replace(path)
            return
        except PermissionError:  # Windows, while another program reads the file
            time.sleep(0.02)
    part.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m nodoscope_sdk.inspect", description="Describe the nodes of a pack."
    )
    parser.add_argument("package", help="import name, for example mypack")
    parser.add_argument("--pack", default="", help="name of the pack, if it differs from the package")
    parser.add_argument("--version", default="")
    parser.add_argument("--distribution", default="", help="installed distribution, for its version")
    parser.add_argument("--out", type=Path, help="write to this file instead of the console")
    args = parser.parse_args(argv)
    sys.path.insert(0, "")
    try:
        found = catalog(args.package, args.pack, args.version, args.distribution)
    except BadNode as error:
        print(f"This pack can't be used yet.\n{error}", file=sys.stderr)
        return 1
    text = json.dumps(found, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        write(args.out, text)
        print(f"{len(found['nodes'])} nodes")
    else:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
