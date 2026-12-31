"""What the editor does: check, run, watch, look at results, save. Through HTTP, as the editor does it."""

from __future__ import annotations

import io
import json
import os
import threading
import time
from pathlib import Path
from queue import SimpleQueue
from typing import Any

import pytest
from PIL import Image as Pillow

from nodoscope.contracts import RunFinished, read_workflow
from nodoscope.contracts.api import RunNews, RunsChanged
from nodoscope.engine.carry import open_workflow
from nodoscope.engine.scheduler import Run

from ..engine.tools import flow, numbers
from .conftest import Server, adding, plain, start


def old_files(folder: Path, **values: object) -> None:
    """The hash of a file that changed just now isn't remembered, so a look would call it new."""
    for name in values:
        numbers(folder, **{name: values[name]})
        os.utime(folder / f"{name}.txt", (when := time.time() - 1000, when))


def states(result: Any) -> dict[str, str]:
    return {node["node"]: node["state"] for node in result["nodes"]}


def value(server: Server, item: Any) -> float:
    """The number in a table of fake_pack."""
    return server.get("/api/artifact/rows", id=item["id"])["rows"][0][-1]


# --- checks ---


def test_the_library(server: Server) -> None:
    found = server.get("/api/nodes")
    assert found["categories"] == ["Check", "Output", "Test"]
    assert "fake_pack.add" in [node["id"] for node in found["nodes"]]
    assert found["accepts"]["Table"] == ["Table", "Objects", "Regions"] and found["accepts"]["Image"] == ["Image"]


def test_a_check_says_what_would_run(server: Server) -> None:
    old_files(server.folder / "in", a=1, b=2)
    first = server.check(adding())
    assert first["problems"] == [] and states(first) == {"load": "stale", "add": "stale", "all": "stale"}
    server.finish(adding())
    assert states(server.check(adding())) == {"load": "cached", "add": "cached", "all": "cached"}
    changed = server.check(adding(amount=5))
    assert states(changed) == {"load": "cached", "add": "stale", "all": "stale"}
    assert states(server.check(adding())) == {"load": "cached", "add": "cached", "all": "cached"}  # changed back


def test_a_check_finds_problems_and_the_rest_still_counts(server: Server) -> None:
    numbers(server.folder / "in", a=1)
    workflow = flow({"load": ("load", {"file": "in"}), "loose": "add", "gone": ("load", {"file": "nowhere"})})
    found = server.check(workflow)
    assert [(problem["code"], problem["node"]) for problem in found["problems"]] == [
        ("missing_input", "loose"),
        ("files", "gone"),
    ]
    assert states(found) == {"load": "stale", "loose": "blocked", "gone": "blocked"}


def test_relative_paths_start_at_the_folder_of_the_workflow(server: Server) -> None:
    numbers(server.folder / "deep" / "in", a=1)
    assert [problem["code"] for problem in server.check(adding())["problems"]] == ["files"]
    assert server.check(adding(), folder=str(server.folder / "deep"))["problems"] == []


def test_a_newer_check_ends_the_older_one(server: Server) -> None:
    """The editor sends one after every key that is pressed."""
    old_files(server.folder / "in", **{f"n{number}": number for number in range(60)})
    answers: list[Any] = [None] * 12

    def ask(number: int) -> None:
        body = {"workflow": plain(adding(amount=number)), "client": "page", "number": number + 1}
        answers[number] = server.client.post("/api/check", json=body)

    threads = [threading.Thread(target=ask, args=(number,)) for number in range(len(answers))]
    for thread in threads:
        thread.start()
        time.sleep(0.003)
    for thread in threads:
        thread.join()
    good = [answer.json() for answer in answers if answer.is_success]
    assert answers[-1].is_success and all(answer.json()["code"] == "outdated" for answer in answers if answer.is_error)
    assert server.get(f"/api/results/{good[-1]['results']}/item")["key"] == "n0"
    assert len(server.service._looks) <= 3


def test_a_page_can_still_ask_about_a_check_that_was_replaced(server: Server) -> None:
    """Its question may wait behind others, while newer checks overtake it."""
    numbers(server.folder / "in", a=1)
    names = [server.check(adding(amount=number), client="page")["results"] for number in range(4)]
    for name in names[1:]:
        server.get(f"/api/results/{name}/item")
    assert server.client.get(f"/api/results/{names[0]}/item").status_code == 404
    for number in range(4):  # the page shows this one until it has a newer one
        server.check(adding(amount=number), client="page", after=[names[-1]])
    server.get(f"/api/results/{names[-1]}/item")
    server.check(adding(), client="page")
    assert server.client.get(f"/api/results/{names[-1]}/item").status_code == 404


def test_other_pages_take_no_results_away(server: Server) -> None:
    numbers(server.folder / "in", a=1)
    mine = server.check(adding(), client="page")["results"]
    for number in range(20):
        server.check(adding(amount=number), client="another page")
    server.get(f"/api/results/{mine}/item")
    for number in range(30):  # closed long ago, but nobody told the server
        server.check(adding(), client=f"page {number}")
    assert server.client.get(f"/api/results/{mine}/item").status_code == 404


def late(server: Server) -> tuple[int, str]:
    """What the first check of the page gets that arrives after the second one."""
    body = {"workflow": plain(adding(amount=1)), "client": "page", "number": 1}
    answer = server.client.post("/api/check", json=body)
    return answer.status_code, answer.json().get("code")


def test_a_check_can_overtake_an_older_one(server: Server) -> None:
    """The one that was sent last counts, not the one that arrives last."""
    numbers(server.folder / "in", a=1)
    newer = server.check(adding(amount=2), client="page", number=2)["results"]
    assert late(server) == (409, "outdated")
    server.get(f"/api/results/{newer}/item")
    server.check(adding(amount=3), client="page")  # without a number, it is the next one
    assert late(server) == (409, "outdated")


def test_an_older_check_that_ends_last_takes_nothing_away(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    numbers(server.folder / "in", a=1)
    look_up, newer = Run.look_up, []

    def slow(look: Run, *rest: Any) -> bool:
        done = look_up(look, *rest)
        monkeypatch.setattr(Run, "look_up", look_up)
        newer.append(server.check(adding(amount=2), client="page", number=2)["results"])
        return done

    monkeypatch.setattr(Run, "look_up", slow)
    assert late(server) == (409, "outdated")
    server.get(f"/api/results/{newer[0]}/item")


def test_older_results_stay_until_there_are_newer_ones(server: Server) -> None:
    """For every item, however often the user changes something, and also if only one item was tried in between."""
    old_files(server.folder / "in", a=1, b=2)

    def check(amount: int, *after: str) -> str:
        return server.check(adding(amount=amount), client="page", after=list(after))["results"]

    def shown(name: str) -> list[tuple[str, float | None, float | None]]:
        """For both items: the state of the node, what it made, and what it had made before."""
        found = [server.get(f"/api/results/{name}/item", key=key)["nodes"]["add"] for key in "ab"]
        both = [(node["outputs"], (node["older"] or {}).get("outputs")) for node in found]
        numbers = [[value(server, outputs["table"][0]) if outputs else None for outputs in pair] for pair in both]
        return [(node["state"], *pair) for node, pair in zip(found, numbers, strict=True)]

    server.finish(adding(amount=10))
    first = check(10)
    assert shown(first) == [("cached", 11, None), ("cached", 12, None)]
    second = check(20, first)
    third = check(30, second, "unknown")
    for name in (first, second):
        del server.service._looks[name]  # the results from before don't need them
    assert shown(third) == [("stale", None, 11), ("stale", None, 12)]
    whole = server.get(f"/api/results/{third}/item")["nodes"]
    assert whole["load"]["older"] is None and whole["all"]["older"]["outputs"]["table"][0]["rows"]["count"] == 2

    server.finish(adding(amount=30), only=["a"])
    fourth = check(30, third)
    assert shown(fourth) == [("cached", 31, None), ("stale", None, 12)]
    assert shown(check(40, fourth)) == [("stale", None, 31), ("stale", None, 12)]

    run = server.finish(adding(amount=50))  # the workflow was changed while it was working
    sixth = check(60, run, fourth)
    assert shown(sixth) == [("stale", None, 51), ("stale", None, 52)]
    another = flow({"load": ("load", {"file": "in"}), "add": "halves"}, "load.table > add.table")
    last = server.check(another, client="page", after=[sixth])["results"]
    assert shown(last) == [("stale", None, None), ("stale", None, None)]  # it has the same name, but is another node


# --- runs ---


def test_a_run_and_its_results(server: Server) -> None:
    numbers(server.folder / "in", a=1, b=2)
    name = server.finish(adding(amount=10))
    view = server.get(f"/api/runs/{name}")
    assert view["info"]["state"] == "done" and view["info"]["seconds"] > 0
    assert {node["node"]: (node["state"], node["done"], node["total"]) for node in view["nodes"]} == {
        "load": ("done", 2, 2), "add": ("done", 2, 2), "all": ("done", 1, 1),
    }  # fmt: skip
    first = server.get(f"/api/results/{name}/item")
    assert first["key"] == "a" and {node: item["key"] for node, item in first["nodes"].items()} == {
        "load": "a", "add": "a", "all": "all",
    }  # fmt: skip
    second = server.get(f"/api/results/{name}/item", key="b")
    ((table,),) = second["nodes"]["add"]["outputs"].values()
    assert table["type"] == "Table" and "path" not in table and value(server, table) == 12
    items = server.get(f"/api/results/{name}/nodes/add/items")
    assert items == {"keys": ["a", "b"], "states": ["done", "done"], "warnings": {}}


def test_a_warning_of_one_node_can_be_found_at_the_others(server: Server) -> None:
    """Whoever looks at the last result should hear of it, although it was the first node that said it."""
    numbers(server.folder / "in", a=1, b=2, c="broken")
    numbers(server.folder / "other", b=2, d=4)
    steps = {
        "load": ("load", {"file": "in"}), "slow": ("slow", {"steps": 1}), "add": "add",
        "other": ("load", {"file": "other"}), "late": ("slow", {"steps": 1}),
    }  # fmt: skip
    name = server.finish(flow(steps, "load.table > slow.table", "slow.table > add.table", "other.table > late.table"))
    items = server.get(f"/api/results/{name}/nodes/add/items")
    assert items["states"] == ["done", "done", "skipped"]
    assert items["warnings"] == {"a": ["slow"], "b": ["slow", "late"]}


def test_the_first_item_is_one_that_all_nodes_know(server: Server) -> None:
    """Only some images may have outlines that somebody drew by hand."""
    numbers(server.folder / "in", a=1, b=2, c=3, d=4)
    numbers(server.folder / "truth", b=2, c=3)
    both = flow({"load": ("load", {"file": "in"}), "truth": ("load", {"file": "truth"})})
    found = server.get(f"/api/results/{server.finish(both)}/item")
    assert found["key"] == "b" and [item["key"] for item in found["nodes"].values()] == ["b", "b"]


def test_what_is_not_about_one_image_says_how_many_it_was_made_from(server: Server) -> None:
    """Otherwise, the viewer shows the name of the first photo above a map of all photos."""
    numbers(server.folder / "in", a=1, b=2)
    numbers(server.folder / "one", c=3)
    steps = {
        "load": ("load", {"file": "in"}), "rows": "gather", "map": "add", "file": "write", "parts": "split",
        "each": "pair", "one": ("load", {"file": "one"}), "alone": "gather",
    }  # fmt: skip
    wires = (
        "load.table > rows.tables", "rows.table > map.table", "map.table > file.table", "map.table > parts.table",
        "load.table > each.left", "map.table > each.right", "one.table > alone.tables",
    )  # fmt: skip
    found = server.get(f"/api/results/{server.finish(flow(steps, *wires))}/item")["nodes"]
    made = {
        node: [item["together"] for items in result["outputs"].values() for item in items]
        for node, result in found.items()
    }
    assert made == {
        "load": [None],
        "rows": [None],  # each of its rows is about one of them
        "map": [2],
        "file": [2],
        "parts": [2, 2],
        "each": [None],
        "one": [None],
        "alone": [1],
    }


def test_events_come_live_and_can_be_asked_for_later(server: Server) -> None:
    numbers(server.folder / "in", a=1, b="broken")
    with server.listen() as socket:
        hello = socket.receive_json()
        assert hello["type"] == "hello" and hello["version"] == "1.2.3" and hello["current"] is None
        assert len(hello["pictures"]) == 12
        name = server.run(adding())
        news = []
        while not news or news[-1]["type"] != "runs" or news[-1]["runs"][0]["state"] in ("queued", "running"):
            news.append(socket.receive_json())
    events = [entry["event"] for entry in news if entry["type"] == "event"]
    assert [event["n"] for event in events] == list(range(1, len(events) + 1))
    assert events[0]["event"]["type"] == "run_started" and events[-1]["event"]["state"] == "incomplete"
    failed = next(event["event"] for event in events if event["event"]["type"] == "failed")
    assert (failed["node"], failed["key"], failed["message"]) == ("load", "b", "b.txt is broken.")
    assert server.get(f"/api/runs/{name}/events") == events
    assert server.get(f"/api/runs/{name}/events", after=4) == events[4:]
    broken = server.get(f"/api/results/{name}/item", key="b")["nodes"]
    assert (broken["load"]["state"], broken["load"]["hint"]) == ("failed", "Take another one.")
    assert broken["add"]["state"] == "skipped" and broken["all"]["state"] == "incomplete"
    assert [broken[node]["because"] for node in ("load", "add", "all")] == [None, "load", None]
    current = server.get("/api/state")["current"]  # what a page gets that is loaded now
    assert current["info"]["id"] == name and current["n"] == len(events)
    assert states(current) == {"load": "failed", "add": "done", "all": "incomplete"}


def test_whoever_asks_in_the_last_moment_of_a_run_still_hears_that_it_ends(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Writing the history takes a moment. Until then the run still works, so its end belongs to what comes next."""
    numbers(server.folder / "in", a=1)
    remember, views = server.service._remember, []

    def look_first(job: Any, info: Any) -> None:
        views.append(server.get(f"/api/runs/{job.info.id}"))
        remember(job, info)

    monkeypatch.setattr(server.service, "_remember", look_first)
    name = server.finish(adding())
    assert [view["info"]["state"] for view in views] == ["running"]
    following = server.get(f"/api/runs/{name}/events", after=views[0]["n"])
    assert [each["event"]["type"] for each in following] == ["run_finished"]


def test_the_user_can_go_on_without_a_broken_image(server: Server) -> None:
    old_files(server.folder / "in", a=1, b="broken")
    server.finish(adding())
    found = server.check(adding())
    assert states(found) == {"load": "failed", "add": "cached", "all": "incomplete"}  # the check knows why
    broken = server.get(f"/api/results/{found['results']}/item", key="b")["nodes"]["load"]
    assert (broken["state"], broken["message"]) == ("failed", "b.txt is broken.")
    missing = next(node["missing"] for node in found["nodes"] if node["node"] == "all")
    name = server.finish(adding(), continue_without=missing)
    assert server.get(f"/api/runs/{name}")["info"]["state"] == "done"
    nodes = server.get(f"/api/results/{name}/item")["nodes"]
    assert [nodes[each]["outputs"]["table"][0]["together"] for each in ("add", "all")] == [None, 1]  # without b
    assert states(server.check(adding(), continue_without=missing))["all"] == "cached"
    assert states(server.check(adding()))["all"] == "incomplete"


def test_a_page_that_is_loaded_during_a_run(server: Server) -> None:
    numbers(server.folder / "in", a=1, b=2)
    slow = flow({"load": ("load", {"file": "in"}), "slow": ("slow", {"steps": 200})}, "load.table > slow.table")
    name = server.run(slow)
    while server.get(f"/api/runs/{name}")["info"]["state"] == "queued":
        time.sleep(0.01)
    with server.listen() as socket:
        current = socket.receive_json()["current"]
        assert current["info"]["id"] == name and set(states(current)) == {"load", "slow"}
        following = next(news for news in iter(socket.receive_json, None) if news["type"] == "event")
        assert following["event"]["n"] <= current["n"] + 1  # nothing is missing in between
    stopped = server.post(f"/api/runs/{name}/stop")
    assert stopped["state"] == "running" and server.wait(name)["info"]["state"] == "stopped"


def test_runs_wait_in_a_queue(server: Server) -> None:
    numbers(server.folder / "in", a=1)
    slow = flow({"load": ("load", {"file": "in"}), "slow": ("slow", {"steps": 100})}, "load.table > slow.table")
    first, second, third = server.run(slow), server.run(adding()), server.run(adding(amount=2))
    waiting = [run["id"] for run in server.get("/api/runs")]
    assert waiting == [third, second, first]  # the newest first
    assert server.post(f"/api/runs/{second}/stop")["state"] == "stopped"
    assert server.wait(first)["info"]["state"] == "done" and server.wait(third)["info"]["state"] == "done"
    assert [run["id"] for run in server.get("/api/runs")] == [third, first]


def test_the_last_list_of_runs_that_a_page_hears_is_the_newest(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    """A thread can stand still between looking at the runs and telling about them, for longer than a short run."""
    numbers(server.folder / "in", a=1)
    server.finish(adding())
    told: list[str] = []

    def tell(news: Any) -> None:
        if isinstance(news, RunsChanged):
            if news.runs[0].state == "queued":
                time.sleep(0.5)
            told.append(news.runs[0].state)

    monkeypatch.setattr(server.service.hub, "tell", tell)
    server.finish(adding())
    until = time.monotonic() + 5
    while len(told) < 3 and time.monotonic() < until:
        time.sleep(0.01)
    assert told == ["queued", "running", "done"]


def test_only_one_item(server: Server) -> None:
    numbers(server.folder / "in", a=1, b=2)
    name = server.finish(adding(), only=["b"], first="b")
    assert server.get(f"/api/runs/{name}")["info"]["only"] == ["b"]
    assert server.get(f"/api/results/{name}/nodes/add/items")["keys"] == ["b"]
    answer = server.client.post("/api/runs", json={"workflow": plain(adding()), "only": ["z"]})
    assert answer.status_code == 400 and answer.json()["code"] == "cannot_run" and "z" in answer.json()["message"]


def test_a_workflow_that_cant_run_at_all(server: Server) -> None:
    answer = server.client.post("/api/runs", json={"workflow": plain(flow({"loose": "add"}))})
    assert answer.status_code == 400
    assert answer.json() == {
        "message": 'Nothing is connected to "Table" of Add.', "hint": "Drag a wire to it.", "code": "cannot_run",
    }  # fmt: skip


def test_a_mistake_in_nodoscope_doesnt_stop_the_queue(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    from nodoscope.engine.scheduler import Run

    numbers(server.folder / "in", a=1)
    with monkeypatch.context() as patch:
        patch.setattr(Run, "_plan", lambda self: 1 / 0)
        name = server.finish(adding())
    info = server.get(f"/api/runs/{name}")["info"]
    assert info["state"] == "failed" and "ZeroDivisionError" in info["message"]
    assert server.get(f"/api/runs/{server.finish(adding())}")["info"]["state"] == "done"


# --- which item ---


def test_pieces_of_an_item(server: Server) -> None:
    numbers(server.folder / "in", a=1, b=2)
    workflow = flow(
        {"load": ("load", {"file": "in"}), "split": ("split", {"parts": 3}), "add": "add"},
        "load.table > split.table", "split.result > add.table",
    )  # fmt: skip
    output = next(node for node in server.get("/api/nodes")["nodes"] if node["id"] == "fake_pack.split")["outputs"][0]
    workflow = workflow.model_copy(
        update={"wires": [wire.model_copy(update={"from_": (wire.from_[0], output["name"] if wire.from_[0] == "split"
                                                             else wire.from_[1])}) for wire in workflow.wires]}
    )  # fmt: skip
    name = server.finish(workflow)
    whole = server.get(f"/api/results/{name}/item", key="b")["nodes"]
    assert len(whole["split"]["outputs"][output["name"]]) == 3 and whole["add"]["key"] == "b/part_0"
    piece = server.get(f"/api/results/{name}/item", key="b/part_2")["nodes"]
    assert piece["load"]["key"] == "b" and piece["add"]["key"] == "b/part_2"
    assert [item["key"] for item in piece["split"]["outputs"][output["name"]]] == ["b/part_2"]
    other = server.get(f"/api/results/{name}/item", key="of other files")
    assert other == server.get(f"/api/results/{name}/item") and other["key"] == "a"


def test_what_a_node_made_of_other_items_is_not_shown_at_this_one(server: Server) -> None:
    """For example, a comparison with all outlines that somebody drew gives one result for each image that has some."""
    old_files(server.folder / "in", a=1, b=2, c=3)
    old_files(server.folder / "new", d=4, e=5)

    def large(source: str) -> Any:
        steps = {"load": ("load", {"file": source}), "above": ("above", {"least": 2}), "split": "split"}
        return flow(steps, "load.table > above.tables", "above.table > split.table")

    def shown(name: str, key: str, node: str = "above") -> list[tuple[str, int | None]]:
        found = server.get(f"/api/results/{name}/item", key=key)["nodes"][node]
        outputs = found["outputs"] or (found["older"] or {}).get("outputs", {})
        return [(item["key"], item["together"]) for items in outputs.values() for item in items]

    run = server.finish(large("in"))
    assert shown(run, "a") == [] and shown(run, "b") == [("b", None)]
    assert shown(run, "b/part_1") == [("b", None)] and shown(run, "b/part_1", "split") == [("b/part_1", None)]
    later = server.check(large("new"), client="page", after=[run])["results"]
    assert server.get(f"/api/results/{later}/item")["key"] == "d"
    assert shown(later, "d") == []


def test_what_is_left_of_several_is_not_shown_at_the_others(server: Server) -> None:
    """If somebody has counted only one photo, its points don't lie on the photo that is on the screen."""
    numbers(server.folder / "in", a=1, b=2, c=3)
    numbers(server.folder / "table", a=5)
    steps = {
        "load": ("load", {"file": "in"}), "left": ("above", {"least": 3}), "add": "add",
        "table": ("load", {"file": "table"}),
    }  # fmt: skip
    name = server.finish(flow(steps, "load.table > left.tables", "left.table > add.table"))

    def shown(**key: str) -> dict[str, list[str]]:
        nodes = server.get(f"/api/results/{name}/item", **key)["nodes"]
        return {name: [item["key"] for item in node["outputs"]["table"]] for name, node in nodes.items()}

    assert shown(key="a") == {"load": ["a"], "left": [], "table": ["a"]}
    assert shown(key="c") == {"load": ["c"], "left": ["c"], "add": ["c"], "table": ["a"]}  # one table is for all
    assert shown() == shown(key="c")  # the first that all nodes know


def test_a_node_that_runs_once_can_make_several_items(server: Server) -> None:
    """The user goes through what it has left, or through the pieces of a map."""
    numbers(server.folder / "in", a=1, b=2, c=3)
    numbers(server.folder / "map", x=4)
    steps = {
        "load": ("load", {"file": "in"}), "left": ("above", {"least": 2}), "slow": ("slow", {"steps": 1}),
        "map": ("load", {"file": "map"}), "cut": ("split", {"parts": 3}),
    }  # fmt: skip
    wires = "load.table > left.tables", "left.table > slow.table", "map.table > cut.table"
    name = server.finish(flow(steps, *wires))

    def items(node: str) -> dict[str, Any]:
        return server.get(f"/api/results/{name}/nodes/{node}/items")

    assert items("load")["keys"] == ["a", "b", "c"] and items("map")["keys"] == ["x"]
    assert items("left") == {"keys": ["b", "c"], "states": ["done"] * 2, "warnings": {"b": ["slow"], "c": ["slow"]}}
    assert items("cut")["keys"] == ["x/part_0", "x/part_1", "x/part_2"]
    found = server.get(f"/api/results/{name}/item", key="x/part_1")
    assert found["key"] == "x/part_1" and [item["key"] for item in found["nodes"]["cut"]["outputs"]["table"]] == [
        "x/part_1"
    ]


# --- history ---


def test_the_history_survives_a_restart(tmp_path: Path) -> None:
    old_files(tmp_path / "in", a=1)
    for round in range(2):
        client, service, keys = start(tmp_path)
        with client:
            server = Server(client, service, keys, tmp_path)
            if round == 0:
                name = server.finish(adding(amount=7))
                continue
            assert [run["id"] for run in server.get("/api/runs")] == [name]
            view = server.get(f"/api/runs/{name}")
            assert (
                view["info"]["state"] == "done" and view["nodes"] == [] and server.get("/api/state")["current"] is None
            )
            opened = server.get(f"/api/runs/{name}/workflow")
            assert opened["folder"] == str(tmp_path) and opened["workflow"]["nodes"]["add"]["params"] == {"amount": 7}
            assert client.get(f"/api/results/{name}/item").json()["code"] == "gone"
            found = server.check(read_workflow(json.dumps(opened["workflow"])), folder=opened["folder"])
            assert states(found) == {"load": "cached", "add": "cached", "all": "cached"}


def test_only_the_last_runs_are_in_memory(server: Server) -> None:
    numbers(server.folder / "in", a=1)
    names = [server.finish(adding(amount=number)) for number in range(6)]
    assert server.client.get(f"/api/results/{names[0]}/item").status_code == 404
    server.get(f"/api/results/{names[-1]}/item")
    assert len(server.get("/api/runs")) == 6


def test_the_history_forgets_what_nobody_asked_for(server: Server) -> None:
    """The editor runs the first node as soon as somebody has chosen its files."""
    numbers(server.folder / "in", a=1)
    kept = [server.finish(adding(amount=number)) for number in range(2)]
    quiet = [server.finish(adding(amount=number), quiet=True) for number in range(6)]
    runs = {run["id"]: run["quiet"] for run in server.get("/api/runs")}
    assert runs == {**dict.fromkeys(kept, False), **dict.fromkeys(quiet[-4:], True)}
    for name in (*kept, quiet[-1]):  # they don't push the others out of the memory
        server.get(f"/api/results/{name}/item")
    history = server.folder / "home" / "history"
    assert {path.stem for path in history.iterdir()} == set(kept)
    server.post(f"/api/runs/{quiet[-1]}/save", {})
    assert {path.stem for path in history.iterdir()} == {*kept, quiet[-1]}
    assert server.get(f"/api/runs/{quiet[-1]}")["info"]["quiet"] is False


# --- pictures and files ---


def picture_flow() -> Any:
    return flow(
        {"load": ("load", {"file": "in"}), "picture": "picture", "mark": "mark", "write": ("write", {"kind": "png"})},
        "load.table > picture.table", "picture.image > mark.image", "load.table > write.table",
    )  # fmt: skip


def test_pictures(server: Server) -> None:
    numbers(server.folder / "in", a=100)
    name = server.finish(picture_flow())
    nodes = server.get(f"/api/results/{name}/item")["nodes"]
    image, labels = nodes["picture"]["outputs"]["image"][0], nodes["mark"]["outputs"]["labels"][0]
    assert (image["raster"]["width"], image["raster"]["dtype"]) == (4, "uint8")
    about = server.get("/api/artifact/describe", id=image["id"])
    assert (about["width"], about["levels"], len(about["channels"])) == (4, 1, 1)
    answer = server.client.get("/api/artifact/tile", params={"id": labels["id"], "level": 0, "x": 0, "y": 0})
    assert answer.headers["content-type"] == "image/png" and "immutable" in answer.headers["cache-control"]
    assert Pillow.open(io.BytesIO(answer.content)).size == (4, 4)
    for hide, code in (("1,12", 200), ("1;2", 422)):
        query = {"id": labels["id"], "level": 0, "x": 0, "y": 0, "hide": hide}
        assert server.client.get("/api/artifact/tile", params=query).status_code == code
    small = server.get("/api/artifact/preview", id=image["id"], size=64)
    assert Pillow.open(io.BytesIO(small)).size == (4, 4)
    part = server.get("/api/artifact/preview", id=image["id"], size=64, part="0,0.5,0.5,1")
    assert Pillow.open(io.BytesIO(part)).size == (2, 2)
    for part in ("0,0,1", "0,0,0,1", "0.5,0,0.2,1", "0,0,2,1", "0,0,nan,1", "a,b,c,d"):
        answer = server.client.get("/api/artifact/preview", params={"id": image["id"], "part": part})
        assert answer.status_code == 422, part
    for query, code in (({"id": "file:x"}, "gone"), ({"id": image["id"], "size": 5}, "bad_request")):
        assert server.client.get("/api/artifact/preview", params=query).json()["code"] == code
    answer = server.client.get("/api/artifact/rows", params={"id": image["id"]})
    assert answer.status_code == 400 and "isn't a table" in answer.json()["message"]
    answer = server.client.get("/api/artifact/shapes", params={"id": labels["id"], "box": "1,2,x"})
    assert answer.status_code == 422


def test_parts_of_a_table(server: Server) -> None:
    numbers(server.folder / "in", a=7)
    name = server.finish(adding())
    table = server.get(f"/api/results/{name}/item")["nodes"]["load"]["outputs"]["table"][0]
    page = server.get("/api/artifact/rows", id=table["id"], limit=10, around=0)
    assert (page["total"], page["offset"], page["numbers"]) == (1, 0, [0])
    for at, column in enumerate(page["columns"]):
        values = server.get("/api/artifact/column", id=table["id"], name=column["name"])["values"]
        assert values == [page["rows"][0][at]]
    assert server.client.get("/api/artifact/column", params={"id": table["id"], "name": "size"}).status_code == 400
    # It has no places and no outlines. That isn't a mistake.
    places = server.client.get("/api/artifact/points", params={"id": table["id"]}).content
    assert len(places) == 8
    head = server.client.get("/api/artifact/shapes", params={"id": table["id"]}).content.partition(b"\n")[0]
    assert json.loads(head) == {"rings": 0, "points": 0, "more": False}


def test_a_web_page_can_be_shown_but_cant_do_anything(server: Server) -> None:
    numbers(server.folder / "in", a=100)
    nodes = {"load": ("load", {"file": "in"}), "write": ("write", {"kind": "html"})}
    name = server.finish(flow(nodes, "load.table > write.table"))
    nodes = server.get(f"/api/results/{name}/item")["nodes"]
    page, table = nodes["write"]["outputs"]["file"][0], nodes["load"]["outputs"]["table"][0]
    answer = server.client.get("/api/artifact/page", params={"id": page["id"]})
    assert answer.text == "<html><body><h1>100</h1></body></html>" and "content-disposition" not in answer.headers
    assert answer.headers["content-type"].startswith("text/html")
    rules = answer.headers["content-security-policy"]
    assert rules.startswith("sandbox allow-popups allow-popups-to-escape-sandbox; default-src 'none';")
    assert answer.headers["x-content-type-options"] == "nosniff"
    refused = server.client.get("/api/artifact/page", params={"id": table["id"]})
    assert refused.status_code == 400 and "is no web page" in refused.json()["message"]
    # The file that one saves holds the workflow, and is otherwise the same.
    saved = server.client.get(f"/api/results/{name}/nodes/write/file", params={"artifact": page["id"]})
    opened = server.client.post("/api/workflow/read", params={"name": "a.html"}, content=saved.content).json()
    assert set(opened["workflow"]["nodes"]) == {"load", "write"}


def test_a_downloaded_result_opens_its_workflow_again(server: Server) -> None:
    numbers(server.folder / "in", a=100)
    name = server.finish(picture_flow())
    file = server.get(f"/api/results/{name}/item")["nodes"]["write"]["outputs"]["file"][0]
    answer = server.client.get(f"/api/results/{name}/nodes/write/file", params={"artifact": file["id"]})
    assert answer.headers["content-disposition"] == 'attachment; filename="a.png"'
    assert list((server.folder / "home" / "outgoing").iterdir()) == []
    dropped = server.client.post("/api/workflow/read", params={"name": "a.png"}, content=answer.content)
    opened = dropped.json()
    assert opened["path"] is None and set(opened["workflow"]["nodes"]) == {"load", "picture", "mark", "write"}
    assert list((server.folder / "home" / "incoming").iterdir()) == []
    assert server.client.get(f"/api/results/{name}/nodes/load/file", params={"artifact": file["id"]}).status_code == 404


def test_an_older_result_carries_the_workflow_that_made_it(server: Server) -> None:
    old_files(server.folder / "in", a=100)

    def writing(amount: int) -> Any:
        return flow(
            {"load": ("load", {"file": "in"}), "add": ("add", {"amount": amount}), "write": ("write", {"kind": "png"})},
            "load.table > add.table", "add.table > write.table",
        )  # fmt: skip

    server.finish(writing(7))
    first = server.check(writing(7), client="page")["results"]
    second = server.check(writing(8), client="page", after=[first])["results"]
    third = server.check(writing(9), client="page", after=[second])["results"]
    older = server.get(f"/api/results/{third}/item")["nodes"]["write"]["older"]["outputs"]["file"][0]
    answer = server.client.get(f"/api/results/{third}/nodes/write/file", params={"artifact": older["id"]})
    made = server.client.post("/api/workflow/read", params={"name": "a.png"}, content=answer.content).json()
    assert made["workflow"]["nodes"]["add"]["params"] == {"amount": 7}


def test_save_results(server: Server) -> None:
    numbers(server.folder / "in", a=1, b=2)
    workflow = picture_flow().model_copy(update={"name": "My count"})
    name = server.finish(workflow)
    saved = server.post(f"/api/runs/{name}/save", {})
    folder = Path(saved["folder"])
    assert folder == server.folder / "My count-results" and saved["files"] == ["Write/a.png", "Write/b.png"]
    assert (folder / "run.json").is_file() and server.get("/api/runs")[0]["saved"] == str(folder)
    assert open_workflow(folder / "Write" / "a.png").name == "My count"
    assert Path(server.post(f"/api/runs/{name}/save", {})["folder"]).name == "My count-results-2"
    again = {"folder": "My count-results"}  # relative to the workflow
    refused = server.client.post(f"/api/runs/{name}/save", json=again)
    assert refused.status_code == 409 and refused.json()["code"] == "not_empty"
    assert server.post(f"/api/runs/{name}/save", again | {"replace": True})["folder"] == str(folder)


def test_results_can_be_saved_as_soon_as_a_page_hears_the_end(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    """The page does it at once if the user wanted it before the run began."""
    numbers(server.folder / "in", a=1)
    tell, answers = server.service.hub.tell, SimpleQueue()

    def hear(news: Any) -> None:
        if isinstance(news, RunNews) and isinstance(news.event.event, RunFinished):
            answers.put(server.client.post(f"/api/runs/{news.event.run}/save", json={"folder": "results"}))
        tell(news)

    monkeypatch.setattr(server.service.hub, "tell", hear)
    name = server.finish(picture_flow())
    answer = answers.get(timeout=10)
    assert answer.is_success, answer.text
    assert server.get(f"/api/runs/{name}")["info"]["saved"] == str(server.folder / "results")


def test_a_stopped_run_saves_nothing(server: Server) -> None:
    numbers(server.folder / "in", a=1, b="broken")
    name = server.finish(adding())
    answer = server.client.post(f"/api/runs/{name}/save", json={})
    assert answer.status_code == 400 and "isn't complete" in answer.json()["message"]
    assert sorted(path.name for path in server.folder.iterdir()) == ["home", "in"]


# --- other programs ---


def test_the_record_of_a_run_that_nobody_has_saved(server: Server) -> None:
    numbers(server.folder / "Client X/in", a=1, b="broken")
    numbers(server.folder / "by hand", a=3)
    nodes = {"load": ("load", {"file": "Client X/in"}), "hand": ("load", {"file": "by hand"}), "slow": "slow"}
    workflow = flow(
        nodes | {"correct": "correct", "check": "compare", "write": "write"},
        "load.table > slow.table", "slow.table > correct.table", "hand.table > correct.by_hand",
        "correct.table > check.found", "hand.table > check.real", "correct.table > write.table",
    )  # fmt: skip
    name = server.run(workflow, only=["a", "b"])
    busy = server.client.get(f"/api/runs/{name}/record")
    assert busy.status_code == 400 and "still working" in busy.json()["message"]
    server.wait(name)
    record = server.get(f"/api/runs/{name}/record")
    assert (record["id"], record["state"], record["only"]) == (name, "failed", ["a", "b"])
    about = record["nodes"]
    assert about["load"]["failed"] == {"b": "b.txt is broken."} and about["slow"]["skipped"] == ["b"]
    assert about["slow"]["warnings"] == {"a": ["a is slow."]} and about["check"]["used_by"] == "correct"
    assert [node for node, each in about.items() if each["used_by"]] == ["check"]
    assert record["outputs"] == [] and "It took 10 breaks" in record["method"] and "Client X" not in str(record)
    assert server.client.get("/api/runs/nothing/record").json()["code"] == "gone"


def test_a_workflow_for_the_next_page(server: Server) -> None:
    opened = {"workflow": plain(adding(amount=3)), "path": None, "folder": str(server.folder)}
    name = server.post("/api/handovers", {"opened": opened})
    for _ in range(2):  # the page may be loaded again
        assert server.get(f"/api/handovers/{name}") == {"opened": opened, "unsaved": True}
    for _ in range(20):
        server.post("/api/handovers", {"opened": opened, "unsaved": False})
    assert server.client.get(f"/api/handovers/{name}").json()["code"] == "gone"


def test_only_a_server_that_nobody_needs_is_ended(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    def end() -> str:
        answer = server.client.post("/api/end")
        return answer.json()["message"] if answer.is_error else "ended"

    left = []
    assert "window" in end()  # somebody has started it, and can end it there
    server.service.leave = lambda: left.append(True)
    numbers(server.folder / "in", a=1)
    name = server.run(
        flow({"load": ("load", {"file": "in"}), "slow": ("slow", {"steps": 200})}, "load.table > slow.table")
    )
    assert "running a workflow" in end()
    server.post(f"/api/runs/{name}/stop")
    server.wait(name)
    with server.listen() as page:
        page.receive_text()
        assert "open in a browser" in end()
    with monkeypatch.context() as changed:
        changed.setattr(type(server.service.stock), "busy", True)
        assert "downloading" in end()
    until = time.monotonic() + 5
    while server.service.hub.pages and time.monotonic() < until:  # the server notices it a moment later
        time.sleep(0.01)
    assert left == [] and end() == "ended" and left == [True]


# --- errors ---


def test_every_error_has_the_same_form(server: Server) -> None:
    client = server.client
    answers = {
        404: client.get("/api/unknown"),
        422: client.post("/api/check", json={"workflow": {"nodes": {"a": {"type": "x"}}}}),
    }
    for status, answer in answers.items():
        assert answer.status_code == status and set(answer.json()) == {"message", "hint", "code"}, answer.text
    assert "workflow → nodes → a → type" in answers[422].json()["message"]
    large = client.post("/api/check", content=b"{" * (65 * 2**20), headers={"Content-Type": "application/json"})
    assert large.status_code == 413
    text = client.post("/api/check", content=json.dumps({"workflow": {}}))  # as a form of another website sends it
    assert text.status_code == 422


def test_how_to_connect_an_assistant(server: Server) -> None:
    """The same as `nodoscope mcp` prints, for people without a terminal."""
    setup = server.get("/api/assistant")
    assert json.loads(setup["file"])["mcpServers"]["nodoscope"]["args"][-1] == "mcp"
    assert setup["claude_code"].endswith(setup["line"]) and setup["codex"].endswith(setup["line"])


def test_the_system(server: Server) -> None:
    found = server.get("/api/system")
    assert found["folder"] == str(server.folder) and found["workers"] == 3 and found["cache_limit"] > 0
