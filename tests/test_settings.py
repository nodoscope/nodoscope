"""Settings in words, as somebody writes them on the command line or tells them to an assistant."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from nodoscope.contracts import NodeInfo, NodeUse, Workflow
from nodoscope.engine.packs import core_pack
from nodoscope.errors import Trouble
from nodoscope.settings import READERS, change

from .engine.tools import flow

NODES = {info.id: info for info in core_pack().catalog.nodes}
FLOW = flow(
    {
        "images": "load_images",
        "background": ("subtract_background", {}, {"mode": "bypass"}),
        "find": ("threshold", {"adjust": 0.8}, {"title": "Fig. 1"}),
        "measure": "measure_objects",
        "clean": "clean_up",
        "summary": "summarise",
        "one": "histogram",
        "two": "histogram",
        "hand": "count_by_hand",
        "plots": "draw_regions",
        "trees": "detect_objects",
        "report": "report",
    },
    pack="core",
)


def find(kind: str) -> NodeInfo | None:
    return NODES.get(kind)


def changed(place: str, value: Any, flow: Workflow = FLOW, folder: Path = Path("here")) -> NodeUse:
    """The only node that is different afterwards."""
    nodes = change(flow, find, {place: value}, folder).nodes
    (name,) = [name for name, use in nodes.items() if use != flow.nodes[name]]
    return nodes[name]


@pytest.mark.parametrize(
    ("place", "given", "name", "expected"),
    [
        ("find.adjust", "1.2", "adjust", 1.2),
        ("Fig. 1.Adjust", 1.2, "adjust", 1.2),  # a title with a dot, and the name of the setting in the editor
        (" fig. 1 . objects ", "Darker", "objects", "dark"),
        ("find.objects", "dark", "objects", "dark"),
        ("find.adjust", "0,9", "adjust", "0,9"),  # the check explains it
        ("find.adjust", True, "adjust", True),
        ("find.adjust", 2.0, "adjust", 2),  # as the editor writes it, so that the cache knows it
        ("threshold.adjust", 2, "adjust", 2),  # the type of the node, because there is only one
        ("core.threshold.Adjust", 2, "adjust", 2),
        ("Threshold.adjust", 2, "adjust", 2),
        ("clean.Fill holes", "no", "fill_holes", False),
        ("clean.fill_holes", False, "fill_holes", False),
        ("summary.columns", "area, circularity", "columns", ["area", "circularity"]),
        ("summary.columns", ["area"], "columns", ["area"]),
        ("trees.kinds", "person,", "kinds", ["person"]),
        ("trees.model", "dfine-s", "model", "dfine-s"),
        ("report.title", 2024, "title", "2024"),
        ("images.Images", "sample:nuclei/images", "source", "sample:nuclei/images"),
    ],
)
def test_both_names_and_every_kind_of_value(place: str, given: Any, name: str, expected: Any) -> None:
    found = changed(place, given).params[name]
    assert found == expected and type(found) is type(expected)


def test_paths_begin_where_somebody_is(tmp_path: Path) -> None:
    assert changed("images.source", "field 1", folder=tmp_path).params == {"source": str(tmp_path / "field 1")}
    assert changed("images.source", "~/field", folder=tmp_path).params == {"source": str(Path.home() / "field")}
    several = changed("images.source", ["a.tif", str(tmp_path / "b.tif")], folder=tmp_path / "x").params["source"]
    assert several == [str(tmp_path / "x" / "a.tif"), str(tmp_path / "b.tif")]


@pytest.mark.parametrize("empty", ["", " ", None])
def test_without_a_value_the_usual_one_counts(empty: str | None) -> None:
    assert changed("find.adjust", empty).params == {}


def test_settings_can_be_grouped_by_node() -> None:
    """As in the file of a workflow. Many language models write them like this."""
    given = {
        "Fig. 1": {"adjust": "0.9", "params": {"objects": "dark"}},
        "background": {"mode": "run", "radius": 20},
        "one": {},
    }
    flow = change(FLOW, find, given, Path("here"))
    assert flow.nodes["find"].params == {"adjust": 0.9, "objects": "dark"}
    assert flow.nodes["background"].params == {"radius": 20} and flow.nodes["background"].mode == "run"
    assert flow.nodes["one"] == FLOW.nodes["one"]
    with pytest.raises(Trouble, match='has no setting "run"'):
        change(FLOW, find, {"find": {"run": "yes"}}, Path("here"))


def test_new_settings_switch_a_node_on() -> None:
    """A small model has set the size of a pixel, and got sizes for another one, because the node was switched off."""
    assert (changed("background.radius", 20).mode, FLOW.nodes["background"].mode) == ("run", "bypass")
    for given in ({"background": "mute", "background.radius": 20}, {"background.radius": 20, "background": "mute"}):
        assert change(FLOW, find, given, Path("here")).nodes["background"].mode == "mute"
    old = change(FLOW, find, {"background": {"radius": 20, "mode": "bypass"}}, Path("here"))
    assert changed("background.radius", None, old).mode == "bypass", "the usual value is no reason"


def test_plots_from_a_file_instead_of_a_drawing(tmp_path: Path) -> None:
    drawn = [{"item": "a", "areas": [{"corners": [[0, 0], [9, 0], [9, 9]]}]}]
    flow = FLOW.model_copy(update={"nodes": FLOW.nodes | {"plots": FLOW.nodes["plots"].model_copy(
        update={"title": "Plots", "params": {"areas": drawn}})}})  # fmt: skip
    for old in (FLOW, flow):
        use = changed("plots.Regions", "trial.gpkg", old, tmp_path)
        assert (use.type, use.title) == ("core.load_regions", old.nodes["plots"].title)
        assert use.version == NODES[use.type].version and use.params == {"file": str(tmp_path / "trial.gpkg")}
    use = change(FLOW, find, {"plots": {"areas": "a.kml", "names": "plot", "mode": "mute"}}, tmp_path).nodes["plots"]
    assert (use.params, use.mode) == ({"file": str(tmp_path / "a.kml"), "names": "plot"}, "mute")
    assert changed("plots.areas", None, flow).type == "core.draw_regions"
    with pytest.raises(Trouble, match="is what a person draws") as found:
        changed("plots.areas", drawn)
    assert found.value.hint == "That needs the editor. If they are in a file, write its name here."


def test_what_reads_a_file_instead_of_a_drawing_has_the_same_ports() -> None:
    """Otherwise a wire would end nowhere. The editor counts on it as well."""
    for drawing, (reading, file) in READERS.items():
        old, new = NODES[drawing], NODES[reading]
        assert old.outputs == new.outputs or {(each.name, each.type) for each in old.outputs} == {
            (each.name, each.type) for each in new.outputs
        }
        ports = {port.name: port.type for port in new.inputs}
        assert {port.name: port.type for port in old.inputs}.items() <= ports.items() and ports[file] == "File"
    editor = (Path(__file__).parents[1] / "frontend/src/graph/files.ts").read_text(encoding="utf-8")
    assert dict(re.findall(r"'(core\.\w+)': \{ type: '(core\.\w+)', port: 'file' \}", editor)) == {
        drawing: reading for drawing, (reading, _) in READERS.items()
    }


def test_a_node_can_be_switched_on_and_off() -> None:
    assert changed("background", "run").mode == "run" and changed("Fig. 1", "mute").mode == "mute"
    with pytest.raises(Trouble) as found:
        changed("background", "off")
    assert 'can only be "run", "bypass" or "mute"' in str(found.value) and "background.radius" in found.value.hint


@pytest.mark.parametrize(
    ("place", "message", "hint"),
    [
        ("adjust", '"adjust" is a setting, so name its node as well', "Write find.adjust."),
        ("Values", '"Values" is a setting', "Write one.Values or two.Values."),
        ("size", 'There is no node "size"', "such as threshold.adjust. The nodes are: images (Load images)"),
        ("fnd.adjust", 'There is no node "fnd"', "The nodes are: images (Load images), background (Subtract"),
        ("find.level", 'Fig. 1 has no setting "level"', "It has: method (otsu | li | triangle | fixed), adjust, "),
        ("images.path", 'has no setting "path"', "It has: source (Images)"),
        ("Histogram.values", 'There are 2 nodes called "Histogram"', "one, two"),
        ("core.histogram", 'There are 2 nodes called "core.histogram"', "one, two"),
        ("hand.points", "is what a person draws", "editor"),
    ],
)
def test_mistakes(place: str, message: str, hint: str) -> None:
    with pytest.raises(Trouble) as found:
        changed(place, "1")
    assert message in str(found.value) and hint in found.value.hint


def test_a_node_whose_pack_is_not_installed() -> None:
    """Nobody knows its settings, but a workflow with it is a workflow."""
    strange = flow({"new": ("else", {"old": 1})}, pack="somebody")
    assert changed("new.level", "3", strange).params == {"old": 1, "level": "3"}
    assert changed("new", "mute", strange).mode == "mute"
