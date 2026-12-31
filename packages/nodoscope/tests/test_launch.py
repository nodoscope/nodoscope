"""The first step of the program, on every kind of Python that a user may have."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nodoscope import __version__, launch

#: Python can only load these if a file from outside of its own folder is found too. Anaconda's fails at that.
FRAGILE = ("_ctypes", "_hashlib", "_sqlite3", "_ssl")


def pretend(monkeypatch, *, version: tuple[int, int] = (3, 12), base: Path | None = None, chip: str = "AMD64") -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "version_info", (*version, 1, "final", 0))
    monkeypatch.setattr(sys, "version", f"{version[0]}.{version[1]}.1 (main) [MSC v.1944 64 bit ({chip})]")
    monkeypatch.setattr(sys, "base_prefix", str(base or "C:/Python"))


def pretend_mac(monkeypatch, version: tuple[int, int], chip: str) -> None:
    pretend(monkeypatch, version=version)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(os, "uname", lambda: SimpleNamespace(machine=chip), raising=False)


@pytest.fixture
def anaconda(tmp_path: Path) -> Path:
    (tmp_path / "conda-meta").mkdir()
    return tmp_path


def test_this_python_is_fine() -> None:
    assert launch.OLDEST <= sys.version_info[:2] <= launch.NEWEST
    assert launch.reason() == "" or (Path(sys.base_prefix) / "conda-meta").is_dir()


@pytest.mark.parametrize(
    ("given", "word", "python"),
    [
        ({"version": (3, 15)}, "Python 3.15", "3.14"),
        ({"version": (3, 13), "chip": "ARM64"}, "processor", "cpython-3.13-windows-x86_64"),
        ({"version": (3, 15), "chip": "ARM64"}, "Python 3.15", "cpython-3.14-windows-x86_64"),
    ],
)
def test_another_python_takes_over(monkeypatch, capsys, given: dict, word: str, python: str) -> None:
    pretend(monkeypatch, **given)
    command, _ = restarted(monkeypatch, "run", "a b.json")
    assert command[command.index("--python") + 1] == python
    assert command[-3:] == ["nodoscope", "run", "a b.json"]
    assert word in capsys.readouterr().err


def test_macs_with_an_intel_processor_need_an_older_python(monkeypatch, capsys) -> None:
    for version, chip in (((3, 14), "arm64"), ((3, 13), "x86_64"), ((3, 12), "x86_64")):
        pretend_mac(monkeypatch, version, chip)
        assert launch.reason() == ""
    found = []

    def execve(program: str, command: list[str], environment: dict[str, str]) -> None:
        found.extend(command)
        raise SystemExit(7)  # the real one never returns

    pretend_mac(monkeypatch, (3, 14), "x86_64")
    monkeypatch.setattr(os, "execve", execve)
    with pytest.raises(SystemExit):
        launch.main()
    assert found[found.index("--python") + 1] == "3.13"
    assert "Intel" in capsys.readouterr().err


def test_anaconda_keeps_the_version_so_that_nothing_is_downloaded_twice(monkeypatch, capsys, anaconda: Path) -> None:
    pretend(monkeypatch, version=(3, 13), base=anaconda)
    monkeypatch.setenv("UV_PYTHON", str(anaconda / "python.exe"))
    monkeypatch.setenv("UV_INDEX_URL", "https://mirror.example/simple")
    command, environment = restarted(monkeypatch)
    assert command[command.index("--python") + 1] == "3.13" and "--managed-python" in command
    assert "UV_PYTHON" not in environment and "UV_INDEX_URL" in environment
    assert "Anaconda" in capsys.readouterr().err


def restarted(monkeypatch, *words: str) -> tuple[list[str], dict[str, str]]:
    """The command that starts Nodoscope again. Checks that its exit code is passed on."""
    found = []
    monkeypatch.setattr(sys, "argv", ["nodoscope", *words])
    monkeypatch.setattr(
        subprocess, "run", lambda *given, **more: found.append((*given, more)) or subprocess.CompletedProcess([], 7)
    )
    with pytest.raises(SystemExit) as end:
        launch.main()
    assert end.value.code == 7
    ((command, more),) = found
    assert Path(command[0]).is_file()
    return command, more["env"]


def test_it_restarts_only_once(monkeypatch) -> None:
    """If the other Python doesn't suit either, the real mistake should be seen."""
    pretend(monkeypatch, version=(3, 15))
    monkeypatch.setenv(launch.RESTARTED, "1")
    monkeypatch.setattr("nodoscope.cli.app", lambda: print("started"))
    launch.main()


def test_the_same_version_starts_again(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(launch, "__file__", str(tmp_path / "nodoscope" / "launch.py"))
    assert launch._source() == f"nodoscope=={__version__}"
    about = tmp_path / f"nodoscope-{__version__}.dist-info"
    about.mkdir()
    (about / "direct_url.json").write_text(json.dumps({"url": "file:///C:/a%20b/nodoscope.whl", "archive_info": {}}))
    assert launch._source() == "file:///C:/a%20b/nodoscope.whl"


def test_the_first_step_needs_only_a_bare_python(anaconda: Path) -> None:
    """All of it, up to the start of the other Python, without libraries and without the parts that may be broken."""
    code = f"""
import subprocess, sys
sys.path.insert(0, {str(Path(launch.__file__).parents[1])!r})
sys.modules |= dict.fromkeys({FRAGILE!r})  # as if they couldn't be loaded
import types
sys.modules["uv"] = types.SimpleNamespace(find_uv_bin=lambda: "uv")
from nodoscope import launch
sys.platform, sys.base_prefix = "win32", {str(anaconda)!r}
subprocess.run = lambda command, env: subprocess.CompletedProcess(command, 0)
try:
    launch.main()
except SystemExit as end:
    print(end.code, "typer" in sys.modules)
"""
    done = subprocess.run(
        [sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, env=dict(os.environ)
    )
    assert done.stdout.split() == ["0", "False"], done.stderr
