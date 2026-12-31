"""How to tell an assistant about Nodoscope. `nodoscope mcp` prints it if a person calls it, and the editor shows it."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from base64 import b64encode
from collections.abc import Iterator
from importlib.metadata import distribution
from pathlib import Path
from textwrap import indent
from urllib.parse import urlencode

from nodoscope.contracts.api import AssistantSetup
from nodoscope.engine.home import home


def command() -> list[str]:
    """Starts this Nodoscope for an assistant. With whole paths, because programs with a window often don't know where
    other programs are."""
    if not _from_uvx():
        return [sys.executable, "-I", "-m", "nodoscope", "mcp"]  # -I: nothing from the folder where the assistant works
    uv = Path(os.environ.get("UV", "uv"))  # uv says there which one it is
    uvx = uv.with_name(uv.name.replace("uv", "uvx"))
    return [*([str(uvx)] if uvx.is_file() else [str(uv), "tool", "run"]), "nodoscope", "mcp"]


def _from_uvx() -> bool:
    """`uvx nodoscope` runs in a folder that may disappear, so its own Python is no address to remember."""
    in_cache = any((folder / "CACHEDIR.TAG").is_file() for folder in Path(sys.prefix).parents)
    return in_cache and distribution("nodoscope").read_text("direct_url.json") is None  # with one, it's a local file


def ways() -> AssistantSetup:
    """What the best known programs want to be told."""
    start, line = command(), _typed(command())
    place = str(home()) if os.environ.get("NODOSCOPE_HOME") else ""  # the assistant may not have this variable
    server = {"command": start[0], "args": start[1:]} | ({"env": {"NODOSCOPE_HOME": place}} if place else {})
    given = ["--env", f"NODOSCOPE_HOME={place}"] if place else []
    # PowerShell takes a bare -- away from programs that npm has installed. In quotes it stays, in every terminal.
    dashes = '"--"' if os.name == "nt" else "--"
    link = {"name": "nodoscope", "config": b64encode(json.dumps(server).encode()).decode()}
    return AssistantSetup(
        line=line,
        claude_code=f"{_typed(['claude', 'mcp', 'add', *given, '--scope', 'user', 'nodoscope'])} {dashes} {line}",
        codex=f"{_typed(['codex', 'mcp', 'add', 'nodoscope', *given])} {dashes} {line}",
        file=json.dumps({"mcpServers": {"nodoscope": server}}, indent=2),
        lm_studio=f"lmstudio://add_mcp?{urlencode(link)}",
    )


def lines() -> Iterator[tuple[str, str]]:
    """What to do in each of them, for a terminal, and the style of each line."""
    setup = ways()
    yield "An AI assistant can work with Nodoscope for you", "bold"
    yield (
        "It chooses a workflow, runs it on your images, looks at the pictures and tells you the counts. Every number",
        "",
    )
    yield (
        "comes from Nodoscope, and you can open every result in the editor. Tell your assistant about Nodoscope once:",
        "",
    )
    yield "\nClaude Code", "bold"
    yield f"  {setup.claude_code}", ""
    yield "\nCodex", "bold"
    yield f"  {setup.codex}", ""
    yield "\nVS Code", "bold"
    yield '  Press F1, choose "MCP: Add Server" and then "Command (stdio)", and enter:', ""
    yield f"  {setup.line}", ""
    yield "\nLM Studio, Claude Desktop and many others", "bold"
    yield '  They have a file for this. LM Studio: Program, Install, "Edit mcp.json". Claude Desktop: Settings,', ""
    yield '  Developer, "Edit Config". If it has a part "mcpServers" already, add only the part "nodoscope" to it:', ""
    yield indent(setup.file, "  "), ""
    yield "\nThen ask", "bold"
    yield f"  Count the seeds in the photos in {Path.home() / 'Pictures' / 'seeds'}.", ""
    yield "\nWhat leaves this computer", "bold"
    yield (
        "  Names of files, tables, and the pictures that the assistant looks at go to whoever runs its model. With a",
        "",
    )
    yield "  model on this computer, such as in LM Studio, nothing leaves it.", ""


def _typed(words: list[str]) -> str:
    """As somebody types it in a terminal."""
    return subprocess.list2cmdline(words) if os.name == "nt" else shlex.join(words)
