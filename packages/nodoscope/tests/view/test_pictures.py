"""What the editor shows of an image. Pictures are checked against the pixels that went in."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import tifffile
from PIL import Image as Pillow

from nodoscope.core_nodes import _look
from nodoscope.core_nodes._drawing import CLASSES, COLOURS, OTHER
from nodoscope.view import pictures
from nodoscope.view.process import Viewer
from nodoscope_sdk import Image, Labels, smaller
from nodoscope_sdk.raster import Raster

RANDOM = np.random.default_rng(7)
WIDTH, HEIGHT = 1300, 700


def decode(answer: tuple[str, bytes]) -> np.ndarray:
    pixels = cv2.imdecode(np.frombuffer(answer[1], "uint8"), cv2.IMREAD_UNCHANGED)
    return pixels if pixels.ndim == 2 else pixels[..., [2, 1, 0, 3][: pixels.shape[2]]]


def stored(kind: type[Raster], pixels: np.ndarray, folder: Path, **info: Any) -> Raster:
    raster = kind(pixels, name="photo.tif", **info)
    raster.save(folder, "photo")
    return kind.open(raster.path, raster.info, raster.name)


def smooth(bands: int, dtype: str = "uint8") -> np.ndarray:
    noise = RANDOM.random((HEIGHT // 20 + 1, WIDTH // 20 + 1, bands)).astype("float32")
    large = cv2.resize(noise, (WIDTH, HEIGHT), interpolation=cv2.INTER_CUBIC).reshape(HEIGHT, WIDTH, bands)
    most = np.iinfo(dtype).max if dtype != "float32" else 1
    return (np.clip(large, 0, 1) * most).astype(dtype)


@pytest.fixture(params=["in memory", "in parts"])
def way(request, monkeypatch) -> str:
    """Large images are read in parts. The result has to be the same."""
    if request.param == "in parts":
        monkeypatch.setattr(pictures, "WHOLE", 200_000)
        monkeypatch.setattr(_look, "BLOCK", 512)
    return request.param


def put_together(sizes: pictures.Sizes, level: int) -> np.ndarray:
    width, height = sizes.shape(level)
    tiles = [
        [decode(pictures.tile(sizes, level, x, y, channel=None, low=None, high=None)) for x in range(-(-width // 512))]
        for y in range(-(-height // 512))
    ]
    if any(each.shape[-1] == 4 for row in tiles for each in row):  # the others have no gaps
        full = [np.full((*each.shape[:2], 1), 255, "uint8") for row in tiles for each in row]
        tiles = [[np.dstack([each, full.pop(0)])[..., :4] for each in row] for row in tiles]
    return np.concatenate([np.concatenate(row, axis=1) for row in tiles], axis=0)


def test_tiles_make_up_the_image(way: str, tmp_path: Path) -> None:
    pixels = smooth(3)
    sizes = pictures.Sizes(stored(Image, pixels, tmp_path))
    assert (sizes.first > 0) == (way == "in parts") and sizes.levels >= 3
    assert np.array_equal(put_together(sizes, 0), pixels)  # without any loss
    half = pixels.reshape(HEIGHT // 2, 2, WIDTH // 2, 2, 3).mean(axis=(1, 3))
    small = put_together(sizes, 1)
    assert small.shape == (HEIGHT // 2, WIDTH // 2, 3) and np.abs(small - half).mean() < 2


def test_labels_keep_their_colours_and_have_outlines(way: str, tmp_path: Path) -> None:
    labels = np.zeros((HEIGHT, WIDTH), "uint16")
    labels[450:600, 480:560] = 300  # across the seam of two tiles, and of four
    labels[10:20, 10:20] = 7
    sizes = pictures.Sizes(stored(Labels, labels, tmp_path))
    painted = put_together(sizes, 0)
    assert np.array_equal(painted, pictures.paint_labels(labels))
    inside, outside = painted[450:600, 480:560], painted[labels == 0]
    assert len(np.unique(inside[..., :3].reshape(-1, 3), axis=0)) == 1 and not outside.any()
    assert (inside[1:-1, 1:-1, 3] == 100).all() and (inside[0, :, 3] == 255).all() and (inside[:, -1, 3] == 255).all()
    assert not np.array_equal(painted[15, 15, :3], painted[500, 500, :3])
    small = put_together(sizes, 1)
    assert small.shape == (HEIGHT // 2, WIDTH // 2, 4) and small[250, 260, 3] > 0


def test_classes_decide_the_colours_of_labels(way: str, tmp_path: Path) -> None:
    """Objects 1 and 2 are plants of the crop, 3 to 5 are weeds."""
    labels = np.zeros((HEIGHT, WIDTH), "uint8")
    for number, left in enumerate((20, 200, 480, 700, 900), start=1):
        labels[40:140, left : left + 90] = number
    classes = {"crop": 2, "stone": 0, "weed": 3}
    sizes = pictures.Sizes(stored(Labels, labels, tmp_path, classes=classes))
    about = pictures.describe(sizes)["classes"]
    assert [(each["name"], each["objects"]) for each in about] == list(classes.items())
    yellow, blue, orange = (tuple(each["colour"]) for each in about)
    assert (yellow, blue, orange) == (COLOURS["yellow"], COLOURS["blue"], COLOURS["orange"])
    for level in (0, 1):
        painted = put_together(sizes, level)
        for number, left in enumerate((20, 200, 480, 700, 900), start=1):
            inside = painted[50 >> level : 130 >> level, (left + 10) >> level : (left + 80) >> level]
            assert (inside[..., :3] == (yellow if number < 3 else orange)).all() and (inside[..., 3] == 100).all()
        assert not painted[200 >> level :].any()
    hidden = decode(pictures.tile(sizes, 0, 0, 0, hide=[1]))
    assert not hidden[:, :300].any() and hidden[90, 500, 3] == 100
    small = decode(pictures.preview(sizes, 325))
    assert tuple(small[20, 15]) == (*yellow, 170) and tuple(small[20, 235]) == (*orange, 170)


def test_a_single_class_shows_where_each_object_ends(tmp_path: Path) -> None:
    labels = np.repeat(np.arange(1, 9, dtype="uint8"), 10)[None].repeat(20, axis=0)
    sizes = pictures.Sizes(stored(Labels, labels, tmp_path, classes={"tree": 8}))
    assert pictures.describe(sizes)["classes"] == []
    assert len(np.unique(decode(pictures.tile(sizes, 0, 0, 0))[..., :3].reshape(-1, 3), axis=0)) > 3


def test_every_class_has_a_colour(tmp_path: Path) -> None:
    """Land cover can have more classes than there are colours."""
    count = len(CLASSES) + 5
    labels = np.repeat(np.arange(1, count + 1, dtype="uint8"), 3)[None].repeat(20, axis=0)
    classes = {f"class {number}": 1 for number in range(count)}
    sizes = pictures.Sizes(stored(Labels, labels, tmp_path, classes=classes))
    colours = [tuple(each["colour"]) for each in pictures.describe(sizes)["classes"]]
    assert len(set(colours)) == len(CLASSES) and set(colours[-6:]) == {OTHER}
    painted = decode(pictures.tile(sizes, 0, 0, 0))[10, 1::3]
    assert [tuple(each) for each in painted[:, :3]] == colours


def test_dim_images_are_shown_bright(tmp_path: Path) -> None:
    pixels = np.full((HEIGHT, WIDTH), 500, "uint16")
    pixels[100:300, 100:300] = 900
    pixels[5, 5] = 65535  # one hot pixel
    sizes = pictures.Sizes(stored(Image, pixels, tmp_path, band_names=("DAPI",)))
    about = pictures.describe(sizes)
    (channel,) = about["channels"]
    assert (about["width"], about["height"], about["colour"], channel["name"]) == (WIDTH, HEIGHT, False, "DAPI")
    assert (channel["low"], channel["high"], channel["most"]) == (500, 900, 65535)
    assert sum(channel["counts"]) == WIDTH * HEIGHT
    painted = decode(pictures.tile(sizes, 0, 0, 0, channel=None, low=None, high=None))
    assert painted[200, 200] == 255 and painted[400, 400] == 0
    painted = decode(pictures.tile(sizes, 0, 0, 0, channel=0, low=0.0, high=900.0))
    assert painted[400, 400] == int((500 / 900) ** 0.7 * 255)


def test_every_tile_has_the_brightness_of_the_whole_image(way: str, tmp_path: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(pictures, "shown_range", lambda pixels: calls.append(pixels.shape) or (100.0, 200.0))
    sizes = pictures.Sizes(stored(Image, np.full((HEIGHT, WIDTH), 200, "uint16"), tmp_path))
    pictures.describe(sizes)
    assert (put_together(sizes, 0) == 255).all() and len(calls) == 1  # it takes longer than the tile itself


def test_large_labels_are_shown_without_reading_all_of_them(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(pictures, "WHOLE", 200_000)
    monkeypatch.setattr(pictures, "reduced", lambda *_: pytest.fail("read everything"))
    labels = np.ones((HEIGHT, WIDTH), "uint16")
    sizes = pictures.Sizes(stored(Labels, labels, tmp_path))
    assert pictures.describe(sizes)["channels"] == []
    assert np.array_equal(put_together(sizes, 0), pictures.paint_labels(labels))


def test_channels_one_by_one(tmp_path: Path) -> None:
    pixels = smooth(5, "uint16")
    sizes = pictures.Sizes(stored(Image, pixels, tmp_path, band_names=tuple("abcde")))
    assert [channel["name"] for channel in pictures.describe(sizes)["channels"]] == list("abcde")
    painted = decode(pictures.tile(sizes, 0, 1, 0, channel=3, low=0.0, high=65535.0))
    expected = (pixels[:512, 512:1024, 3].astype("float32") / 65535) ** 0.7 * 255
    assert np.abs(painted - expected).max() <= 1.5


def test_red_green_and_blue_are_found_by_name(tmp_path: Path) -> None:
    """Cameras for plants often have blue first."""
    pixels = smooth(5)
    names = ("Blue", "Green", "Red", "NIR", "RedEdge")
    sizes = pictures.Sizes(stored(Image, pixels, tmp_path, band_names=names))
    painted = decode(pictures.tile(sizes, 0, 0, 0, channel=None, low=None, high=None))
    assert np.array_equal(painted, pixels[:512, :512, [2, 1, 0]])


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32"])
def test_pixels_outside_a_map_are_transparent(way: str, dtype: str, tmp_path: Path) -> None:
    pixels, seen = smooth(3, dtype), np.zeros((HEIGHT, WIDTH), bool)
    pixels[...] = np.iinfo(dtype).max if dtype != "float32" else 1  # white, apart from a black stripe
    pixels[300:310] = 0
    seen[101:601, 203:1203] = True
    seen[RANDOM.random(seen.shape) < 0.002] = False  # a few pixels are missing here and there
    sizes = pictures.Sizes(stored(Image, pixels, tmp_path, valid=seen))
    assert pictures.describe(sizes)["gaps"]
    painted = decode(pictures.tile(sizes, 0, 0, 0, channel=None, low=None, high=None))
    assert painted.shape == (512, 512, 4) and np.array_equal(painted[..., 3], seen[:512, :512] * 255)
    for level in range(1, sizes.levels):
        small = put_together(sizes, level)
        there, step = small[..., 3] > 0, 2**level
        # The edge is at most one pixel off, missing pixels don't become holes, and nothing gets darker.
        top, left, bottom, right = 101 // step, 203 // step, 601 // step, 1203 // step
        assert there[top + 1 : bottom, left + 1 : right].mean() > 0.999
        there[top : bottom + 1, left : right + 1] = False
        assert not there.any()
        for rows in (slice(top + 2, 290 // step), slice(320 // step + 1, bottom - 1)):
            assert small[rows, left + 2 : right - 1, :3].min() > 240
    kind, _ = answer = pictures.preview(sizes, 300)
    assert kind == "image/webp" and decode(answer)[50, 100, 3] == 255 and decode(answer)[10, 10, 3] == 0


def test_smaller_copies_in_the_file_are_used(tmp_path: Path, monkeypatch) -> None:
    """Large maps often have them. They are found at once, and the whole file doesn't have to be read."""
    monkeypatch.setattr(pictures, "WHOLE", 200_000)
    monkeypatch.setattr(_look, "halved", lambda *_, **__: pytest.fail("made it smaller"))
    pixels = np.dstack([smooth(3), np.full((HEIGHT, WIDTH), 255, "uint8")])
    pixels[:, :300, 3] = 0
    with tifffile.TiffWriter(tmp_path / "map.tif") as file:
        for step in (1, 2, 4):
            some = pixels[::step, ::step].copy()
            some[..., :3] = 60 * step  # so that they can be told apart
            options = {"tile": (128, 128), "extrasamples": ["unassalpha"], "metadata": None}
            file.write(some, photometric="rgb", subfiletype=int(step > 1), **options)
    sizes = pictures.Sizes(Image.open(tmp_path / "map.tif"))
    assert sizes.first == 2
    for level in (0, 1, 2):
        painted = put_together(sizes, level)
        assert painted.shape[:2] == sizes.shape(level)[::-1]
        assert np.abs(painted[painted[..., 3] > 0][:, 0].astype(int) - 60 * 2**level).max() < 12
        assert painted[-1, -1, 3] == 255 and painted[5, 5, 3] == 0
    (tmp_path / "map.tif").rename(tmp_path / "moved.tif")


@pytest.mark.parametrize("dtype", ["uint8", "uint16"])
@pytest.mark.parametrize("bands", [1, 3, 5])
def test_the_quick_way_to_make_photos_smaller_gives_the_same(dtype: str, bands: int) -> None:
    pixels = RANDOM.integers(0, np.iinfo(dtype).max, (600, 850, bands), dtype, endpoint=True)
    assert np.array_equal(_look.halved(pixels, None)[0], smaller.halved(pixels)[0])


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32"])
def test_preview(tmp_path: Path, dtype: str) -> None:
    pixels = smooth(1, dtype)
    sizes = pictures.Sizes(stored(Image, pixels, tmp_path))
    assert not pictures.describe(sizes)["gaps"]
    kind, _ = answer = pictures.preview(sizes, 400)
    assert kind == "image/jpeg" and decode(answer).shape == (215, 400)
    labels = pictures.Sizes(stored(Labels, (pixels > np.nanmedian(pixels)).astype("uint8"), tmp_path))
    kind, _ = answer = pictures.preview(labels, 400)
    assert kind == "image/png" and decode(answer).shape == (215, 400, 4)


def test_a_part_of_an_image_is_shown_closely(way: str, tmp_path: Path) -> None:
    pixels = smooth(3)
    sizes = pictures.Sizes(stored(Image, pixels, tmp_path))
    found = decode(pictures.preview(sizes, 2000, (0.5, 0, 1, 0.5)))  # more than 512 pixels wide
    expected = pixels[: HEIGHT // 2, WIDTH // 2 :]
    assert found.shape == expected.shape and np.abs(found.astype(int) - expected).mean() < 3  # it is a JPEG
    small = decode(pictures.preview(sizes, 200, (0.5, 0, 1, 0.5)))
    assert small.shape[:2] == (108, 200)
    assert np.abs(small - cv2.resize(expected, (200, 108), interpolation=cv2.INTER_AREA).astype(float)).mean() < 5
    assert decode(pictures.preview(sizes, 200, (0.999, 0.999, 1, 1))).shape == (1, 2, 3)  # never nothing


def test_a_part_with_gaps_and_a_part_of_labels(way: str, tmp_path: Path) -> None:
    seen = np.ones((HEIGHT, WIDTH), bool)
    seen[:, :650] = False
    image = pictures.Sizes(stored(Image, smooth(3), tmp_path, valid=seen))
    kind, _ = answer = pictures.preview(image, 1000, (0.25, 0.25, 0.75, 0.75))
    assert kind == "image/webp" and (decode(answer)[..., 3] == 255 * seen[175:525, 325:975]).all()
    labels = np.zeros((HEIGHT, WIDTH), "uint16")
    labels[300:400, 600:800] = 7
    (tmp_path / "labels").mkdir()
    marked = pictures.Sizes(stored(Labels, labels, tmp_path / "labels"))
    found = decode(pictures.preview(marked, 1000, (0.25, 0.25, 0.75, 0.75)))
    assert np.array_equal(found[..., 3] > 0, labels[175:525, 325:975] > 0)


def test_small_images_arent_made_larger(tmp_path: Path) -> None:
    sizes = pictures.Sizes(stored(Image, np.arange(12, dtype="uint8").reshape(3, 4), tmp_path))
    assert sizes.levels == 1 and decode(pictures.preview(sizes, 400)).shape == (3, 4)


def test_the_users_file_isnt_kept_open(way: str, tmp_path: Path) -> None:
    raster = stored(Image, smooth(3), tmp_path)
    sizes = pictures.Sizes(raster)
    pictures.tile(sizes, 0, 0, 0, channel=None, low=None, high=None)
    raster.path.rename(tmp_path / "moved.tif")  # Windows refuses this while a file is open


# --- pictures of files ---


def test_thumbnails(tmp_path: Path) -> None:
    colours = smooth(3)
    turned = Pillow.fromarray(colours)
    exif = turned.getexif()
    exif[0x0112] = 6  # the camera was held upright
    turned.save(tmp_path / "a.jpg", exif=exif)
    turned.save(tmp_path / "b.png")
    Pillow.fromarray(smooth(1, "uint16")[..., 0]).save(tmp_path / "c.png")
    tifffile.imwrite(tmp_path / "d.tif", smooth(1, "uint16")[..., 0])
    tifffile.imwrite(tmp_path / "e.tif", colours, photometric="rgb", rowsperstrip=8)
    shapes = {name: decode(pictures.thumbnail(tmp_path / name, 200)).shape[:2] for name in
              ("a.jpg", "b.png", "c.png", "d.tif", "e.tif")}  # fmt: skip
    assert shapes.pop("a.jpg") == (200, 108) and set(shapes.values()) == {(108, 200)}


def test_thumbnails_of_maps(tmp_path: Path, monkeypatch) -> None:
    """They come from the smallest copy inside the file that is large enough, and empty parts are transparent."""
    down, across = np.mgrid[:HEIGHT, :WIDTH]
    colours = np.dstack([across // 6, down // 3, 255 - across // 6, np.where(across < 650, 0, 255)]).astype("uint8")
    seen: list = []
    options = {"photometric": "rgb", "extrasamples": ["unassalpha"], "metadata": None, "tile": (256, 256)}
    with tifffile.TiffWriter(tmp_path / "map.tif") as out:
        out.write(colours, **options)
        for step in (2, 4, 8):
            out.write(colours[::step, ::step], subfiletype=1, **options)
    with tifffile.TiffWriter(tmp_path / "inner.tif") as out:  # microscopes keep the copies one step further inside
        out.write(colours, subifds=2, **options)
        for step in (2, 4):
            out.write(colours[::step, ::step], subfiletype=1, **options)
    original = pictures.rasterio.open
    monkeypatch.setattr(pictures.rasterio, "open", lambda path: seen.append(original(path)) or seen[-1])
    # A number, because maps can have more than 2 GB, and there GDAL can't find a place in a file on Windows.
    assert pictures._small_page(tmp_path / "map.tif", 200) == "3"
    assert pictures._small_page(tmp_path / "map.tif", 2000) == "1"
    expected = cv2.resize(colours[..., :3], (200, 108), interpolation=cv2.INTER_AREA).astype(float)
    for name in ("map.tif", "inner.tif"):
        found = decode(pictures.thumbnail(tmp_path / name, 200))
        assert found.shape == (108, 200, 4) and seen[-1].width == WIDTH // 4
        assert not found[:, :95, 3].any() and (found[:, 105:, 3] == 255).all()
        assert np.abs(found[:, 105:, :3] - expected[:, 105:]).max() < 10


def test_a_damaged_file_is_explained(tmp_path: Path) -> None:
    from nodoscope.view.process import explain

    (tmp_path / "bad.tif").write_bytes(b"II*\0 not an image")
    with pytest.raises(Exception) as caught:
        Viewer().do_thumbnail(str(tmp_path / "bad.tif"), 100)
    assert "can't be shown" in explain(caught.value)["message"]
    with pytest.raises(FileNotFoundError) as gone:
        Viewer().do_thumbnail(str(tmp_path / "gone.jpg"), 100)
    assert "isn't there any more" in explain(gone.value)["message"]
