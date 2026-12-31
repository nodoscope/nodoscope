"""Files on other computers. A stranger's workflow can name any, and Windows would introduce the user there."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from nodoscope.engine.computers import Computers, FarAway, computer_of
from nodoscope.engine.files import find_files

from .tools import flow, local_engine, numbers

WINDOWS = os.name == "nt"
#: A folder on another computer, as this system writes it.
FAR = r"\\evil\share" if WINDOWS else "/net/evil/share"
#: Other ways to write the same.
WAYS = (
    (r"//evil/share", r"\\\evil\share", r"/\evil/share", r"\\?\UNC\evil\share", r"//./unc/evil/share", r"\\EVIL\share")
    if WINDOWS
    else ("//net/evil/share", "/net//evil/share", "/var/run/../net/evil/share", "/net/EVIL/share")
)


@pytest.mark.parametrize(
    ("path", "computer"),
    [
        (r"\\server\photos\a.tif", "server"),
        ("//Server.lab.org/photos", "server.lab.org"),
        (r"\\\server\photos", "server"),
        (r"\\server@SSL@8443\DavWWWRoot\a.tif", "server@ssl@8443"),
        (r"\\192.168.1.7\photos", "192.168.1.7"),
        (r"\\server", "server"),
        (r"\\?\UNC\server\photos\a.tif", "server"),
        (r"\\.\unc\server\photos", "server"),
        (r"\\?\\UNC\\server\photos", "server"),
        (r"\??\UNC\server\photos", "server"),
        (r"\\?\GLOBALROOT\Device\Mup\server\photos", "?globalroot"),
        (r"\\.\pipe\name", ".pipe"),
        (r"\\?\C:\photos\a.tif", None),
        (r"\\.\c:\photos", None),
        (r"C:\photos\a.tif", None),
        (r"Z:\photos on a drive that the user has connected", None),
        (r"photos\\server\a.tif", None),
        (r"\photos\a.tif", None),
        ("/net/server/photos", None),
    ],
)
def test_whose_file_it_is_on_windows(path: str, computer: str | None) -> None:
    assert computer_of(PureWindowsPath(path)) == computer


@pytest.mark.parametrize(
    ("path", "computer"),
    [
        ("/net/server/photos/a.tif", "server"),
        ("//net//Server/photos", "server"),
        ("/home/me/flows/../../../net/server/a.tif", "server"),
        ("/home/me/net/work/a.tif", None),
        ("/net", None),
        ("/network/photos", None),
        (r"\\server\photos\a.tif", None),  # only a strange name there
        ("photos/a.tif", None),
    ],
)
def test_whose_file_it_is_elsewhere(path: str, computer: str | None) -> None:
    assert computer_of(PurePosixPath(path)) == computer


@pytest.mark.parametrize("way", [FAR, *WAYS])
@pytest.mark.parametrize("end", ["/a.txt", "", "/*.txt"])
def test_a_workflow_cannot_make_this_computer_ask_another_one(
    tmp_path: Path, asked: list[str], way: str, end: str
) -> None:
    """It is checked as soon as somebody opens it, so even that would be too much."""
    with local_engine(tmp_path / "home") as engine:
        checked = engine.check(flow({"a": ("load", {"file": way + end})}), tmp_path)
        (problem,) = checked.problems
        assert (problem.code, problem.node, problem.port) == ("another_computer", "a", "file")
        assert "Load" in problem.message and "evil" in problem.message and problem.hint
        assert checked.computers == ["evil"] and not checked.steps and asked == []


def test_one_file_among_others(tmp_path: Path, asked: list[str]) -> None:
    numbers(tmp_path / "in", a=1)
    files = [str(tmp_path / "in" / "a.txt"), f"{FAR}/b.txt", f"{FAR}/c.txt"]
    nodes = {"a": ("load", {"file": files}), "b": ("load", {"file": f"{FAR}/d.txt"}), "c": ("load", {"file": "in"})}
    with local_engine(tmp_path / "home") as engine:
        checked = engine.check(flow(nodes), tmp_path)
        assert checked.computers == ["evil"] and list(checked.steps) == ["c"] and asked == []
        muted = flow({"a": ("load", {"file": FAR}, {"mode": "mute"}), "c": ("load", {"file": "in"})})
        checked = engine.check(muted, tmp_path)
        assert checked.ok and checked.computers == [] and asked == []


def test_a_computer_that_the_user_has_named(tmp_path: Path, asked: list[str]) -> None:
    wanted = flow({"a": ("load", {"file": f"{FAR}/a.txt"})})
    with local_engine(tmp_path / "home") as engine:
        engine.computers.add("Evil")
        (problem,) = engine.check(wanted, tmp_path).problems
        assert problem.code == "files" and "doesn't exist" in problem.message and asked
    again = Computers(tmp_path / "home")  # after the next start
    again.check(Path(FAR))
    with pytest.raises(FarAway) as refused:
        again.check(Path(FAR.replace("evil", "other")))
    assert refused.value.computer == "other"


def test_the_folder_of_the_workflow_is_on_that_computer(tmp_path: Path, asked: list[str]) -> None:
    """Then the user has opened it there."""
    for file in ("a.txt", "../b.txt", f"{FAR}/a.txt"):
        with local_engine(tmp_path / "home") as engine:
            checked = engine.check(flow({"a": ("load", {"file": file})}), Path(FAR, "flows"))
            assert checked.computers == [] and checked.problems[0].code == "files" and asked
        asked.clear()


def test_the_list_of_computers(tmp_path: Path) -> None:
    computers = Computers(tmp_path / "home")
    computers.name(tmp_path)
    assert not (tmp_path / "home").exists(), "nothing to remember"
    computers.name(Path(FAR))
    computers.name(Path(FAR, "more"))
    computers.add("nas")
    file = tmp_path / "home" / "computers.json"
    assert file.read_text(encoding="utf-8") == '["evil", "nas"]\n'
    for damaged in ("", "{}", "[1, null]", '"evil"', "\x00"):
        file.write_text(damaged, encoding="utf-8")
        with pytest.raises(FarAway):
            Computers(tmp_path / "home").check(Path(FAR))
    Computers(tmp_path / "home").add("nas")
    assert file.read_text(encoding="utf-8") == '["nas"]\n'


def test_sample_data_is_never_far_away(tmp_path: Path, asked: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Some people have their own folder on a server. Nodoscope's folder is there too, and it asks for that anyway."""
    monkeypatch.setattr(Path, "home", lambda: Path(FAR, "me"))
    computers = Computers(tmp_path / "home")
    computers.check(Path(FAR, "me", "photos"))
    kinds = {"endings": (".txt",), "many": True, "computers": Computers(Path(FAR))}
    with pytest.raises(Exception, match="isn't on this computer yet"):
        find_files("sample:unknown", folder=tmp_path, samples=Path(FAR, "samples"), **kinds)
