"""For all Python tests."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def nothing_on_this_computer(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test starts or uses the Docker and OpenDroneMap of whoever runs it. Nobody listens at port 9."""
    if "live" not in request.keywords:
        monkeypatch.setenv("DOCKER_HOST", "tcp://127.0.0.1:9")
        monkeypatch.setenv("NODOSCOPE_NODEODM", "http://127.0.0.1:9")


def pytest_testnodedown(node: Any, error: object) -> None:
    """A process that ran tests has ended by itself. Its exit code may be the only trace that it leaves."""
    if error:
        try:
            code = node.gateway._io.popen.wait(10)
            text = f"ended with exit code {code} ({code & 0xFFFFFFFF:#010x})"
        except subprocess.TimeoutExpired:
            text = "still runs, but its pipe is closed"
        node.config.get_terminal_writer().line(f"\nThe test process {node.gateway.id} {text}.")
