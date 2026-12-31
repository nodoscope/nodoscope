"""A page can ask for many paths. None of them leads to another computer before the user has named it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nodoscope.server import folders

from ..engine.test_computers import FAR
from ..engine.tools import flow
from .conftest import Server, plain

FILE = f"{FAR}/a.tif"
FLOW = flow({"a": ("load", {"file": f"{FAR}/a.txt"})})


@pytest.fixture
def quiet(server: Server, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """What the view process would be asked. It is another process, so `asked` can't see what it does."""
    heard: list[Any] = []

    async def hear(*given: Any, **named: Any) -> tuple[str, bytes]:
        heard.append((given, named))
        return "image/webp", b""

    monkeypatch.setattr(server.service.view, "ask", hear)
    return heard


@pytest.mark.parametrize(
    ("method", "path", "more"),
    [
        ("GET", "files", {"params": {"folder": FAR}}),
        ("GET", "files/picture", {"params": {"path": FILE}}),
        ("GET", "workflow", {"params": {"path": f"{FAR}/x.nodoscope.json"}}),
        ("PUT", "workflow", {"json": {"workflow": plain(FLOW), "path": f"{FAR}/x"}}),
        ("POST", "open-folder", {"params": {"path": FAR}}),
        ("POST", "model/look", {"json": {"path": f"{FAR}/x.onnx"}}),
    ],
)
def test_no_route_asks_another_computer(
    server: Server, quiet: list[Any], asked: list[str], method: str, path: str, more: dict[str, Any]
) -> None:
    answer = server.client.request(method, f"/api/{path}", **more)
    assert (answer.status_code, answer.json()["code"]) == (400, "another_computer") and "evil" in answer.text
    assert asked == [] and quiet == []


def test_the_first_file_and_results(server: Server, quiet: list[Any], asked: list[str]) -> None:
    assert server.get("/api/files/first", of=FILE) is None
    (server.folder / "in").mkdir()
    (server.folder / "in" / "a.txt").write_text("1")
    run = server.finish(flow({"a": ("load", {"file": "in"})}))
    answer = server.client.post(f"/api/runs/{run}/save", json={"folder": FAR})
    assert answer.json()["code"] == "another_computer" and asked == []


def test_a_workflow_from_a_stranger(server: Server, asked: list[str]) -> None:
    """The page says which computer it is, and asks again after the user has agreed."""
    checked = server.check(FLOW)
    assert checked["computers"] == ["evil"] and checked["problems"][0]["code"] == "another_computer" and asked == []
    assert server.client.put("/api/computers/evil").status_code == 204
    checked = server.check(FLOW)
    assert checked["computers"] == [] and checked["problems"][0]["code"] == "files" and asked


def test_a_path_that_the_user_has_typed(server: Server, asked: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Nodoscope remembers the computer only if there is something."""
    answer = server.client.get("/api/files", params={"folder": FAR, "named": True})
    assert answer.json()["code"] == "trouble" and asked
    assert server.check(FLOW)["computers"] == ["evil"]
    (server.folder / "there").mkdir()
    real = folders.os.scandir
    monkeypatch.setattr(folders.os, "scandir", lambda _: real(server.folder / "there"))
    assert Path(server.get("/api/files", folder=FAR, named=True)["path"]) == Path(FAR)
    assert server.check(FLOW)["computers"] == []


def test_a_workflow_in_a_folder_on_a_server(server: Server, asked: list[str]) -> None:
    """The page tells where the workflow is that the user has opened."""
    assert server.check(flow({"a": ("load", {"file": "a.txt"})}), folder=FAR)["computers"] == [] and asked
