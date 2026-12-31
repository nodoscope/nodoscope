"""The workflow file: what it accepts, what it refuses, and that writing it is stable."""

from __future__ import annotations

import json

import pytest

from nodoscope.contracts import BadFile, NodeUse, Wire, Workflow, read_workflow, write_workflow

EXAMPLE = {
    "nodoscope": 1,
    "name": "Count nuclei",
    "requires": {"packs": {"core": "0.1.0"}},
    "nodes": {
        "n1": {"type": "core.load_images", "version": "1.0.0", "params": {"source": "sample:nuclei"}},
        "n2": {"type": "core.threshold", "version": "1.0.0", "params": {"sigma": 1.5}, "ui": {"x": 320, "y": 0}},
    },
    "wires": [{"from": ["n1", "image"], "to": ["n2", "image"]}],
}


def test_reads_the_example() -> None:
    workflow = read_workflow(json.dumps(EXAMPLE))
    assert workflow.nodes["n2"].params == {"sigma": 1.5}
    assert workflow.wires[0].from_ == ("n1", "image")
    assert workflow.nodes["n1"].mode == "run"


def test_writing_is_stable_and_leaves_out_defaults() -> None:
    text = write_workflow(read_workflow(json.dumps(EXAMPLE)))
    assert text == write_workflow(read_workflow(text))
    data = json.loads(text)
    assert list(data)[:2] == ["nodoscope", "name"]
    assert "groups" not in data and "mode" not in data["nodes"]["n1"]
    assert data["wires"] == EXAMPLE["wires"]


def test_order_of_nodes_and_letters_survive() -> None:
    names = [f"n{i}" for i in range(12)]
    workflow = Workflow(
        name="Bäume zählen",
        nodes={name: NodeUse(type="core.threshold", version="1.0.0") for name in names},
        wires=[Wire(from_=("n0", "image"), to=("n1", "image"))],
    )
    text = write_workflow(workflow)
    assert "Bäume zählen" in text
    assert list(read_workflow(text).nodes) == names


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"nodoscope": 2}, "newer Nodoscope (format 2"),
        ({"nodoscope": "1"}, "unknown format number"),
        ({"nodoscope": True}, "unknown format number"),
        ({"colour": "red"}, "damaged at colour"),  # a typing mistake is not ignored
        ({"nodes": {"n 1": EXAMPLE["nodes"]["n1"]}}, "damaged at nodes → n 1"),
        ({"nodes": {"n1": {"type": "Threshold", "version": "1.0.0"}}}, "damaged at nodes → n1 → type"),
        ({"wires": [{"from": ["n1"], "to": ["n2", "image"]}]}, "damaged at wires → 0 → from"),
    ],
)
def test_says_what_is_wrong(change: dict, message: str) -> None:
    with pytest.raises(BadFile) as error:
        read_workflow(json.dumps({**EXAMPLE, **change}))
    assert message in str(error.value)


@pytest.mark.parametrize("text", ["", "{", "[]", '{"nodes": {}}', "null", '"text"', b"\xff\xfe"])
def test_other_files_are_refused(text: str | bytes) -> None:
    with pytest.raises(BadFile, match="isn't a Nodoscope workflow"):
        read_workflow(text)
