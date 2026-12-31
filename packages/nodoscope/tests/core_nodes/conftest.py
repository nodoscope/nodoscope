"""Run a node without the app."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from nodoscope_sdk import Context
from nodoscope_sdk.context import Program, set_current


class Caller:
    """`call(node, ...)` runs a node like a worker does, in a folder of its own. `call.said` holds its messages."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.count, self.said = folder, 0, []
        self.program: Program | None = None  # that the node talks to

    def __call__(self, node: Callable[..., Any], *args: Any, key: str = "a", **settings: Any) -> Any:
        self.count += 1
        folder = self.folder / f"task {self.count}"
        folder.mkdir()
        self.said = []
        context = Context(folder, key, send=self.hear, program=self.program)
        set_current(context)
        return node(context, *args, **settings)

    def hear(self, kind: str, /, **values: Any) -> None:
        if kind == "say":
            self.said.append((values["level"], values["text"]))

    @property
    def warnings(self) -> list[str]:
        return [text for level, text in self.said if level == "warning"]


@pytest.fixture
def call(tmp_path: Path) -> Iterator[Caller]:
    yield Caller(tmp_path)
    set_current(None)
