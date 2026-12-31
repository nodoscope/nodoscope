"""The computer stays awake while it works."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from pathlib import Path

import pytest

from nodoscope.engine import awake as module
from nodoscope.engine.awake import KEEPERS, awake


def until(true: object, seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while not true() and time.monotonic() < end:
        time.sleep(0.01)
    return true()


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows can be asked like this")
def test_windows_knows_that_it_has_to_stay_awake() -> None:
    def required() -> bool:
        """By any program. 16 stands for the state of the whole system."""
        state = ctypes.c_uint32()
        assert ctypes.windll.powrprof.CallNtPowerInformation(16, None, 0, ctypes.byref(state), 4) == 0
        return bool(state.value & module.SYSTEM_REQUIRED)

    with awake(after=0):
        assert until(required)


def test_quick_work_isnt_worth_the_trouble(monkeypatch) -> None:
    said = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(module, "_tell_windows", said.append)
    with awake():
        pass
    assert said == []
    with awake(after=0):
        assert until(lambda: said)
    assert said == [0x80000001, 0x80000000]


def test_other_systems_have_a_program_for_it(tmp_path: Path, monkeypatch) -> None:
    """It ends together with the work."""
    began, ended = tmp_path / "began", tmp_path / "ended"
    program = (
        "import pathlib, sys; pathlib.Path(sys.argv[1]).touch(); sys.stdin.read(); pathlib.Path(sys.argv[2]).touch()"
    )
    monkeypatch.setitem(KEEPERS, "darwin", [sys.executable, "-c", program, str(began), str(ended)])
    monkeypatch.setattr(sys, "platform", "darwin")
    with awake(after=0):
        assert until(began.exists) and not ended.exists()
    assert ended.exists()


def test_a_computer_without_such_a_program(monkeypatch) -> None:
    monkeypatch.setitem(KEEPERS, "linux", ["/nowhere/systemd-inhibit"])
    monkeypatch.setattr(sys, "platform", "linux")
    with awake(after=0):
        time.sleep(0.05)
    assert all(thread.name != "awake" for thread in threading.enumerate())
