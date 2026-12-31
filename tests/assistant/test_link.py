"""From an assistant to the server, with real processes: who starts whom, and who ends when."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import anyio
import mcp
import psutil
import pytest
from mcp import StdioServerParameters

from nodoscope.assistant import link
from nodoscope.assistant.link import Link
from nodoscope.errors import Trouble
from nodoscope.server.client import Client, find

pytestmark = pytest.mark.xdist_group("processes")
ASSISTANT = [sys.executable, "-I", "-m", "nodoscope", "mcp"]


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    """A folder of its own, and in the end no server that uses it."""
    yield tmp_path / "home"
    if server := running(tmp_path / "home"):
        for process in [server, *server.children(recursive=True)]:
            process.kill()


def running(home: Path) -> psutil.Process | None:
    """The server for this folder."""
    note = home / "server.json"
    there = find(home) is not None
    return psutil.Process(json.loads(note.read_text(encoding="utf-8"))["pid"]) if there else None


def soon(happens: Callable[[], Any], seconds: float = 20) -> bool:
    until = time.monotonic() + seconds
    while not happens() and time.monotonic() < until:
        time.sleep(0.05)
    return bool(happens())


def test_a_whole_talk(home: Path, tmp_path: Path) -> None:
    """The server starts with the first question, and ends with the talk. Nothing but the protocol is on its output."""
    said = []

    async def talk() -> None:
        given = StdioServerParameters(
            command=ASSISTANT[0], args=ASSISTANT[1:], env={"NODOSCOPE_HOME": str(home)}, cwd=str(tmp_path)
        )
        async with mcp.Client(given) as client:
            assert len((await client.list_tools()).tools) == 10
            assert not (home / "server.json").exists(), "nobody has asked for anything yet"
            said.append(await client.call_tool("list_workflows", {}))
            said.append(running(home))

    anyio.run(talk)
    answer, server = said
    assert not answer.is_error and "own/count-nuclei" in answer.content[0].text and server
    assert soon(lambda: not server.is_running()) and not (home / "server.json").exists()
    assert (home / "logs" / "assistant.log").read_text(encoding="utf-8").strip() == "Stopped. What is finished is kept."


def test_the_server_goes_on_if_the_assistant_is_killed_with_all_that_it_has_started(home: Path, tmp_path: Path) -> None:
    """Some programs do that. A run that the user looks at in the browser must not end with the talk."""
    environment = {**os.environ, "NODOSCOPE_HOME": str(home)}
    ask = "import time; from nodoscope.assistant.link import Link; Link().client(); print('ready', flush=True)"
    with subprocess.Popen(
        [sys.executable, "-c", f"{ask}; time.sleep(99)"],
        stdout=subprocess.PIPE,
        env=environment,
        cwd=tmp_path,
        text=True,
    ) as assistant:
        assert assistant.stdout.readline() == "ready\n"
        server = running(home)
        everything = [*psutil.Process(assistant.pid).children(recursive=True), psutil.Process(assistant.pid)]
        assert server and server not in everything
        for process in everything:
            process.kill()
    time.sleep(0.5)
    assert server.is_running() and find(home).ask("GET", "runs")[1] == b"[]"


def test_one_that_was_there_before_is_used_and_goes_on(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = Link(home), Link(home)
    monkeypatch.setenv("NODOSCOPE_HOME", str(home))
    port = first.client().port
    server = running(home)
    assert second.client().port == port
    second.close()  # it hasn't started it
    time.sleep(0.5)
    assert server and server.is_running() and first.client().port == port
    first.close()
    assert soon(lambda: not server.is_running())
    first.close()  # nothing happens, because nobody is there any more


def test_a_server_that_cant_start_says_why(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(link, "ALONE", "soon")  # no number, so the command ends with a mistake
    began = time.monotonic()
    with pytest.raises(Trouble, match="doesn't start") as problem:
        Link(home).client()
    assert "Invalid value for '--end-after'" in problem.value.hint
    assert time.monotonic() - began < 30, "it doesn't wait until its patience has ended"


def test_another_version(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def other(place: Path) -> Client:
        raise Trouble("Nodoscope 99.0 is still running.", "Stop the other one first.")

    monkeypatch.setattr(link, "find", other)
    with pytest.raises(Trouble, match="is still running") as problem:
        Link(home).client()
    assert problem.value.hint == (
        "Stop the other one first. To use that one, connect it with this assistant: nodoscope mcp --setup says how."
    )
    Link(home).close()  # it is no reason to fail when the assistant leaves


def test_pages_for_the_user(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each gets an invitation of its own, and never the key itself."""
    opened: list[str] = []
    monkeypatch.setattr(link.webbrowser, "open", lambda address: opened.append(address) or True)
    monkeypatch.setenv("NODOSCOPE_HOME", str(home))
    asks = Link(home)
    assert asks.show(asks.client(), run="20260101-000000-abcd") and asks.show(asks.client())
    one, other = (parse_qs(urlsplit(address).query) for address in opened)
    assert one["run"] == ["20260101-000000-abcd"] and "run" not in other
    assert one["key"] != other["key"] and find(home).key not in "".join(opened)
    asks.close()


def test_the_helper_ends_with_the_program_that_it_starts(tmp_path: Path) -> None:
    """Otherwise somebody would wait for a server that has failed already."""
    log = tmp_path / "log.txt"
    helper = subprocess.Popen(
        [*link.PYTHON, "nodoscope.assistant.apart", str(log), sys.executable, "-c", "print('no'); raise SystemExit(3)"],
        stdin=subprocess.PIPE,
    )
    assert helper.wait(30) == 3 and log.read_text().strip() == "no"
    helper.stdin.close()
