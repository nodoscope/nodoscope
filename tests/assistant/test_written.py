"""Workflows as an assistant writes them."""

from __future__ import annotations

import json
from typing import Any

import pytest

from nodoscope.assistant.written import Written, join, read, write
from nodoscope.contracts import NodeInfo, Workflow, read_workflow
from nodoscope.engine.packs import core_pack
from nodoscope.errors import Trouble
from nodoscope.templates import templates

from ..engine.tools import flow

NODES = {info.id: info for info in core_pack().catalog.nodes}


def named(name: str) -> NodeInfo:
    if info := NODES.get(f"core.{name}"):
        return info
    raise Trouble(f'There is no node "{name}".')


def written(**parts: Any) -> Written:
    return read(json.dumps(parts), named, NODES.get)


def wires(flow: Workflow) -> list[str]:
    return [f"{'.'.join(wire.from_)} > {'.'.join(wire.to)}" for wire in flow.wires]


@pytest.mark.parametrize(
    "wire",
    [
        "a.image > b.image",
        " a.image->b.image ",
        "a.image → b.image",
        {"from": "a.image", "to": "b.image"},
        {"from": ["a", "image"], "to": ["b", "image"]},
    ],
)
def test_a_wire(wire: Any) -> None:
    new = written(nodes={"a": {"type": "load_images"}, "b": {"type": "core.threshold"}}, wires=[wire])
    assert wires(new.flow) == ["a.image > b.image"]


@pytest.mark.parametrize("wire", ["a > b", "a.image b.image", ["a.image", "b.image"], None, 3, {"a.image": "b.image"}])
def test_a_wire_that_cant_be_read(wire: Any) -> None:
    with pytest.raises(Trouble):
        written(nodes={"a": {"type": "load_images"}, "b": {"type": "threshold"}}, wires=[wire])


@pytest.mark.parametrize(
    "node",
    [
        {"type": "threshold", "params": {"adjust": 0.9}},
        {"type": "core.threshold", "version": "0.0.1", "settings": {"adjust": 0.9}, "params": None},
        {"type": "threshold", "adjust": 0.9},
    ],
)
def test_settings_wherever_they_stand(node: dict[str, Any]) -> None:
    new = written(name=None, nodes={"find": node}, remove=None)
    assert new.settings == {"find.adjust": 0.9} and new.remove == [] and new.start == ""
    use = new.flow.nodes["find"]
    assert use.params == {} and use.version == NODES["core.threshold"].version, "the version of today"


@pytest.mark.parametrize("text", ['{"nodes": ', '{"nodes": []}', '{"nodes": {"a": "threshold"}}', '{"wires": "a > b"}'])
def test_what_cant_be_read_shows_an_example(text: str) -> None:
    with pytest.raises(Trouble) as problem:
        read(text, named, NODES.get)
    assert '"wires": ["images.image > find.image"' in problem.value.hint


def test_a_node_of_a_pack_that_isnt_installed() -> None:
    """The check says what is missing, as for a file."""
    assert written(nodes={"cells": {"type": "cellpose.find"}}).flow.nodes["cells"].type == "cellpose.find"
    with pytest.raises(Trouble, match='no node "find_cells"'):
        written(nodes={"cells": {"type": "find_cells"}})


OLD = flow(
    {
        "images": ("load_images", {"source": "photos"}, {"ui": {"x": 40, "y": 60}}),
        "find": ("threshold", {"adjust": 0.8}, {"ui": {"x": 340, "y": 90}}),
        "measure": ("measure_objects", {}, {"ui": {"x": 640, "y": 60}}),
        "report": ("report", {}, {"ui": {"x": 940, "y": 60}}),
        "draw": ("draw_objects", {}, {"ui": {"x": 940, "y": 700}}),
    },
    "images.image > find.image",
    "find.labels > measure.labels",
    "images.image > draw.image",
    "measure.objects > draw.objects",
    "draw.file > report.pictures",
    pack="core",
)


def test_changes() -> None:
    new = written(
        nodes={"smooth": {"type": "smooth"}, "chart": {"type": "bar_chart"}, "find": {"type": "threshold"}},
        wires=["images.image > smooth.image", "smooth.image > find.image", "chart.file > report.pictures"],
        remove="measure",
    )
    flow = join(OLD, new, NODES.get)
    assert wires(flow) == [
        "images.image > draw.image",
        "draw.file > report.pictures",
        "images.image > smooth.image",
        "smooth.image > find.image",  # instead of the old one, because only one can end there
        "chart.file > report.pictures",  # besides the old one
    ]
    places = {name: (use.ui.x, use.ui.y) for name, use in flow.nodes.items()}
    assert places == {
        "images": (40, 60),
        "find": (340, 90),  # where the old one was
        "report": (940, 60),
        "draw": (940, 700),
        "smooth": (40, 1220),
        "chart": (340, 1220),
    }
    assert flow.nodes["find"].params == {}
    assert OLD.nodes["find"].params == {"adjust": 0.8} and "smooth" not in OLD.nodes, "the old one stays as it was"


def test_what_isnt_there_cant_be_removed() -> None:
    with pytest.raises(Trouble, match="no node sizes to remove") as problem:
        join(OLD, written(remove=["sizes", "draw"]), NODES.get)
    assert problem.value.hint == "There are: images, find, measure, report, draw"


def test_a_new_workflow_has_no_places() -> None:
    """So the editor arranges it."""
    flow = join(Workflow(), written(nodes={"a": {"type": "load_images"}, "b": {"type": "threshold"}}), NODES.get)
    assert {(use.ui.x, use.ui.y) for use in flow.nodes.values()} == {(0, 0)}


def test_every_template_can_be_read_again() -> None:
    for own in (False, True):
        for name, file in templates(own).items():
            flow = read_workflow(file.read_bytes())
            text = write(flow, NODES.get)
            again = join(Workflow(), read(text, named, NODES.get), NODES.get)
            assert wires(again) == wires(flow) and [*again.nodes] == [*flow.nodes], name
            assert '"ui":' not in text and "corners" not in text, name
            assert {name: use.mode for name, use in again.nodes.items()} == {
                name: use.mode for name, use in flow.nodes.items()
            }, name
