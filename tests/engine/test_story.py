"""How results came about: what a report and a methods section can say, and that it is true."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nodoscope import __version__
from nodoscope.contracts import Param
from nodoscope.engine.results import describe, save
from nodoscope.engine.story import applies, column_name, reference, split, written

from .tools import card, execute, flow, local_engine, numbers, states

LOAD = ("load", {"file": "Client X/in"})


@pytest.fixture
def engine(tmp_path: Path):
    with local_engine(tmp_path / "home") as engine:
        yield engine


def told(run, node: str = "report") -> dict:
    (task,) = run.nodes[node].tasks.values()
    (item,) = task.outputs["file"].values()
    return json.loads(Path(item.artifact.path).read_text(encoding="utf-8"))


def test_several_wires_end_at_one_input(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1, b=2)
    nodes = {
        "load": LOAD,
        "add": ("add", {}, {"title": "One more"}),
        "all": "gather",
        "text": "write",
        "half": ("halves", {}, {"title": "Two parts"}),
        "report": "report",
    }
    wires = ["load.table > add.table", "add.table > all.tables", "load.table > text.table", "text.file > report.files"]
    wires += ["load.table > half.table"]
    flows = [["add.table > report.tables", "all.table > report.tables"], ["all.table > report.tables"] * 2]
    first, second = (execute(engine, flow(nodes, *wires, *more), tmp_path) for more in flows)
    assert told(first)["tables"] == [
        ["One more", "add", "table", {"a": 2, "b": 3}],
        ["Gather", "all", "table", {"all": 5}],
    ]
    assert told(first)["written"] == [["Write", ["a.txt", "b.txt"]]]
    assert told(second)["tables"] == [["Gather", "all", "table", {"all": 5}]]  # the same wire twice says nothing new
    turned = execute(engine, flow(nodes, *wires, *reversed(flows[0])), tmp_path)
    assert [name for name, *_ in told(turned)["tables"]] == ["Gather", "One more"]
    # If a node has several outputs, the name of the output helps.
    halves = execute(engine, flow(nodes, *wires, "half.low > report.tables", "half.high > report.tables"), tmp_path)
    assert [name for name, *_ in told(halves)["tables"]] == ["Two parts Low", "Two parts High"]


def test_a_wire_from_a_muted_node_isnt_there(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1)
    nodes = {
        "load": LOAD,
        "off": ("add", {}, {"mode": "mute"}),
        "skip": ("add", {}, {"mode": "bypass"}),
        "report": "report",
    }
    wires, both = ["load.table > off.table", "load.table > skip.table"], ["off.table > report.tables"]
    both.append("skip.table > report.tables")
    for order in (both, both[::-1]):  # the muted node says nothing, wherever its wire is
        run = execute(engine, flow(nodes, *wires, *order), tmp_path)
        assert told(run)["tables"] == [["Load", "load", "table", {"a": 1}]]
    alone = told(execute(engine, flow(nodes, *wires, both[0]), tmp_path))
    assert (alone["tables"], alone["steps"]) == ([], [])


def test_the_story_has_all_that_was_before_and_nothing_else(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1, b="broken", c=3)
    nodes = {
        "load": LOAD,
        "slow": ("slow", {"steps": 2}, {"title": "Rest"}),
        "all": "gather",
        "add": ("add", {"amount": 1000}),
        "after": ("write", {}),
        "elsewhere": "gather",
        "report": ("report", {"title": f"Notes in {tmp_path / 'notes.txt'}"}),
    }
    wires = [
        "load.table > slow.table", "slow.table > all.tables", "all.table > add.table", "add.table > report.tables",
        "add.table > after.table", "load.table > elsewhere.tables",
    ]  # fmt: skip
    workflow = flow(nodes, *wires).model_copy(update={"name": "Wheat"})
    run = execute(engine, workflow, tmp_path, continue_without=["b"])
    story = told(run)
    assert story["workflow"] == "Wheat" and story["only"] is None
    assert [step["node"] for step in story["steps"]] == ["load", "slow", "all", "add"]
    load, slow, gathered, add = story["steps"]
    assert (load["items"], load["failed"], slow["skipped"]) == (3, {"b": "b.txt is broken."}, ["b"])
    assert gathered["left_out"] == ["b"] and slow["warnings"] == {"a": ["a is slow."], "c": ["c is slow."]}
    assert (slow["title"], slow["version"], slow["category"]) == ("Rest", "1.0.0", "Test")
    assert add["settings"] == [["Amount", "1,000"], ["Fail at", "not set"]]
    assert load["settings"] == [["File", "a.txt, b.txt, c.txt"]]
    assert [(file["node"], file["name"], file["bytes"]) for file in story["files"]] == [
        ("load", "a.txt", 1), ("load", "b.txt", 6), ("load", "c.txt", 1),
    ]  # fmt: skip
    assert story["packs"]["fake_pack"]["libraries"] == {"numpy": "1"} and story["system"]["app"] == __version__
    assert "Client X" not in json.dumps(story) and tmp_path.name not in json.dumps(story)

    assert story["method"] == (
        f"The analysis was done with Nodoscope {__version__} [1]. Load (fake_pack.load 1.0.0) was used. "
        "It took 2 breaks [2, 3]. Each was 0.01 s long. Gather (fake_pack.gather 1.0.0) was used. "
        "Add (fake_pack.add 1.0.0) was used. The results were made without b, because of errors."
    )
    ourselves, otsu, page = story["references"]
    assert ourselves["link"] == "https://github.com/nodoscope/nodoscope" and otsu["text"].startswith("Otsu, N. (1979)")
    assert page == {"text": "", "link": "https://example.org/slow"}
    record = save(run, tmp_path / "out")
    assert record.method.startswith("The analysis was done with") and "Gather" in record.method  # of all nodes
    assert record.references[1].link == "https://doi.org/10.1109/TSMC.1979.4310076"


def test_a_story_says_which_check_is_worth_nothing(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1)
    numbers(tmp_path / "by hand", a=3)
    numbers(tmp_path / "other", a=3)
    nodes = {
        "load": LOAD,
        "hand": ("load", {"file": "by hand"}),
        "other": ("load", {"file": "other"}),
        "correct": "correct",
        "check": "compare",
        "report": "report",
    }
    wires = ["load.table > correct.table", "hand.table > correct.by_hand", "correct.table > check.found"]
    wires.append("check.table > report.tables")
    for real, pupil in (("hand", "correct"), ("other", None)):
        steps = told(execute(engine, flow(nodes, *wires, f"{real}.table > check.real"), tmp_path))["steps"]
        assert {step["node"]: step["used_by"] for step in steps if step["used_by"]} == (
            {"check": pupil} if pupil else {}
        )
        assert {"check", "correct", "hand", "load"} <= {step["node"] for step in steps}


def test_a_story_says_which_checks_wait_for_somebody(engine, tmp_path: Path) -> None:
    """So that a report can say how to get one, and not only that there is none."""
    numbers(tmp_path / "Client X/in", a=1)
    nodes = {
        "load": LOAD,
        "picture": "picture",
        "fields": "corners",
        "hand": ("dots", {}, {"title": "My counts"}),
        "check": ("compare", {}, {"title": "How good?"}),
        "report": "report",
    }
    wires = ["load.table > picture.table", "picture.image > hand.image", "picture.image > fields.image"]
    wires += ["load.table > report.tables", "check.table > report.tables", "hand.table > report.tables"]
    for found, first in (("load", []), ("fields", [["Draw", "Corners"]])):
        run = execute(engine, flow(nodes, *wires, f"{found}.table > check.found", "hand.table > check.real"), tmp_path)
        assert told(run)["waiting"] == [{"title": "How good?", "first": [*first, ["Set points", "My counts"]]}]
    muted = nodes | {"check": ("compare", {}, {"mode": "mute"})}
    run = execute(engine, flow(muted, *wires, "load.table > check.found", "hand.table > check.real"), tmp_path)
    assert told(run)["waiting"] == []


def test_a_story_is_part_of_the_result(engine, tmp_path: Path) -> None:
    """A report is made again if what it says has changed, although its tables are the same."""
    numbers(tmp_path / "Client X/in", a=1)
    nodes = {"load": LOAD, "add": "add", "report": "report", "other": "add"}
    wires = ["load.table > add.table", "add.table > report.tables", "add.table > other.table"]

    def states_after(**changes) -> dict[str, str]:
        found = flow(nodes | changes, *wires)
        return states(execute(engine, found, tmp_path))

    assert set(states_after().values()) == {"done"}
    assert set(states_after().values()) == {"cached"}
    assert states_after(other=("add", {"amount": 5})) == {
        "load": "cached", "add": "cached", "report": "cached", "other": "done",
    }  # fmt: skip
    renamed = states_after(add=("add", {}, {"title": "Plus one"}))
    assert (renamed["add"], renamed["report"]) == ("cached", "done")


def test_it_waits_for_everything_before_it(engine, tmp_path: Path) -> None:
    """Also for items that it doesn't get itself, because the story says what became of them."""
    numbers(tmp_path / "Client X/in", a=1)
    numbers(tmp_path / "Client X/more", a=1, b=2, c=3, d=4)
    nodes = {
        "load": LOAD,
        "more": ("load", {"file": "Client X/more"}),
        "slow": ("slow", {"steps": 5}),
        "pair": "pair",
        "report": "report",
    }
    wires = [
        "more.table > slow.table",
        "load.table > pair.left",
        "slow.table > pair.right",
        "pair.table > report.tables",
    ]
    story = told(execute(engine, flow(nodes, *wires), tmp_path))
    assert next(step for step in story["steps"] if step["node"] == "slow")["items"] == 4


def test_a_sentence_says_how_many_items_there_were(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1, b="broken", **{f"c{n}": n for n in range(1200)})
    wires = ["load.table > join.tables", "join.table > report.tables"]

    def told_about(**options) -> tuple[str, int]:
        run = execute(engine, flow({"load": LOAD, "join": "join", "report": "report"}, *wires), tmp_path, **options)
        story = told(run)
        return story["steps"][1]["method"], len(story["references"])

    assert told_about(continue_without=["b"]) == ("The 1,201 tables were joined [2].", 2)
    assert told_about(only=["a"]) == ("There was one table.", 1)


def test_only_some_images(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1, b=2)
    workflow = flow({"load": LOAD, "report": "report"}, "load.table > report.tables")
    story = told(execute(engine, workflow, tmp_path, only=["b"]))
    assert story["only"] == ["b"] and [file["name"] for file in story["files"]] == ["b.txt"]


def test_models_are_named_and_cited(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1)
    source = tmp_path / "wheat.onnx"
    source.write_bytes(b"100")
    engine.models.add(card("wheat", b"100", cite=["10.1007/978-3-319-10602-1_48"]), source)
    nodes = {"load": LOAD, "find": ("recognise", {"model": "wheat", "kinds": ["leaf"]}), "report": "report"}
    run = execute(engine, flow(nodes, "load.table > find.table", "find.table > report.tables"), tmp_path)
    find = told(run)["steps"][1]
    assert find["settings"] == [["Model", "Wheat"], ["Kinds", "leaf"]] and find["model"]["id"] == "wheat"
    assert find["method"] == "Recognise (fake_pack.recognise 1.0.0) was used [2]."
    assert describe(run).references[1].text.startswith("Lin, T.-Y.")


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Plain.", "Plain."),
        ("[method=otsu] Otsu.", "Otsu."),
        ("[method=li] Li.", None),
        ("[method!=li] [size=2] Both.", "Both."),
        ("[method!=li] [size!=2] One.", None),
        ("[value] Set.", None),
        ("[!value] Not set.", "Not set."),
        ("[fill] Filled.", "Filled."),
        ("[fill=true] [none=false] Filled.", "Filled."),
        ("[none] None.", None),
        ("[zero] Zero is a number.", "Zero is a number."),
        ("[1, 2] isn't a condition", "[1, 2] isn't a condition"),
    ],
)
def test_conditions(text: str, found: str | None) -> None:
    values = {"method": "otsu", "size": 2.0, "value": None, "fill": True, "none": False, "zero": 0}
    assert applies(text, values) == found


def test_words_for_settings() -> None:
    def text(kind: str, value, **more) -> str:
        return written(Param(name="a", label="A", kind=kind, default=None, **more), value)

    assert text("number", 1234.5, unit="um") == "1,234.5 µm" and text("whole", 25, unit="pct") == "25 %"
    assert (text("number", 0), text("number", None), text("text", "a  b\nc")) == ("0", "", "a b c")
    assert (text("switch", True), text("switch", False)) == ("yes", "no")
    choices = [{"value": "li", "label": "Li"}]
    assert text("choice", "li", choices=choices) == "Li"
    assert text("columns", ["area_um2", "mean"]) == "area (µm²), mean" and text("classes", ["a", "b"]) == "a, b"
    assert text("areas", [{"areas": [1, 2]}, {"areas": [3]}]) == "3 drawn"
    assert text("points", [{"points": [1] * 1200}, {}]) == "1,200 on 2 images"
    assert column_name("density_per_mm2") == "density (per mm²)" and column_name("angle_deg") == "angle (°)"
    assert column_name("plot_name") == "plot name"


def test_references() -> None:
    assert reference("10.1109/TSMC.1979.4310076").text.startswith("Otsu, N. (1979).")
    assert reference("10.1/unknown").link == "https://doi.org/10.1/unknown"
    assert split("[method=otsu] [!value] 10.1/x") == ("method=otsu, !value", "10.1/x")


def test_we_cite_ourselves_as_the_repository_says() -> None:
    text = (Path(__file__).parents[2] / "CITATION.cff").read_text(encoding="utf-8")
    assert "family-names: Ohagwu" in text and "title: Nodoscope" in text
