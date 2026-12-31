"""What `nodoscope mcp` tells a person, and what happens if it doesn't know who is asking."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from importlib.metadata import PathDistribution
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from nodoscope.assistant import setup
from nodoscope.cli import app


@pytest.fixture
def uvx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An environment as `uvx nodoscope` makes it, in the cache of uv."""
    cache, about = tmp_path / "uv cache", tmp_path / "nodoscope.dist-info"
    (cache / "archive-v0" / "abc").mkdir(parents=True)
    (cache / "CACHEDIR.TAG").touch()
    about.mkdir()
    monkeypatch.setattr(sys, "prefix", str(cache / "archive-v0" / "abc"))
    monkeypatch.setattr(setup, "distribution", lambda name: PathDistribution(about))
    program = tmp_path / "bin" / ("uv.exe" if sys.platform == "win32" else "uv")
    program.parent.mkdir()
    monkeypatch.setenv("UV", str(program))
    return program


def test_with_the_python_that_is_running() -> None:
    assert setup.command() == [sys.executable, "-I", "-m", "nodoscope", "mcp"]


def test_from_uvx(uvx: Path) -> None:
    """Its folder may be gone tomorrow."""
    assert setup.command() == [str(uvx), "tool", "run", "nodoscope", "mcp"]
    beside = uvx.with_name(uvx.name.replace("uv", "uvx"))
    beside.touch()
    assert setup.command() == [str(beside), "nodoscope", "mcp"]


def test_uvx_with_a_file_that_isnt_published(uvx: Path) -> None:
    (uvx.parents[1] / "nodoscope.dist-info" / "direct_url.json").write_text('{"url": "file:///nodoscope.whl"}')
    assert setup.command()[0] == sys.executable


def test_what_a_person_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NODOSCOPE_HOME", "/data/my images")
    monkeypatch.setattr(setup, "command", lambda: ["/my programs/uvx", "nodoscope", "mcp"])
    said = CliRunner().invoke(app, ["mcp", "--setup"]).output
    folder, on_windows = Path("/data/my images").absolute(), sys.platform == "win32"
    line = '"/my programs/uvx" nodoscope mcp' if on_windows else "'/my programs/uvx' nodoscope mcp"
    place = f'"NODOSCOPE_HOME={folder}"' if on_windows else f"'NODOSCOPE_HOME={folder}'"
    dashes = '"--"' if on_windows else "--"
    assert f"claude mcp add --env {place} --scope user nodoscope {dashes} {line}\n" in said
    assert f"codex mcp add nodoscope --env {place} {dashes} {line}\n" in said
    file = said[said.index('  {\n    "mcpServers"') : said.index("\n  }\n") + 4]
    server = {"command": "/my programs/uvx", "args": ["nodoscope", "mcp"], "env": {"NODOSCOPE_HOME": str(folder)}}
    assert json.loads(file)["mcpServers"]["nodoscope"] == server
    assert "What leaves this computer" in said
    monkeypatch.delenv("NODOSCOPE_HOME")
    said = CliRunner().invoke(app, ["mcp", "--setup"]).output
    assert "--env" not in said and '"env"' not in said


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell")
def test_the_line_reaches_a_program_that_npm_has_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Such a program is a script for PowerShell, which takes a bare -- away from it."""
    monkeypatch.setattr(setup, "command", lambda: ["C:\\my programs\\uvx.exe", "nodoscope", "mcp"])
    (tmp_path / "claude.ps1").write_text("$args | ForEach-Object { $_ }", encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    line = setup.ways().claude_code
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", line]
    said = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True).stdout.splitlines()
    assert said == ["mcp", "add", "--scope", "user", "nodoscope", "--", "C:\\my programs\\uvx.exe", "nodoscope", "mcp"]


@pytest.mark.parametrize("person", [True, False])
def test_a_person_at_the_keyboard_is_no_assistant(person: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """Who types the command wants to know what to do with it, and not to look at a cursor that waits."""
    served = []
    monkeypatch.setattr("nodoscope.assistant.tools.serve", lambda: served.append(True))
    monkeypatch.setattr("nodoscope.cli.sys", SimpleNamespace(stdin=SimpleNamespace(isatty=lambda: person)))
    said = CliRunner().invoke(app, ["mcp"]).output
    assert ("claude mcp add" in said) == person and served == ([] if person else [True])
