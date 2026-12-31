"""What the editor asks after every change: which results are there already, and what would have to run?"""

from __future__ import annotations

import itertools
import os
import time
from pathlib import Path

import pytest

from .tools import execute, flow, local_engine, numbers, states, values

LOAD = ("load", {"file": "in"})
CLOCK = itertools.count(int(time.time()) - 100_000)


@pytest.fixture
def engine(tmp_path: Path):
    with local_engine(tmp_path / "home") as engine:
        yield engine


def files(folder: Path, **contents: object) -> None:
    """Files that weren't changed just now. The hash of a fresh file isn't remembered, because it may change again."""
    numbers(folder, **contents)
    for name in contents:
        os.utime(folder / f"{name}.txt", (when := next(CLOCK), when))


def look(engine, workflow, folder: Path, only=None, failed=None, **options):
    checked = engine.check(workflow, folder, only)
    assert checked.ok, checked.problems
    found = engine.run(checked, **options)
    assert found.look_up(failed=failed)
    return found


def counts(found) -> dict[str, tuple[str, int, int]]:
    return {status.node: (status.state, status.done, status.total) for status in found.statuses()}


def three_steps(amount: float = 1.0):
    return flow(
        {"load": LOAD, "add": ("add", {"amount": amount}), "all": "gather"},
        "load.table > add.table", "add.table > all.tables",
    )  # fmt: skip


def test_nothing_is_there_before_the_first_run(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b=2)
    found = look(engine, three_steps(), tmp_path)
    assert counts(found) == {"load": ("stale", 0, 2), "add": ("stale", 0, 2), "all": ("stale", 0, 1)}
    assert engine.pool.workers == []  # looking starts nothing


def test_after_a_run_everything_is_there(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b=2)
    run = execute(engine, three_steps(), tmp_path)
    found = look(engine, three_steps(), tmp_path)
    assert set(states(found).values()) == {"cached"} and values(found, "all") == values(run, "all") == {"all": 5}
    assert found.nodes["add"].tasks["a"].outputs == run.nodes["add"].tasks["a"].outputs


def test_files_that_were_written_just_before_the_run(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "in", a=1, b=2)
    execute(engine, three_steps(), tmp_path)
    assert set(states(look(engine, three_steps(), tmp_path)).values()) == {"cached"}


def test_a_change_makes_only_the_later_nodes_stale_until_it_is_undone(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b=2)
    execute(engine, three_steps(), tmp_path)
    assert states(look(engine, three_steps(9), tmp_path)) == {"load": "cached", "add": "stale", "all": "stale"}
    assert set(states(look(engine, three_steps(), tmp_path)).values()) == {"cached"}


def test_new_and_changed_files(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b=2)
    execute(engine, three_steps(), tmp_path)
    files(tmp_path / "in", b=5, c=3)
    found = look(engine, three_steps(), tmp_path)
    assert counts(found) == {"load": ("stale", 1, 3), "add": ("stale", 1, 3), "all": ("stale", 0, 1)}
    assert {name: task.state for name, task in found.nodes["add"].tasks.items()} == {
        "a": "cached",
        "b": "stale",
        "c": "stale",
    }


def test_what_failed_would_run_again(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b="broken")
    execute(engine, three_steps(), tmp_path)
    found = look(engine, three_steps(), tmp_path)
    assert counts(found) == {"load": ("stale", 1, 2), "add": ("stale", 1, 2), "all": ("stale", 0, 1)}


def test_failures_of_an_earlier_run_stay_visible(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b="broken")
    known = execute(engine, three_steps(), tmp_path).failures()
    found = look(engine, three_steps(), tmp_path, failed=known)
    assert states(found) == {"load": "failed", "add": "cached", "all": "incomplete"}
    task = found.nodes["load"].tasks["b"]
    assert (task.message, task.hint) == ("b.txt is broken.", "Take another one.")
    assert {status.node: status.missing for status in found.statuses()}["all"] == ["b"]
    # Another file under the same name may be a good one.
    files(tmp_path / "in", b=2)
    assert states(look(engine, three_steps(), tmp_path, failed=known)) == dict.fromkeys(("load", "add", "all"), "stale")


def test_an_item_that_was_given_up_stays_given_up(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b="broken", c=3)
    run = execute(engine, three_steps(), tmp_path, continue_without=["b"])
    found = look(engine, three_steps(), tmp_path, failed=run.failures(), continue_without=["b"])
    assert states(found)["all"] == "cached" and values(found, "all") == {"all": 6}
    assert {status.node: status.text for status in found.statuses()}["all"] == "Made without b."


def test_items_without_a_partner_are_a_failure_already(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b=2)
    files(tmp_path / "right", b=1)
    files(tmp_path / "right", c=1)
    workflow = flow(
        {"a": LOAD, "b": ("load", {"file": "right"}), "c": "pair", "d": "add"},
        "a.table > c.left", "b.table > c.right", "c.table > d.table",
    )  # fmt: skip
    found = look(engine, workflow, tmp_path)
    assert {name: task.state for name, task in found.nodes["c"].tasks.items()} == {
        "a": "failed",
        "b": "stale",
        "c": "failed",
    }
    assert {name: task.state for name, task in found.nodes["d"].tasks.items()} == {
        "a": "skipped",
        "b": "stale",
        "c": "skipped",
    }


def test_one_item_that_becomes_several(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", a=1, b=2)
    workflow = flow({"a": LOAD, "s": ("split", {"parts": 2}), "x": "add"}, "a.table > s.table", "s.table > x.table")
    assert counts(look(engine, workflow, tmp_path))["x"] == ("stale", 0, 2)  # nobody knows yet how many there will be
    execute(engine, workflow, tmp_path)
    assert counts(look(engine, workflow, tmp_path))["x"] == ("cached", 4, 4)
    files(tmp_path / "in", b=3)
    assert counts(look(engine, workflow, tmp_path))["x"] == ("stale", 2, 3)


def test_a_look_can_be_outdated(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", **{f"n{number}": number for number in range(20)})
    run = engine.run(engine.check(three_steps(), tmp_path))
    answers = iter([False] * 5)
    assert run.look_up(lambda: next(answers, True)) is False


def test_the_item_that_somebody_watches_comes_first(engine, tmp_path: Path) -> None:
    files(tmp_path / "in", **{f"n{number}": number for number in range(60)})
    nodes = {"load": LOAD, "add": "add", "again": ("add", {"amount": 5})}
    workflow = flow(nodes, "load.table > add.table", "add.table > again.table")
    run = engine.run(engine.check(workflow, tmp_path), first="n47")
    done: list[str] = []
    finish = run._finish

    def watch(task, state) -> None:
        if task.node.step and state == "done":
            done.append(task.name)
        finish(task, state)

    run._finish = watch
    run.execute()
    assert run.state == "done" and [place for place, name in enumerate(done) if name == "n47"][-1] < 15
