"""The results folder: the files that a run made, and the record of how it made them. See documentation/spec/run.md."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from nodoscope import system
from nodoscope.contracts import FileRecord, Item, NodeRecord, RunRecord, Workflow, write_workflow
from nodoscope.contracts.workflow import plain_workflow
from nodoscope.engine.carry import copy_with_workflow
from nodoscope.engine.graph import ALL, listed
from nodoscope.engine.scheduler import Node, Run
from nodoscope.engine.share import Folders, shareable
from nodoscope.engine.story import Method, ends_of, files_of, folders_of, in_order, packs_of
from nodoscope.errors import Trouble

RECORD = "run.json"
ENDING = ".nodoscope.json"
LONGEST = 60  # characters of a name that comes from a title


class NotEmpty(Trouble):
    pass


def save(run: Run, folder: Path, *, replace: bool = False) -> RunRecord:
    """Copy the files of a finished run into this folder, and write down how they were made."""
    earlier = check_folder(folder, replace=replace)
    if earlier:
        _remove(folder, earlier)
    folder.mkdir(parents=True, exist_ok=True)
    record = describe(run)
    beside = _workflow_file(record)
    taken = {path.relative_to(folder).as_posix().casefold() for path in folder.rglob("*") if path.is_file()}
    places = list(_places(run, taken | {RECORD, beside.casefold()}))
    for parent in {(folder / place.name).parent for place in places}:
        parent.mkdir(exist_ok=True)

    def copy(place: _Place) -> FileRecord:
        target = folder / place.name
        try:
            copy_with_workflow(place.source, target, record.workflow)
        except OSError as problem:
            raise Trouble(f"Couldn't write {target}: {problem.strerror or problem}.", _advice(target)) from problem
        return FileRecord(
            node=place.node, key=place.key, name=place.name, sha256=_hash(target), bytes=target.stat().st_size
        )

    with ThreadPoolExecutor(8) as threads:
        record = record.model_copy(update={"outputs": list(threads.map(copy, places))})
    (folder / beside).write_text(write_workflow(record.workflow), encoding="utf-8", newline="\n")
    data = record.model_dump(mode="json", by_alias=True) | {"workflow": plain_workflow(record.workflow)}
    # Last, so that a folder without it isn't complete.
    (folder / RECORD).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return record


def check_folder(folder: Path, *, replace: bool = False) -> RunRecord | None:
    """Raises `Trouble` if no results can go there. Returns the record of the results that they would replace."""
    if folder.exists() and not folder.is_dir():
        raise Trouble(f"{folder} is a file.", "Choose a folder for the results.")
    if not folder.is_dir() or not any(folder.iterdir()):
        return None
    if not replace:
        raise NotEmpty(f"The folder {folder} isn't empty.", "Choose another one.")
    try:
        record = RunRecord.model_validate_json((folder / RECORD).read_bytes())
    except (OSError, ValidationError):
        raise Trouble(
            f"The folder {folder} holds other files, and no results that can be replaced.", "Choose another folder."
        ) from None
    changed = [file.name for file in record.outputs if _is_ours(folder, file) is False]
    if changed:
        raise Trouble(
            f"These files were changed after the earlier run: {listed(changed)}.",
            "Nothing was replaced. Move them somewhere else, or choose another folder.",
        )
    return record


def _is_ours(folder: Path, file: FileRecord) -> bool | None:
    """Is this file still as the run wrote it? None if it isn't there. The record may come from a stranger."""
    path = folder / file.name
    if not _is_below(file.name) or not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
        return None
    return _hash(path) == file.sha256


def _is_below(name: str) -> bool:
    """Looking at another place would already be too much: it can be on the computer of whoever made this record."""
    return not re.search(r"[\\:]|^/|(^|/)\.\.(/|$)", name)


def _remove(folder: Path, record: RunRecord) -> None:
    """Only what the earlier run wrote."""
    for file in record.outputs:
        if _is_ours(folder, file):
            (folder / file.name).unlink()
    beside = folder / _workflow_file(record)
    if beside.is_file() and beside.read_text(encoding="utf-8") == write_workflow(record.workflow):
        beside.unlink()
    for parent in {(folder / file.name).parent for file in record.outputs if _is_below(file.name)} - {folder}:
        with suppress(OSError):  # there is something else in it
            parent.rmdir()
    (folder / RECORD).unlink()


# --- where each file goes ---


class _Place(NamedTuple):
    node: str
    key: str
    source: Path
    name: str


def _places(run: Run, taken: set[str]) -> Iterator[_Place]:
    """A node that ran once writes into the results folder itself, any other into a folder with its name."""
    for name, node in run.nodes.items():
        info = node.step.info
        if not info.saves:
            continue
        ports = [port for port in info.outputs if port.type == "File"]
        files = [
            item for task in node.tasks.values() for port in ports for item in task.outputs.get(port.name, {}).values()
        ]
        if not files:
            continue
        once = not node.step.ports(all=False) and not any(port.expands for port in ports)
        if once or list(node.tasks) == [ALL]:
            parent = ""
        else:
            parent = _free(plain_name(node.step.title), "", taken) + "/"
        for item in files:
            file = file_name(node, item)
            place = _free(parent + file.stem, file.suffix, taken)
            yield _Place(name, item.key, Path(item.artifact.path), place)


def file_name(node: Node, item: Item) -> Path:
    """What a file is called when it leaves the cache."""
    source = Path(item.artifact.path)
    return source.with_stem(plain_name(node.step.title)) if source.stem == ALL else source  # "all" would say nothing


def new_folder(parent: Path, name: str) -> Path:
    """For the results of a workflow, when the user doesn't choose a folder."""
    folder = first = parent / f"{plain_name(name)}-results"
    number = 1
    while folder.exists():
        number += 1
        folder = first.with_name(f"{first.name}-{number}")
    return folder


def _free(name: str, ending: str, taken: set[str]) -> str:
    """Adds a number if something has this name already. Windows and macOS see no difference between a and A."""
    number, found = 1, name + ending
    while found.casefold() in taken:
        number += 1
        found = f"{name} {number}{ending}"
    taken.add(found.casefold())
    return found


def plain_name(title: str) -> str:
    """A title as the name of a file or folder, on every system."""
    plain = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title)[:LONGEST].strip(" .")
    return f"_{plain}" if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)?(\..*)?", plain) else plain


def _workflow_file(record: RunRecord) -> str:
    return plain_name(record.name or "workflow") + ENDING


def _advice(path: Path) -> str:
    return "The whole path is too long for Windows. Choose a shorter folder." if len(str(path)) > 259 else ""


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# --- the record ---


def plain_flow(run: Run) -> Workflow:
    """The workflow for the results that carry it: without folders."""
    return shareable(run.checked, folders_of(run))


def describe(run: Run) -> RunRecord:
    """What went in, what was done and with which versions. Without folders, and without the files that came out."""
    checked, folders = run.checked, folders_of(run)
    told = [run.nodes[name] for name in in_order(checked.steps, ends_of(checked.steps))]
    workflow, text = shareable(checked, folders), Method(run, told, folders)
    nodes = {name: _node(run, node, folders) for name, node in run.nodes.items()}
    left_out = dict.fromkeys(checked.muted, "muted") | dict.fromkeys(checked.open, "open")
    for name, state in (left_out | dict.fromkeys(checked.blocked, "blocked")).items():
        use, (_, info) = workflow.nodes[name], checked.known.get(name, (None, None))
        nodes[name] = NodeRecord(
            type=use.type, version=use.version, name=use.title or (info.name if info else use.type), params=use.params,
            device=info.device if info else "cpu", state=state, items=0, cached=0, seconds=0,
        )  # fmt: skip
    return RunRecord(
        id=run.id,
        name=workflow.name,
        state=run.state,
        started=run.started,
        finished=run.finished,
        seconds=run.seconds,
        system=system.describe(run.gpu),
        packs=packs_of(run.nodes.values()),
        workflow=workflow,
        inputs=files_of(run, run.nodes),
        nodes=nodes,
        outputs=[],
        only=checked.only,
        continued_without={
            name: left_out
            for name, node in run.nodes.items()
            if (left_out := [item for task in node.tasks.values() for item in task.left_out])
        },
        method=text.whole,
        references=text.references,
    )


def _node(run: Run, node: Node, folders: Folders) -> NodeRecord:
    step, tasks = node.step, node.tasks.values()
    warnings = {task.name: [folders.hide(text) for level, text in task.said if level == "warning"] for task in tasks}
    return NodeRecord(
        type=step.info.id,
        version=step.info.version,
        name=step.title,
        params={name: folders.hide(value) for name, value in step.params.items()},
        device=run.device(step),
        state=node.state,
        items=len(tasks),
        cached=node.count["cached"],
        seconds=round(sum(task.seconds for task in tasks), 3),
        failed={task.name: folders.hide(task.message) for task in tasks if task.state == "failed"},
        skipped=[task.name for task in tasks if task.state in ("skipped", "incomplete")],
        warnings={name: texts for name, texts in warnings.items() if texts},
        used_by=run.checked.used_by.get(node.name),
    )
