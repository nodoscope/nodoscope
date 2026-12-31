from __future__ import annotations

import os
from pathlib import Path

import pytest

from nodoscope.engine.computers import Computers
from nodoscope.engine.files import BadChoice, files_beside, find_files, name_items


@pytest.fixture
def photos(tmp_path: Path) -> Path:
    for name in (
        "IMG_10.jpg",
        "IMG_2.JPG",
        "notes.txt",
        ".hidden.jpg",
        "one/a.tif",
        "two/a.tif",
        "samples/nuclei/x.tif",
        "samples/nuclei/sample.json",
        "samples/unfinished/z.png",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return tmp_path


def choose(folder: Path, value: object, endings=(".jpg", ".tif"), many=True) -> list[str]:
    about = {"folder": folder, "samples": folder / "samples", "computers": Computers(folder)}
    found = find_files(value, **about, endings=endings, many=many)
    return [name for name, _ in found]


def test_a_folder_a_pattern_a_list_and_sample_data(photos: Path) -> None:
    assert choose(photos, ".") == ["IMG_2", "IMG_10"]  # numbers count as numbers
    assert choose(photos, str(photos)) == ["IMG_2", "IMG_10"]
    assert choose(photos, "IMG_1*.jpg") == ["IMG_10"]
    assert choose(photos, "**/*.tif") == ["one/a", "x", "two/a"]
    assert choose(photos, ["IMG_2.JPG", "one/a.tif", "one/a.tif"]) == ["IMG_2", "a"]
    assert choose(photos, "sample:nuclei") == ["x"]
    assert choose(photos, "sample:nuclei/*.tif") == ["x"]


@pytest.mark.parametrize(
    ("pattern", "names"),
    [
        ("*.jpg", ["IMG_2", "IMG_10"]),
        ("img_*.JPG", ["IMG_2", "IMG_10"]),
        ("img_[1-9].jpg", ["IMG_2"]),
        ("[h-j]mg_*", ["IMG_2", "IMG_10"]),
        ("[!H-J]mg_*.jpg", None),
        ("[!H-J]*/a.tif", ["one/a", "two/a"]),
        ("[]I]mg_1?.jpg", ["IMG_10"]),
        ("[-i]mg_1?.jpg", ["IMG_10"]),
        ("**/A.tif*", ["one/a", "two/a"]),
        ("T*/**/A*", ["a"]),
    ],
)
def test_a_pattern_finds_the_same_files_on_every_computer(
    photos: Path, monkeypatch: pytest.MonkeyPatch, pattern: str, names: list[str] | None
) -> None:
    """Drones write DJI_0001.JPG. On Linux, *.jpg would find nothing, or only some of the photos without a word."""
    monkeypatch.setattr(os.path, "normcase", str)  # capital letters are other letters, also on Windows
    if names is None:
        with pytest.raises(BadChoice):
            choose(photos, pattern)
    else:
        assert choose(photos, pattern) == names


def test_folders_with_brackets_in_their_names(tmp_path: Path) -> None:
    here = tmp_path / "data [old]" / "flight [2]"
    here.mkdir(parents=True)
    for name in ("a [1].tif", "b.tif"):
        (here / name).touch()
    assert choose(tmp_path / "data [old]", "flight [2]/*.tif") == ["a [1]", "b"]
    assert choose(tmp_path, str(here / "*.tif")) == ["a [1]", "b"]
    assert choose(tmp_path, "data [old]/*/[ab]*.tif") == ["a [1]", "b"]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (None, "No files are chosen"),
        ([" "], "No files are chosen"),
        ("missing.tif", '"missing.tif" doesn\'t exist'),
        ("notes.txt", "notes.txt can't be used here"),
        ("*.png", "has no files that can be used here"),
        ("sample:cells", "isn't on this computer yet"),
        ("sample:unfinished", "isn't on this computer yet"),
        ("sample:../one", "isn't the name of sample data"),
        ("sample:nuclei/../../one", "isn't the name of sample data"),
    ],
)
def test_what_can_be_wrong(photos: Path, value: object, message: str) -> None:
    with pytest.raises(BadChoice, match=message):
        choose(photos, value)


def test_one_file_only(photos: Path) -> None:
    assert choose(photos, "one/a.tif", many=False) == ["a"]
    with pytest.raises(BadChoice, match="Only one file is possible here, but 2 are chosen"):
        choose(photos, ".", many=False)


@pytest.mark.parametrize(
    ("paths", "names"),
    [
        (["x/a.png", "x/b.png"], ["a", "b"]),
        (["x/a.png", "x/a.tif", "x/b.tif"], ["a.png", "a.tif", "b"]),
        (["x/a.png", "y/a.png", "y/b.png"], ["x/a", "y/a", "b"]),
        (["1/x/a.png", "2/x/a.png"], ["1/x/a", "2/x/a"]),
        (["x/a.png", "x/a.tif", "y/a.tif"], ["a.png", "a.tif", "a"]),
        ([], []),
    ],
)
def test_names_are_short_but_unique(paths: list[str], names: list[str]) -> None:
    assert name_items([Path(path) for path in paths]) == names


def test_files_that_belong_together(tmp_path: Path) -> None:
    """The names of plots are in another file than their outlines, and the place of a map can be beside it."""
    names = ("plots.shp", "plots.DBF", "plots.prj", "plots.txt", "map.tif", "map.tfw", "map.tif.aux.xml", "map.dbf",
             "photo.tif", "other.jpg")  # fmt: skip
    for name in names:
        (tmp_path / name).touch()
    paths = [tmp_path / name for name in ("plots.shp", "map.tif", "photo.tif", "other.jpg")]
    found = {path.name: [each.name for each in others] for path, others in files_beside(paths).items()}
    assert found == {"plots.shp": ["plots.DBF", "plots.prj"], "map.tif": ["map.tfw", "map.tif.aux.xml"]}
    assert files_beside([tmp_path / "gone" / "map.tif"]) == {}
