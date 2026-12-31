"""What the tools say about tables, runs and reports."""

from __future__ import annotations

from typing import Any

import pytest

from nodoscope.assistant import texts
from nodoscope.contracts import Column, NodeChanged, NodeRecord, RunRecord
from nodoscope.contracts.api import RowsPage
from nodoscope.engine.packs import core_pack

from ..engine.tools import flow

NODES = {info.id: info for info in core_pack().catalog.nodes}


def columns(**kinds: str) -> list[Column]:
    """columns(area_ha="number ha", count="whole")"""
    return [Column(name=name, kind=kind.split()[0], unit=[*kind.split(), None][1]) for name, kind in kinds.items()]


def page(kinds: dict[str, str], *rows: list[Any]) -> RowsPage:
    return RowsPage(total=len(rows), offset=0, columns=columns(**kinds), rows=[*rows], numbers=[*range(len(rows))])


def test_a_table() -> None:
    field = page(
        {"name": "text", "x": "number px", "area_ha": "number ha", "height": "number m", "seen": "switch"},
        ["Plot 1, north", 12.5, 0.123456, None, True],
        ["Plot 2", 1.0, 12345.678, 0.00012345, False],
    )
    assert texts.table(field) == (
        'name,x [px],area_ha,height [m],seen\n"Plot 1, north",12.5,0.1235,,yes\nPlot 2,1,12346,0.0001234,no'
    )
    assert texts.table(field, places=False).startswith("name,area_ha,height [m],seen\n")
    file = page({"name": "text", "left_px": "whole", "top_m": "number", "x_ray": "whole"}, ["Plot 1", 12, 3.5, 7])
    assert texts.table(file, places=False) == "name,x_ray\nPlot 1,7", "in files for people a name has its unit"
    assert not any(texts.measured(column) or texts.groups(column) for column in file.columns[1:3])
    assert texts.one_row(page({"images": "whole", "f1": "number", "bias_pct": "number %"}, [8, 0.93211, None])) == (
        "images: 8, f1: 0.9321"
    ), "what nobody knows is left out"


def test_sums_and_means() -> None:
    """A language model must not work them out itself, so they are here. But only those that mean something."""
    kinds = {
        "item": "text",
        "treatment": "text",
        "year": "whole",
        "plot": "whole",
        "count": "whole",
        "area_m2": "number m2",
        "count_per_ha": "number",
        "sd_area_m2": "number m2",
        "x": "number px",
        "mean_length_px": "whole px",
    }
    rows = [
        ["a", "dry", 2024, 1, 10, 2.0, 50.0, 0.1, 5.0, 7],
        ["b", "wet", 2024, 2, 20, 4.0, 60.0, 0.2, 6.0, 8],
        ["c", "dry", 2025, 3, 30, None, 70.0, 0.3, 7.0, 9],
        ["d", None, 2025, 4, 41, 6.0, 80.0, 0.4, 8.0, 8],
    ]
    values = {name: [row[place] for row in rows] for place, name in enumerate(kinds)}
    said = texts.all_rows(columns(**kinds), values).splitlines()
    assert said[0] == (
        "All 4 rows: count: sum 101, mean 25.25, 10 to 41; area_m2: sum 12, mean 4, 2 to 6; "
        "count_per_ha: mean 65, 50 to 80; mean_length_px: mean 8, 7 to 9"
    )
    assert [line.partition(":")[0] for line in said] == ["All 4 rows", "By year"], "a treatment for each row is none"


def test_groups_with_nothing_known() -> None:
    kinds = columns(treatment="text", area_px="number px")
    values = {"treatment": ["dry", "dry", "wet", "wet"], "area_px": [None, None, 3.0, 5.0]}
    assert texts.all_rows(kinds, values).splitlines()[1] == (
        "By treatment: rows dry 2, wet 2; sum of area_px dry 0, wet 8; mean area_px dry unknown, wet 4"
    )
    assert texts.all_rows(kinds, {"treatment": [], "area_px": []}) == ""


def record(**nodes: dict[str, Any]) -> RunRecord:
    about = {"version": "1.0.0", "params": {}, "device": "cpu", "state": "done", "items": 3, "cached": 0, "seconds": 1}
    return RunRecord.model_construct(
        nodes={name: NodeRecord.model_validate(about | node) for name, node in nodes.items()}, continued_without={}
    )


def test_can_one_trust_it() -> None:
    draw = {"type": "core.draw_objects", "name": "Draw objects"}
    check = {"type": "core.compare_counts", "name": "Compare counts"}
    hand = {"type": "core.count_by_hand", "name": "My count", "state": "open"}
    fit = {"type": "core.fit_to_counts", "name": "Fit to counts by hand"}
    assert texts.trust(record(draw=draw), NODES, {}).endswith("Then run again with ground_truth.")
    assert texts.trust(record(compare=check), NODES, {"compare": 3}).startswith("Validated: ")
    assert texts.trust(record(compare=check), NODES, {"compare": 0}).startswith("Not validated: "), "nothing compared"
    said = texts.trust(record(compare=check | {"used_by": "fit"}, fit=fit), NODES, {"compare": 3})
    assert said.startswith("Not validated: ") and "looks better than it is" in said, "it has learned from them"
    said = texts.trust(record(hand=hand), NODES, {})
    assert '"Set points" in "My count" (hand). open_editor opens it.' in said
    said = texts.trust(record(hand=hand, compare=check | {"state": "skipped"}), NODES, {})
    assert said.endswith("Compare counts (compare) has no result, see below."), "it had files, so it needs no others"


def test_what_went_wrong() -> None:
    blurred = {f"photo_{number}": ["It is blurred.", "Look at it."] for number in range(5)}
    said = texts.troubles(
        record(
            load={
                "type": "core.load_images",
                "name": "Load images",
                "items": 9,
                "failed": {"a": "It is empty.", "b": "It is empty.", "c": "No.", "d": "Why?", "e": "Never.", "f": "x"},
            },
            find={"type": "core.threshold", "name": "Threshold", "items": 9, "warnings": blurred},
            one={"type": "core.report", "name": "Report", "items": 1, "warnings": {"all": ["Too long."]}},
        ),
        [],
        {"load": "Save them again.", "find": ""},
    )
    assert said.splitlines() == [
        "Load images (load) failed for 6 of 9 items. a, b: It is empty. c: No. d: Why? and 2 other messages. Save them "
        "again.",
        "Threshold (find) warns for 5 of 9 items. photo_0, photo_1, photo_2 and 2 more: It is blurred. Look at it.",
        "Report (one) warns: Too long.",
        "If a warning advises another setting, change it and run again before you tell the user a result.",
    ]


def test_how_far_a_run_is() -> None:
    states = [
        NodeChanged(node="load", state="cached", done=4, total=4, share=1),
        NodeChanged(node="find", state="running", done=1, total=4, share=0.25, left=70),
        NodeChanged(node="sum", state="waiting"),
        NodeChanged(node="off", state="muted"),
        NodeChanged(node="map", state="running", done=0, total=1, share=0.75),
    ]
    said = texts.progress(states, {"find": "Threshold", "map": "Stitch photos"})
    assert said == "About 50 % is done. Threshold: 1 of 4, about 1 min left. Stitch photos: 75 %."
    assert texts.share([]) == 0


def test_the_order_of_nodes() -> None:
    chain = flow({"c": "add", "b": "add", "a": "load"}, "a.table > b.table", "b.table > c.table")
    assert texts.in_order(chain) == ["a", "b", "c"]
    circle = flow({"a": "add", "b": "add", "c": "load"}, "a.table > b.table", "b.table > a.table")
    assert texts.in_order(circle) == ["c", "a", "b"], "a workflow with a mistake can be shown as well"


def test_the_words_of_a_page() -> None:
    page = """<!doctype html><html><head><title>Hidden</title><style>p {}</style></head><body><h1>Trees</h1>
      <p>41 trees in <b>two</b>
      fields.</p><table><tr><th>Field</th><th>Trees</th></tr><tr><td>A &amp; B</td><td>41</td></tr></table>
      <svg><text>chart</text></svg><details><summary>Details</summary><table><tr><td>sha</td></tr></table></details>
      <script>alert(1)</script><p>End</p></body></html>"""
    assert texts.words(page.encode()) == "Trees\n41 trees in two fields.\nField | Trees\nA & B | 41\nEnd"


@pytest.mark.parametrize(("text", "expected"), [("a\nb", "a\nb"), ("a" * 5 + "\n" + "b" * 20, "aaaaa\n(cut here")])
def test_long_texts_say_that_they_are_cut(text: str, expected: str) -> None:
    assert texts.cut(text, 12).startswith(expected)
