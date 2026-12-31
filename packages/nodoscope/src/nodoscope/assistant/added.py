"""Nodes that nobody has to write, for what only the user knows: how large a pixel is, and what a person has counted.

An assistant passes on what it has heard, and the workflow gets the nodes that belong to it. Small models fail if they
have to put these together themselves.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from contextlib import suppress
from itertools import chain, count
from pathlib import Path

from pydantic import JsonValue

from nodoscope.assistant.written import Written, join
from nodoscope.contracts import NodeUse, Workflow
from nodoscope.contracts.workflow import Wire
from nodoscope.errors import Trouble
from nodoscope.settings import READERS, Find, change
from nodoscope_sdk.units import METRES

type End = tuple[str, str]  # a node, and one of its outputs or inputs

IMAGES, SCALE, MEASURE = "core.load_images", "core.set_scale", "core.measure_objects"
SUMMARY, PER_REGION, COVER = "core.summarise", "core.count_per_region", "core.measure_cover"
DRAW, REPORT = "core.draw_objects", "core.report"
OBJECTS, AREAS, COUNTS = "core.compare_objects", "core.compare_areas", "core.compare_counts"

LENGTH = re.compile(r"(?<![\w.,-])(\d+(?:[.,]\d+)?(?:e-?\d+)?)\s*([a-zµμ]*)")
UNITS = {"nano": "nm", "micr": "um", "µ": "um", "μ": "um", "milli": "mm", "centi": "cm", "met": "m"}  # how they begin
THOUSANDS = re.compile(r"[1-9]\d{0,2},\d{3}")

#: What opens each kind of ground truth: a node, its setting for the files, its output, and its title
LOADS = {
    "counts": ("core.load_table", "source", "table", "Counted by hand"),
    "marks": ("core.load_objects", "files", "objects", "Marked by hand"),
    "labels": ("core.load_labels", "source", "labels", "Marked by hand"),
}
FITS = "core.fit_to_counts"  # compares counts as well, and learns from them
NAMES = ("truth", "outlines", "check")  # of the nodes that ground truth can bring
REPORTED = {  # what a check has for a report, and where it goes there
    OBJECTS: (("summary", "tables"), ("images", "tables")),
    AREAS: (("summary", "tables"), ("images", "tables")),
    COUNTS: (("summary", "tables"), ("rows", "tables"), ("chart", "pictures")),
}
TABLES = {".csv", ".tsv", ".xlsx", ".ods", ".parquet"}
#: Columns that say where an object is, as in Load objects. A table of counts has none of them.
PLACES = {"left", "xmin", "minx", "x1", "bx", "bboxleft", "bboxxmin", "x", "bboxx", "centerx", "centrex", "xcenter",
          "xcentre", "centroidx", "xcentroid", "cx", "xc", "xm", "bbox", "box"}  # fmt: skip
FEW = 10  # tables of a folder that are looked into


# --- the size of a pixel ---


def with_pixel_size(flow: Workflow, said: str, find: Find) -> Workflow:
    """As the user has said it. The node for it is switched on. If there is none, one comes right behind the images."""
    width, unit = _length(said)
    names = [name for name, use in flow.nodes.items() if use.type == SCALE]
    if not names:
        for load in [name for name, use in flow.nodes.items() if use.type == IMAGES]:
            name = _free(flow, "scale")
            after = [wire.to for wire in flow.wires if wire.from_ == (load, "image")]
            wires = [((load, "image"), (name, "image")), *(((name, "image"), end) for end in after)]
            flow = _and(flow, {name: _use(SCALE, find)}, wires, find)
            names.append(name)
    if not names:
        raise Trouble("This workflow opens no images, so there are no pixels.", "Leave pixel_size out.")
    settings = {"mode": "run", "width": width, "unit": unit, "height": None}
    return change(flow, find, dict.fromkeys(names, settings), Path())


def _length(said: str) -> tuple[float, str]:
    """0.65 um, 0,65 µm per pixel, or 1 px = 65 nanometres. With another number in it, nobody knows which one counts.
    And 1,200 nm can be a thousand or one."""
    found = [(number, _unit(word)) for number, word in LENGTH.findall(said.lower())]
    sizes = [(number, unit) for number, unit in found if unit]
    others = [number for number, unit in found if not unit and number != "1"]
    if len(sizes) == 1 and not others and not THOUSANDS.fullmatch(sizes[0][0]):
        number, unit = sizes[0]
        return float(number.replace(",", ".")), unit
    advice = f"Write only one number, without a comma, and one of these units: {', '.join(METRES)}."
    raise Trouble(f'"{said}" isn\'t the size of a pixel.', advice)


def _unit(word: str) -> str:
    return word if word in METRES else next((unit for begin, unit in UNITS.items() if word.startswith(begin)), "")


# --- what a person has marked or counted ---


def with_ground_truth(flow: Workflow, files: JsonValue, folder: Path, find: Find) -> Workflow:
    """With the nodes that compare the result with these files. `folder` is where their relative paths begin."""
    kind = _kind(flow, files, folder, find)
    objects = _into(flow, SUMMARY, "objects") or _last_objects(flow, find)
    cover = _into(flow, COVER, "labels")
    if kind == "counts":
        compares, port, found = COUNTS, "manual", _counts(flow) or objects
    elif kind == "marks" or objects:
        compares, port, found = OBJECTS, "truth", objects
    else:
        compares, port, found = AREAS, "truth", cover
    if not found:
        needed = "It measures an area, so it needs images in which a person has marked this area."
        advice = needed if cover else "Leave ground_truth out."
        raise Trouble("Nothing in this workflow can be compared with these files.", advice)
    flow, check = _with_check(flow, compares, port, found, find)

    load, setting, output, title = LOADS[kind]
    truth = _free(flow, "truth")
    nodes, wires, last = {truth: _use(load, find, title)}, [], (truth, output)
    if kind == "marks" and (image := _image_before(flow, found[0], find)):
        wires.append((image, (truth, "images")))
    if kind == "labels" and compares == OBJECTS:
        outlines = _free(flow, "outlines")
        nodes[outlines] = _use(MEASURE, find, "Measure the marks")
        wires.append((last, (outlines, "labels")))
        last = (outlines, "objects")
    flow = _and(flow, nodes, [*wires, (last, (check, port))], find)
    return change(flow, find, {f"{truth}.{setting}": files}, folder)


def _kind(flow: Workflow, files: JsonValue, folder: Path, find: Find) -> str:
    """counts: tables. marks: files of programs for marking, and maps. labels: images, each object in its own colour.

    Files that aren't there count as the last of these, and the check of the workflow says what is wrong with them."""
    paths = [folder / Path(str(each).strip()).expanduser() for each in (files if isinstance(files, list) else [files])]
    every = [file for path in paths for file in _files(path)]
    endings = {file.suffix.lower() for file in every} - {""}
    marks, labels = _endings("marks", find) - TABLES, _endings("labels", find)
    if endings & marks or any(map(_says_where, every[:FEW])):
        return "marks"
    images = {str(use.params.get("source")) for use in flow.nodes.values() if use.type == IMAGES}
    themselves = not images.isdisjoint(map(str, paths))
    if endings & TABLES and (themselves or not endings & labels):
        return "counts"
    if themselves:
        told = "Leave ground_truth out, or choose the files with the marks or counts."
        raise Trouble("These are the images themselves, and not what a person has marked in them.", told)
    if endings and not endings & labels:
        told = "That can be label images, files of COCO, YOLO, Pascal VOC, LabelMe or a map, or a table with counts."
        raise Trouble(f"Nothing in {json.dumps(files)} says what a person has marked or counted.", told)
    return "labels"


def _files(path: Path) -> list[Path]:
    """Those in a folder, or the one with this name, even if it isn't there."""
    with suppress(OSError):
        return [each for each in path.iterdir() if each.is_file()] if path.is_dir() else [path]
    return []


def _endings(kind: str, find: Find) -> set[str]:
    info = find(LOADS[kind][0])
    return {ending for port in info.inputs if port.picker for ending in port.picker.endings} if info else set()


def _says_where(file: Path) -> bool:
    """Has this table a row for each object, and not one for each image or plot?"""
    if file.suffix.lower() not in (".csv", ".tsv"):
        return False
    names: list[str] = []
    with suppress(OSError), file.open(encoding="utf-8-sig", errors="replace") as text:
        names = [re.sub(r"[\W_]|px$", "", name.casefold()) for name in re.split(r"[,;\t]", text.readline(5000))]
    return not PLACES.isdisjoint(names) and not any("count" in name for name in names)


def _with_check(flow: Workflow, kind: str, port: str, found: End, find: Find) -> tuple[Workflow, str]:
    """A node that compares, and its name. If there is one already, it forgets with what it has compared so far."""
    for name, use in flow.nodes.items():
        if use.mode == "run" and (use.type == kind or (use.type, kind) == (FITS, COUNTS)):
            flow = _without(flow, (name, port))
            waits = any(wire.to == (name, "found") and _waits(flow, wire.from_[0]) for wire in flow.wires)
            return (_and(flow, {}, [(found, (name, "found"))], find) if waits else flow), name
    name = _free(flow, "check")
    wires = [(found, (name, "found"))]
    for report in [each for each, use in flow.nodes.items() if use.type == REPORT]:
        wires += [((name, output), (report, end)) for output, end in REPORTED[kind]]
    if kind == OBJECTS:  # then the pictures show what is missing or too much
        ends = [wire.to for wire in flow.wires if wire.from_ == found and _type(flow, wire.to[0]) == DRAW]
        wires += [((name, "objects"), end) for end in ends]
    return _and(flow, {name: _use(kind, find)}, wires, find), name


def _without(flow: Workflow, end: End) -> Workflow:
    """Without the wire that ends here, and without the nodes before it that nothing else needs."""
    starts = {wire.from_[0] for wire in flow.wires if wire.to == end}
    flow = flow.model_copy(update={"wires": [wire for wire in flow.wires if wire.to != end]})
    for idle in starts - {wire.from_[0] for wire in flow.wires}:
        for before in [wire.to for wire in flow.wires if wire.to[0] == idle]:
            flow = _without(flow, before)
        flow = flow.model_copy(update={"nodes": {name: use for name, use in flow.nodes.items() if name != idle}})
    return flow


# --- what is in a workflow ---


def _counts(flow: Workflow) -> End | None:
    """The numbers for each region, or for each image if there are no regions."""
    runs = {name: use.type for name, use in flow.nodes.items() if use.mode == "run"}
    regions = [(name, "regions") for name, kind in runs.items() if kind == PER_REGION and not _waits(flow, name)]
    images = [(name, "table") for name, kind in runs.items() if kind == SUMMARY]
    return next(iter([*regions, *images]), None)


def _waits(flow: Workflow, name: str) -> bool:
    """Does this node need regions that nobody has drawn?"""
    sources = [flow.nodes.get(wire.from_[0]) for wire in flow.wires if wire.to == (name, "regions")]
    return _type(flow, name) == PER_REGION and any(
        use and use.type in READERS and not use.params.get("areas") for use in sources
    )


def _type(flow: Workflow, name: str) -> str:
    """Empty if a wire names a node that isn't there. The check says so."""
    return flow.nodes[name].type if name in flow.nodes else ""


def _into(flow: Workflow, kind: str, port: str) -> End | None:
    """What goes into a node of this type."""
    return next((wire.from_ for wire in flow.wires if (_type(flow, wire.to[0]), wire.to[1]) == (kind, port)), None)


def _last_objects(flow: Workflow, find: Find) -> End | None:
    """Those from which no others are made."""
    ends: dict[str, str] = {}
    for name, use in flow.nodes.items():
        info = find(use.type)
        if info and info.category in ("Detect", "Measure") and use.mode != "mute":
            for port in info.outputs:
                if port.type == "Objects":  # the others are what a filter has left out, or a model isn't sure about
                    ends.setdefault(name, port.name)
    used = {wire.from_ for wire in flow.wires if wire.to[0] in ends}
    return next((end for end in ends.items() if end not in used), None)


def _image_before(flow: Workflow, name: str, find: Find) -> End | None:
    """The image in which these objects were found: the nearest one on the way back."""
    way = [name]
    for each in way:  # which grows
        for wire in flow.wires:
            if wire.to[0] == each and wire.from_[0] not in way:
                info = find(_type(flow, wire.from_[0]))
                if info and any((port.name, port.type) == (wire.from_[1], "Image") for port in info.outputs):
                    return wire.from_
                way.append(wire.from_[0])
    return None


# --- new nodes ---


def _use(kind: str, find: Find, title: str | None = None) -> NodeUse:
    info = find(kind)
    return NodeUse(type=kind, version=info.version if info else "0.0.0", title=title)


def _free(flow: Workflow, wanted: str) -> str:
    names = chain([wanted], (f"{wanted}_{number}" for number in count(2)))
    return next(name for name in names if name not in flow.nodes)


def _and(flow: Workflow, nodes: Mapping[str, NodeUse], wires: Sequence[tuple[End, End]], find: Find) -> Workflow:
    new = Workflow(nodes=dict(nodes), wires=[Wire(from_=start, to=end) for start, end in wires])
    return join(flow, Written("", new, {}, []), find)
