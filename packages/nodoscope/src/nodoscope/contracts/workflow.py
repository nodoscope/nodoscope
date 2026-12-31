"""The workflow file. See documentation/spec/workflow.md."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal

from pydantic import Field, JsonValue, ValidationError

from nodoscope.contracts.base import Contract, NodeId, NodeName, PortName, Sha256, Version
from nodoscope.contracts.models import ModelCard, ModelId
from nodoscope.errors import Trouble

FORMAT = 1


class Look(Contract):
    """Where and how a node, note or group is drawn. It never changes a result."""

    x: float = 0
    y: float = 0
    width: float | None = None
    height: float | None = None
    collapsed: bool = False
    colour: str | None = None


class NodeUse(Contract):
    """One node on the canvas."""

    type: NodeId
    version: Version = Field(description="Version of the node when the workflow was saved")
    params: dict[PortName, JsonValue] = Field(
        {}, description="Settings that the user changed. The rest have their default"
    )
    mode: Literal["run", "mute", "bypass"] = Field(
        "run", description="mute: doesn't run. bypass: passes its input on unchanged"
    )
    title: str | None = Field(None, description="A name given by the user")
    ui: Look = Look()


class Wire(Contract):
    from_: tuple[NodeName, PortName] = Field(alias="from")
    to: tuple[NodeName, PortName]


class Note(Contract):
    text: str
    ui: Look = Look()


class Group(Contract):
    title: str
    ui: Look = Look()


class PythonNode(Contract):
    """Code that travels with the workflow. It never runs before the user trusts this exact hash."""

    source: str
    sha256: Sha256


class Requires(Contract):
    packs: dict[str, str] = Field({}, description="Pack and the version it was made with")
    models: dict[ModelId, ModelCard] = Field(
        {}, description="Every model that it uses, as it was then. So whoever gets the workflow needs only the file"
    )


class Workflow(Contract):
    nodoscope: Literal[1] = Field(1, description="Number of this file format")
    name: str = ""
    description: str = ""
    requires: Requires = Requires()
    nodes: dict[NodeName, NodeUse] = {}
    wires: list[Wire] = []
    groups: list[Group] = []
    notes: list[Note] = []
    python_nodes: dict[NodeId, PythonNode] = {}


class BadFile(Trouble):
    """The file can't be used."""


#: From format n to n + 1. Every change of the format adds one, and a test with an old file.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}


def read_workflow(text: str | bytes) -> Workflow:
    try:
        data = json.loads(text)
    except ValueError as error:
        raise BadFile("This isn't a Nodoscope workflow. The file isn't valid JSON.") from error
    if not isinstance(data, dict) or "nodoscope" not in data:
        raise BadFile('This isn\'t a Nodoscope workflow. It has no "nodoscope" format number.')
    number = data["nodoscope"]
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        raise BadFile(f"This workflow has an unknown format number: {number!r}.")
    if number > FORMAT:
        raise BadFile(
            f"This workflow was made with a newer Nodoscope (format {number}, this version reads up to {FORMAT}).",
            "Update Nodoscope to open it.",
        )
    while number < FORMAT:
        data = MIGRATIONS[number](data)
        number += 1
        data["nodoscope"] = number
    try:
        return Workflow.model_validate(data)
    except ValidationError as error:
        first = error.errors()[0]
        place = " → ".join(str(part) for part in first["loc"])
        raise BadFile(f"This workflow is damaged at {place}: {first['msg']}.") from error


def write_workflow(workflow: Workflow) -> str:
    """Stable text: the same workflow always gives the same file, so it works well with Git."""
    return json.dumps(plain_workflow(workflow), indent=2, ensure_ascii=False) + "\n"


def plain_workflow(workflow: Workflow) -> dict[str, Any]:
    """Ready for JSON, without what has its default."""
    data = workflow.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    return {"nodoscope": FORMAT, "name": workflow.name, **data}
