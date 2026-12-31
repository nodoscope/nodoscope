"""Messages between the server and a worker, as JSON over a pipe. See documentation/spec/worker.md."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue, TypeAdapter

from nodoscope.contracts.artifacts import Item
from nodoscope.contracts.base import Contract, NodeName, PortName
from nodoscope.contracts.story import Story

PROTOCOL = 1

# --- to the worker ---


class Bundle(Contract):
    """What one of several wires brings to the same input."""

    node: NodeName = Field(description="Where the wire begins")
    output: PortName
    title: str = Field(description="Of this node, as the user sees it")
    label: str = Field("", description="Of this output, as the user sees it. Empty if the node has only one")
    items: list[Item]


class ProgramPlace(Contract):
    """Where the program is that a node talks to: at an address, or in a folder of this computer."""

    address: str = Field("", description="Of its service, for example http://127.0.0.1:3000")
    folder: str = Field("", description="Where it is installed. Then the node starts it itself, whenever it needs it")
    work: str = Field("", description="A folder for what isn't finished, so that the next run can go on there")
    missing: str = Field("", description="What to say if nobody answers at the address")
    hint: str = Field("", description="What the user can do then")


class RunTask(Contract):
    type: Literal["run"] = "run"
    task: str = Field(description="Key of the task. Results use it in their ids")
    function: str = Field(description='"module:function"')
    key: str = Field(description='Name of the item, or "all" for a node that runs once')
    params: dict[PortName, JsonValue]
    inputs: dict[PortName, Item | list[Item] | list[Bundle] | None]
    folder: str = Field(description="An empty folder. The worker writes only here")
    device: str = Field("cpu", description='"cpu", or for example "cuda:0"')
    threads: int = Field(1, ge=1)
    story: Story | None = Field(None, description="Only for nodes that ask for it")
    program: ProgramPlace | None = Field(None, description="Only for nodes that talk to one")


class Cancel(Contract):
    type: Literal["cancel"] = "cancel"
    task: str


class Unload(Contract):
    """Let go of loaded models, because another worker needs the graphics card."""

    type: Literal["unload"] = "unload"


class Stop(Contract):
    type: Literal["stop"] = "stop"


ToWorker = Annotated[RunTask | Cancel | Unload | Stop, Field(discriminator="type")]

# --- from the worker ---


class Ready(Contract):
    type: Literal["ready"] = "ready"
    protocol: int
    sdk: str
    python: str
    pid: int


class Started(Contract):
    """The task has begun. If a worker ends before it says so, the task can run again on another one."""

    type: Literal["started"] = "started"
    task: str


class Progress(Contract):
    type: Literal["progress"] = "progress"
    task: str
    done: float
    total: float
    text: str = ""


class Say(Contract):
    type: Literal["say"] = "say"
    task: str
    level: Literal["info", "warning"]
    text: str


class Preview(Contract):
    type: Literal["preview"] = "preview"
    task: str
    path: str


class Done(Contract):
    type: Literal["done"] = "done"
    task: str
    outputs: dict[PortName, list[Item]] = Field(
        description="An output that doesn't expand has one item, and its key is empty"
    )
    seconds: float


class Failed(Contract):
    type: Literal["failed"] = "failed"
    task: str
    kind: Literal["error", "cancelled", "memory", "result"] = Field(
        description="error: raised by the node. memory: not enough. result: not what the node says it returns"
    )
    message: str = Field(description="One or two sentences for the user")
    hint: str = ""
    traceback: str = ""


FromWorker = Annotated[Ready | Started | Progress | Say | Preview | Done | Failed, Field(discriminator="type")]
from_worker: TypeAdapter[FromWorker] = TypeAdapter(FromWorker)
