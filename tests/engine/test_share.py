"""What is shared has no folders in it."""

from __future__ import annotations

from pathlib import PurePosixPath, PureWindowsPath

import pytest

from nodoscope.engine.share import Folders, names

HOME = Folders([PureWindowsPath("C:/Users/Ana Maria/Field trial"), PurePosixPath("/home/ana maria/field trial")])


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        (r"C:\Users\Ana Maria\Field trial\img 1.tif is damaged.", "img 1.tif is damaged."),
        (r"C:\Users\Ana Maria\Field trial\day 1\img 1.tif is damaged.", "img 1.tif is damaged."),
        ("[Errno 2] No such file: 'C:\\\\Users\\\\Ana Maria\\\\x.tif'", "[Errno 2] No such file: 'x.tif'"),
        ("D:/Clients/Big Farm/x.tif and D:/Clients/y.tif", "x.tif and y.tif"),
        (r"\\server\secret project\x.tif", "x.tif"),
        ("/home/ana maria/field trial/day1/img.tif is damaged.", "img.tif is damaged."),
        ("'/mnt/clients/farm/x.tif'", "'x.tif'"),
        ("file:///home/ana maria/x.tif", "file://x.tif"),
        # These aren't folders on this computer.
        ("https://example.org/home/page.html", "https://example.org/home/page.html"),
        ("3 km/h and/or 1 / 2", "3 km/h and/or 1 / 2"),
        ("mean = a/b/c", "mean = a/b/c"),
        ("Ratio 3:/4", "Ratio 3:/4"),
    ],
)
def test_paths_in_texts(text: str, hidden: str) -> None:
    assert HOME.hide(text) == hidden


def test_other_values_stay() -> None:
    assert [HOME.hide(value) for value in (1.5, None, True, ["/tmp/x/y.csv", 3])] == [1.5, None, True, ["y.csv", 3]]  # noqa: S108


@pytest.mark.parametrize(
    ("chosen", "shared"),
    [
        (r"C:\Users\Ana\flight 3", "flight 3"),
        ("/data/client/*.tif", "*.tif"),
        ("../client/photo.jpg", "photo.jpg"),
        ("flight/", "flight"),
        ("sample:nuclei/truth/test", "sample:nuclei/truth/test"),
        (["a/1.tif", "b/2.tif"], ["1.tif", "2.tif"]),
        (None, None),
    ],
)
def test_chosen_files(chosen: object, shared: object) -> None:
    assert names(chosen) == shared


def test_a_long_list_is_cut_and_says_so() -> None:
    shared = names([f"x/{number}.tif" for number in range(5000)])
    assert shared[:2] == ["0.tif", "1.tif"] and shared[-1] == "… and 4980 more" and len(shared) == 21
