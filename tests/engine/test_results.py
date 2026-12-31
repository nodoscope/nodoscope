"""The results folder. Somebody who gets it should learn how the results were made, and nothing about the computer."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from nodoscope.contracts import RunRecord, read_workflow
from nodoscope.engine.carry import open_workflow
from nodoscope.engine.results import NotEmpty, check_folder, save
from nodoscope.errors import Trouble

from .tools import execute, flow, local_engine, numbers

LOAD = ("load", {"file": "Client X/in"})


@pytest.fixture
def engine(tmp_path: Path):
    with local_engine(tmp_path / "home") as engine:
        yield engine


def tree(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_where_each_file_goes(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1, b=2)
    nodes = {
        "load": LOAD,
        "all": "gather",
        "one": ("write", {}, {"title": "Sum: a/b"}),
        "each": ("write", {}, {"title": "Pictures"}),
        "same": ("write", {"kind": "png"}, {"title": "pictures"}),
        "off": ("write", {}, {"mode": "mute"}),
    }
    wires = ("load.table > all.tables", "all.table > one.table", "load.table > each.table", "load.table > same.table")
    workflow = flow(nodes, *wires, "load.table > off.table").model_copy(update={"name": "Test: 1"})
    record = save(execute(engine, workflow, tmp_path), tmp_path / "out")
    files = {"Sum_ a_b.txt", "Pictures/a.txt", "Pictures/b.txt", "pictures 2/a.png", "pictures 2/b.png"}
    assert {file.name for file in record.outputs} == files
    assert tree(tmp_path / "out") == files | {"run.json", "Test_ 1.nodoscope.json"}
    assert (tmp_path / "out/Sum_ a_b.txt").read_text() == "3"
    for file in record.outputs:
        content = (tmp_path / "out" / file.name).read_bytes()
        assert (file.sha256, file.bytes) == (sha(content), len(content))
    assert json.loads((tmp_path / "out/run.json").read_text(encoding="utf-8"))["workflow"]["name"] == "Test: 1"
    assert RunRecord.model_validate_json((tmp_path / "out/run.json").read_bytes()) == record


def test_the_record_answers_what_happened(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1, b="broken", c=3)
    nodes = {"load": LOAD, "slow": ("slow", {"steps": 1}), "all": "gather", "add": ("add", {"fail_at": 4})}
    wires = ("load.table > slow.table", "slow.table > all.tables", "all.table > add.table")
    more = {"off": ("add", {"amount": 9}, {"mode": "mute"}), "shown": "picture", "dots": "dots"}
    wires += ("load.table > off.table", "load.table > shown.table", "shown.image > dots.image")
    workflow = flow(nodes | more, *wires)
    choices = {"only": ["a", "b"], "continue_without": True}
    execute(engine, workflow, tmp_path, **choices)
    record = save(execute(engine, workflow, tmp_path, **choices), tmp_path / "out")
    assert (record.state, record.only, record.continued_without) == ("done", ["a", "b"], {"all": ["b"]})
    assert [(file.node, file.key, file.name, file.bytes, file.sha256) for file in record.inputs] == [
        ("load", "a", "a.txt", 1, sha(b"1")),
        ("load", "b", "b.txt", 6, sha(b"broken")),
    ]
    load, slow, off = (record.nodes[name] for name in ("load", "slow", "off"))
    assert (load.state, load.items, load.cached, load.failed) == ("failed", 2, 1, {"b": "b.txt is broken."})
    assert (slow.state, slow.items, slow.cached, slow.skipped) == ("cached", 2, 1, ["b"])
    assert slow.params == {"steps": 1, "pause": 0.01} and slow.seconds > 0  # also when it comes from the cache
    assert slow.warnings == {"a": ["a is slow."]}
    assert (off.state, off.items, off.params) == ("muted", 0, {"amount": 9})
    assert record.nodes["dots"].state == "open"
    assert record.packs["fake_pack"].libraries == {"numpy": "1"}
    assert record.system.gpu is None and record.system.processor and record.system.memory_gb > 0


def test_no_folder_and_no_user_name_gets_out(engine, tmp_path: Path) -> None:
    """The most important test here: people publish these files."""
    numbers(tmp_path / "Client X/in", a=1, b=2)
    (tmp_path / "Client X/in/c.txt").write_text("-")
    place = str((tmp_path / "Client X" / "in").absolute())
    nodes = {"load": ("load", {"file": place}), "tell": ("tell", {"text": f"{place}/x.csv"})}
    for kind in ("png", "geojson", "txt"):
        nodes[kind] = ("write", {"kind": kind})
    wires = [f"tell.table > {kind}.table" for kind in ("png", "geojson", "txt")]
    run = execute(engine, flow(nodes, "load.table > tell.table", *wires), tmp_path)
    assert any(str(tmp_path) in event.model_dump_json().replace("\\\\", "\\") for event in run.events)  # it was there
    record = save(run, tmp_path / "out")
    assert record.nodes["tell"].warnings["a"] == ["Reads x.csv for a.txt"]
    assert record.nodes["tell"].params == {"text": "x.csv"}
    assert "could not convert" in record.nodes["load"].failed["c"]
    secrets = {"Client X", Path.home().name, tmp_path.name, "home"}
    for name in tree(tmp_path / "out"):
        content = (tmp_path / "out" / name).read_bytes()
        texts = [content.decode("utf-8", "replace")]
        if not name.endswith(".txt") and name != "run.json":
            texts.append(open_workflow(tmp_path / "out" / name).model_dump_json())
        for text in texts:
            assert not [secret for secret in secrets if secret in text], name


def test_every_result_opens_the_same_workflow(engine, tmp_path: Path) -> None:
    numbers(tmp_path / "Client X/in", a=1)
    nodes = {"load": LOAD, "png": ("write", {"kind": "png"}), "geojson": ("write", {"kind": "geojson"})}
    workflow = flow(nodes, "load.table > png.table", "load.table > geojson.table")
    record = save(execute(engine, workflow, tmp_path), tmp_path / "out")
    names = ["run.json", "workflow.nodoscope.json", *(file.name for file in record.outputs)]
    found = [open_workflow(tmp_path / "out" / name) for name in names]
    assert len(names) == 4 and all(one == record.workflow for one in found)
    assert found[0].wires == workflow.wires and found[0].requires.packs == {"fake_pack": "0.0.0"}
    assert found[0].nodes["load"].params == {"file": "in"}
    assert read_workflow((tmp_path / "out/workflow.nodoscope.json").read_bytes()) == record.workflow


# --- results that replace others ---


@pytest.fixture
def out(engine, tmp_path: Path) -> Path:
    numbers(tmp_path / "Client X/in", a=1, b=2)
    save(execute(engine, flow({"load": LOAD, "w": "write"}, "load.table > w.table"), tmp_path), tmp_path / "out")
    return tmp_path / "out"


def again(engine, tmp_path: Path):
    """The same with one image less."""
    workflow = flow({"load": LOAD, "w": "write"}, "load.table > w.table")
    return execute(engine, workflow, tmp_path, only=["b"])


def test_earlier_results_are_replaced_only_on_request(engine, tmp_path: Path, out: Path) -> None:
    (out / "notes.txt").write_text("mine")
    (out / "Write/b 2.txt").write_text("mine")
    run = again(engine, tmp_path)
    with pytest.raises(NotEmpty, match="isn't empty"):
        save(run, out)
    save(run, out, replace=True)
    assert tree(out) == {"run.json", "workflow.nodoscope.json", "Write/b.txt", "notes.txt", "Write/b 2.txt"}


def test_a_changed_file_is_never_lost(engine, tmp_path: Path, out: Path) -> None:
    (out / "Write/a.txt").write_text("my correction")
    before = tree(out)
    with pytest.raises(Trouble, match=r"changed after the earlier run: Write/a\.txt"):
        save(again(engine, tmp_path), out, replace=True)
    assert tree(out) == before
    (out / "Write/a.txt").unlink()
    save(again(engine, tmp_path), out, replace=True)


def test_other_folders_are_left_alone(tmp_path: Path) -> None:
    folder = numbers(tmp_path / "photos", a=1)
    with pytest.raises(Trouble, match="holds other files"):
        check_folder(folder, replace=True)
    with pytest.raises(Trouble, match="is a file"):
        check_folder(folder / "a.txt")
    assert check_folder(tmp_path / "new") is None and not (tmp_path / "new").exists()


def test_a_record_cant_delete_files_elsewhere(engine, tmp_path: Path, out: Path, asked: list[str]) -> None:
    """The folder may come from a stranger."""
    (tmp_path / "precious.txt").write_text("1")
    record = json.loads((out / "run.json").read_text(encoding="utf-8"))
    (tmp_path / "empty").mkdir()
    far = (r"\\evil\share\a.txt", "//evil/share/a.txt", "/net/evil/a.txt", "x/../../empty/a.txt")
    for name in ("../precious.txt", str(tmp_path / "precious.txt"), *far):
        record["outputs"].append({"node": "w", "key": "a", "name": name, "sha256": sha(b"1"), "bytes": 1})
    (out / "run.json").write_text(json.dumps(record), encoding="utf-8")
    save(again(engine, tmp_path), out, replace=True)
    assert (tmp_path / "precious.txt").exists() and (tmp_path / "empty").is_dir() and asked == []


def test_a_problem_while_writing_is_explained(engine, tmp_path: Path, monkeypatch) -> None:
    numbers(tmp_path / "Client X/in", a=1)
    run = execute(engine, flow({"load": LOAD, "w": "write"}, "load.table > w.table"), tmp_path)

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("nodoscope.engine.results.copy_with_workflow", full)
    with pytest.raises(Trouble, match="No space left on device"):
        save(run, tmp_path / "out")
    assert not (tmp_path / "out/run.json").exists()
