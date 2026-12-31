from __future__ import annotations

from pathlib import Path

import pytest

from nodoscope.contracts import Workflow
from nodoscope.engine.computers import Computers
from nodoscope.engine.graph import Link, check, match
from nodoscope.engine.models import Models
from nodoscope.engine.packs import Packs

from .tools import flow, numbers, pack

LOAD = ("load", {"file": "in"})


def look(folder: Path, workflow, only=None):
    models = Models(folder / "models", known={})
    about = {"folder": folder, "samples": folder / "samples", "computers": Computers(folder)}
    return check(workflow, Packs([pack("fake_pack")]), models, **about, only=only)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    numbers(tmp_path / "in", a=1, b=2)
    numbers(tmp_path / "other", c=1, d=2)
    numbers(tmp_path / "one", x=1)
    return tmp_path


# --- which items meet ---


@pytest.mark.parametrize(
    ("ports", "items", "alone"),
    [
        ({}, {"all": {}}, {}),
        ({"a": ["1", "2"]}, {"1": {"a": "1"}, "2": {"a": "2"}}, {}),
        ({"a": ["1", "2"], "b": ["2", "1"]}, {"1": {"a": "1", "b": "1"}, "2": {"a": "2", "b": "2"}}, {}),
        ({"a": ["1", "2"], "b": ["x"]}, {"1": {"a": "1", "b": "x"}, "2": {"a": "2", "b": "x"}}, {}),
        ({"a": ["1"], "b": ["x"]}, {"1": {"a": "1", "b": "x"}}, {}),
        ({"a": ["1", "2"], "b": ["2", "3"]}, {"2": {"a": "2", "b": "2"}}, {"1": ["b"], "3": ["a"]}),
        ({"a": [], "b": ["1", "2"]}, {}, {"1": ["a"], "2": ["a"]}),
        ({"a": []}, {}, {}),
    ],
)
def test_match(ports, items, alone) -> None:
    found = match(ports)
    assert (found.items, found.alone) == (items, alone)


@pytest.mark.parametrize(
    ("ports", "items", "alone"),
    [
        ({"a": ["1", "2", "3"], "b": ["2"]}, {"2": {"a": "2", "b": "2"}}, {"1": ["b"], "3": ["b"]}),
        ({"a": ["1", "2"], "b": ["2"], "c": ["x"]}, {"2": {"a": "2", "b": "2", "c": "x"}}, {"1": ["b"]}),
        ({"a": ["1/x", "1/y"], "b": ["1/y"]}, {"1/y": {"a": "1/y", "b": "1/y"}}, {"1/x": ["b"]}),
        ({"a": ["1", "2"], "b": ["1/x"]}, {}, {"1": ["b"], "2": ["b"], "1/x": ["a"]}),
        ({"a": ["1/x", "1/y"], "b": ["1"]}, {"1/x": {"a": "1/x", "b": "1"}, "1/y": {"a": "1/y", "b": "1"}}, {}),
        ({"a": ["11", "12"], "b": ["1"]}, {"11": {"a": "11", "b": "1"}, "12": {"a": "12", "b": "1"}}, {}),
        # The others are already gone, but it is known that there were some.
        ({"a": ["i1"], "b": ["i2"]}, {}, {"i1": ["b"], "i2": ["a"]}),
        ({"a": ["i1"], "b": ["i1"], "c": ["x"]}, {"i1": {"a": "i1", "b": "i1", "c": "x"}}, {}),
        ({"a": ["x"], "b": ["i2"]}, {"i2": {"a": "x", "b": "i2"}}, {}),
        # One table for all has the name of the first image.
        ({"a": ["i1", "i2"], "one": ["i1"]}, {"i1": {"a": "i1", "one": "i1"}, "i2": {"a": "i2", "one": "i1"}}, {}),
        ({"a": ["i2"], "one": ["i1"]}, {"i2": {"a": "i2", "one": "i1"}}, {}),
    ],
)
def test_a_single_item_can_be_one_of_several(ports, items, alone) -> None:
    """For example the points on the only image that somebody has counted. They don't belong on the others."""
    found = match(ports, several={"i1", "i2"}, free={"one"})
    assert (found.items, found.alone) == (items, alone)


# --- problems ---


def problem(folder: Path, workflow, only=None) -> tuple[str, str]:
    found = look(folder, workflow, only)
    assert not found.ok
    (first, *_) = found.problems
    return first.code, first.message


@pytest.mark.parametrize(
    ("workflow", "code", "message"),
    [
        (flow({}), "empty", "This workflow has no nodes."),
        (flow({"a": "skop.cellpose"}), "missing_pack", 'needs the pack "skop"'),
        (flow({"a": "fake_pack.gone"}), "unknown_node", 'no node "fake_pack.gone"'),
        (flow({"a": LOAD}, "a.table > b.table"), "unknown_port", 'node "b", which doesn\'t exist'),
        (flow({"a": LOAD, "b": "add"}, "a.numbers > b.table"), "unknown_port", 'Load has no output "numbers"'),
        (flow({"a": LOAD, "b": "add"}, "a.table > b.numbers"), "unknown_port", 'Add has no input "numbers"'),
        (flow({"a": LOAD, "b": "add"}, "a.table > b.table", "a.table > b.table"), "two_wires", "Two wires lead to"),
        (flow({"b": "add"}), "missing_input", 'Nothing is connected to "Table" of Add'),
        (flow({"a": "load"}), "files", "Load: No files are chosen."),
        (flow({"a": ("load", {"file": "gone"})}), "files", 'Load: "gone" doesn\'t exist.'),
        (flow({"a": ("load", {"file": "sample:nuclei"})}), "missing_sample", 'data "nuclei" isn\'t on this computer'),
        (
            flow({"a": LOAD, "b": "picture", "c": "add"}, "a.table > b.table", "b.image > c.table"),
            "wrong_type",
            '"Table" of Add needs Table, but Picture gives Image.',
        ),
        (flow({"a": "add", "b": "add"}, "a.table > b.table", "b.table > a.table"), "loop", "in a circle: Add, Add"),
        (flow({"a": ("load", {"file": "in", "speed": 1})}), "unknown_setting", 'Load has no setting "speed"'),
        (
            flow({"a": LOAD, "b": ("add", {"amount": "3"})}, "a.table > b.table"),
            "bad_setting",
            "Add: \"Amount\" should be a number, but it is '3'.",
        ),
        (
            flow({"a": LOAD, "b": ("write", {"kind": "pdf"})}, "a.table > b.table"),
            "bad_setting",
            "should be one of txt, png, geojson, html, but it is 'pdf'",
        ),
        (flow({"a": ("load", {"file": "in"}, {"mode": "mute"})}), "nothing_to_do", "Every node is muted"),
        (
            flow({"a": LOAD, "b": ("load", {"file": "other"}), "c": "pair"}, "a.table > c.left", "b.table > c.right"),
            "names_dont_match",
            'Pair: no names match. "Left" has a, b. "Right" has c, d.',
        ),
    ],
)
def test_problems(folder: Path, workflow, code: str, message: str) -> None:
    found = problem(folder, workflow)
    assert found[0] == code and message in found[1]


def test_a_newer_node_is_only_a_warning(folder: Path) -> None:
    found = look(folder, flow({"a": ("load", {"file": "in"}, {"version": "0.9.0"})}))
    assert found.ok and found.problems[0].code == "other_version"
    assert found.problems[0].message == (
        "Load has changed since this workflow was saved (0.9.0, now 1.0.0). Results may differ."
    )


# --- a workflow that isn't complete ---


def blocked(folder: Path, nodes: dict, *wires: str) -> tuple[list[str], dict[str, str], list[str]]:
    found = look(folder, flow(nodes, *wires))
    return list(found.steps), found.blocked, [problem.code for problem in found.problems]


def test_the_rest_can_run_while_one_node_has_a_problem(folder: Path) -> None:
    nodes = {"a": LOAD, "b": "add", "loose": "add", "c": ("add", {"amount": "x"}), "d": "add", "e": "pair"}
    wires = ("a.table > b.table", "a.table > c.table", "c.table > d.table", "b.table > e.left", "d.table > e.right")
    steps, why, codes = blocked(folder, nodes, *wires)
    assert steps == ["a", "b"] and codes == ["missing_input", "bad_setting"]
    assert why == {
        "loose": 'Nothing is connected to "Table" of Add.',
        "c": "Add: \"Amount\" should be a number, but it is 'x'.",
        "d": "Waits for Add.",
        "e": "Waits for Add.",
    }


def test_nodes_behind_an_unknown_one_wait(folder: Path) -> None:
    nodes = {"a": LOAD, "x": "skop.cellpose", "y": "skop.stardist", "b": "add", "c": "add"}
    steps, why, codes = blocked(folder, nodes, "a.table > x.image", "x.labels > b.table", "a.table > c.table")
    assert steps == ["a", "c"] and codes == ["missing_pack"]
    assert set(why) == {"x", "y", "b"} and why["b"] == "Waits for skop.cellpose."


def test_only_the_circle_is_named(folder: Path) -> None:
    nodes = {
        "a": LOAD, "before": "add", "one": ("pair", {}, {"title": "One"}), "two": ("add", {}, {"title": "Two"}),
        "after": "add",
    }  # fmt: skip
    wires = (
        "a.table > before.table", "before.table > one.left", "two.table > one.right", "one.table > two.table",
        "two.table > after.table",
    )  # fmt: skip
    found = look(folder, flow(nodes, *wires))
    assert found.problems[0].message == "These nodes wait for each other in a circle: One, Two."
    assert list(found.steps) == ["a", "before"] and set(found.blocked) == {"one", "two", "after"}


def test_wrong_wires_block_only_where_they_lead(folder: Path) -> None:
    nodes = {"a": LOAD, "b": "add", "c": "add", "d": "add"}
    wires = ("a.numbers > b.table", "gone.table > c.table", "a.table > d.table", "a.table > gone.table")
    steps, why, codes = blocked(folder, nodes, *wires)
    assert steps == ["a", "d"] and set(why) == {"b", "c"} and codes == ["unknown_port"] * 3


def test_names_that_dont_match_block_what_follows(folder: Path) -> None:
    nodes = {"a": LOAD, "b": ("load", {"file": "other"}), "c": "pair", "d": "add"}
    steps, why, _ = blocked(folder, nodes, "a.table > c.left", "b.table > c.right", "c.table > d.table")
    assert steps == ["a", "b"] and why["d"] == "Waits for Pair."


# --- what the user draws ---

SQUARE = [[0, 0], [4, 0], [4, 4], [0, 4]]


def drawn(kind: str, value, **more) -> Workflow:
    port = "areas" if kind == "corners" else "points"
    nodes = {"a": LOAD, "b": "picture", "c": (kind, {} if value is None else {port: value})}
    return flow(nodes, "a.table > b.table", "b.image > c.image")


@pytest.mark.parametrize(
    ("kind", "value", "code", "message"),
    [
        ("dots", [[1, 2]], "bad_setting", 'Dots: "Points" is damaged at 0:'),
        ("dots", [{"points": [[1, 2]]}], "bad_setting", "either crs or size says what the places mean"),
        ("corners", [{"size": [4, 4], "areas": [{"corners": SQUARE[:2]}]}], "bad_setting", "damaged at 0 → areas → 0"),
        (
            "corners",
            [{"size": [4, 4], "areas": [{"corners": SQUARE[:3], "plots": {"rows": 2}}]}],
            "bad_setting",
            "only an area with four corners can be divided",
        ),
        (
            "dots",
            [{"item": "x", "size": [4, 4]}, {"item": "y", "size": [4, 4]}],
            "drawn_elsewhere",
            "Dots: the points are on x, y, but the images are called a, b.",
        ),
    ],
)
def test_problems_with_a_drawing(folder: Path, kind: str, value, code: str, message: str) -> None:
    found = problem(folder, drawn(kind, value))
    assert found[0] == code and message in found[1]


def test_a_drawing_has_one_way_to_be_written(folder: Path) -> None:
    """Otherwise equal drawings would have different results in the cache."""
    sheet = {"item": None, "size": [4, 4], "areas": [{"name": "", "corners": SQUARE, "plots": None}], "points": []}
    plain = {"size": [4, 4], "areas": [{"corners": [[float(x), float(y)] for x, y in SQUARE]}]}
    assert look(folder, drawn("corners", [sheet])).steps["c"].params == {"areas": [plain]}


def test_points_on_an_image_that_is_gone_are_not_forgotten(folder: Path) -> None:
    """For example because somebody has taken it out of the folder. The rest still counts."""
    points = [{"item": name, "size": [4, 4], "points": [[1, 2]]} for name in ("a", "x", "y")]
    found = look(folder, drawn("dots", points))
    (told,) = found.problems
    assert found.ok and (told.level, told.code, told.node, told.port) == ("warning", "points_unused", "c", "points")
    assert told.message == "Dots: The points on x, y aren't used, because these images aren't here any more."
    assert not look(folder, drawn("dots", points[:1])).problems
    assert not look(folder, drawn("dots", points), only=["b"]).problems


def test_trying_an_image_without_points_is_no_problem(folder: Path) -> None:
    points = [{"item": "a", "size": [4, 4], "points": [[1, 2]]}]
    assert look(folder, drawn("dots", points), only=["b"]).ok


# --- steps ---


def test_settings_have_their_defaults_and_types(folder: Path) -> None:
    found = look(folder, flow({"a": LOAD, "b": ("add", {"amount": 2})}, "a.table > b.table"))
    params = found.steps["b"].params
    assert params == {"amount": 2.0, "fail_at": None} and isinstance(params["amount"], float)


def test_order_and_depth(folder: Path) -> None:
    workflow = flow(
        {"d": "pair", "c": "add", "b": "add", "a": LOAD},
        "a.table > b.table", "b.table > c.table", "c.table > d.left", "a.table > d.right",
    )  # fmt: skip
    found = look(folder, workflow)
    assert [(step.name, step.depth) for step in found.steps.values()] == [("a", 1), ("b", 2), ("c", 3), ("d", 4)]


def test_mute_takes_along_what_cant_work_without_it(folder: Path) -> None:
    nodes = {"a": LOAD, "m": ("add", {}, {"mode": "mute"}), "b": "add", "c": "pair"}
    wires = ("a.table > m.table", "m.table > b.table", "a.table > c.left", "a.table > c.right", "m.table > c.extra")
    found = look(folder, flow(nodes, *wires))
    assert found.muted == ["m", "b"]
    assert list(found.steps) == ["a", "c"]
    assert found.steps["c"].sources["extra"] is None  # optional, so it goes on without


@pytest.mark.parametrize(
    ("kind", "nothing", "something", "text"),
    [
        ("dots", None, {"points": []}, "No points are set yet."),
        ("corners", None, {"areas": [{"corners": SQUARE}]}, "Nothing is drawn yet."),
        ("corners", [{"size": [4, 4]}], {"areas": [{"corners": SQUARE}]}, "Nothing is drawn yet."),
    ],
)
def test_what_nobody_has_drawn_yet_stops_nothing_else(folder: Path, kind: str, nothing, something, text: str) -> None:
    """A map is worth having before somebody draws plots on it. But the node isn't muted, so the user sees it wait."""
    port = "areas" if kind == "corners" else "points"
    empty = (kind, {} if nothing is None else {port: nothing})
    nodes = {"a": LOAD, "p": "picture", "d": empty, "b": "add", "c": "pair"}
    wires = ["a.table > p.table", "p.image > d.image", "d.table > b.table"]
    wires += ["a.table > c.left", "a.table > c.right", "d.table > c.extra"]
    found = look(folder, flow(nodes, *wires))
    assert found.ok and found.muted == [] and set(found.steps) == {"a", "p", "c"}
    assert found.open == {"d": text, "b": f"Waits for {kind.capitalize()}."}
    (said,) = found.problems
    assert (said.level, said.node, said.port) == ("warning", "d", port) and said.message.endswith(f"{text[1:]}")
    drawn = (kind, {port: [{"size": [4, 4], **something}]})
    done = look(folder, flow({**nodes, "d": drawn}, *wires))
    assert done.open == {} and not done.problems
    for off, what, others in (("d", kind, ["d", "b"]), ("p", "picture", ["p", "d", "b"])):
        muted = look(folder, flow({**nodes, off: (what, {}, {"mode": "mute"})}, *wires))
        assert muted.ok and muted.muted == others and muted.open == {} and not muted.problems


def test_a_node_that_lets_its_input_pass_until_somebody_has_counted(folder: Path) -> None:
    """Otherwise nobody would see what a model has found before counting some of it by hand."""
    nodes = {"a": LOAD, "p": "picture", "d": "dots", "c": "correct", "b": "add", "e": ("add", {}, {"mode": "bypass"})}
    wires = ["a.table > p.table", "p.image > d.image", "d.table > c.by_hand", "a.table > c.table"]
    wires += ["c.table > e.table", "e.table > b.table"]
    found = look(folder, flow(nodes, *wires))
    assert found.ok and found.open == {"d": "No points are set yet.", "c": "Waits for Dots."}
    assert found.to_draw == {"d": {"d": "Set points"}, "c": {"d": "Set points"}}
    assert set(found.steps) == {"a", "p", "b"} and found.steps["b"].sources["table"] == Link("a", "table")
    counted = look(folder, flow({**nodes, "d": ("dots", {"points": [{"size": [4, 4], "points": []}]})}, *wires))
    assert counted.open == {} and counted.steps["b"].sources["table"] == Link("c", "table")
    for off in ("d", "p"):  # somebody doesn't want to count at all
        muted = look(folder, flow({**nodes, off: (nodes[off], {}, {"mode": "mute"})}, *wires))
        assert "c" in muted.muted and muted.steps["b"].sources["table"] == Link("a", "table")
    muted = look(folder, flow({**nodes, "c": ("correct", {}, {"mode": "mute"})}, *wires))
    assert muted.muted == ["c", "b"]  # that is what it means to mute a node
    loose = look(folder, flow(nodes, *wires[:3], *wires[4:]))  # nothing comes in that could pass
    assert loose.open.keys() == {"d", "c", "b"} and not loose.blocked


def test_who_has_learned_from_counts_is_checked_with_others(folder: Path) -> None:
    """Otherwise a report would call a result checked, although the check could only come out well."""
    nodes = {"a": LOAD, "h": LOAD, "o": LOAD, "c": "correct", "s": "add", "k": "compare"}
    wires = ["a.table > c.table", "h.table > c.by_hand", "c.table > s.table", "s.table > k.found"]
    found = look(folder, flow(nodes, *wires, "h.table > k.real"))
    (doubt,) = found.problems
    assert found.ok and found.used_by == {"k": "c"}
    assert (doubt.code, doubt.level, doubt.node) == ("used_twice", "warning", "k")
    assert doubt.message.startswith("Compare: Correct has learned from the same data, so this comparison looks better")
    assert doubt.hint == "Compare with other images."
    # The same counts, by another way
    found = look(folder, flow({**nodes, "t": "add"}, *wires, "h.table > t.table", "t.table > k.real"))
    assert found.used_by == {"k": "c"} and len(found.problems) == 1
    for real in ("o.table", "a.table"):  # other counts, or what went into the node that has learned
        found = look(folder, flow(nodes, *wires, f"{real} > k.real"))
        assert found.used_by == {} and not found.problems
    # The result as it was before that node
    found = look(folder, flow(nodes, *wires[:3], "a.table > k.found", "h.table > k.real"))
    assert found.used_by == {} and not found.problems
    bypassed = {**nodes, "c": ("correct", {}, {"mode": "bypass"})}
    assert look(folder, flow(bypassed, *wires, "h.table > k.real")).used_by == {}


def test_nobody_can_draw_without_an_image(folder: Path) -> None:
    """So that is worth saying first."""
    found = look(folder, flow({"a": LOAD, "d": "dots", "b": "add"}, "d.table > b.table"))
    assert [problem.code for problem in found.problems] == ["missing_input"]
    assert found.open == {} and set(found.blocked) == {"d", "b"}


def test_bypass_passes_its_input_on(folder: Path) -> None:
    skip = {"mode": "bypass"}
    nodes = {"a": LOAD, "b": ("add", {}, skip), "c": ("add", {}, skip), "d": "add"}
    found = look(folder, flow(nodes, "a.table > b.table", "b.table > c.table", "c.table > d.table"))
    assert list(found.steps) == ["a", "d"]
    assert found.steps["d"].sources["table"] == Link("a", "table")
    nodes = {"a": LOAD, "b": ("picture", {}, skip), "c": "mark"}
    code, message = problem(folder, flow(nodes, "a.table > b.table", "b.image > c.image"))
    assert code == "missing_input" and "Image" in message


def test_only_some_items(folder: Path) -> None:
    nodes = {"a": LOAD, "b": ("load", {"file": "one"}), "c": "pair"}
    workflow = flow(nodes, "a.table > c.left", "b.table > c.right")
    found = look(folder, workflow, only={"b"})
    assert list(found.steps["a"].sources["file"].items) == ["b"]
    assert list(found.steps["b"].sources["file"].items) == ["x"]  # a single file belongs to every item
    assert problem(folder, workflow, only=["b", "z"]) == ("unknown_item", "There is no item called z.")


def test_the_only_mask_is_about_another_image(folder: Path) -> None:
    """So it isn't used for the one that the user looks at. A table with the same name is."""
    numbers(folder / "one", x=1)
    nodes = {"a": LOAD, "one": ("load_picture", {"file": "mask"}), "table": ("load", {"file": "mask"}), "both": "pair"}
    workflow = flow(nodes, "a.table > both.left", "table.table > both.right")
    numbers(folder / "mask", a=7)

    def files(only: list[str] | None) -> list[list[str]]:
        found = look(folder, workflow, only)
        assert found.ok
        return [list(found.steps[name].sources["file"].items) for name in ("a", "one", "table")]

    assert files(None) == [["a", "b"], ["a"], ["a"]]
    assert files(["a"]) == [["a"], ["a"], ["a"]]
    assert files(["b"]) == [["b"], [], ["a"]]


def test_an_input_may_have_none_of_the_chosen_items(folder: Path) -> None:
    """Not every image has a ground truth. The rest of the workflow still works."""
    workflow = flow({"a": LOAD, "b": ("load", {"file": "other"})})
    found = look(folder, workflow, only=["b"])
    assert found.ok and [list(found.steps[name].sources["file"].items) for name in "ab"] == [["b"], []]
