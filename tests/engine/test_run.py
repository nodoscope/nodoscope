"""How items travel through a workflow. The nodes run inside the test process, so hundreds of runs take seconds."""

from __future__ import annotations

import hashlib
import random
import sqlite3
import threading
import time
from contextlib import contextmanager
from itertools import pairwise
from pathlib import Path

import pytest

from nodoscope.contracts import Workflow
from nodoscope.engine import pace, scheduler
from nodoscope.engine.results import describe

from .tools import events, execute, flow, local_engine, numbers, states, values

LOAD = ("load", {"file": "in"})


@pytest.fixture
def engine(tmp_path: Path):
    with local_engine(tmp_path / "home") as engine:
        yield engine


def test_each_item_goes_its_own_way(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2, c=3)
    workflow = flow({"load": LOAD, "add": ("add", {"amount": 10})}, "load.table > add.table")
    run = execute(engine, workflow, tmp_path)
    assert run.state == "done" and states(run) == {"load": "done", "add": "done"}
    assert values(run, "add") == {"a": 11, "b": 12, "c": 13}


def test_a_second_run_does_nothing_and_a_change_only_what_follows(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2)

    def workflow(amount: float):
        nodes = {"load": LOAD, "add": ("add", {"amount": amount}), "all": "gather"}
        return flow(nodes, "load.table > add.table", "add.table > all.tables")

    assert set(states(execute(engine, workflow(1), tmp_path)).values()) == {"done"}
    assert set(states(execute(engine, workflow(1), tmp_path)).values()) == {"cached"}
    changed = execute(engine, workflow(2), tmp_path)
    assert states(changed) == {"load": "cached", "add": "done", "all": "done"}
    assert values(changed, "all") == {"all": 7}
    numbers(tmp_path / "in", b=5)
    changed = execute(engine, workflow(2), tmp_path)
    assert changed.nodes["add"].count == {"cached": 1, "done": 1}
    assert values(changed, "all") == {"all": 10}


def test_one_item_meets_all_the_others(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2)
    numbers(tmp_path / "one", x=7)
    nodes = {"a": LOAD, "one": ("load", {"file": "one"}), "pair": "pair", "part": "relate"}
    wires = ("a.table > pair.left", "one.table > pair.right", "pair.table > part.table", "a.table > part.all")
    run = execute(engine, flow(nodes, *wires), tmp_path)
    assert values(run, "pair") == {"a": 17, "b": 27}
    assert values(run, "part") == {"a": 17 / 3, "b": 9}


def test_a_file_chosen_on_a_node_doesnt_name_the_result_of_all(engine, tmp_path: Path) -> None:
    """Such as the ground control points for a map of many photos."""
    numbers(tmp_path / "in", a=1, b=2)
    numbers(tmp_path / "notes", points=7)
    nodes = {"a": LOAD, "all": ("gather", {"note": "notes"}), "next": "add"}
    run = execute(engine, flow(nodes, "a.table > all.tables", "all.table > next.table"), tmp_path)
    assert values(run, "all") == {"all": 3} and values(run, "next") == {"all": 4}


def test_what_is_left_of_several_items_belongs_to_itself(engine, tmp_path: Path) -> None:
    """If somebody has counted only one photo, the points don't appear on all others."""
    numbers(tmp_path / "in", a=1, b=2, c=3)
    numbers(tmp_path / "table", a=5)
    nodes = {
        "a": LOAD,
        "left": ("above", {"least": 3}),
        "both": "pair",
        "t": ("load", {"file": "table"}),
        "all": "pair",
    }
    wires = "a.table > left.tables", "a.table > both.left", "left.table > both.right"
    run = execute(engine, flow(nodes, *wires, "a.table > all.left", "t.table > all.right"), tmp_path)
    assert values(run, "left") == {"c": 3} and values(run, "both") == {"c": 33}
    assert {event.key: event.message for event in events(run, "failed")} == {
        "a": '"Right" has no item called a.',
        "b": '"Right" has no item called b.',
    }
    assert values(run, "all") == {"a": 15, "b": 25, "c": 35}  # a file for all may be called like the first of them


def test_items_without_a_partner_fail_alone(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2, c=3)
    numbers(tmp_path / "right", b=1, c=1, d=1)
    nodes = {"a": LOAD, "b": ("load", {"file": "right"}), "c": "pair"}
    run = execute(engine, flow(nodes, "a.table > c.left", "b.table > c.right"), tmp_path)
    assert run.state == "failed" and values(run, "c") == {"b": 21, "c": 31}
    assert {event.key: event.message for event in events(run, "failed")} == {
        "a": '"Right" has no item called a.',
        "d": '"Left" has no item called d.',
    }


def on_pictures(kind: str, sheets: list) -> Workflow:
    setting = {"areas" if kind == "corners" else "points": sheets}
    nodes = {"load": LOAD, "picture": "picture", "drawn": (kind, setting), "all": "gather"}
    return flow(nodes, "load.table > picture.table", "picture.image > drawn.image", "drawn.table > all.tables")


def test_each_image_has_its_own_drawing(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2, c=3)
    triangle = {"corners": [[0, 0], [4, 0], [0, 4]]}
    square = {"corners": [[0, 0], [4, 0], [4, 4], [0, 4]]}

    def sheets(*of_b: dict) -> list:
        return [
            {"size": [4, 4], "areas": [triangle]},  # on every image
            {"item": "a", "size": [4, 4], "areas": [square]},
            {"item": "b", "size": [4, 4], "areas": list(of_b)},
        ]

    run = execute(engine, on_pictures("corners", sheets(square)), tmp_path)
    assert values(run, "drawn") == {"a": 7, "b": 7, "c": 3}
    run = execute(engine, on_pictures("corners", sheets(square, triangle)), tmp_path)
    assert values(run, "drawn") == {"a": 7, "b": 10, "c": 3}
    assert run.nodes["drawn"].count == {"cached": 2, "done": 1}  # only the image that was changed


def test_points_are_only_for_images_that_somebody_has_looked_at(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2, c=3)
    sheets = [{"item": "a", "size": [4, 4], "points": [[1, 1], [2, 2]]}, {"item": "c", "size": [4, 4]}]
    run = execute(engine, on_pictures("dots", sheets), tmp_path)
    assert run.state == "done" and values(run, "drawn") == {"a": 2, "c": 0}
    run = execute(engine, on_pictures("dots", sheets), tmp_path, only=["b"])
    assert run.nodes["drawn"].state == "done" and values(run, "drawn") == {}


def test_points_on_an_image_that_was_left_out_on_the_way(engine, tmp_path: Path) -> None:
    """Nobody can know it before the run. Without a word, one would look for the mistake in one's counts."""
    numbers(tmp_path / "in", a=1, b=2, c=3)
    nodes = {"load": LOAD, "large": ("above", {"least": 2}), "picture": "picture"}
    wires = ("load.table > large.tables", "large.table > picture.table", "picture.image > dots.image")

    def text(*items: str, **how) -> str:
        sheets = [{"item": item, "size": [4, 4], "points": [[1, 1]]} for item in items]
        run = execute(engine, flow({**nodes, "dots": ("dots", {"points": sheets})}, *wires), tmp_path, **how)
        assert run.state == "done"
        return next(status.text for status in run.statuses() if status.node == "dots")

    assert text("b", "c") == ""
    assert text("a", "b") == "The points on a aren't used, because this image isn't here any more."
    assert text("a", "x") == "The points on a, x aren't used, because these images aren't here any more."
    assert text("a", "b", only=["c"]) == ""


def test_several_outputs(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=4)
    nodes = {"a": LOAD, "h": "halves", "p": "pair"}
    run = execute(engine, flow(nodes, "a.table > h.table", "h.low > p.left", "h.high > p.right"), tmp_path)
    assert values(run, "p") == {"a": 28}


def test_one_item_becomes_several(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2)
    nodes = {"a": LOAD, "s": ("split", {"parts": 2}), "x": "add", "y": "pair", "all": "gather"}
    wires = ("a.table > s.table", "s.table > x.table", "s.table > y.left", "x.table > y.right", "y.table > all.tables")
    run = execute(engine, flow(nodes, *wires), tmp_path)
    parts = {"a/part_0": 1.0, "a/part_1": 1.1, "b/part_0": 2.0, "b/part_1": 2.1}
    assert values(run, "s") == parts
    assert values(run, "y") == pytest.approx({name: 11 * value + 1 for name, value in parts.items()})
    assert run.nodes["all"].state == "done"


def test_nothing_to_do_isnt_an_error(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=0)
    nodes = {"a": LOAD, "s": ("split", {"parts": 0}), "x": "add", "all": "gather"}
    run = execute(engine, flow(nodes, "a.table > s.table", "s.table > x.table", "x.table > all.tables"), tmp_path)
    assert run.state == "done" and values(run, "x") == {} and values(run, "all") == {"all": 0}


# --- when something fails ---

BROKEN = flow(
    {"load": LOAD, "add": "add", "all": "gather", "after": "add", "each": "add"},
    "load.table > add.table", "add.table > all.tables", "all.table > after.table", "add.table > each.table",
)  # fmt: skip


def test_a_broken_file_stops_only_what_needs_it(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b="broken", c=3)
    run = execute(engine, BROKEN, tmp_path)
    assert run.state == "incomplete"
    assert states(run) == {"load": "failed", "add": "done", "each": "done", "all": "incomplete", "after": "skipped"}
    (failed,) = events(run, "failed")
    assert (failed.node, failed.key, failed.message, failed.hint) == (
        "load",
        "b",
        "b.txt is broken.",
        "Take another one.",
    )
    final = {event.node: event for event in events(run, "node")}
    assert (final["add"].done, final["add"].skipped, final["add"].total) == (2, 1, 3)
    assert final["all"].text == "1 of 3 items is missing: b." and final["all"].missing == ["b"]
    assert final["load"].text == "b: b.txt is broken." and final["load"].missing == []
    assert final["after"].text == "Waits for Gather."
    # What is skipped knows where the trouble began, also if that is several nodes before.
    assert [run.nodes[name].tasks["b"].because.node.name for name in ("add", "each")] == ["load", "load"]
    assert run.nodes["after"].tasks["all"].because.node.name == "all"
    assert run.nodes["each"].tasks["a"].because is None


@pytest.mark.parametrize("choice", [True, ["b"], ["x", "b"]])
def test_the_user_can_go_on_without_it(engine, tmp_path: Path, choice) -> None:
    numbers(tmp_path / "in", a=1, b="broken", c=3)
    run = execute(engine, BROKEN, tmp_path, continue_without=choice)
    assert run.state == "done"
    final = {event.node: event for event in events(run, "node")}
    assert final["all"].text == "Made without b." and final["all"].missing == []
    assert values(run, "all") == {"all": 6} and values(run, "after") == {"all": 7}
    assert run.nodes["all"].tasks["all"].left_out == ["b"]
    # The result without b is another one than the result with it.
    numbers(tmp_path / "in", b=2)
    assert values(execute(engine, BROKEN, tmp_path), "all") == {"all": 9}


def test_giving_up_one_item_says_nothing_about_others(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b="broken", c=3, d="broken")
    run = execute(engine, BROKEN, tmp_path, continue_without=["b"])
    assert run.state == "incomplete"
    final = {event.node: event for event in events(run, "node")}
    assert final["all"].text == "2 of 4 items are missing: b, d." and final["all"].missing == ["b", "d"]


def test_other_failures_still_count(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b="broken", c=3)
    nodes = {"load": LOAD, "all": "gather", "add": ("add", {"fail_at": 3})}
    workflow = flow(nodes, "load.table > all.tables", "load.table > add.table")
    assert execute(engine, workflow, tmp_path, continue_without=True).state == "failed"


def test_if_everything_fails_there_is_nothing_to_go_on_with(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a="broken", b="broken")
    run = execute(engine, BROKEN, tmp_path, continue_without=True)
    assert run.state == "failed" and run.nodes["all"].state == "skipped"
    final = {event.node: event.text for event in events(run, "node")}
    assert {final[name] for name in ("add", "each", "all", "after")} == {"Nothing arrived, because Load failed."}


def test_a_file_that_disappears(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2)
    checked = engine.check(BROKEN, tmp_path)
    (tmp_path / "in" / "b.txt").unlink()
    run = engine.run(checked)
    run.execute()
    (failed,) = events(run, "failed")
    assert (failed.node, failed.key) == ("load", "b") and failed.message.startswith("Couldn't read b.txt")
    assert values(run, "add") == {"a": 2}


def test_a_change_beside_a_file_is_a_change_of_the_file(engine, tmp_path: Path) -> None:
    """The names of the plots in a shapefile are in a second file."""
    numbers(tmp_path, a=1)
    plots, names = (tmp_path / "a.txt").rename(tmp_path / "a.shp"), tmp_path / "a.dbf"
    names.write_text("one", encoding="utf-8")
    use = flow({"a": ("load", {"file": "a.shp"})})
    first = execute(engine, use, tmp_path)
    assert states(first) == {"a": "done"} and states(execute(engine, use, tmp_path)) == {"a": "cached"}
    record = describe(first)
    assert [(file.name, file.bytes) for file in record.inputs] == [("a.shp", plots.stat().st_size), ("a.dbf", 3)]
    assert [file.sha256 for file in record.inputs] == [
        hashlib.sha256(path.read_bytes()).hexdigest() for path in (plots, names)
    ]
    names.write_text("two", encoding="utf-8")
    assert states(execute(engine, use, tmp_path)) == {"a": "done"}
    names.unlink()
    assert states(execute(engine, use, tmp_path)) == {"a": "done"}


def test_a_mistake_on_another_thread_ends_the_run(engine, tmp_path: Path, monkeypatch) -> None:
    """Files are read on a thread of their own. If it only stopped there, the run would wait forever."""

    def broken(*args: object, **options: object) -> str:
        raise sqlite3.OperationalError("disk I/O error")

    numbers(tmp_path / "in", a=1)
    monkeypatch.setattr(engine.cache, "hash", broken)
    with pytest.raises(sqlite3.OperationalError):
        execute(engine, flow({"load": LOAD}), tmp_path)


def test_an_error_shows_where_it_happened(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1)
    run = execute(engine, flow({"a": LOAD, "b": ("add", {"fail_at": 1})}, "a.table > b.table"), tmp_path)
    (failed,) = events(run, "failed")
    assert failed.message == "ValueError: 1 isn't allowed" and "in add" in failed.log


def test_a_node_hears_where_its_program_is(engine, tmp_path: Path, monkeypatch) -> None:
    numbers(tmp_path / "in", a=1, b=2)
    workflow = flow({"a": LOAD, "s": "survey"}, "a.table > s.table")
    monkeypatch.setenv("NODOSCOPE_NODEODM", "ftp://somewhere")
    run = execute(engine, workflow, tmp_path)
    assert states(run) == {"a": "done", "s": "failed"}
    assert events(run, "failed")[0].message == "'ftp://somewhere' in NODOSCOPE_NODEODM isn't an address."
    monkeypatch.setenv("NODOSCOPE_NODEODM", "http://127.0.0.1:7")
    run = execute(engine, workflow, tmp_path)
    (said, _) = [task.said for task in run.nodes["s"].tasks.values()]
    assert said == [("info", "It should be at http://127.0.0.1:7")] and states(run)["s"] == "done"


# --- events, stop, and equal work ---


def test_events_are_numbered_and_complete(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2)
    heard = []
    workflow = flow({"a": LOAD, "s": ("slow", {"steps": 3})}, "a.table > s.table")
    run = execute(engine, workflow, tmp_path, listener=heard.append)
    assert heard == list(run.events) and [event.n for event in heard] == list(range(1, len(heard) + 1))
    assert (heard[0].event.type, heard[-1].event.type) == ("run_started", "run_finished")
    assert {(event.key, event.level, event.text) for event in events(run, "say")} == {
        ("a", "warning", "a is slow."),
        ("b", "warning", "b is slow."),
    }
    assert {event.key for event in events(run, "progress")} == {"a", "b"}
    # What a node said is part of its result, so it isn't lost when the result comes from the cache.
    again = execute(engine, workflow, tmp_path)
    assert len(events(again, "say")) == 2 and events(again, "progress") == []
    for each in (run, again):
        assert {status.node: status.warned for status in each.statuses()} == {"a": 0, "s": 2}


def test_a_node_says_how_far_it_is_and_how_long_it_will_need(engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(scheduler, "LOOK_EVERY", 0.05)
    monkeypatch.setattr(pace, "SURE_AFTER", 0.3)
    numbers(tmp_path / "in", a=1, b=2)
    workflow = flow({"a": LOAD, "s": ("slow", {"steps": 20, "pause": 0.02})}, "a.table > s.table")
    run = execute(engine, workflow, tmp_path)
    said = [event for event in events(run, "node") if event.node == "s"]
    shares = [event.share for event in said]
    assert shares == sorted(shares) and shares[-1] == 1 and len(set(shares)) > 5, "also between two items"
    assert any(0 < event.share < 0.5 and event.done == 0 for event in said)
    assert any(event.left is not None for event in said)
    assert all(event.left is None for event in said if event.state != "running")
    assert all(one != other for one, other in pairwise(said)), "nothing is said twice"
    assert run.statuses()[1].share == 1


def test_finished_work_takes_no_time(engine, tmp_path: Path, monkeypatch) -> None:
    """98 of 100 items come from the cache, and the last two need the same time as before."""
    monkeypatch.setattr(pace, "SURE_AFTER", 0)
    numbers(tmp_path / "in", **{f"n{number}": number for number in range(98)})
    workflow = flow({"a": LOAD, "b": "add"}, "a.table > b.table")
    execute(engine, workflow, tmp_path)
    numbers(tmp_path / "in", new=1, other=2)
    asked = []
    monkeypatch.setattr(pace.Pace, "left", lambda self, share, now: asked.append(share))
    run = execute(engine, workflow, tmp_path)
    assert run.nodes["b"].count == {"cached": 98, "done": 2}
    assert set(asked) <= {0, 0.5, 1}


def test_muted_nodes_are_named(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1)
    run = execute(engine, flow({"a": LOAD, "b": ("add", {}, {"mode": "mute"})}, "a.table > b.table"), tmp_path)
    assert ("b", "muted") in [(event.node, event.state) for event in events(run, "node")]


def test_nodes_that_wait_for_somebody_who_draws_are_named(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1)
    nodes = {"a": LOAD, "p": "picture", "d": "dots", "b": "add"}
    run = execute(engine, flow(nodes, "a.table > p.table", "p.image > d.image", "d.table > b.table"), tmp_path)
    assert run.state == "done"
    states = {event.node: (event.state, event.text) for event in events(run, "node")}
    assert states["d"] == ("open", "No points are set yet.") and states["b"] == ("open", "Waits for Dots.")


def test_the_finished_part_of_a_workflow_runs(engine, tmp_path: Path) -> None:
    """Somebody is still building it: one node has nothing to work on, and another one has a wrong setting."""
    numbers(tmp_path / "in", a=1)
    workflow = flow(
        {"load": LOAD, "add": "add", "loose": "add", "wrong": ("add", {"amount": "x"}), "after": "add",
         "strange": "other_pack.node"},
        "load.table > add.table", "load.table > wrong.table", "wrong.table > after.table",
    )  # fmt: skip
    checked = engine.check(workflow, tmp_path)
    with pytest.raises(ValueError, match="problems"):
        engine.run(checked)
    run = engine.run(checked, partial=True)
    run.execute()
    assert run.state == "done" and values(run, "add") == {"a": 2}
    found = {status.node: status for status in run.statuses()}
    blocked = {name for name, status in found.items() if status.state == "blocked"}
    assert blocked == {"loose", "wrong", "after", "strange"} and found["add"].state == "done"
    assert found["loose"].text == 'Nothing is connected to "Table" of Add.' and found["after"].text == "Waits for Add."
    record = describe(run)
    assert {name for name, node in record.nodes.items() if node.state == "blocked"} == blocked
    assert record.nodes["strange"].name == "other_pack.node" and record.workflow.nodes.keys() == workflow.nodes.keys()


def test_equal_work_is_done_once(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2)
    workflow = flow({"a": LOAD, "x": ("add", {}), "y": ("add", {})}, "a.table > x.table", "a.table > y.table")
    run = execute(engine, workflow, tmp_path)
    assert (run.nodes["x"].count + run.nodes["y"].count) == {"done": 2, "cached": 2}
    assert values(run, "x") == values(run, "y")


@contextmanager
def stop_at_the_fourth(run):
    """The nodes of these tests run one after the other, so three items are finished when the fourth begins."""

    def wait() -> None:
        while len(events(run, "say")) < 4:
            time.sleep(0.002)
        run.stop()

    thread = threading.Thread(target=wait)
    thread.start()
    yield
    thread.join()


def test_stop_and_continue(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", **{f"n{number:02}": number for number in range(12)})
    nodes = {"a": LOAD, "s": ("slow", {"steps": 5, "pause": 0.01}), "all": "gather"}
    workflow = flow(nodes, "a.table > s.table", "s.table > all.tables")
    run = execute(engine, workflow, tmp_path, during=stop_at_the_fourth)
    assert run.state == "stopped"
    finished = run.nodes["s"].count["done"]
    assert 2 <= finished < 12
    assert {event.node: event.state for event in events(run, "node")}["all"] == "waiting"
    again = execute(engine, workflow, tmp_path)
    assert again.state == "done" and again.nodes["s"].count["cached"] >= finished


# --- random workflows against the rules in documentation/spec/nodes.md ---


def expected(workflow: Workflow, files: dict[str, dict[str, object]]) -> dict[str, dict[str, object]]:
    """The same rules in the simplest way: node by node, without a cache or workers. A text means: failed or skipped."""
    made: dict[tuple[str, str], dict[str, object]] = {}
    # Comes from a single file, so its item can be for all, whatever its name is.
    alone: dict[tuple[str, str], bool] = {}
    source = {wire.to: wire.from_ for wire in workflow.wires}
    lost = lambda value: isinstance(value, str)  # noqa: E731
    for name, use in workflow.nodes.items():  # written in an order in which they can run
        kind, params = use.type.removeprefix("fake_pack."), use.params
        given = {port: made[start] for (node, port), start in source.items() if node == name}
        out = {"table": {}}
        if kind == "load":
            out["table"] = {k: "failed" if v == "broken" else float(v) for k, v in files[params["file"]].items()}
        elif kind == "add":
            for key, value in given["table"].items():
                failed = "failed" if value == params.get("fail_at") else None
                out["table"][key] = "skipped" if lost(value) else failed or value + params["amount"]
        elif kind == "halves":
            out = {"low": {}, "high": {}}
            for key, value in given["table"].items():
                out["low"][key] = "skipped" if lost(value) else value / 2
                out["high"][key] = "skipped" if lost(value) else value * 2
        elif kind == "split":
            for key, value in given["table"].items():
                if lost(value) or value < 0:
                    out["table"][key] = "skipped"
                else:
                    parts = params["parts"] or int(value)  # as many as the number says
                    out["table"] |= {f"{key}/part_{part}": value + part / 10 for part in range(parts)}
        elif kind == "pair":
            left, right = given["left"], given["right"]
            names = {key for items in [left, right, *files.values()] if len(items) > 1 for key in items}
            single = [
                len(items) == 1
                and (alone[source[name, port]] or not any(f"{key}/" in f"{next(iter(items))}/" for key in names))
                for port, items in [("left", left), ("right", right)]
            ]
            if single[0] and not single[1]:
                left = dict.fromkeys(right, *left.values())
            elif single[1]:
                right = dict.fromkeys(left, *right.values())
            for key in {**left, **right}:
                if key not in left or key not in right:
                    out["table"][key] = "failed"
                elif lost(left[key]) or lost(right[key]):
                    out["table"][key] = "skipped"
                else:
                    out["table"][key] = 10 * left[key] + right[key]
        elif kind == "gather":
            items = list(given["tables"].values())
            state = "skipped" if items and all(map(lost, items)) else "incomplete" if any(map(lost, items)) else ""
            out["table"]["all"] = state or sum(items)
        made |= {(name, output): items for output, items in out.items()}
        starts = [alone[start] for (node, _), start in source.items() if node == name]
        lone = len(out["table"]) == 1 if kind == "load" else kind != "gather" and all(starts)
        alone |= {(name, output): lone for output in out}
    return {f"{name}.{output}": items for (name, output), items in made.items()}


def random_workflow(rng: random.Random) -> tuple[Workflow, dict[str, dict[str, object]]]:
    files = {
        "many": {name: rng.choice([1, 2, 3, "broken"]) for name in "abcde"[: rng.randint(2, 5)]},
        "some": {name: rng.randint(1, 5) for name in "bcdef"[: rng.randint(2, 5)]},
        "one": {rng.choice("xc"): rng.randint(1, 5)},
    }
    nodes: dict[str, object] = {name: ("load", {"file": name}) for name in files}
    outputs, wires = [(name, "table") for name in files], []
    for number in range(rng.randint(2, 7)):
        name = f"n{number}"
        kind = rng.choice(["add", "add", "halves", "split", "pair", "pair", "gather"])
        params = {
            "add": {"amount": rng.randint(-3, 3), "fail_at": rng.choice([None, 2.0])},
            "split": {"parts": rng.randint(0, 2)},
        }.get(kind, {})
        nodes[name] = (kind, params)
        for port in {"pair": ["left", "right"], "gather": ["tables"]}.get(kind, ["table"]):
            start = rng.choice(outputs)
            wires.append(f"{start[0]}.{start[1]} > {name}.{port}")
        outputs += [(name, output) for output in (["low", "high"] if kind == "halves" else ["table"])]
    return flow(nodes, *wires), files


@pytest.mark.parametrize("block", range(4))
def test_random_workflows(engine, tmp_path: Path, block: int) -> None:
    ran = 0
    for seed in range(block * 25, block * 25 + 25):
        workflow, files = random_workflow(random.Random(seed))  # noqa: S311
        for name, items in files.items():
            numbers(tmp_path / str(seed) / name, **items)
        checked = engine.check(workflow, tmp_path / str(seed))
        if not checked.ok:
            assert {problem.code for problem in checked.problems} == {"names_dont_match"}
            continue
        run = engine.run(checked)
        run.execute()
        ran += 1
        for place, items in expected(workflow, files).items():
            name, output = place.split(".")
            good = {key: value for key, value in items.items() if not isinstance(value, str)}
            assert values(run, name, output) == pytest.approx(good), f"seed {seed}, {place}"
            if run.nodes[name].step.info.id != "fake_pack.split":
                states = {key: task.state for key, task in run.nodes[name].tasks.items() if not task.outputs}
                assert states == {key: value for key, value in items.items() if isinstance(value, str)}, f"seed {seed}"
    assert ran > 10
