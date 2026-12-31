"""Models over HTTP: which there are, how they arrive, and what a workflow says about those that are missing."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from onnx import helper
from PIL import Image as Pillow
from starlette.requests import Request

from nodoscope.contracts import Artifact, ModelCard, Requires
from nodoscope.engine.models import Models
from nodoscope.errors import Trouble
from nodoscope.server.app import while_there
from nodoscope.view.client import Stopped

from .. import networks
from ..engine.tools import card, flow, numbers
from .conftest import Server

URL = "https://example.org/x.onnx"


def linked(name: str, content: bytes = b"100") -> ModelCard:
    plain = card(name, content)
    return plain.model_copy(update={"file": plain.file.model_copy(update={"url": URL})})


@pytest.fixture
def web(server: Server, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The internet: what it answers, or what goes wrong. A gate holds the download open."""
    server.service.engine.models = Models(server.folder / "models", known={"oats": linked("oats")})
    web: dict[str, Any] = {"content": b"100", "problem": None, "gate": threading.Event()}
    web["gate"].set()

    def fetch(url: str, path: Path, sha256: str, size: int, progress: Any) -> Path:
        progress(1)
        assert web["gate"].wait(10) and url == URL
        if web["problem"]:
            raise web["problem"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(web["content"])
        return path

    monkeypatch.setattr("nodoscope.engine.models.fetch", fetch)
    return web


def about(server: Server, name: str) -> dict[str, Any]:
    return next(info for info in server.get("/api/models") if info["card"]["id"] == name)


def finished(server: Server, name: str) -> dict[str, Any]:
    until = time.monotonic() + 5
    while (info := about(server, name))["state"] == "loading" and time.monotonic() < until:
        time.sleep(0.01)
    return info


def using(name: str, *saved: ModelCard) -> Any:
    workflow = flow({"load": ("load", {"file": "in"}), "find": ("recognise", {"model": name})},
                    "load.table > find.table")  # fmt: skip
    return workflow.model_copy(update={"requires": Requires(models={each.id: each for each in saved})})


def plain(card: ModelCard) -> dict[str, Any]:
    return card.model_dump(mode="json")


def test_download_a_model(server: Server, web: dict) -> None:
    numbers(server.folder / "in", a=1)
    assert about(server, "oats")["state"] == "missing" and not about(server, "oats")["own"]
    found = server.check(using("oats"))
    assert found["models"] == ["oats"] and found["problems"][0]["code"] == "missing_model"
    web["gate"].clear()
    with server.listen() as socket:
        socket.receive_json()
        assert server.post("/api/models/oats")["state"] == "loading"
        assert server.post("/api/models/oats")["state"] == "loading"  # a second click changes nothing
        news = [socket.receive_json(), socket.receive_json()]
        assert [each["type"] for each in news] == ["model", "model"] and news[1]["model"]["done"] == 1
        web["gate"].set()
        last = socket.receive_json()["model"]
    assert last["state"] == "here" and last["done"] == 3 and about(server, "oats") == last
    found = server.check(using("oats"))
    assert found["models"] == [] and found["problems"] == []
    assert server.wait(server.run(using("oats")))["info"]["state"] == "done"
    assert server.client.post("/api/models/barley").json()["code"] == "gone"


def test_a_download_that_fails_can_be_repeated(server: Server, web: dict) -> None:
    web["problem"] = Trouble("No connection.", "Try again.")
    server.post("/api/models/oats")
    info = finished(server, "oats")
    assert (info["state"], info["message"]) == ("failed", "No connection. Try again.")
    web["problem"] = None
    assert server.post("/api/models/oats")["state"] == "loading" and finished(server, "oats")["state"] == "here"


def test_a_model_that_a_workflow_brings_along(server: Server, web: dict) -> None:
    """Its card says where the file is, or somebody has to ask for it."""
    numbers(server.folder / "in", a=1)
    rye = linked("rye")
    assert server.check(using("rye", rye))["models"] == ["rye"]
    assert server.post("/api/models", {"card": plain(rye)})["state"] == "loading"
    assert finished(server, "rye")["own"]
    assert server.check(using("rye", rye))["problems"] == []
    server.post("/api/models", {"card": plain(card("wheat"))})
    info = finished(server, "wheat")
    assert info["state"] == "failed" and "Ask whoever gave it to you for wheat.onnx." in info["message"]


def test_a_model_that_arrives_while_the_list_is_made(
    server: Server, web: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """There is no moment in which it is neither on its way nor here."""
    web["gate"].clear()
    server.post("/api/models", {"card": plain(linked("rye"))})
    models, until = server.service.engine.models, time.monotonic() + 5
    before = models.all

    def slowly() -> dict[str, ModelCard]:
        found = before()
        web["gate"].set()
        while not models.own() and time.monotonic() < until:
            time.sleep(0.01)
        time.sleep(0.1)  # now it is here, and nothing is on its way any more
        return found

    monkeypatch.setattr(models, "all", slowly)
    assert about(server, "rye")["state"] in ("loading", "here")


def test_the_users_own_models(server: Server, web: dict, tmp_path: Path) -> None:
    file = tmp_path / "mine.onnx"
    file.write_bytes(b"100")
    wheat = card(memory_mb=1)
    with server.listen() as socket:
        socket.receive_json()
        info = server.post("/api/models", {"card": plain(wheat), "path": str(file)})
        assert (info["state"], info["own"], info["fits"]) == ("here", True, True)
        assert socket.receive_json() == {"type": "model", "model": info}

        changed = {**plain(wheat), "about": "New words.", "memory_mb": 10**9}
        info = server.client.put("/api/models/wheat", json=changed).json()
        assert info["card"]["about"] == "New words." and info["fits"] is False
        assert about(server, "wheat") == info and socket.receive_json()["model"] == info

        assert server.client.delete("/api/models/wheat").status_code == 204
        assert socket.receive_json() == {"type": "model_gone", "id": "wheat"}
    assert [each["card"]["id"] for each in server.get("/api/models")] == ["oats"] and file.exists()

    def refused(answer: Any) -> str:
        assert not answer.is_success
        return answer.json()["code"]

    put = server.client.put
    assert refused(server.client.delete("/api/models/wheat")) == "gone"
    assert refused(put("/api/models/wheat", json=plain(card("rye")))) == "trouble"
    assert refused(put("/api/models/oats", json=plain(linked("oats")))) == "trouble"
    file.write_bytes(b"5")
    other = {"card": plain(card("oats", b"5")), "path": str(file)}
    assert refused(server.client.post("/api/models", json=other)) == "exists"
    assert refused(server.client.post("/api/models", json={"card": {**plain(wheat), "classes": []}})) == "bad_request"


def test_removing_a_known_model_frees_the_disk(server: Server, web: dict) -> None:
    server.post("/api/models/oats")
    finished(server, "oats")
    assert server.client.delete("/api/models/oats").status_code == 204
    assert about(server, "oats")["state"] == "missing"


def test_a_saved_workflow_holds_the_cards(server: Server, web: dict, tmp_path: Path) -> None:
    body = {"workflow": using("oats").model_dump(mode="json", by_alias=True), "path": str(tmp_path / "x.json")}
    saved = server.client.put("/api/workflow", json=body).json()["workflow"]
    assert saved["requires"]["models"]["oats"] == plain(linked("oats"))
    assert server.get("/api/workflow", path=str(tmp_path / "x.json"))["workflow"] == saved


# --- a network that somebody brings ---


@pytest.fixture
def photo(server: Server) -> Path:
    """Two rectangles on a black background."""
    values = np.zeros((320, 320, 3), "uint8")
    values[20:60, 30:90] = 250, 0, 0
    values[200:240, 100:180] = 0, 0, 200
    Pillow.fromarray(values).save(server.folder / "photo.png")
    return server.folder / "photo.png"


def test_describe_a_network_try_it_and_add_it(server: Server, photo: Path) -> None:
    file = networks.rectangles(server.folder / "Blocks and bricks.onnx")
    draft = server.post("/api/model/look", {"path": str(file)})
    card = draft["card"]
    assert card["id"] == "blocks-and-bricks" and card["file"]["name"] == "Blocks-and-bricks.onnx"
    assert not draft["known"] and draft["open"] == ["classes", "input", "looks_at"]
    assert draft["inputs"] == [{"name": "images", "kind": "float32", "shape": [1, 3, 320, 320]}]

    card = {**card, "classes": ["red", "green", "blue"], "score": 0.5}
    trial = server.post("/api/model/try", {"card": card, "path": draft["path"], "file": str(photo)})
    assert [each["name"] for each in trial["objects"]] == ["red", "blue"]
    assert trial["objects"][0]["box"] == [30 / 320, 20 / 320, 90 / 320, 60 / 320]
    assert trial["picture"].startswith("data:image/") and trial["tried"] is None
    search = {"card": card, "path": draft["path"], "file": str(photo), "search": True}
    tried = server.post("/api/model/try", search)["tried"]
    assert tried["images"] == 1 and tried["found"]

    info = server.post("/api/models", {"card": card, "path": draft["path"]})
    assert info["state"] == "here" and info["own"] and info["card"]["score"] == 0.5
    # From now on, nobody has to guess, and the file doesn't have to be named.
    again = server.post("/api/model/look", {"path": str(file)})
    assert again["known"] and again["card"] == info["card"]
    trial = server.post("/api/model/try", {"card": info["card"], "file": str(photo)})
    assert len(trial["objects"]) == 2


def test_an_image_from_the_workflow(server: Server, photo: Path) -> None:
    file = networks.rectangles(server.folder / "net.onnx")
    card = {**server.post("/api/model/look", {"path": str(file)})["card"], "classes": ["red", "green", "blue"]}
    size = {"width": 320, "height": 320, "bands": 3, "dtype": "uint8", "band_names": ["red", "green", "blue"]}
    about = {"id": "a" * 64, "type": "Image", "path": str(photo), "name": "photo.png", "raster": size}
    server.service.artifact = lambda name: Artifact.model_validate({**about, "id": name})  # type: ignore[method-assign]
    trial = server.post("/api/model/try", {"card": card, "path": str(file), "artifact": "a" * 64})
    assert [each["name"] for each in trial["objects"]] == ["red", "blue"]


def test_a_card_from_a_workflow_that_somebody_sent(server: Server) -> None:
    """Whoever has the file as well doesn't have to describe it again."""
    mean = helper.make_node("ReduceMean", ["images"], ["mean"], keepdims=0)
    file = networks.save(server.folder / "strange.onnx", [mean], {"images": (networks.FLOAT, [1, 3, 48, 64])}, ["mean"])
    assert not server.client.post("/api/model/look", json={"path": str(file)}).is_success
    saved = card("strange", file.read_bytes())
    draft = server.post("/api/model/look", {"path": str(file), "cards": [plain(saved)]})
    assert draft["known"] and draft["card"]["id"] == "strange"


def test_another_network_with_the_same_name_gets_a_number(server: Server) -> None:
    server.service.engine.models.add(card("bricks", b"100"), _written(server.folder / "x.onnx", b"100"))
    file = networks.rectangles(server.folder / "bricks.onnx")
    assert server.post("/api/model/look", {"path": str(file)})["card"]["id"] == "bricks-2"


def test_files_that_come_through_the_page_stay_only_until_the_model_is_added(server: Server) -> None:
    home = server.service.home
    two = networks.rectangles(server.folder / "net.onnx", second="net.onnx.data")
    folder = server.post("/api/uploads", keep=False)["id"]
    for name in ("net.onnx", "net.onnx.data"):
        path = server._good(
            server.client.put(f"/api/uploads/{folder}/{name}", content=(two.parent / name).read_bytes())
        )
    assert Path(path).is_relative_to(home / "incoming")
    draft = server.post("/api/model/look", {"path": str(Path(path).with_name("net.onnx"))})
    assert Path(draft["path"]).is_relative_to(home / "incoming") and len(list((home / "incoming").iterdir())) == 2
    server.post("/api/models", {"card": draft["card"], "path": draft["path"]})
    assert [each.name for each in (home / "incoming").iterdir()] == [folder]  # what isn't used goes with the next start
    assert two.exists()


@pytest.mark.parametrize("place", ["incoming/../net.onnx", "incoming/../models/net.onnx"])
def test_adding_a_model_never_deletes_other_folders(server: Server, place: str) -> None:
    home = server.service.home
    (home / "incoming").mkdir(exist_ok=True)
    file = home / place
    file.parent.mkdir(parents=True, exist_ok=True)
    content = networks.rectangles(server.folder / "net.onnx").read_bytes()
    Path(home / place.replace("incoming/../", "")).write_bytes(content)
    server.post("/api/models", {"card": plain(card("net", content)), "path": str(file)})
    assert (home / place.replace("incoming/../", "")).exists() and server.service.engine.models.is_here(
        card("net", content)
    )


def test_work_ends_when_the_page_has_gone() -> None:
    """A page that asks something else closes the connection. The computer should be free for its next question."""
    ended: list[str] = []

    async def work(seconds: float, answer: str = "done") -> str:
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            ended.append("stopped")
            raise
        if not answer:
            raise Trouble("This doesn't work.")
        return answer

    async def ask(stays: float, *what: Any) -> str:
        page = Request({"type": "http"}, receive=lambda: asyncio.sleep(stays, {"type": "http.disconnect"}))
        return await while_there(page, work(*what))

    assert asyncio.run(ask(9, 0)) == "done" and not ended
    with pytest.raises(Trouble, match="doesn't work"):
        asyncio.run(ask(9, 0, ""))
    with pytest.raises(Trouble, match="Nobody waits"):
        asyncio.run(ask(0, 9))
    assert ended == ["stopped"]


def test_problems_with_a_network_are_said_in_plain_words(server: Server, photo: Path) -> None:
    def refused(path: str, body: dict) -> dict:
        answer = server.client.post(path, json=body)
        assert not answer.is_success
        return answer.json()

    assert refused("/api/model/look", {"path": str(server.folder / "no.onnx")})["code"] == "gone"
    assert "complete path" in refused("/api/model/look", {"path": "net.onnx"})["message"]
    torch = _written(server.folder / "best.pt", b"PK\x03\x04")
    assert "yolo export" in refused("/api/model/look", {"path": str(torch)})["hint"]
    file = networks.rectangles(server.folder / "net.onnx")
    draft = server.post("/api/model/look", {"path": str(file)})
    assert "Choose one" in refused("/api/model/try", {"card": draft["card"], "path": str(file)})["hint"]
    wrong = {**draft["card"], "classes": ["only one"]}
    said = refused("/api/model/try", {"card": wrong, "path": str(file), "file": str(photo)})
    assert "names 1 classes" in said["hint"]


def test_a_network_that_ends_the_program_that_opens_it(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    async def ended(*_: Any, **__: Any) -> Any:
        raise Stopped("The viewer stopped while it opened this.", "Try again.")

    monkeypatch.setattr(server.service.view, "ask", ended)
    file = networks.rectangles(server.folder / "net.onnx")
    said = server.client.post("/api/model/look", json={"path": str(file)}).json()
    assert "ended while it worked with this one" in said["message"] and "more memory" in said["hint"]


def _written(path: Path, content: bytes) -> Path:
    path.write_bytes(content)
    return path
