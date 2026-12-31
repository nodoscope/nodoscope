"""Photos of a flight for a map show each place many times. A few of them show each place once."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from tests.cameras import FIELD, photo

from nodoscope.core_nodes import _camera
from nodoscope.core_nodes.leave_out_overlap import leave_out_overlap
from nodoscope_sdk import Collection, Image, NodeError, PixelSize

WIDTH, HEIGHT = 15.0, 10.0  # metres that a photo of the tests shows on the ground
SMALL = 100  # times smaller than the photos of a real camera


@pytest.fixture
def seen(tmp_path: Path):
    """A photo from 10.94 m above the ground, `at` so many metres to the east and to the north."""
    folder = tmp_path / "photos"
    folder.mkdir()

    def take(at: tuple[float, float] | None, heading: float | None = 0, size: float = 0.3, **about) -> Image:
        if heading is not None:
            about["GimbalYawDegree"] = f"{heading:+.2f}"
        path = photo(folder, (5000, 3333), by=SMALL, at=at, **about)
        return Image.open(path).with_info(pixel_size=PixelSize.of(size, "m"))

    return take


def named(photos: list[Image]) -> Collection[Image]:
    return Collection({image.name.removesuffix(".JPG"): image for image in photos})


def turned(x: float, y: float, by: float) -> tuple[float, float]:
    """Clockwise, as a compass counts."""
    angle = math.radians(by)
    return x * math.cos(angle) + y * math.sin(angle), y * math.cos(angle) - x * math.sin(angle)


@pytest.mark.parametrize("heading", [0, 90, -127.3])
@pytest.mark.parametrize("start", [FIELD, (-33.9, 151.2), (64.1, -21.9)])
def test_a_flight_for_a_map(call, seen, heading: float, start: tuple[float, float]) -> None:
    """Five lines with eleven photos each. A place is on up to 20 of them."""
    places = [turned(4 * line, 2 * along, heading) for line in range(5) for along in range(11)]
    photos = named([seen(place, heading, start=start) for place in places])
    left = call(leave_out_overlap, photos)
    assert [*left] == [name for name in photos if name in left] and len(left) == 6
    assert all(left[name] is photos[name] for name in left)
    corners = [turned(*places[int(name[-4:])], -heading) for name in left]
    for at, (x, y) in enumerate(corners):
        assert all(abs(x - other) > 14.9 or abs(y - upper) > 9.8 for other, upper in corners[:at])
    assert call.said == [("info", "6 of 55 photos are left. They show 891 m².")]


def test_some_overlap_is_allowed(call, seen) -> None:
    photos = named([seen((0, 2 * step)) for step in range(11)])  # each shows 10 m, so four fifths are the same
    assert len(call(leave_out_overlap, photos)) == 3  # at 0, 10 and 20 m
    assert len(call(leave_out_overlap, photos, share=20)) == 3
    assert call.said == [("info", "3 of 11 photos are left. They show 446 m².")]
    assert len(call(leave_out_overlap, photos, share=40)) == 4  # at 0, 6, 14 and 20 m, for example
    ((_, text),) = call.said
    assert text == "4 of 11 photos are left. They show 449 m²."  # what two of them show counts once


def test_which_way_the_camera_was_turned(call, seen) -> None:
    def left(first: float | None, second: float | None = None, by: float = 12, **about) -> int:
        """Two photos, one `by` metres north of the other. On the ground they are 15 m wide and 10 m high."""
        second = first if second is None else second
        return len(call(leave_out_overlap, named([seen((0, 0), first, **about), seen((0, by), second, **about)])))

    assert left(0) == left(180) == left(-179.9) == 2  # north is at the upper side
    assert left(90) == left(-90) == left(45) == 1
    assert left(0, 90) == 1 and left(0, 90, by=13) == 2
    # If nobody knows it, they might have been turned like the second pair
    assert left(None) == left(None, by=17.5) == 1 and left(None, by=18.5) == 2
    assert left(0, turned=6) == 1  # somebody has turned the photo afterwards


def test_photos_of_another_day_show_another_state(call, seen) -> None:
    photos = [seen((0, 0), day=day) for day in ("2021:05:04", "2021:05:04", "2021:05:20", "2021:05:20", "")]
    left = call(leave_out_overlap, named(photos))
    assert [*left] == ["DJI_0000", "DJI_0002", "DJI_0004"]
    assert call.said == [("info", "3 of 5 photos are left. They show 446 m².")]


def test_the_first_photo_stays(call, seen) -> None:
    """The user is looking at it, so its results should be there after the run."""
    left = call(leave_out_overlap, named([seen((0, 2 * step)) for step in (3, 0, 1, 2, 4, 5, 6, 7, 8, 9, 10)]))
    assert [*left] == ["DJI_0000", "DJI_0008"]  # at 6 and 16 m, although three fit between 0 and 20 m


def test_photos_that_do_not_overlap(call, seen) -> None:
    photos = named([seen((20 * step, 0)) for step in range(3)])
    assert [*call(leave_out_overlap, photos)] == [*photos]
    assert call.said == [("info", "None of the 3 photos show the same ground, so all of them stay. They show 446 m².")]
    side_by_side = named([seen((0, 9.9 * step)) for step in range(3)])  # 9.9 m is what a photo shows
    assert len(call(leave_out_overlap, side_by_side)) == 3


def test_photos_without_a_place(call, seen) -> None:
    photos = [seen((0, 0)), seen(None), seen((0, 1)), seen(None)]
    left = call(leave_out_overlap, named(photos))
    assert [*left] == ["DJI_0000", "DJI_0001", "DJI_0003"]
    assert call.said == [
        ("warning", "2 photos don't say where they were taken, so they may show the same ground as others: "
                    "DJI_0001.JPG, DJI_0003.JPG."),
        ("info", "3 of 4 photos are left."),
    ]  # fmt: skip
    changed = Image(np.zeros((33, 50, 3), "uint8"), name="changed.tif", pixel_size=PixelSize.of(0.3, "m"))
    assert len(call(leave_out_overlap, Collection({"a": changed, "b": changed}))) == 2
    assert call.said == [
        ("warning", "No photo says where it was taken, so some of them may show the same ground. Only the files of the "
                    "camera say it, so connect Load images and Scale from flight height directly to this node."),
    ]  # fmt: skip


def test_photos_without_a_scale(call, seen) -> None:
    plain = Image.open(seen((0, 1)).path)
    with pytest.raises(NodeError, match=r"DJI_0000\.JPG has no scale, so nobody knows how much ground it shows") as why:
        call(leave_out_overlap, named([seen((0, 0)), plain]))
    assert "Scale from flight height" in why.value.hint and "Set scale" in why.value.hint


def test_what_needs_no_look(call, seen) -> None:
    """A single photo, and maps, which stay beside each other."""
    alone = named([seen(None, None)])
    assert [*call(leave_out_overlap, alone)] == [*alone] and not call.said
    place = (0.05, 0, 341300, 0, -0.05, 4589900)
    size = PixelSize.of(5, "cm")
    maps = [Image(np.ones((3, 4, 3), "uint8"), pixel_size=size, crs="EPSG:32630", transform=place) for _ in range(2)]
    assert len(call(leave_out_overlap, Collection(dict(zip("ab", maps, strict=True))))) == 2 and not call.said


def test_what_a_camera_says_about_a_place() -> None:
    def said(north, east, south="N", west="E") -> tuple[float, float] | None:
        return _camera._place({1: south, 2: north, 3: west, 4: east})

    assert said((41.0, 30.0, 36.0), (4.0, 15.0, 0.0), west="W") == pytest.approx((41.51, -4.25))
    assert said((9, 0, 0), (78, 30, 0), "S", "W") == (-9, -78.5)
    for wrong in [((0, 0, 0), (0, 0, 0)), ((91, 0, 0), (4, 0, 0)), ((41, 0, 0), (181, 0, 0)), (None, (4, 0, 0)),
                  ((math.nan, 0, 0), (4, 0, 0)), ("somewhere", (4, 0, 0))]:  # fmt: skip
        assert said(*wrong) is None
    assert _camera._place({}) is None
