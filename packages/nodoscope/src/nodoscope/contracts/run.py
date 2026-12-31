"""What a run reports while it works, and the record it leaves behind. See documentation/spec/run.md."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue

from nodoscope.contracts.base import Contract, Device, NodeId, NodeName, PortName, Sha256
from nodoscope.contracts.workflow import Workflow

#: open: somebody still has to draw or count something for it by hand. blocked: a problem in the workflow keeps it from
#: running. stale: only from a check. It would run, because the cache doesn't have its result.
type NodeState = Literal[
    "waiting", "running", "done", "cached", "failed", "skipped", "incomplete", "muted", "open", "blocked", "stale"
]
type RunState = Literal["running", "done", "failed", "incomplete", "stopped"]


class Problem(Contract):
    """Something that is wrong with a workflow before it runs."""

    level: Literal["error", "warning"]
    code: str = Field(description='For programs, for example "missing_input"')
    message: str
    hint: str = ""
    node: NodeName | None = None
    port: PortName | None = None


# --- events ---


class RunStarted(Contract):
    type: Literal["run_started"] = "run_started"
    nodes: list[NodeName] = Field(description="Nodes that take part, in the order they run")


class NodeChanged(Contract):
    type: Literal["node"] = "node"
    node: NodeName
    state: NodeState
    done: int = Field(0, description="Finished items, including those from the cache")
    total: int | None = Field(None, description="null while it isn't known yet")
    cached: int = 0
    failed: int = 0
    skipped: int = 0
    warned: int = Field(0, description="Finished items about which the node says a warning")
    share: float = Field(0, description="How much is done, from 0 to 1. Items that are in work count in part")
    left: float | None = Field(None, description="Seconds that it will probably still need. null: nobody can say")
    text: str = Field("", description="Why, when the state needs an explanation")
    missing: list[str] = Field(
        [], description="If it is incomplete: the items without which it goes on only if the user agrees"
    )


class TaskProgress(Contract):
    type: Literal["progress"] = "progress"
    node: NodeName
    key: str
    done: float
    total: float
    text: str = ""


class TaskPreview(Contract):
    type: Literal["preview"] = "preview"
    node: NodeName
    key: str
    path: str


class TaskSays(Contract):
    type: Literal["say"] = "say"
    node: NodeName
    key: str
    level: Literal["info", "warning"]
    text: str


class TaskFailed(Contract):
    type: Literal["failed"] = "failed"
    node: NodeName
    key: str
    message: str
    hint: str = ""
    log: str = Field("", description="Traceback, or the last lines a crashed worker wrote")


class RunFinished(Contract):
    type: Literal["run_finished"] = "run_finished"
    state: RunState
    seconds: float


class Event(Contract):
    """Numbered, so that a client that lost the connection can ask for what it missed."""

    run: str
    n: int = Field(ge=1)
    at: str = Field(description="Time in UTC, ISO 8601")
    event: Annotated[
        RunStarted | NodeChanged | TaskProgress | TaskPreview | TaskSays | TaskFailed | RunFinished,
        Field(discriminator="type"),
    ]


# --- record ---


class FileRecord(Contract):
    """A file that went in or came out."""

    node: NodeName
    key: str
    name: str = Field(description="Without its folder. A result may be in a subfolder: Pictures/photo_01.png")
    sha256: Sha256
    bytes: int


class NodeRecord(Contract):
    type: NodeId
    version: str
    name: str
    params: dict[PortName, JsonValue] = Field(description="All settings, including the defaults")
    device: Device
    state: NodeState
    items: int
    cached: int
    seconds: float = Field(description="Working time of all items, also when they came from the cache")
    failed: dict[str, str] = Field({}, description="Item and message")
    skipped: list[str] = []
    warnings: dict[str, list[str]] = Field({}, description="Item and messages")
    used_by: NodeName | None = Field(
        None,
        description="Only for a check: a node before it that has learned from the same counts or marks. So the check "
        "looks better than the result is",
    )


class PackRecord(Contract):
    version: str
    sdk: str
    libraries: dict[str, str]


class Reference(Contract):
    """One entry of a list of references."""

    text: str
    link: str = ""


class SystemRecord(Contract):
    app: str
    python: str
    system: str
    processor: str
    memory_gb: float
    gpu: str | None


class RunRecord(Contract):
    nodoscope: Literal[1] = 1
    id: str
    name: str
    state: RunState
    started: str
    finished: str
    seconds: float
    system: SystemRecord
    packs: dict[str, PackRecord]
    workflow: Workflow = Field(description="Without folders, user names and keys. It holds the cards of the models")
    inputs: list[FileRecord]
    nodes: dict[NodeName, NodeRecord]
    outputs: list[FileRecord]
    only: list[str] | None = Field(None, description="The run was limited to these items, so its results are partial")
    continued_without: dict[NodeName, list[str]] = Field(
        {}, description="Items that a node left out because the user chose to continue without them"
    )
    method: str = Field(
        "", description="Text for the methods section of a paper. Numbers in brackets stand for `references`"
    )
    references: list[Reference] = []
