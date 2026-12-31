"""How the inputs of a node came about. Only nodes that write reports need this."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Any


@dataclass(frozen=True)
class Step:
    """What one node did. contracts/schema.json in the program explains each field."""

    node: str
    type: str
    version: str
    title: str
    category: str
    settings: list[tuple[str, str]]
    method: str
    device: str
    items: int
    failed: dict[str, str]
    skipped: list[str]
    left_out: list[str]
    warnings: dict[str, list[str]]
    notes: list[str]
    model: dict[str, Any] | None
    used_by: str | None


@dataclass(frozen=True)
class Story:
    """All that happened before a node. It gets this if it has an argument of this type:

    @node(id="mypack.report", version="1.0.0", name="Report", category="Output", saves=True)
    def report(ctx: Context, story: Story, tables: Several[Table]) -> File:
        '''Everything on one page.'''
        for step in story.steps:
            ...
    """

    workflow: str
    steps: list[Step]
    files: list[dict[str, Any]]
    method: str
    references: list[dict[str, str]]
    system: dict[str, Any]
    packs: dict[str, dict[str, Any]]
    only: list[str] | None
    waiting: list[dict[str, Any]]

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Story:
        steps = [Step(**_known(Step, step)) for step in data["steps"]]
        return cls(**{**_known(cls, data), "steps": steps})

    def step(self, node: str) -> Step:
        return next(step for step in self.steps if step.node == node)


def _known(kind: type, data: Mapping[str, Any]) -> dict[str, Any]:
    """A newer server may say more."""
    return {field.name: data[field.name] for field in fields(kind)}
