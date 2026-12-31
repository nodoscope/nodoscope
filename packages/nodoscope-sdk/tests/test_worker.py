"""One task inside a worker, without the process around it. The app's tests cover the process."""

from __future__ import annotations

import sys
import threading
import types
from queue import Queue
from typing import NamedTuple

import numpy as np
import pytest

from nodoscope_sdk import (
    Cancelled,
    Collection,
    Context,
    Expand,
    File,
    Image,
    Labels,
    NodeError,
    Several,
    Story,
    Table,
    node,
)
from nodoscope_sdk import worker as worker_module
from nodoscope_sdk.context import let_go, set_current
from nodoscope_sdk.worker import find, next_task, run, save


class Two(NamedTuple):
    image: Image
    table: Table


def sample(name: str, result):
    """A node whose body is chosen by the test."""

    def work(ctx: Context, image: Image, amount: float = 1.0):
        """Help."""
        return module.body(ctx, image, amount)

    work.__annotations__["return"] = result
    module.work = node(id=f"sample.{name}", version="1.0.0", name=name, category="Test")(work)


module = types.ModuleType("sample_nodes")


@pytest.fixture(autouse=True)
def registered(monkeypatch):
    monkeypatch.setitem(sys.modules, "sample_nodes", module)


def execute(tmp_path, body, result=Image, cancelled=lambda: False, inputs=None) -> list[dict]:
    module.body = body
    sample("work", result)
    find.cache_clear()  # a real worker sees each function once
    folder = tmp_path / "task"
    folder.mkdir(exist_ok=True)
    source = Image(np.arange(12, dtype="uint8").reshape(3, 4), name="photo.png")
    item = {"key": "photo", "artifact": save(source, "Image", tmp_path, "source", "file:1")}
    sent: list[dict] = []
    task = {
        "task": "t1", "function": "sample_nodes:work", "key": "photo", "params": {"amount": 2.0}, "folder": str(folder),
        "inputs": inputs or {"image": item}, "device": "cpu", "threads": 1,
    }  # fmt: skip
    run(task, lambda kind, /, **values: sent.append({"type": kind, **values}), cancelled)
    return sent


def test_a_result_becomes_a_file_with_a_description(tmp_path) -> None:
    *_, done = execute(tmp_path, lambda ctx, image, amount: Image(image.read() * int(amount), like=image))
    assert done["type"] == "done" and done["seconds"] >= 0
    (item,) = done["outputs"]["image"]
    assert (item["key"], item["artifact"]["id"], item["artifact"]["name"]) == ("", "t1/image", "photo.png")
    assert Image.open(item["artifact"]["path"]).read().tolist()[2] == [16, 18, 20, 22]
    assert item["artifact"]["raster"]["width"] == 4


def test_an_unchanged_input_is_linked_and_not_copied(tmp_path) -> None:
    *_, done = execute(tmp_path, lambda ctx, image, amount: image)
    assert done["outputs"]["image"][0]["artifact"]["path"] == str(tmp_path / "source.tif")
    assert not list((tmp_path / "task").iterdir())


@pytest.mark.parametrize("ending", ["png", "tif"])
def test_changing_what_was_read_doesnt_change_the_image(tmp_path, ending) -> None:
    from PIL import Image as Pillow

    Pillow.fromarray(np.full((4, 4), 7, "uint8")).save(tmp_path / f"a.{ending}")
    image = Image.open(tmp_path / f"a.{ending}")
    image.read()[:] = 0
    assert image.read().min() == 7


def test_several_outputs_and_several_items(tmp_path) -> None:
    *_, done = execute(tmp_path, lambda ctx, image, amount: Two(image, Table({"a": [1, 2]})), Two)
    assert done["outputs"]["table"][0]["artifact"]["rows"]["count"] == 2

    def rows(ctx, image, amount):
        for row in range(3):
            yield f"row {row}", Image(image.read((0, row, 4, 1)), like=image.info.part(0, row, 4, 1))

    *_, done = execute(tmp_path, rows, Expand[Image])
    assert [item["key"] for item in done["outputs"]["image"]] == ["row 0", "row 1", "row 2"]
    assert len({item["artifact"]["path"] for item in done["outputs"]["image"]}) == 3


def test_a_collection_opens_its_items_when_needed(tmp_path) -> None:
    images = Collection({"a": lambda: opened.append("a") or 1, "b": lambda: opened.append("b") or 2})
    opened: list[str] = []
    assert list(images) == ["a", "b"] and opened == []
    assert images["b"] == 2 and images["b"] == 2 and opened == ["b"]


def test_several_wires_and_the_story(tmp_path) -> None:
    def work(ctx: Context, how: Story, tables: Several[Table]) -> Table:
        """Help."""
        assert how.step("n1").title == "First" and how.steps[0].settings == [["Size", "1 px"]] and how.only is None
        assert len(tables) == 2 and tables[1].node == "n2" and [wire.title for wire in tables] == ["First", "Second"]
        assert [wire.label for wire in tables] == ["Rows", ""]
        return Table(
            {"wire": [wire.output for wire in tables], "sum": [sum(t["a"].sum() for t in w.values()) for w in tables]}
        )

    module.work = node(id="sample.several", version="1.0.0", name="Several", category="Test")(work)
    find.cache_clear()
    folder = tmp_path / "task"
    folder.mkdir()

    def item(key: str, *values: int) -> dict:
        return {"key": key, "artifact": save(Table({"a": list(values)}), "Table", tmp_path, key, f"file:{key}")}

    wires = [
        {"node": "n1", "output": "rows", "title": "First", "label": "Rows", "items": [item("a", 1, 2), item("b", 3)]},
        {"node": "n2", "output": "table", "title": "Second", "items": [item("c", 4)]},
    ]
    step = {
        "node": "n1", "type": "core.a", "version": "1.0.0", "title": "First", "category": "Test",
        "settings": [["Size", "1 px"]], "method": "", "device": "cpu", "items": 2, "failed": {}, "skipped": [],
        "left_out": [], "warnings": {}, "notes": [], "model": None, "used_by": None,
        "what a newer server says": 1,
    }  # fmt: skip
    story = {
        "workflow": "", "steps": [step], "files": [], "method": "", "references": [], "system": {}, "packs": {},
        "only": None, "waiting": [],
    }  # fmt: skip
    sent: list[dict] = []
    task = {
        "task": "t1", "function": "sample_nodes:work", "key": "all", "params": {}, "folder": str(folder),
        "inputs": {"tables": wires}, "device": "cpu", "threads": 1, "story": story,
    }  # fmt: skip
    run(task, lambda kind, /, **values: sent.append({"type": kind, **values}), lambda: False)
    (done,) = sent
    assert done["type"] == "done", done
    made = Table.open(done["outputs"]["table"][0]["artifact"]["path"])
    assert list(made["wire"]) == ["rows", "table"] and list(made["sum"]) == [6, 4]


def fails(error: BaseException):
    def body(ctx, image, amount):
        raise error

    return body


@pytest.mark.parametrize(
    ("body", "kind", "message"),
    [
        (fails(ValueError("no good")), "error", "ValueError: no good"),
        (fails(NodeError("Add a scale.", hint="With Set scale.")), "error", "Add a scale."),
        (fails(MemoryError()), "memory", "isn't enough memory"),
        (fails(SystemExit(3)), "error", "SystemExit: 3"),
        (fails(Cancelled()), "cancelled", "Stopped."),
        (lambda ctx, image, amount: None, "result", "should return Image, but it returned nothing"),
        (lambda ctx, image, amount: image.read(), "result", "but it returned ndarray"),
        (lambda ctx, image, amount: Labels(image.read()), "result", "but it returned Labels"),
    ],
)
def test_what_can_go_wrong(tmp_path, body, kind: str, message: str) -> None:
    (failed,) = execute(tmp_path, body)
    assert (failed["type"], failed["kind"]) == ("failed", kind)
    assert message in failed["message"]
    if "no good" in message:
        assert "in body" in failed["traceback"] and "nodoscope_sdk" not in failed["traceback"]


def test_a_message_can_have_details(tmp_path) -> None:
    error = NodeError("The other program failed.", hint="Try again.", details="line 1\nline 2")
    (failed,) = execute(tmp_path, fails(error))
    assert (failed["message"], failed["hint"]) == ("The other program failed.", "Try again.")
    assert failed["traceback"] == "line 1\nline 2"


def test_other_wrong_results(tmp_path) -> None:
    (failed,) = execute(tmp_path, lambda ctx, image, amount: File(tmp_path / "missing.txt"), File)
    assert "never wrote it" in failed["message"]
    (failed,) = execute(tmp_path, lambda ctx, image, amount: image, Two)
    assert "should return 2 results: image, table" in failed["message"]
    (failed,) = execute(tmp_path, lambda ctx, image, amount: [("a", image), ("a", image)], Expand[Image])
    assert "used twice" in failed["message"]


def test_progress_is_limited_but_the_last_one_arrives(tmp_path) -> None:
    def body(ctx, image, amount):
        for _ in ctx.each(range(5000)):
            pass
        ctx.warn("Careful.")
        return image

    *steps, warning, done = execute(tmp_path, body)
    assert len(steps) < 100 and steps[-1]["done"] == 5000
    assert (warning["type"], warning["level"], done["type"]) == ("say", "warning", "done")


def test_stop_reaches_a_loop_that_reports_progress(tmp_path) -> None:
    seen = []

    def body(ctx, image, amount):
        for number in ctx.each(range(1000)):
            seen.append(number)
        return image

    (*_, failed) = execute(tmp_path, body, cancelled=lambda: len(seen) >= 3)
    assert failed["kind"] == "cancelled" and len(seen) == 3


@pytest.fixture
def clock(monkeypatch):
    """A clock that the test turns, and nothing that an earlier test has kept."""
    let_go()
    now = [1000.0]
    monkeypatch.setattr("nodoscope_sdk.context.now", lambda: now[0])
    yield now
    let_go()


def test_something_large_is_kept_for_the_next_task(tmp_path, clock) -> None:
    made = []

    def body(ctx, image, amount):
        assert ctx.keep("network", lambda: made.append(clock[0]) or "network") == "network"
        clock[0] += 500  # a large map takes longer than anything is kept without use
        return image

    execute(tmp_path, body)
    assert let_go(60)  # it was used until now
    execute(tmp_path, body)
    assert len(made) == 1
    clock[0] += 61
    assert not let_go(60)
    execute(tmp_path, body)
    assert len(made) == 2


def test_only_two_large_things_are_kept(clock) -> None:
    made, ctx = [], Context()
    for name in "abacab":
        ctx.keep(name, lambda name=name: made.append(name))
    assert "".join(made) == "abcb"  # b had to go for c, and c for b


def test_a_worker_without_work_gives_its_memory_back(monkeypatch, clock) -> None:
    monkeypatch.setattr(worker_module, "KEEP", 0.02)
    tasks: Queue = Queue()
    Context().keep("network", object)
    set_current(None)  # the task has ended
    clock[0] += 1
    threading.Timer(0.2, tasks.put, [{"task": "t"}]).start()
    assert next_task(tasks) == {"task": "t"} and not let_go(60)
    Context().keep("network", object)
    tasks.put(None)  # the app needs the graphics card for another worker
    tasks.put({"task": "u"})
    assert next_task(tasks) == {"task": "u"} and not let_go(60)
