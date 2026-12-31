"""Shared by all tests that need the app and the SDK together."""

from __future__ import annotations

import builtins
import errno
import importlib.util
import io
import os
import re
import sys
from collections.abc import Callable
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(FIXTURES))


@pytest.fixture(scope="session")
def script() -> Callable[[str], ModuleType]:
    """A program from scripts/ as a module, by its name."""

    @cache
    def load(name: str) -> ModuleType:
        spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # its data classes look there
        spec.loader.exec_module(module)
        return module

    return load


FAR = re.compile(r"(?<![a-z])evil\b", re.IGNORECASE)  # and not devil


@pytest.fixture
def asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every look at a file on the computer "evil". Nobody is there, and no look gets as far as the network."""
    asked: list[str] = []

    def is_far(path: str) -> bool:
        inside = path.startswith(str(tmp_path)) and ".." not in path  # a folder with this name, on this computer
        return bool(FAR.search(path)) and not inside

    def watch(place: object, name: str, answer: bool | None = None) -> None:
        real = getattr(place, name)

        def instead(path: Any = ".", *given: Any, **named: Any) -> Any:
            if not isinstance(path, str | os.PathLike) or not is_far(str(os.fspath(path))):
                return real(path, *given, **named)
            asked.append(f"{name} {os.fspath(path)}")
            if answer is None:
                raise FileNotFoundError(errno.ENOENT, "Nobody is there", os.fspath(path))
            return answer

        monkeypatch.setattr(place, name, instead)

    for name in ("stat", "lstat", "scandir", "listdir", "open", "mkdir", "replace", "unlink"):
        watch(os, name)
    for name in ("isfile", "isdir", "exists", "lexists"):
        watch(os.path, name, answer=False)
    for place in (builtins, io):
        watch(place, "open")
    return asked
