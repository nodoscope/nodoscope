"""A server with the nodes of fake_pack. They run inside the test process, but the view process is a real one."""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient, WebSocketTestSession

from nodoscope.contracts import Workflow
from nodoscope.engine import Engine
from nodoscope.server.app import create_app
from nodoscope.server.guard import Keys
from nodoscope.server.hub import Hub
from nodoscope.server.service import Service
from nodoscope.view.client import View

from ..engine.tools import flow, local_engine

PORT = 8733
ADDRESS = f"127.0.0.1:{PORT}"
WORKING = ("queued", "running")


@dataclass
class Server:
    client: TestClient
    service: Service
    keys: Keys
    folder: Path  # where it was started

    def get(self, path: str, /, **query: Any) -> Any:
        """The answer, which has to be a success."""
        return self._good(self.client.get(path, params=query))

    def post(self, path: str, body: Any = None, /, **query: Any) -> Any:
        return self._good(self.client.post(path, json=body, params=query))

    def _good(self, answer: Any) -> Any:
        assert answer.is_success, answer.text
        return answer.json() if answer.headers.get("content-type") == "application/json" else answer.content

    def check(self, workflow: Workflow, **more: Any) -> Any:
        return self.post("/api/check", {"workflow": plain(workflow), **more})

    def run(self, workflow: Workflow, **more: Any) -> str:
        return self.post("/api/runs", {"workflow": plain(workflow), **more})["id"]

    def finish(self, workflow: Workflow, **more: Any) -> str:
        """The id of a run that has finished."""
        name = self.run(workflow, **more)
        self.wait(name)
        return name

    def wait(self, name: str) -> Any:
        until = time.monotonic() + 20
        while time.monotonic() < until:
            view = self.get(f"/api/runs/{name}")
            if view["info"]["state"] not in WORKING:
                return view
            time.sleep(0.01)
        raise AssertionError("The run doesn't end.")

    def listen(self) -> WebSocketTestSession:
        return self.client.websocket_connect(f"ws://{ADDRESS}/api/events", headers={"Origin": f"http://{ADDRESS}"})


def plain(workflow: Workflow) -> dict[str, Any]:
    return workflow.model_dump(mode="json", by_alias=True)


def start(folder: Path, engine: Engine | None = None, **options: Any) -> tuple[TestClient, Service, Keys]:
    """The page and the manual are in the folders "web" and "manual", if a test has put something there."""
    home = folder / "home"
    engine = engine or local_engine(home, **options)
    keys = Keys()
    service = Service(engine, View(home / "logs"), Hub(), home, folder, "1.2.3")
    app = create_app(service, keys, PORT, folder / "web", folder / "manual")
    client = TestClient(app, base_url=f"http://{ADDRESS}", headers={"Authorization": f"Bearer {keys.key}"})
    return client, service, keys


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    client, service, keys = start(tmp_path)
    with client:
        yield Server(client, service, keys, tmp_path)


def adding(**settings: Any) -> Workflow:
    """load, add, and a table of all numbers."""
    return flow(
        {"load": ("load", {"file": "in"}), "add": ("add", settings), "all": "gather"},
        "load.table > add.table", "add.table > all.tables",
    )  # fmt: skip
