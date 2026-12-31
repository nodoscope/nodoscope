"""How a result came about, for people who read a report. A node that asks for it gets it with its task."""

from __future__ import annotations

from pydantic import Field

from nodoscope.contracts.base import Contract, Device, NodeId, NodeName, Version
from nodoscope.contracts.models import ModelCard
from nodoscope.contracts.run import FileRecord, PackRecord, Reference, SystemRecord


class StoryStep(Contract):
    """What one node did."""

    node: NodeName
    type: NodeId
    version: Version
    title: str = Field(description="As the user sees it on the canvas")
    category: str
    settings: list[tuple[str, str]] = Field(description="Names and values as people read them, also the defaults")
    method: str = Field("", description="Its part of the methods section")
    device: Device
    items: int
    failed: dict[str, str] = Field({}, description="Item and message")
    skipped: list[str] = Field([], description="Items that never came here, because something before failed")
    left_out: list[str] = Field([], description="Items that are missing in its result, because the user agreed to that")
    warnings: dict[str, list[str]] = Field({}, description="Item and messages")
    notes: list[str] = Field([], description="What else it said, if it ran once")
    model: ModelCard | None = Field(None, description="The network that it used")
    used_by: NodeName | None = Field(
        None,
        description="Only for a check: a node before it that has learned from the same counts or marks. So the check "
        "looks better than the result is",
    )


class WaitingCheck(Contract):
    """It is connected to the node, but can't run before somebody has drawn or counted."""

    title: str = Field(description="As the user sees it on the canvas")
    first: list[tuple[str, str]] = Field(description="What somebody has to press, and the titles of the nodes with it")


class Story(Contract):
    """All that happened before a node, in the order of the workflow. Without folders."""

    workflow: str = Field(description="Its name")
    steps: list[StoryStep]
    files: list[FileRecord] = Field(description="What went in. The models are with the steps")
    method: str = Field(description="Methods section of a paper. Numbers in brackets stand for `references`")
    references: list[Reference]
    system: SystemRecord
    packs: dict[str, PackRecord]
    only: list[str] | None = Field(None, description="The run was limited to these items, so its results are partial")
    waiting: list[WaitingCheck] = Field([], description="Checks that couldn't run yet")
