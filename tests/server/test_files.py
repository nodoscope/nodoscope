"""Dialogs for files and folders, uploads, workflow files, templates and sample data."""

from __future__ import annotations

import io
import json
import os
import time
import zipfile
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image as Pillow

from nodoscope.contracts import Workflow, read_workflow, write_workflow
from nodoscope.engine import samples
from nodoscope.engine.carry import open_workflow
from nodoscope.engine.models import Models
from nodoscope.engine.samples import SAMPLES, Archive, Sample
from nodoscope.errors import Trouble
from nodoscope.server import flows, folders
from nodoscope.templates import OWN, templates

from ..engine.tools import flow, numbers
from .conftest import Server, adding, plain

# --- folders ---


def test_what_is_in_a_folder(server: Server, tmp_path: Path) -> None:
    here = tmp_path / "photos"
    (here / "flight 10").mkdir(parents=True)
    (here / "flight 2").mkdir()
    for name in ("b10.TIF", "b2.tif", "notes.txt", "a.czi", "B.CZI", "README", ".hidden.tif"):
        (here / name).write_bytes(b"12345")
    found = server.get("/api/files", folder=str(here), endings=".tif,.png")
    assert [file["name"] for file in found["files"]] == ["b2.tif", "b10.TIF"] and found["more"] == 0
    assert found["others"] == {".czi": 2, ".txt": 1, "": 1} and next(iter(found["others"])) == ".czi"
    assert [folder["name"] for folder in found["folders"]] == ["flight 2", "flight 10"]
    assert found["files"][0]["bytes"] == 5 and found["files"][0]["path"] == str(here / "b2.tif")
    assert found["parents"][-1]["path"] == str(tmp_path) and Path(found["parents"][0]["path"]) == Path(here.anchor)
    assert found["sample"] is None
    assert len(server.get("/api/files", folder=str(here))["files"]) == 6
    for wrong in (str(here / "gone"), "photos", str(here / "b2.tif")):
        assert server.client.get("/api/files", params={"folder": wrong}).status_code == 400


def test_the_first_file_that_a_setting_means(server: Server, tmp_path: Path) -> None:
    here = tmp_path / "photos"
    (here / "more").mkdir(parents=True)
    for name in ("b10.tif", "b2.TIF", "a.txt", "more/c.tif"):
        (here / name).write_bytes(b"12345")
    first = partial(server.get, "/api/files/first", endings=".tif,.png")
    assert first(of="photos", folder=str(tmp_path))["path"] == str(here / "b2.TIF")
    assert first(of="more/../*.tif", folder=str(here))["path"] == str(here / "b2.TIF")
    assert first(of=str(here / "b10.tif")) | {"changed": 0} == {
        **{"name": "b10.tif", "path": str(here / "b10.tif"), "bytes": 5, "changed": 0}
    }
    (server.folder / "own.png").write_bytes(b"1")
    assert first(of="own.png")["name"] == "own.png"
    for nothing in ("gone", "photos/*.png", "photos/a.txt", "sample:unknown", " "):
        assert first(of=nothing, folder=str(tmp_path)) is None


def test_a_folder_with_very_many_files(server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list ends somewhere, but whoever takes the whole folder takes them all."""
    monkeypatch.setattr(folders, "MOST", 3)
    for number in range(5):
        (tmp_path / f"{number}.tif").write_bytes(b"1")
    found = server.get("/api/files", folder=str(tmp_path), endings=".tif")
    assert [file["name"] for file in found["files"]] == ["0.tif", "1.tif", "2.tif"]
    assert (found["more"], found["others"]) == (2, {})


@pytest.mark.skipif(os.name != "nt", reason="Only Windows hides files with an attribute")
def test_hidden_files_of_windows(server: Server, tmp_path: Path) -> None:
    import ctypes

    (tmp_path / "Thumbs.db").write_text("x")
    (tmp_path / "seen.db").write_text("x")
    ctypes.windll.kernel32.SetFileAttributesW(str(tmp_path / "Thumbs.db"), 2)
    found = server.get("/api/files", folder=str(tmp_path))
    assert [file["name"] for file in found["files"]] == ["seen.db"]


def test_places_to_start_from(server: Server) -> None:
    found = server.get("/api/places")
    assert found[0]["path"] == str(server.folder) and "home" in [place["kind"] for place in found]
    assert all(Path(place["path"]).is_dir() for place in found)
    assert len({place["path"] for place in found}) == len(found)
    first, *others = folders.places(Path.home(), server.folder)  # a terminal usually begins there
    assert first.kind == "home" and Path.home() not in [Path(place.path) for place in others]


def test_a_picture_of_a_file(server: Server, tmp_path: Path) -> None:
    Pillow.new("RGB", (400, 200), "red").save(tmp_path / "photo ä.jpg")
    answer = server.client.get("/api/files/picture", params={"path": str(tmp_path / "photo ä.jpg"), "size": 100})
    assert answer.headers["content-type"] == "image/jpeg" and len(answer.content) < 5000
    (tmp_path / "text.txt").write_text("x")
    answer = server.client.get("/api/files/picture", params={"path": str(tmp_path / "text.txt")})
    assert answer.status_code == 400 and "can't be shown" in answer.json()["message"]


def test_only_folders_are_opened(server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened = []
    monkeypatch.setattr(folders.os, "startfile", opened.append, raising=False)
    starter = SimpleNamespace(Popen=lambda command, **_: opened.append(command[1]), DEVNULL=None)
    monkeypatch.setattr(folders, "subprocess", starter)
    assert server.client.post("/api/open-folder", params={"path": str(tmp_path)}).status_code == 204
    (tmp_path / "program.exe").write_text("x")
    for wrong in (str(tmp_path / "program.exe"), "..", "https://example.com"):
        assert server.client.post("/api/open-folder", params={"path": wrong}).status_code == 404
    assert [str(path) for path in opened] == [str(tmp_path)]


# --- uploads ---


def test_files_that_were_dropped(server: Server) -> None:
    upload = server.post("/api/uploads")
    folder = Path(upload["folder"])
    content = os.urandom(3_000_000)
    for name in ("photo ä.tif", "photo ä.tif", "con.tif"):
        assert server.client.put(f"/api/uploads/{upload['id']}/{name}", content=content).status_code == 201
    assert sorted(path.name for path in folder.iterdir()) == ["_con.tif", "photo ä 2.tif", "photo ä.tif"]
    assert (folder / "photo ä.tif").read_bytes() == content
    assert server.client.put("/api/uploads/unknown/a.tif", content=b"x").status_code == 404
    assert server.client.put(f"/api/uploads/{upload['id']}/..%5C..%5Ca.tif", content=b"x").status_code == 201
    assert {path.parent for path in server.folder.rglob("*a.tif")} == {folder}


# --- workflow files ---


def test_save_and_open(server: Server) -> None:
    numbers(server.folder / "in", a=1)
    body = {"workflow": plain(adding(amount=3)), "path": "count", "folder": None}
    saved = server._good(server.client.put("/api/workflow", json=body))
    path = Path(saved["path"])
    assert path == server.folder / "count.nodoscope.json" and saved["folder"] == str(server.folder)
    opened = server.get("/api/workflow", path=str(path))
    assert opened == saved and opened["workflow"]["requires"]["packs"] == {"fake_pack": "0.0.0"}
    refused = server.client.put("/api/workflow", json=body)
    assert refused.status_code == 409 and refused.json()["code"] == "exists"
    assert server.client.put("/api/workflow", json=body | {"replace": True}).is_success
    assert [entry.name for entry in server.folder.iterdir() if entry.suffix == ".part"] == []
    refused = server.client.put("/api/workflow", json=body | {"path": "nowhere/count"})
    assert refused.status_code == 400 and "doesn't exist" in refused.json()["message"]
    assert server.client.get("/api/workflow", params={"path": "gone.json"}).json()["code"] == "gone"


def test_a_saved_workflow_still_finds_its_files(server: Server, tmp_path: Path) -> None:
    engine = server.service.engine
    old, new = tmp_path / "old", tmp_path / "new"
    chosen = ["in", str(new / "photos" / "*.tif"), "../new/a.tif", "sample:nuclei/images", "~/x.tif", ""]
    workflow = flow({"load": ("load", {"file": chosen}), "add": ("add", {"amount": 2})})
    moved = flows.settle(workflow, engine, old, new)
    assert moved.nodes["load"].params["file"] == [
        str(old / "in"), "photos/*.tif", "a.tif", "sample:nuclei/images", "~/x.tif", "",
    ]  # fmt: skip
    assert moved.nodes["add"].params == {"amount": 2}
    assert flows.settle(moved, engine, new, new) == moved
    single = flow({"load": ("load", {"file": "in"})})
    assert flows.settle(single, engine, old, old).nodes["load"].params == {"file": "in"}


def test_nodes_of_unknown_packs_are_kept(server: Server, tmp_path: Path) -> None:
    text = json.dumps(
        {
            "nodoscope": 1,
            "requires": {"packs": {"other": "2.0.0", "unused": "1.0.0"}},
            "nodes": {"a": {"type": "other.node", "version": "2.0.0", "params": {"file": "x.tif"}}},
        }
    )
    kept = flows.settle(read_workflow(text), server.service.engine, tmp_path, tmp_path / "new")
    assert kept.nodes["a"].params == {"file": "x.tif"} and kept.nodes["a"].version == "2.0.0"
    assert kept.requires.packs == {"other": "2.0.0"}


def test_a_result_isnt_the_workflows_own_file(server: Server) -> None:
    """Otherwise, saving would replace a picture with text."""
    numbers(server.folder / "in", a=1)
    folder = Path(server.post(f"/api/runs/{server.finish(flow_with_file())}/save", {})["folder"])
    opened = server.get("/api/workflow", path=str(folder / "run.json"))
    assert opened["path"] is None and opened["folder"] == str(folder) and "write" in opened["workflow"]["nodes"]


def flow_with_file():
    return flow({"load": ("load", {"file": "in"}), "write": "write"}, "load.table > write.table")


@pytest.mark.parametrize(
    ("name", "content", "says"),
    [
        ("a.csv", b"a,b\n1,2\n", "a.csv holds no workflow."),
        ("a.json", b'{"a": 1}', "isn't a Nodoscope workflow"),
        ("a.json", b"{broken", "isn't valid JSON"),
        ("a.png", b"\x89PNG\r\n\x1a\n", "a.png holds no workflow."),
        ("a.geojson", b'{"type": "FeatureCollection", "features": [], "nodoscope": 5}', "holds no workflow"),
        ("new.json", b'{"nodoscope": 99}', "newer Nodoscope"),
    ],
)
def test_dropped_files_without_a_workflow(server: Server, name: str, content: bytes, says: str) -> None:
    answer = server.client.post("/api/workflow/read", params={"name": name}, content=content)
    assert answer.status_code == 400 and answer.json()["code"] == "bad_file" and says in answer.json()["message"]


def test_a_dropped_workflow(server: Server) -> None:
    text = write_workflow(adding(amount=4))
    answer = server.client.post("/api/workflow/read", params={"name": "x.json"}, content=text.encode())
    assert answer.json()["workflow"]["nodes"]["add"]["params"] == {"amount": 4}
    assert answer.json()["path"] is None and answer.json()["folder"] is None


def test_a_file_that_somebody_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path, real, tries = tmp_path / "flow.json", Path.replace, []

    def replace(self: Path, target: Path) -> Path:
        tries.append(1)
        if len(tries) < 4:
            raise PermissionError(13, "in use")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(flows.time, "sleep", lambda seconds: None)
    flows.write_whole(path, "new")
    assert path.read_text() == "new" and len(tries) == 4 and len(list(tmp_path.iterdir())) == 1


def test_templates(server: Server) -> None:
    found = {template["id"]: template for template in server.get("/api/templates")}
    assert found["count-nuclei"]["samples"] == ["nuclei-5"] and found["count-nuclei"]["nodes"] > 10
    assert found["count-nuclei"]["download"] == 0 and all(template["picture"] for template in found.values())
    opened = server.get("/api/templates/count-nuclei")
    assert opened["path"] is None and opened["workflow"]["name"] == found["count-nuclei"]["name"]
    assert server.client.get("/api/templates/unknown").json()["code"] == "gone"
    answer = server.client.get("/api/templates/count-nuclei/picture")
    assert answer.headers["content-type"] == "image/webp"
    with Pillow.open(io.BytesIO(answer.content)) as picture:
        assert picture.size == (480, 320)
    assert server.client.get("/api/templates/unknown/picture").json()["code"] == "gone"


def test_templates_for_own_images(server: Server) -> None:
    """One for each of those with samples, and more. None of them has images yet."""
    found = {template["id"]: template for template in server.get("/api/templates", own="true")}
    ours = {OWN.get(template["id"], template["id"]) for template in server.get("/api/templates")}
    assert {*found} == {*ours, "check-model"} and [*found] == [each for each in templates(own=True) if each in found]
    for name, template in found.items():
        assert template["samples"] == [] and template["picture"]
        workflow = Workflow.model_validate(server.get(f"/api/templates/{name}", own="true")["workflow"])
        assert workflow.name == template["name"] and len(workflow.nodes) == template["nodes"]
    assert server.client.get("/api/templates/check-model").json()["code"] == "gone"


@pytest.mark.parametrize("name", ["count-plants", "count-crowns"])
def test_a_template_whose_model_has_no_address(server: Server, name: str) -> None:
    """Nobody can download it, so it helps only where somebody has added the model."""

    def offered() -> dict[str, dict]:
        return {template["id"]: template for template in server.get("/api/templates", own="true")}

    [card] = open_workflow(templates(own=True)[name]).requires.models.values()
    assert card.file.url is None and name not in offered()
    path = server.service.engine.models.path_of(card)
    path.parent.mkdir(parents=True)
    with path.open("wb") as file:
        file.truncate(card.file.bytes)
    found = offered()
    assert found[name]["download"] == 0 and found[name]["picture"]
    assert [*found] == [each for each in templates(own=True) if each in found]


def test_a_template_says_what_it_has_to_download(server: Server) -> None:
    """Those that need nothing come first."""
    engine, card = server.service.engine, Models(Path()).known["dfine-s"]
    before = server.get("/api/templates")
    needs = {template["id"]: template["download"] for template in before}
    assert [name for name, size in needs.items() if not size] == [*needs][:3]
    assert needs["count-animals"] == card.file.bytes and needs["count-trees"] == SAMPLES["orchard"].size
    path = engine.models.path_of(card)
    path.parent.mkdir(parents=True)
    with path.open("wb") as file:
        file.truncate(card.file.bytes)
    after = {template["id"]: template["download"] for template in server.get("/api/templates")}
    assert after == needs | {"count-animals": 0}
    assert not any(template["download"] for template in server.get("/api/templates", own="true"))


# --- sample data ---


def test_the_samples_inside_the_package(server: Server) -> None:
    """They are there without a download, and a workflow names them without a path."""
    places = {Path(place["path"]).name: place for place in server.get("/api/places") if place["kind"] == "sample"}
    for name, ending, count in (("nuclei-5", ".tif", 5), ("animals-12", ".jpg", 12)):
        found = server.get("/api/files", folder=str(Path(places[name]["path"]) / "images"), endings=ending)
        assert found["sample"] == f"sample:{name}/images" and len(found["files"]) == count
    for template in server.get("/api/templates"):
        workflow = Workflow.model_validate(server.get(f"/api/templates/{template['id']}")["workflow"])
        assert server.check(workflow)["samples"] == (["orchard"] if template["id"] == "count-trees" else [])


@pytest.fixture
def fruit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[bytes]:
    """Sample data without the internet. The list gets what goes wrong."""
    archive, problems = tmp_path / "fruit.zip", []
    with zipfile.ZipFile(archive, "w") as file:
        file.writestr("a.txt", "1")

    def get(name: str, folder: Path, progress) -> Path:
        for done in range(0, 101, 20):
            progress(done, 100)
            time.sleep(0.02)
        if problems:
            raise problems[0]
        numbers(folder / name, a=1)
        (folder / name / samples.DONE).write_text('{"title": "Fruit"}')
        return folder / name

    sample = Sample("Fruit", "Three.", "https://example.org", "CC0-1.0", "Nobody", {"a": Archive("x", "0", 100)}, None)
    monkeypatch.setattr(samples, "SAMPLES", {"fruit": sample})
    monkeypatch.setattr("nodoscope.server.service.SAMPLES", {"fruit": sample})
    monkeypatch.setattr("nodoscope.server.stock.SAMPLES", {"fruit": sample})
    monkeypatch.setattr("nodoscope.server.stock.get", get)
    return problems


def test_download_sample_data(server: Server, fruit: list) -> None:
    workflow = flow({"load": ("load", {"file": "sample:fruit"})})
    assert server.check(workflow)["samples"] == ["fruit"]
    assert server.get("/api/samples")[0]["state"] == "missing"
    with server.listen() as socket:
        socket.receive_json()
        assert server.post("/api/samples/fruit")["state"] == "loading"
        assert server.post("/api/samples/fruit")["state"] == "loading"  # a second click changes nothing
        news = [socket.receive_json()["sample"]]
        while news[-1]["state"] == "loading":
            news.append(socket.receive_json()["sample"])
    assert news[-1]["state"] == "here" and 2 <= len(news) <= 5
    found = server.check(workflow)
    assert found["samples"] == [] and found["problems"] == []
    place = next(place for place in server.get("/api/places") if place["name"] == "Fruit")
    assert place["kind"] == "sample"
    assert server.get("/api/files", folder=place["path"], endings=".txt")["sample"] == "sample:fruit"


def test_a_download_that_fails_can_be_repeated(server: Server, fruit: list) -> None:
    fruit.append(Trouble("No connection.", "Try again."))
    server.post("/api/samples/fruit")

    def finished() -> dict:
        until = time.monotonic() + 5
        while (info := server.get("/api/samples")[0])["state"] == "loading" and time.monotonic() < until:
            time.sleep(0.02)
        return info

    info = finished()
    assert info["state"] == "failed" and info["message"] == "No connection. Try again."
    fruit.clear()
    assert server.post("/api/samples/fruit")["state"] == "loading" and finished()["state"] == "here"
    assert server.client.post("/api/samples/unknown").status_code == 404
