"""What the installer of OpenDroneMap needs from the real Windows. The rest is in tests/server/test_programs.py."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from nodoscope import installer
from nodoscope.errors import Trouble

pytestmark = pytest.mark.skipif(os.name != "nt", reason="about Windows")


def test_what_windows_says() -> None:
    assert installer._read(installer.ALL, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "SystemRoot")
    assert installer._read(installer.USER, r"Software\Nobody\Nothing", "SystemRoot") == ""


def test_a_folder_that_is_not_complete_does_not_count(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(installer, "_read", lambda whose, *_: str(tmp_path) if whose == installer.ALL else "")
    assert installer.find() is None
    for name in installer.NEEDED:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    assert installer.find() == tmp_path


def test_where_it_goes(tmp_path: Path, monkeypatch) -> None:
    own, shared = tmp_path / "Jose" / "Programs" / "OpenDroneMap", tmp_path / "data"
    monkeypatch.setenv("PROGRAMDATA", str(shared))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Jose"))
    assert installer._place() == installer._place() == own
    (own / "somebody's file.txt").touch()
    with pytest.raises(Trouble, match="There is no place"):
        installer._place()
    shared.mkdir()
    assert installer._place().parent == shared
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "José"))
    # Every user can make a folder there, and could change everything in it later. So it is always a new one
    assert installer._place() != installer._place()


@pytest.mark.skipif(sys.version_info < (3, 12, 4), reason="Python ignored the rights of new folders on Windows")
def test_only_this_user_can_change_it(tmp_path: Path, monkeypatch) -> None:
    """Otherwise, somebody else at this computer could replace what Nodoscope starts."""
    shared = tmp_path / "data"
    shared.mkdir()
    subprocess.run(["icacls", str(shared), "/grant", "*S-1-1-0:(OI)(CI)F"], capture_output=True, check=True)  # everyone
    monkeypatch.setenv("PROGRAMDATA", str(shared))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "José"))
    ours, other = installer._place() / "run.py", shared / "other.txt"
    for path, everyone in ((ours, False), (other, True)):
        path.touch()
        rights = tmp_path / "rights.txt"
        subprocess.run(["icacls", str(path), "/save", str(rights)], capture_output=True, check=True)
        assert (";;;WD)" in rights.read_text(encoding="utf-16-le")) == everyone, path


def test_the_installer_gets_its_words(tmp_path: Path, monkeypatch) -> None:
    script = tmp_path / "setup.py"
    script.write_text(
        "import sys; sys.exit(sys.argv[1:] == [*sys.argv[1:-1], r'/DIR=C:\\ODM'] and 7)", encoding="utf-8"
    )
    run = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda command, **more: run([sys.executable, *command], **more))
    assert installer._run(script, Path(r"C:\ODM")) == 7


def test_windows_refuses_to_start_it(tmp_path: Path) -> None:
    setup = tmp_path / "setup.exe"
    setup.write_bytes(b"no program")
    with pytest.raises(Trouble, match="Windows doesn't start the installer"):
        installer._run(setup, tmp_path)
