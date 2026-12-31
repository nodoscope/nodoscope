from __future__ import annotations

import json
import os

import pytest
from tests.docker import Engine
from tests.nodeodm import NodeODM
from tests.odm import Windows
from typer.testing import CliRunner

from nodoscope import __version__, docker, doctor
from nodoscope.cli import app
from nodoscope.docker import WINDOWS
from nodoscope.doctor import GIB, Check, Status

runner = CliRunner()


@pytest.mark.parametrize(
    ("version", "status"),
    [((3, 11), Status.FAIL), ((3, 12), Status.OK), ((3, 14), Status.OK), ((3, 15), Status.FAIL)],
)
def test_python_range(version: tuple[int, int], status: Status) -> None:
    assert doctor.check_python(version).status is status


def test_low_memory_and_disk_warn_but_do_not_fail(tmp_path) -> None:
    assert doctor.check_memory(available=GIB, total=16 * GIB).status is Status.WARN
    assert doctor.check_memory(available=8 * GIB, total=16 * GIB).status is Status.OK
    assert doctor.check_disk(tmp_path, free=5 * GIB).status is Status.WARN
    assert doctor.check_disk(tmp_path, free=50 * GIB).status is Status.OK


def test_uv_is_found() -> None:
    check = doctor.check_uv()
    assert check.status is Status.OK, check
    assert check.found.startswith("uv ")


@pytest.mark.parametrize(
    ("output", "status", "found"),
    [
        ("NVIDIA GeForce RTX 3050 Ti Laptop GPU, 4096", Status.OK, "NVIDIA GeForce RTX 3050 Ti Laptop GPU, 4 GB"),
        (None, Status.NOTE, "no NVIDIA GPU found"),
    ],
)
def test_gpu(monkeypatch, output: str | None, status: Status, found: str) -> None:
    monkeypatch.setattr(doctor, "_program", lambda name: name)
    monkeypatch.setattr(doctor, "_run", lambda *_args, **_kwargs: output)
    check = doctor.check_gpu()
    assert (check.status, check.found) == (status, found)


def test_only_programs_that_were_installed(monkeypatch, tmp_path) -> None:
    """Not one that lies in the current folder. It may have come with somebody's workflow."""
    name = "nvidia-smi.exe" if WINDOWS else "nvidia-smi"
    for folder in ("installed", "downloads"):
        (tmp_path / folder).mkdir()
    (tmp_path / "downloads" / name).touch()
    monkeypatch.chdir(tmp_path / "downloads")
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", str(tmp_path / "installed")]))
    asked: list[str] = []
    monkeypatch.setattr(doctor, "_run", lambda command: asked.append(command[0]))
    assert doctor.check_gpu().status is Status.NOTE and not asked
    (tmp_path / "installed" / name).touch()
    doctor.check_gpu()
    assert asked == [str(tmp_path / "installed" / name)]


def test_docker_is_only_needed_for_one_thing(monkeypatch) -> None:
    monkeypatch.setattr(docker, "is_installed", lambda: False)
    check = doctor.check_docker()
    assert (check.status, check.found) == (Status.NOTE, "not installed") and docker.GET in check.advice
    monkeypatch.setattr(docker, "is_installed", lambda: True)
    monkeypatch.setattr(docker, "find", lambda: None)
    assert doctor.check_docker().found == "installed, not running"
    with Engine() as engine:
        monkeypatch.setattr(docker, "find", lambda: docker.Docker(engine.address))
        check = doctor.check_docker()
    assert (check.status, check.found) == (Status.OK, "28.5.1, running")


def test_opendronemap(monkeypatch) -> None:
    with NodeODM() as service:
        monkeypatch.setenv("NODOSCOPE_NODEODM", service.address)
        assert doctor.check_opendronemap() == Check("OpenDroneMap", Status.OK, "ready")
    check = doctor.check_opendronemap()
    assert (check.status, check.found) == (Status.NOTE, "not running")


def test_opendronemap_needs_no_docker_on_windows(monkeypatch, tmp_path) -> None:
    windows = Windows(tmp_path / "ODM", monkeypatch)
    found = {check.name: check for check in doctor.run_checks(tmp_path)}
    assert "Docker" not in found and found["OpenDroneMap"].found == "not installed"
    assert "installs it" in found["OpenDroneMap"].advice
    windows.install()
    assert doctor.check_opendronemap() == Check("OpenDroneMap", Status.OK, "ready")


def test_a_command_that_does_not_exist_gives_none() -> None:
    assert doctor._run(["nodoscope-no-such-command"]) is None


def test_version_option() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"nodoscope {__version__}"


@pytest.mark.parametrize(("status", "exit_code"), [(Status.WARN, 0), (Status.FAIL, 1)])
def test_doctor_exit_code_and_json(monkeypatch, status: Status, exit_code: int) -> None:
    monkeypatch.setattr("nodoscope.doctor.run_checks", lambda _folder: [Check("Thing", status, "found", "advice")])
    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == exit_code
    assert json.loads(result.output) == [
        {"name": "Thing", "status": status.value, "found": "found", "advice": "advice"}
    ]
    assert "advice" in runner.invoke(app, ["doctor"]).output
