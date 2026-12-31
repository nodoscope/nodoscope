"""OpenDroneMap as a program of this computer, as on Windows. What both ways have in common: test_stitch_photos.py."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest
from tests import odm as stand_in
from tests.nodeodm import FAILS, flight

from nodoscope.core_nodes import _opendronemap
from nodoscope.core_nodes import stitch_photos as module
from nodoscope.core_nodes._opendronemap import Installed
from nodoscope.core_nodes.stitch_photos import stitch_photos
from nodoscope_sdk import Cancelled, File, NodeError
from nodoscope_sdk.context import Program

only_windows = pytest.mark.skipif(os.name != "nt", reason="about Windows")


@pytest.fixture
def work(tmp_path: Path) -> Path:
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


@pytest.fixture
def odm(call, work: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> stand_in.Program:
    monkeypatch.setattr(module, "PAUSE", 0.01)
    program = stand_in.install(tmp_path / "ODM", monkeypatch)
    call.program = Program(folder=str(program.folder), work=str(work))
    return program


def left(work: Path) -> list[str]:
    """Names of the maps that aren't finished. Python keeps there as well what it has compiled."""
    return [each.name for each in work.iterdir() if each.name != "compiled"]


def alive(number: int) -> bool:
    return psutil.pid_exists(number) and psutil.Process(number).status() != psutil.STATUS_ZOMBIE


def test_photos_become_a_map(call, odm, work, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OMP_NUM_THREADS", "2")  # the engine sets this for all nodes
    monkeypatch.setenv("NODOSCOPE_HOME", "secret")
    monkeypatch.setenv("PYTHONHOME", "of somebody else")
    image = call(stitch_photos, flight(tmp_path / "flight"), size=2.5, more="--max-concurrency 3")
    assert (image.name, image.width, image.info.crs, str(image.pixel_size)) == ("map.tif", 40, "EPSG:32630", "2 cm")
    assert call.said == [("info", "Stitched by OpenDroneMap 3.6.2.")]
    (start,) = odm.calls
    folder = Path(start["folder"])
    usual = ["--fast-orthophoto", "--skip-3dmodel", "--skip-report", "--optimize-disk-space"]
    settings = ["--max-concurrency=3", "--orthophoto-resolution=2.5"]
    assert start["words"] == ["--project-path", str(work), *settings, *usual, folder.name]
    assert start["files"][:4] == [f"images/DJI_000{n}.JPG" for n in range(1, 5)]
    assert Path(start["at"]) == odm.folder
    found = start["environment"]
    assert not {"OMP_NUM_THREADS", "NODOSCOPE_HOME", "PYTHONHOME"} & found.keys()
    assert found["TEMP"] == str(folder / "tmp") and str(odm.folder) in found["PATH"].split(os.pathsep)[0]
    # As OpenDroneMap sets it, all users of the computer can write there, and Python runs what it finds
    assert found["PYTHONPYCACHEPREFIX"] == str(work / "compiled")
    assert not left(work)  # nothing stays there, and only the map here
    assert [path.name for path in (tmp_path / "task 1").iterdir()] == ["map.tif"]


def test_ground_control_points_lie_beside_the_photos(call, odm, tmp_path) -> None:
    path = tmp_path / "points.txt"
    lines = [f"3413{n}0 4589824 780 10 12 DJI_000{n}.JPG" for n in range(1, 5)]
    path.write_text("\n".join(["EPSG:32630", *lines]), encoding="utf-8")
    call(stitch_photos, flight(tmp_path / "flight", place=False), File(path))
    assert "gcp_list.txt" in odm.calls[0]["files"] and not call.warnings


def test_stop_ends_everything_that_it_has_started(call, odm, work, tmp_path, monkeypatch) -> None:
    odm.plan(holds=True)
    monkeypatch.setattr(
        "nodoscope_sdk.Context.check", lambda self: (_ for _ in ()).throw(Cancelled) if odm.processes else None
    )
    with pytest.raises(Cancelled):
        call(stitch_photos, flight(tmp_path / "flight"))
    assert len(odm.processes) == 2 and not any(alive(each) for each in odm.processes)
    assert not left(work)


@pytest.fixture
def interrupted(call, odm, tmp_path, monkeypatch):
    """Photos of which a map was begun when the computer went off. OpenDroneMap had started its work."""
    photos, wait = flight(tmp_path / "flight"), module._wait

    def goes_off(ctx, stitcher, task, said) -> None:
        while not odm.processes:
            time.sleep(0.01)
        _opendronemap._end(stitcher._process)
        raise KeyboardInterrupt

    odm.plan(holds=True)
    monkeypatch.setattr(module, "_wait", goes_off)
    with pytest.raises(KeyboardInterrupt):
        call(stitch_photos, photos)
    monkeypatch.setattr(module, "_wait", wait)
    monkeypatch.setattr(Installed, "begin", None)  # so nobody can give it the photos again
    odm.plan()
    return photos


def test_the_next_run_goes_on(call, odm, work, interrupted) -> None:
    assert call(stitch_photos, interrupted).width == 40
    first, second = odm.calls
    assert second["words"] == first["words"] and "images/DJI_0004.JPG" in second["files"]
    assert not left(work)


def test_damaged_files_of_an_interrupted_run(call, odm, interrupted) -> None:
    odm.plan(damaged=True)
    assert call(stitch_photos, interrupted).width == 40
    assert ["--rerun-all" in each["words"] for each in odm.calls] == [False, False, True]


@only_windows
def test_another_window_makes_the_same_map(call, odm, work, interrupted) -> None:
    folder = work / left(work)[0]
    with (folder / "nodoscope.log").open("ab"), pytest.raises(NodeError, match="another window of Nodoscope"):
        call(stitch_photos, interrupted)
    assert len(odm.calls) == 1 and (folder / "images" / "DJI_0004.JPG").exists()


@pytest.mark.parametrize(
    ("line", "code", "hint"),
    [
        (FAILS, 1, "enough overlap."),
        ("run.py: error: argument --feature-quality: invalid choice: 'best'", 2, "--feature-quality: invalid choice"),
        ("Traceback (most recent call last):", 1, "It ended with the code 1."),
    ],
)
def test_it_fails(call, odm, work, tmp_path, line: str, code: int, hint: str) -> None:
    odm.plan(wrong=line, code=code)
    with pytest.raises(NodeError, match="can't make a map of these photos") as error:
        call(stitch_photos, flight(tmp_path / "flight"))
    assert hint in error.value.hint and line in error.value.details
    assert len(odm.calls) == 1 and not left(work)


def test_the_memory_of_this_computer(call, odm, tmp_path, monkeypatch) -> None:
    """Other programs use a part of it. So only the size of the groups goes by all of it, which is always the same."""
    memory = SimpleNamespace(total=500_000, available=100_000)
    monkeypatch.setattr(_opendronemap.psutil, "virtual_memory", lambda: memory)
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    photos = flight(tmp_path / "flight", 45)
    call(stitch_photos, photos)
    assert "has only 0.0 GB of memory" in call.warnings[0]
    call(stitch_photos, photos, group=45)
    memory.available = 400_000
    call(stitch_photos, photos, group=45)
    chosen = [[word for word in each["words"] if "max-" in word or "split=" in word] for each in odm.calls]
    assert chosen == [
        ["--max-concurrency=5", "--split=21"],  # 25 bytes for each of 1,200 pixels, and at least half of the memory
        ["--max-concurrency=5"],
        ["--max-concurrency=8"],
    ]


def test_old_folders_are_deleted(call, odm, work, tmp_path) -> None:
    long_ago = time.time() - 3 * 24 * 3600
    for name in ("compiled", "old", "new"):
        (work / name / "images").mkdir(parents=True)
        for path in (work / name / "images", work / name) if name != "new" else ():
            os.utime(path, (long_ago, long_ago))
    call(stitch_photos, flight(tmp_path / "flight"))
    assert left(work) == ["new"] and (work / "compiled" / "images").exists()


def test_its_settings(odm, work) -> None:
    found = Installed(odm.folder, work).options()
    assert found["feature-quality"] == {"name": "feature-quality", "type": "enum"}
    assert (found["rolling-shutter"]["type"], found["split"]["type"], found["split-overlap"]["type"]) == (
        "bool",
        "int",
        "float",
    )
    assert not {"gcp", "project-path", "name"} & found.keys()  # files and folders


@only_windows
def test_it_can_start_itself_for_each_group(odm, work) -> None:
    """With the command as its version 3.6.2 has it, in a shell."""
    script = odm.folder / "says.py"
    script.write_text("import sys; print(sys.argv[1:]); sys.exit(7)", encoding="utf-8")
    environment = Installed(odm.folder, work)._environment(work) | {"VIRTUAL_ENV": sys.prefix}
    command = f'python3 "{script.with_suffix("")}" --split 999999 --boundary "a b" submodel_0000'
    done = subprocess.run(command, shell=True, env=environment, capture_output=True, text=True, check=False)  # noqa: S602
    assert (done.returncode, done.stdout.strip()) == (7, "['--split', '999999', '--boundary', 'a b', 'submodel_0000']")
