"""Workflow files: open, save, and read what somebody dropped on the page."""

from __future__ import annotations

import os
import secrets
import time
from asyncio import to_thread
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from pathlib import Path

from pydantic import JsonValue

from nodoscope.contracts import Requires, Workflow, write_workflow
from nodoscope.contracts.api import OpenedWorkflow, SaveWorkflow, TemplateInfo
from nodoscope.engine import Engine
from nodoscope.engine.carry import open_workflow
from nodoscope.engine.computers import Computers
from nodoscope.engine.models import used
from nodoscope.engine.samples import PREFIX, SAMPLES, is_there, needed
from nodoscope.errors import Trouble
from nodoscope.server.errors import Exists, Gone
from nodoscope.templates import ENDING, picture_of, templates

LARGEST_DROP = 2**30  # bytes


def open_file(name: str, computers: Computers) -> OpenedWorkflow:
    path = Path(name).expanduser().absolute()
    computers.check(path)
    if not path.is_file():
        raise Gone(f"{path} doesn't exist.", "It may have been moved or renamed.")
    try:
        workflow = open_workflow(path)
    except OSError as problem:
        raise Trouble(f"{path} can't be read: {problem.strerror or problem}.") from None
    # A result carries the workflow, but it isn't the workflow's file. Saving must not replace it.
    own = path.name.lower().endswith(ENDING)
    return OpenedWorkflow(workflow=workflow, path=str(path) if own else None, folder=str(path.parent))


async def read_dropped(name: str, content: AsyncIterator[bytes], folder: Path) -> OpenedWorkflow:
    """The browser gives only the content of a file, and not where it is."""
    await to_thread(folder.mkdir, parents=True, exist_ok=True)
    path, size = folder / f"{secrets.token_hex(8)}{Path(name).suffix[:20]}", 0
    try:
        with path.open("xb") as file:
            async for chunk in content:
                size += len(chunk)
                if size > LARGEST_DROP:
                    raise Trouble(f"{name} is too large.", "Drop the workflow file instead.")
                file.write(chunk)
        return OpenedWorkflow(workflow=await to_thread(open_workflow, path, name), path=None, folder=None)
    finally:
        path.unlink(missing_ok=True)


def save_file(request: SaveWorkflow, engine: Engine, started: Path) -> OpenedWorkflow:
    path = Path(request.path).expanduser()
    if not path.is_absolute():
        path = started / path
    if not path.name.lower().endswith(".json"):
        path = path.with_name(path.name + ENDING)
    path = Path(os.path.abspath(path))
    engine.computers.check(path, *([Path(request.folder)] if request.folder else []))
    if not path.parent.is_dir():
        raise Trouble(f"The folder {path.parent} doesn't exist.", "Choose another one.")
    if path.exists() and not request.replace:
        raise Exists(f"There is already a file {path.name}.", "Replace it, or choose another name.")
    workflow = settle(request.workflow, engine, Path(request.folder) if request.folder else started, path.parent)
    try:
        write_whole(path, write_workflow(workflow))
    except OSError as problem:
        raise Trouble(
            f"{path.name} couldn't be saved: {problem.strerror or problem}.", "Choose another folder."
        ) from None
    return OpenedWorkflow(workflow=workflow, path=str(path), folder=str(path.parent))


def settle(workflow: Workflow, engine: Engine, old: Path, new: Path) -> Workflow:
    """The workflow as it belongs into a file in the folder `new`. It has the versions that are installed, the cards of
    its models, and paths that still lead to the chosen files."""
    nodes, versions = {}, dict(workflow.requires.packs)
    for name, use in workflow.nodes.items():
        found = engine.packs.find(use.type)
        if found:
            pack, info = found
            pickers = {port.name for port in info.inputs if port.picker}
            params = {key: _moved(value, old, new) if key in pickers else value for key, value in use.params.items()}
            use = use.model_copy(update={"params": params, "version": info.version})
            versions[pack.name] = pack.catalog.version
        nodes[name] = use
    packs = {use.type.partition(".")[0] for use in nodes.values()}
    requires = Requires(
        packs={name: version for name, version in versions.items() if name in packs},
        models=used(workflow, engine.packs, engine.models),
    )
    return workflow.model_copy(update={"nodes": nodes, "requires": requires})


def _moved(value: JsonValue, old: Path, new: Path) -> JsonValue:
    if isinstance(value, list):
        return [_moved(entry, old, new) for entry in value]
    if not isinstance(value, str) or not value.strip() or value.strip().startswith((PREFIX, "~")):
        return value
    path = Path(os.path.abspath(old / value.strip()))
    return path.relative_to(new).as_posix() if path.is_relative_to(new) else str(path)


def write_whole(path: Path, text: str) -> None:
    """In one step, so that a crash or a full disk never leaves half a file."""
    part = path.with_name(f"{path.name}.{secrets.token_hex(3)}.part")
    try:
        part.write_text(text, encoding="utf-8", newline="\n")
        patiently(lambda: part.replace(path))
    finally:
        part.unlink(missing_ok=True)


def patiently(do: Callable[[], object]) -> None:
    """On Windows, a virus scanner or OneDrive may hold a file for a moment."""
    for _ in range(20):
        with suppress(PermissionError):
            do()
            return
        time.sleep(0.05)
    do()


# --- templates ---


def list_templates(engine: Engine, own: bool) -> list[TemplateInfo]:
    """`own`: those for somebody's own images. Without those that need a model which nobody can get from here."""
    found = []
    for name, path in templates(own).items():
        flow = open_workflow(path)
        cards, samples = used(flow, engine.packs, engine.models).values(), needed(flow)
        files = [card.file for card in cards if engine.models.look_up(card.id, card).path is None]
        if not all(file.url for file in files):
            continue
        missing = [file.bytes for file in files]
        missing += [SAMPLES[each].size for each in samples if each in SAMPLES and not is_there(each, engine.samples)]
        found.append(TemplateInfo(
            id=name, name=flow.name, description=flow.description, nodes=len(flow.nodes), samples=samples,
            download=sum(missing), picture=picture_of(name).is_file(),
        ))  # fmt: skip
    return found


def template_picture(name: str) -> Path:
    if name not in templates() | templates(own=True) or not picture_of(name).is_file():
        raise Gone(f'There is no picture of a template "{name}".')
    return picture_of(name)


def open_template(name: str, own: bool) -> OpenedWorkflow:
    path = templates(own).get(name)
    if path is None:
        raise Gone(f'There is no template "{name}".')
    return OpenedWorkflow(workflow=open_workflow(path), path=None, folder=None)
