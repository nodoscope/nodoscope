"""An assistant and a server with the core nodes, both inside the test process. Only pictures come from another one."""

from __future__ import annotations

import base64
import io
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import mcp
import numpy as np
import pytest
from mcp.server import MCPServer
from PIL import Image as Pillow
from skimage.draw import disk
from starlette.testclient import TestClient

from nodoscope.assistant.tools import create
from nodoscope.contracts.api import Refusal
from nodoscope.engine import Engine
from nodoscope.engine.packs import core_pack
from nodoscope.engine.workers import Pool
from nodoscope.server.client import Client, Refused

from ..engine.tools import LocalWorker, pack
from ..server.conftest import PORT, Server, start


class Near(Client):
    """Asks the server in this process."""

    def __init__(self, http: TestClient) -> None:
        super().__init__(PORT, "")
        self._http = http

    def ask(
        self, method: str, path: str, body: Any = None, /, *, timeout: float = 600, **query: Any
    ) -> tuple[str, bytes]:
        answer = self._http.request(
            method,
            f"/api/{path}",
            content=None if body is None else body.model_dump_json(by_alias=True),
            params={name: value for name, value in query.items() if value is not None},
            headers={"Content-Type": "application/json"},
        )
        if not answer.is_success:
            raise Refused(Refusal.model_validate_json(answer.content))
        return answer.headers.get("content-type", "").partition(";")[0], answer.content


@dataclass
class NearLink:
    """Instead of `Link`. It writes down what it should open in a browser."""

    http: TestClient
    shown: list[dict[str, str]] = field(default_factory=list)

    def client(self) -> Near:
        return Near(self.http)

    def show(self, client: Client, **asked: str) -> bool:
        self.shown.append(asked)
        return True

    def close(self) -> None:
        pass


@dataclass
class Assistant:
    tools: MCPServer
    link: NearLink
    server: Server
    folder: Path  # where it works

    def answer(self, tool: str, /, **given: Any) -> Any:
        async def talk() -> Any:
            async with mcp.Client(self.tools) as client:
                return await client.call_tool(tool, given)

        return anyio.run(talk)

    def ask(self, tool: str, /, **given: Any) -> str:
        """The words of the answer, which has to be a good one."""
        answer = self.answer(tool, **given)
        text = "\n".join(part.text for part in answer.content if part.type == "text")
        assert not answer.is_error, text
        return text

    def look(self, tool: str, /, **given: Any) -> Pillow.Image:
        """The picture in the answer."""
        (picture,) = (part for part in self.answer(tool, **given).content if part.type == "image")
        found = Pillow.open(io.BytesIO(base64.b64decode(picture.data)))
        assert picture.mime_type == f"image/{(found.format or '').lower()}"
        return found

    def refused(self, tool: str, /, **given: Any) -> str:
        answer = self.answer(tool, **given)
        assert answer.is_error, answer.content
        return answer.content[0].text.removeprefix(f"Error executing tool {tool}: ")


@pytest.fixture
def assistant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Assistant]:
    """It works in a folder with three photos, which show 1, 2 and 3 bright discs."""
    here = tmp_path / "work"
    (here / "photos").mkdir(parents=True)
    for count in (1, 2, 3):
        Pillow.fromarray(discs(count)).save(here / "photos" / f"photo_{count}.png")
    monkeypatch.chdir(here)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    home = tmp_path / "home"
    monkeypatch.setenv("NODOSCOPE_HOME", str(home))
    engine = Engine(home, [core_pack(), pack("fake_pack")], pool=Pool(home / "logs", 3, make=LocalWorker))
    http, service, keys = start(tmp_path, engine)
    with http:
        link = NearLink(http)
        yield Assistant(create(link), link, Server(http, service, keys, tmp_path), here)


def discs(count: int, bright: int = 200, dark: int = 20) -> np.ndarray:
    pixels = np.full((90, 120), dark, "uint8")
    for number in range(count):
        pixels[disk((45, 20 + 35 * number), 12)] = bright
    return pixels
