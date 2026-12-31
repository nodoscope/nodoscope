"""Talk to OpenDroneMap, a large program of its own that makes maps of overlapping photos, if it runs as a service.

NodeODM is that service: https://github.com/OpenDroneMap/NodeODM. It is started with Docker, by the user or after a
click in the editor (programs.py). Nodoscope only sends requests to it, and contains nothing of it. On Windows,
OpenDroneMap is usually a program like others: see _opendronemap.py, which has the same methods.
"""

from __future__ import annotations

import http.client
import itertools
import json
import re
import shutil
import uuid
import zipfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import parse_qsl, urlencode, urlsplit

QUEUED, RUNNING, FAILED, DONE, STOPPED = 10, 20, 30, 40, 50  # its numbers for the state of a task
PATIENCE = 60  # seconds for an answer
PIECE = 2**20  # bytes to send or receive at once
JSON = "application/json"


class NoAnswer(Exception):
    """Nobody is there, or the connection broke."""


class Refused(Exception):
    """It says that it can't do this, and why."""


@dataclass(frozen=True)
class State:
    code: int
    problem: str  # why it failed
    lines: list[str]  # what it printed since the line that was asked for


class Service:
    for_map = 36  # bytes that it needs for each pixel of a map
    more_memory = "Give Docker more memory (in Docker Desktop: Settings > Resources)"

    def __init__(self, address: str) -> None:
        parts = urlsplit(address)
        self._kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self._host, self._port, self._folder = parts.hostname, parts.port, parts.path.rstrip("/")
        self._token = dict(parse_qsl(parts.query)).get("token", "")
        self.address = f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}"  # without anything secret

    # --- what it can do ---

    def about(self) -> dict[str, Any] | None:
        """Its version and what it runs on. None if a program that isn't NodeODM answers."""
        try:
            found = self._ask("GET", "/info")
        except ValueError:
            return None
        return found if isinstance(found, dict) and "engineVersion" in found else None

    def options(self) -> dict[str, dict[str, Any]]:
        """The settings that this version has, by their names."""
        return {option["name"]: option for option in self._ask("GET", "/options")}

    def state(self, task: str, line: int = 0) -> State | None:
        """None if it knows no such task."""
        try:
            found = self._ask("GET", f"/task/{task}/info", with_output=line)
        except Refused:
            return None
        status = found["status"]
        lines = [str(each).rstrip() for each in found.get("output") or []]
        return State(status["code"], str(status.get("errorMessage") or ""), lines)

    def goes_on(self, task: str) -> bool:
        """An earlier run has started it, and it isn't lost. Maybe it is ready."""
        state = self.state(task)
        return state is not None and state.code not in (FAILED, STOPPED)

    def begin(self, task: str, options: Mapping[str, Any], wanted: Sequence[str]) -> None:
        """A new task that waits for its photos. `wanted` are the files that `fetch` brings later."""
        self._send(
            "/task/new/init",
            {
                "name": "Nodoscope",
                "options": json.dumps([{"name": name, "value": value} for name, value in options.items()]),
                "outputs": json.dumps(list(wanted)),
                "skipPostProcessing": "true",
            },
            headers={"set-uuid": task},
        )

    def add(self, task: str, name: str, file: BinaryIO, size: int) -> None:
        edge = f"edge-{uuid.uuid4().hex}"
        before = f'--{edge}\r\nContent-Disposition: form-data; name="images"; filename="{name}"\r\n'
        before += "Content-Type: application/octet-stream\r\n\r\n"
        begin, end = before.encode(), f"\r\n--{edge}--\r\n".encode()
        body = itertools.chain([begin], iter(lambda: file.read(PIECE), b""), [end])
        kind = {"Content-Type": f"multipart/form-data; boundary={edge}"}
        length = {"Content-Length": str(len(begin) + size + len(end))}
        self._ask("POST", f"/task/new/upload/{task}", body, kind | length)

    def start(self, task: str) -> None:
        self._ask("POST", f"/task/new/commit/{task}")

    def forget(self, task: str) -> None:
        """Stop a task, if it is running, and delete its files. A task that doesn't exist is fine."""
        if not self._forgotten(task):
            try:
                self.start(task)  # photos that wait for the others can only be deleted as a task
            except Refused:  # there are none
                return
            self._forgotten(task)

    def _forgotten(self, task: str) -> bool:
        try:
            self._ask("POST", "/task/remove", urlencode({"uuid": task}), {"Content-Type": FORM})
        except Refused:
            return False
        return True

    def fetch(self, task: str, wanted: Mapping[str, Path]) -> Iterator[tuple[int, int]]:
        """Write each file to its path, if it exists. Says how many bytes are here, and of how many."""
        archive = next(iter(wanted.values())).with_name("result.zip")
        yield from self._download(task, archive)
        with zipfile.ZipFile(archive) as packed:
            for name in wanted.keys() & set(packed.namelist()):
                with packed.open(name) as source, wanted[name].open("wb") as target:
                    shutil.copyfileobj(source, target, PIECE)
        archive.unlink()

    def _download(self, task: str, path: Path) -> Iterator[tuple[int, int]]:
        with self._answer("GET", f"/task/{task}/download/all.zip") as answer:
            if JSON in answer.getheader("Content-Type", ""):
                self._understood(self._read(answer))
            total, here = int(answer.getheader("Content-Length") or 0), 0
            with path.open("wb") as file:
                while piece := self._read(answer, PIECE):
                    file.write(piece)
                    here += len(piece)
                    yield here, max(total, here)
            if here < total:
                raise NoAnswer("The connection broke.")

    # --- requests ---

    def _send(self, path: str, values: Mapping[str, str], headers: Mapping[str, str]) -> Any:
        """A form. It takes the settings of a task only like this."""
        edge = f"edge-{uuid.uuid4().hex}"
        lines = [
            f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            for name, value in values.items()
        ]
        body = "".join([*lines, f"--{edge}--\r\n"]).encode()
        return self._ask("POST", path, body, {**headers, "Content-Type": f"multipart/form-data; boundary={edge}"})

    def _ask(
        self, method: str, path: str, body: Any = None, headers: Mapping[str, str] | None = None, **query: Any
    ) -> Any:
        with self._answer(method, path, body, headers, **query) as answer:
            return self._understood(self._read(answer))

    @contextmanager
    def _answer(
        self, method: str, path: str, body: Any = None, headers: Mapping[str, str] | None = None, **query: Any
    ) -> Iterator[http.client.HTTPResponse]:
        """Without a proxy, because it is on this computer or in the same building. Closes the connection at the end."""
        if self._token:
            query["token"] = self._token
        target = f"{self._folder}{path}{f'?{urlencode(query)}' if query else ''}"
        connection = self._kind(self._host, self._port, timeout=PATIENCE)
        try:
            try:
                connection.request(method, target, body, dict(headers or {}))
                answer = connection.getresponse()
            except (OSError, http.client.HTTPException) as problem:
                raise NoAnswer(str(problem)) from problem
            yield answer
        finally:
            connection.close()

    @staticmethod
    def _read(answer: http.client.HTTPResponse, size: int | None = None) -> bytes:
        try:
            return answer.read(size)
        except (OSError, http.client.HTTPException) as problem:
            raise NoAnswer(str(problem)) from problem

    @staticmethod
    def _understood(content: bytes) -> Any:
        """Problems come as an answer like any other. Raises ValueError if this isn't JSON."""
        found = json.loads(content)
        if isinstance(found, dict) and found.get("error"):
            raise Refused(_plain(str(found["error"])))
        return found


FORM = "application/x-www-form-urlencoded"


def _plain(problem: str) -> str:
    """What is wrong with some settings comes as a list."""
    try:
        return ", ".join(f"{each['name']}: {each['error']}" for each in json.loads(problem))
    except (ValueError, TypeError, KeyError):
        return re.sub(r"\s+", " ", problem).strip()
