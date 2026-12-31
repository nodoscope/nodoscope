"""How large a pixel of a drone photo is, from what the camera has written into the file. The numbers are those of real
drones, and of a flight for which OpenDroneMap has measured the same."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image as Pillow
from tests.cameras import photo

from nodoscope.core_nodes import _camera
from nodoscope.core_nodes.load_images import load_images
from nodoscope.core_nodes.resize import resize
from nodoscope.core_nodes.scale_from_height import scale_from_height
from nodoscope_sdk import File, Image, NodeError, PixelSize


@pytest.fixture
def scaled(call, tmp_path: Path):
    """The pixel size in millimetres, as if the photo hadn't been made smaller."""
    folder = tmp_path / "photos"
    folder.mkdir()

    def run(*args, settings: dict | None = None, by: int = 16, **said: str) -> float:
        image = call(load_images, File(photo(folder, *args, by=by, **said)))
        found = call(scale_from_height, image, **(settings or {}))
        assert found.path == image.path and found.pixel_size.unit == "m"
        assert found.pixel_size.x == found.pixel_size.y
        return found.pixel_size.x * 1000 / by

    return run


def test_the_height_that_the_drone_has_written(call, scaled) -> None:
    said = {"RelativeAltitude": "+54.90", "GimbalPitchDegree": "-89.90"}
    assert scaled(**said) == pytest.approx(15.05, abs=0.02)  # the map from these photos has pixels of 14.6 mm
    (told,) = call.said
    assert told == (
        "info",
        "A pixel is 0.2408 m wide on the ground. The photo was taken 54.9 m above the start of the flight.",
    )
    assert scaled(**said, settings={"height": 27.45}) == pytest.approx(7.52, abs=0.01)
    assert call.warnings == ["The drone has recorded a height of 54.9 m. Now 27.45 m is used."]
    assert scaled(**said, settings={"height": 50}) == pytest.approx(13.71, abs=0.02) and not call.warnings


@pytest.mark.parametrize(
    ("size", "film", "expected"),
    [
        ((5472, 3648), 24, 2.741),  # Phantom 4 Pro and Mavic 2 Pro: 13.2 mm for 5472 pixels, and a lens of 8.8 mm
        ((5472, 3078), 24, 2.741),  # the same camera, with 16:9 and 4:3. The lens doesn't change
        ((4864, 3648), 24, 2.741),
        ((4000, 3000), 20, 4.327),  # Phantom 4: 6.25 mm for 4000 pixels, and a lens of 3.61 mm
        ((4000, 2250), 20, 4.327),
        ((6000, 4000), 35, 1.714),  # a camera on an airplane
        ((6000, 3376), 35, 1.648),  # nobody knows the shape of its sensor, so this can be off by a few percent
        ((3000, 4000), 20, 4.327),  # held upright
    ],
)
def test_cameras(size: tuple[int, int], film: float, expected: float) -> None:
    """From 10 m, in millimetres."""
    assert 10_000 / _camera._from_film(film, size) == pytest.approx(expected, rel=0.002)


def test_a_camera_that_was_measured(scaled) -> None:
    """Drones for surveying say it more exactly, but only about the whole photo."""
    about = {"RelativeAltitude": "+10.0", "CalibratedFocalLength": "458.3", "CalibratedOpticalCenterX": "342.0"}
    assert scaled((5472, 3648), 24, by=8, **about) == pytest.approx(10_000 / 458.3 / 8)
    smaller = {**about, "CalibratedFocalLength": "3666.7", "CalibratedOpticalCenterX": "2736.0"}
    assert scaled((5472, 3648), 24, by=8, **smaller) == pytest.approx(2.741, rel=0.001)


def test_other_ways_to_write_it() -> None:
    for text in (b'drone-dji:RelativeAltitude="+10.50"', b"<drone:RelativeAltitude>10.5</drone:RelativeAltitude>",
                 b"Camera:RelativeAltitude = '10.5'"):  # fmt: skip
        assert _camera._said(b"<x>" + text, "RelativeAltitude") == 10.5
    for text in (b"", b'drone-dji:RelativeAltitude=""', b'drone-dji:RelativeAltitude="high"', b"RelativeAltitude",
                 b'drone-dji:RelativeAltitude="1.2.3"'):  # fmt: skip
        assert _camera._said(text, "RelativeAltitude") is None


def test_what_somebody_enters(call, scaled, tmp_path: Path) -> None:
    """For a camera on a pole, or a photo from which a program has removed all of this."""
    assert scaled((4032, 3024), 26, by=8, settings={"height": 1.5}) == pytest.approx(
        1500 / (26 / 43.267 * 5040), rel=0.001
    )
    with pytest.raises(NodeError, match="doesn't say how high the camera was") as caught:
        scaled()
    assert "Enter the flight height" in caught.value.hint and "Set scale" in caught.value.hint
    with pytest.raises(NodeError, match="doesn't say with which lens"):
        scaled(film=None, RelativeAltitude="+10.0")
    for nothing in ("+0.00", "-3.10"):  # the barometer wasn't set, or the field is below the place of the start
        with pytest.raises(NodeError, match="doesn't say how high"):
            scaled(RelativeAltitude=nothing)
    by_hand = {"height": 10, "lens": 24}
    assert scaled(film=None, settings=by_hand) == pytest.approx(2.741, rel=0.001)
    assert scaled(film=50, settings=by_hand) == pytest.approx(2.741, rel=0.001)
    Pillow.new("RGB", (5472 // 16, 3648 // 16)).save(tmp_path / "plain.tif")
    image = call(load_images, File(tmp_path / "plain.tif"))
    assert call(scale_from_height, image, **by_hand).pixel_size.x == pytest.approx(16 * 0.002741, rel=0.001)


def test_a_photo_from_the_side(scaled) -> None:
    height = {"RelativeAltitude": "+10.0"}
    assert scaled(**height, GimbalPitchDegree="-81.0")
    with pytest.raises(NodeError, match=r"wasn't taken straight down\. The camera was tilted by 45°"):
        scaled(**height, GimbalPitchDegree="-45.00")


def test_a_map_keeps_its_scale(call) -> None:
    own = Image([[0, 1]], pixel_size=PixelSize.of(2, "cm"), name="field.tif")
    assert call(scale_from_height, own, height=10) is own
    assert call.said == [("info", "field.tif keeps its pixels of 2 cm, because it has a scale already.")]


def test_after_another_node(call, tmp_path: Path) -> None:
    """Its file doesn't say anything about the camera any more."""
    image = call(load_images, File(photo(tmp_path, RelativeAltitude="+10.0")))
    smaller = call(resize, image, size=2, unit="px")
    with pytest.raises(NodeError, match="doesn't say how high") as caught:
        call(scale_from_height, smaller)
    assert caught.value.hint
    with pytest.raises(NodeError, match="with which lens") as caught:
        call(scale_from_height, smaller, height=10)
    assert "Connect Load images directly" in caught.value.hint


def test_files_that_no_camera_has_made(call, tmp_path: Path, monkeypatch) -> None:
    """Pillow refuses very large images, and it doesn't know every kind. Neither has to do with the height."""
    Pillow.new("1", (14_000, 13_000)).save(tmp_path / "scan.png")
    scan = call(load_images, File(tmp_path / "scan.png"))
    seven = Image(np.zeros((20, 30, 7), "float32"), name="spectrum.tif")
    seven.save(tmp_path, "spectrum")
    monkeypatch.setattr(Pillow, "MAX_IMAGE_PIXELS", 89_478_485)  # as in a process that hasn't read an image yet
    for image in (scan, seven):
        with pytest.raises(NodeError, match="doesn't say how high the camera was"):
            call(scale_from_height, image)


def test_the_diagonal_of_film() -> None:
    assert math.isclose(_camera.DIAGONAL, 43.267, abs_tol=0.001)
