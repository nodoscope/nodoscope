"""How Docker is found and started. Nothing here needs it."""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tests.docker import Engine

from nodoscope import docker
from nodoscope.docker import WINDOWS, Docker, Refused
from nodoscope.errors import Trouble


@pytest.fixture(autouse=True)
def nothing_here(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Not even the Docker of whoever runs the tests."""
    for name in ("DOCKER_HOST", "DOCKER_CONTEXT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "config"))
    monkeypatch.setattr(docker, "PIPES", ())
    monkeypatch.setattr(docker, "SOCKETS", ())
    monkeypatch.setattr(docker, "desktop", lambda: None)
    monkeypatch.setattr(docker, "PAUSE", 0.01)
    monkeypatch.setattr(docker, "STUCK", 1)


def context(folder: Path, name: str, address: str) -> None:
    """As `docker context create` writes it."""
    place = folder / "contexts" / "meta" / hashlib.sha256(name.encode()).hexdigest() / "meta.json"
    place.parent.mkdir(parents=True)
    place.write_text(json.dumps({"Name": name, "Endpoints": {"docker": {"Host": address}}}))


def test_the_chosen_one_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    folder = tmp_path / "config"
    with Engine() as one, Engine() as other:
        context(folder, "one", one.address)
        context(folder, "other", other.address)
        assert docker.find() is None  # nobody has chosen
        (folder / "config.json").write_text(json.dumps({"auths": {}, "currentContext": "one"}))
        assert docker.find().ask("GET", "/version")["Version"] == "28.5.1"
        assert one.asked and not other.asked
        one.asked.clear()
        monkeypatch.setenv("DOCKER_CONTEXT", "other")
        assert docker.find() and other.asked and not one.asked
        monkeypatch.setenv("DOCKER_HOST", one.address)
        assert docker.find() and one.asked


@pytest.mark.parametrize("address", ["tcp://192.0.2.1:2375", "ssh://me@example.org", "nonsense", ""])
def test_only_the_one_on_this_computer(monkeypatch: pytest.MonkeyPatch, address: str) -> None:
    monkeypatch.setattr(socket, "create_connection", lambda *_, **__: pytest.fail("It asked another computer"))
    with pytest.raises(OSError, match="isn't on this computer"):
        Docker(address).ask("GET", "/version")


def test_it_says_what_is_wrong() -> None:
    with Engine() as engine, pytest.raises(Refused, match="No such container: x") as problem:
        Docker(engine.address).ask("GET", "/containers/x/json")
    assert problem.value.status == 404


def serve(answer: bytes) -> str:
    """A Docker with the kind of address that it has on this system. It answers every question with the same."""

    def pipe(place: str) -> None:
        from multiprocessing.connection import Listener

        with Listener(place, "AF_PIPE") as listener:
            ready.set()
            while True:
                with listener.accept() as line:
                    line.recv_bytes()
                    line.send_bytes(answer)

    def file(place: str) -> None:
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(place)
            listener.listen()
            ready.set()
            while True:
                line, _ = listener.accept()
                with line:
                    line.recv(10_000)
                    line.sendall(answer)

    ready, name = threading.Event(), f"nodoscope-{uuid.uuid4().hex[:8]}"
    place = rf"\\.\pipe\{name}" if WINDOWS else f"{tempfile.gettempdir()}/{name}.sock"
    threading.Thread(target=pipe if WINDOWS else file, args=(place,), daemon=True).start()
    assert ready.wait(5)
    return f"npipe:////./pipe/{name}" if WINDOWS else f"unix://{place}"


@pytest.mark.parametrize("more", [b"", b"Connection: close\r\n"])
def test_pipes_and_sockets(monkeypatch: pytest.MonkeyPatch, more: bytes) -> None:
    content = json.dumps({"Version": "28.5.1", "About": "x" * 20_000}).encode()
    answer = b"HTTP/1.1 200 OK\r\n" + more + b"Content-Length: %d\r\n\r\n" % len(content) + content
    monkeypatch.setenv("DOCKER_HOST", serve(answer))
    for _ in range(3):
        assert docker.find().ask("GET", "/version")["Version"] == "28.5.1"


def test_it_is_not_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setenv("DOCKER_HOST", "tcp://127.0.0.1:1")
    monkeypatch.setattr(socket, "create_connection", refuse)
    with pytest.raises(Trouble, match="You aren't allowed to use Docker on this computer") as problem:
        docker.find()
    assert ("docker-users" if WINDOWS else "usermod -aG docker") in problem.value.hint


def test_it_never_waits_forever(monkeypatch: pytest.MonkeyPatch) -> None:
    """While Docker Desktop starts, it may take a question and answer much later."""
    monkeypatch.setattr(docker, "STUCK", 0.2)
    with socket.create_server(("127.0.0.1", 0)) as silent:
        monkeypatch.setenv("DOCKER_HOST", f"tcp://127.0.0.1:{silent.getsockname()[1]}")
        begin = time.monotonic()
        assert docker.find(0.1) is None
        assert time.monotonic() - begin < 5


@pytest.fixture
def program(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[Callable[[], None]], list[Path]]:
    """Docker Desktop is installed, and does this when it is opened."""

    def install(opened: Callable[[], None]) -> list[Path]:
        clicks: list[Path] = []

        def click(path: Path) -> None:
            clicks.append(path)
            opened()

        monkeypatch.setattr(docker, "desktop", lambda: tmp_path / "Docker Desktop.exe")
        monkeypatch.setattr("os.startfile", click, raising=False)
        monkeypatch.setattr(subprocess, "run", lambda command, **_: click(command[-1]))
        return clicks

    return install


def test_docker_desktop_is_started_and_needs_a_while(program, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    with Engine() as engine:

        def later() -> None:
            time.sleep(0.3)
            monkeypatch.setenv("DOCKER_HOST", engine.address)

        clicks = program(lambda: threading.Thread(target=later).start())
        assert docker.wake().ask("GET", "/version")["Version"] == "28.5.1"
        assert clicks == [tmp_path / "Docker Desktop.exe"]
        docker.wake()
        assert len(clicks) == 1  # it is there already


def test_docker_desktop_does_not_start(program, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docker, "START", 0.1)
    program(lambda: None)
    with pytest.raises(Trouble, match="Docker Desktop doesn't start"):
        docker.wake()

    def fail() -> None:
        raise OSError("The operation was canceled by the user")

    program(fail)
    with pytest.raises(Trouble, match="Docker Desktop can't be started"):
        docker.wake()


def test_docker_desktop_is_not_the_one_that_was_given(program, monkeypatch: pytest.MonkeyPatch) -> None:
    clicks = program(lambda: None)
    monkeypatch.setenv("DOCKER_HOST", "tcp://127.0.0.1:9")
    with pytest.raises(Trouble, match="Docker isn't running") as problem:
        docker.wake()
    assert "tcp://127.0.0.1:9" in problem.value.hint and not clicks


def test_without_docker_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docker, "is_installed", lambda: True)
    with pytest.raises(Trouble, match="Docker isn't running"):
        docker.wake()
    monkeypatch.setattr(docker, "is_installed", lambda: False)
    with pytest.raises(Trouble, match="Docker isn't on this computer"):
        docker.wake()


def test_is_it_installed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("shutil.which", lambda _: None)
    assert not docker.is_installed()
    if WINDOWS:
        name = serve(b"").rpartition("/")[2]
        monkeypatch.setattr(docker, "PIPES", (name,))
    else:
        (tmp_path / "docker.sock").touch()
        monkeypatch.setattr(docker, "SOCKETS", (str(tmp_path / "docker.sock"),))
    assert docker.is_installed()
