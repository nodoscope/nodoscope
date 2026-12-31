"""`nodoscope edit` as a process of its own: starting, starting twice, and stopping."""

from __future__ import annotations

import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from logging.handlers import QueueListener
from pathlib import Path

import psutil
import pytest

from nodoscope.contracts import write_workflow
from nodoscope.errors import Trouble
from nodoscope.server import client, start
from nodoscope.server.client import Client, Refused, Unreachable, end, find
from nodoscope.server.guard import proof

from .conftest import adding

pytestmark = pytest.mark.xdist_group("processes")
WINDOWS = os.name == "nt"


@contextmanager
def nodoscope(folder: Path, *words: str) -> Iterator[subprocess.Popen[str]]:
    environment = {**os.environ, "NODOSCOPE_HOME": str(folder / "home"), "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
    process = subprocess.Popen(
        [sys.executable, "-m", "nodoscope", *words],
        cwd=folder,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
    )
    try:
        yield process
    finally:
        for child in [*psutil.Process(process.pid).children(recursive=True)] if process.poll() is None else []:
            child.kill()
        process.kill()
        process.wait()


def read_until(process: subprocess.Popen[str], pattern: str) -> str:
    """What it printed, up to the line with this text."""
    text = ""
    while line := process.stdout.readline():
        text += line
        if re.search(pattern, line):
            return text
    raise AssertionError(f"It ended without {pattern!r}:\n{text}")


def ask(address: str, key: str) -> dict:
    request = urllib.request.Request(address, headers={"Authorization": f"Bearer {key}"})  # noqa: S310
    with urllib.request.urlopen(request, timeout=10) as answer:  # noqa: S310
        return json.loads(answer.read())


def test_start_twice_and_stop(tmp_path: Path) -> None:
    (tmp_path / "flow.json").write_text(write_workflow(adding()), encoding="utf-8")
    with nodoscope(tmp_path, "edit", "--no-browser", "flow.json") as first:
        said = read_until(first, "Ctrl\\+C")
        port, key = re.search(r"http://127\.0\.0\.1:(\d+)/\?key=([\w-]+)", said).groups()
        opened = re.search(r"&handover=(\w+)", said)[1]
        assert "flow" not in said, "an address never has a path"
        assert ask(f"http://127.0.0.1:{port}/api/handovers/{opened}", key)["opened"]["path"] is None
        assert ask(f"http://127.0.0.1:{port}/api/state", key)["type"] == "hello"
        with socket.socket() as other:  # nobody outside of this computer can connect
            other.settimeout(1)
            address = next(
                (a.address for each in psutil.net_if_addrs().values() for a in each
                 if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254."))), None,
            )  # fmt: skip
            assert address is None or other.connect_ex((address, int(port))) != 0

        with nodoscope(tmp_path, "edit", "--no-browser", "flow.json") as second:
            said = second.communicate(timeout=30)[0]
            assert "running already" in said and second.returncode == 0
            opened = re.search(r"&handover=(\w+)", said)[1]
            found = ask(f"http://127.0.0.1:{port}/api/handovers/{opened}", key)
            assert found["opened"]["folder"] == str(tmp_path) and not found["unsaved"]

        assert (tmp_path / "home" / "server.json").is_file()
        first.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGINT)
        children = psutil.Process(first.pid).children(recursive=True) if first.poll() is None else []
        assert "Stopped." in first.communicate(timeout=15)[0] and first.returncode == 0
        _, alive = psutil.wait_procs(children, timeout=5)
        assert alive == [] and not (tmp_path / "home" / "server.json").exists()


def test_the_note_of_a_server_that_is_gone(tmp_path: Path) -> None:
    """The computer was switched off, or the port belongs to another program now."""
    assert find(tmp_path) is None
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        port = other.getsockname()[1]
        for note in (f'{{"port": {port}, "key": "x"}}', f'{{"port": {port}}}', "{}", "[]", "broken", '{"port": "x"}'):
            (tmp_path / "server.json").write_text(note)
            assert find(tmp_path) is None


def test_nobody_else_gets_the_key(tmp_path: Path) -> None:
    """After a crash, another user of this computer can listen where the server was. All they hear is a question."""
    heard: list[tuple[str, dict[str, str]]] = []

    class Other(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            heard.append((self.path, dict(self.headers)))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(proof("a guess", self.server.server_port, self.path.partition("=")[2]).encode())

        do_POST = do_GET

        def log_message(self, *_: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Other) as other:
        threading.Thread(target=other.serve_forever, daemon=True).start()
        (tmp_path / "server.json").write_text(json.dumps({"port": other.server_port, "key": "the secret"}))
        assert find(tmp_path) is None
        other.shutdown()
    ((path, headers),) = heard
    assert path.startswith("/api/proof?of=") and "the secret" not in str(headers) + path


def running(folder: Path) -> tuple[dict, Client]:
    """The note of a server that has just been started without a window, and a way to talk to it."""
    until = time.monotonic() + 30
    while time.monotonic() < until:
        if found := find(folder / "home"):
            return json.loads((folder / "home" / "server.json").read_text()), found
        time.sleep(0.05)
    raise AssertionError("It doesn't start.")


def test_a_server_without_a_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It keeps the key to itself, ends when nobody needs it, and makes room for another version."""
    home = tmp_path / "home"
    with nodoscope(tmp_path, "edit", "--no-browser", "--end-after", "30") as process:
        note, found = running(tmp_path)
        assert note["alone"] and json.loads(found.ask("GET", "runs")[1]) == []
        with nodoscope(tmp_path, "edit", "--no-browser", "--end-after", "30") as second:  # two started at once
            assert second.communicate(timeout=30)[0] == "" and second.returncode == 0
        with nodoscope(tmp_path, "edit", "--no-browser") as person:  # who opens the editor in the usual way
            assert "running already" in person.communicate(timeout=30)[0]
        with pytest.raises(Refused, match="no run") as refused:
            found.ask("GET", "runs/no run/workflow?")
        assert refused.value.code == "gone"
        monkeypatch.setattr(client, "__version__", "99.0")
        assert find(home) is None and not (home / "server.json").exists()
        assert process.communicate(timeout=15)[0].strip() == "Stopped. What is finished is kept."
        assert process.returncode == 0 and end(home, found)
        with pytest.raises(Unreachable):
            found.ask("GET", "runs")


def test_a_server_that_nobody_asks_ends_by_itself(tmp_path: Path) -> None:
    with nodoscope(tmp_path, "edit", "--no-browser", "--end-after", "0.05") as process:
        _, found = running(tmp_path)
        for _ in range(5):  # every question starts the time again
            time.sleep(1)
            assert found.ask("GET", "runs")[0] == "application/json"
        assert process.wait(15) == 0 and not (tmp_path / "home" / "server.json").exists()


def test_another_version_with_a_window_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with nodoscope(tmp_path, "edit", "--no-browser") as process:
        read_until(process, "Ctrl\\+C")
        monkeypatch.setattr(client, "__version__", "99.0")
        with pytest.raises(Trouble, match="still running") as problem:
            find(tmp_path / "home")
        assert "Ctrl+C in its window" in problem.value.hint and process.poll() is None


def test_a_port_that_is_in_use() -> None:
    with start._listen(None) as first:
        port = first.getsockname()[1]
        first.listen()
        with start._listen(None) as second:
            assert second.getsockname()[1] != port
        with pytest.raises(Trouble, match=f"uses port {port}"):
            start._listen(port)


def test_small_answers_leave_at_once() -> None:
    """Otherwise the second part of an answer waits until the first has arrived: 44 ms for every answer on Linux."""
    with start._listen(None) as server, socket.socket() as client:
        server.listen()
        client.connect(server.getsockname())
        with server.accept()[0] as connection:
            assert connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)


def test_a_file_that_isnt_there(tmp_path: Path) -> None:
    with nodoscope(tmp_path, "edit", "gone.json") as process:
        said = process.communicate(timeout=30)[0]
    assert 'There is no file "gone.json"' in said and process.returncode == 2


@contextmanager
def log(path: Path) -> Iterator[QueueListener]:
    root, ours = logging.getLogger(), logging.getLogger("nodoscope")
    before = root.handlers[:], ours.handlers[:], root.level
    try:
        yield start._write_log(path)
        for handler in root.handlers:
            handler.close()
    finally:
        root.handlers[:], ours.handlers[:] = before[0], before[1]
        root.setLevel(before[2])


def test_a_terminal_that_stands_still_stops_nothing(tmp_path: Path, monkeypatch) -> None:
    """Windows holds a program at its next line as long as somebody marks text in its window."""
    go_on, shown = threading.Event(), []

    class Window:
        def write(self, text: str) -> None:
            go_on.wait(20)
            shown.append(text)

        def flush(self) -> None: ...

    monkeypatch.setattr(sys, "stderr", Window())
    with log(tmp_path / "server.log") as writer:
        began = time.monotonic()
        logging.getLogger("nodoscope.server").warning("First")
        logging.getLogger("nodoscope.server").warning("Second")
        assert time.monotonic() - began < 5 and shown == []
        go_on.set()
        writer.stop()
    assert "".join(shown) == "First\nSecond\n"


def test_errors_are_short_in_the_terminal_and_complete_in_the_log(tmp_path: Path, capsys) -> None:
    with log(tmp_path / "server.log") as writer:
        try:
            raise ValueError("the reason")
        except ValueError:
            logging.getLogger("nodoscope.server").exception("It broke")
        logging.getLogger("uvicorn.error").error("Only for the file")
        writer.stop()
    text = (tmp_path / "server.log").read_text(encoding="utf-8")
    assert "the reason" in text and "Only for the file" in text
    assert capsys.readouterr().err == "It broke\n"


def test_a_browser_that_closes_a_connection_is_no_mistake(tmp_path: Path) -> None:
    """On Windows, asyncio says so each time, and the lines that matter would drown in it."""
    with log(tmp_path / "server.log") as writer:
        for problem in (ConnectionResetError(10054, "closed by the remote host"), ValueError("a real one")):
            try:
                raise problem
            except (ConnectionResetError, ValueError) as error:
                logging.getLogger("asyncio").error("Exception in callback %s", type(error).__name__, exc_info=error)
        writer.stop()
    text = (tmp_path / "server.log").read_text(encoding="utf-8")
    assert "a real one" in text and "ConnectionResetError" not in text
