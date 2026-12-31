"""Images and labels: pixels, meaning, tiles and large results."""

from __future__ import annotations

import json

import numpy as np
import pytest
from PIL import Image as Pillow

import nodoscope_sdk.raster
from nodoscope_sdk import Context, Image, Labels, NodeError, PixelSize, RasterInfo
from nodoscope_sdk.context import set_current
from nodoscope_sdk.smaller import halved
from nodoscope_sdk.tiff import TiffWriter


@pytest.fixture(autouse=True)
def folder(tmp_path):
    set_current(Context(tmp_path, send=lambda *a, **k: None))
    yield tmp_path
    set_current(None)


def ramp(height: int, width: int) -> np.ndarray:
    return np.arange(height * width, dtype="uint32").reshape(height, width)


def test_like_takes_over_the_meaning_but_not_the_pixels(folder) -> None:
    size = PixelSize.of(0.65, "um")
    image = Image(
        np.zeros((40, 60, 3), "uint8"), pixel_size=size, band_names=("red", "green", "blue"), name="cells.tif"
    )
    mask = Labels(np.ones((40, 60), bool), like=image)
    assert (mask.pixel_size, mask.name, mask.bands, mask.info.band_names) == (size, "cells.tif", 1, ())
    assert mask.dtype == np.uint8
    with pytest.raises(ValueError, match="modelled on is 60 x 40"):
        Image(np.zeros((40, 59)), like=image)


@pytest.mark.parametrize("in_memory", [True, False])
def test_reading_windows_and_bands(folder, in_memory: bool) -> None:
    pixels = np.random.default_rng(0).integers(0, 65535, (600, 700, 3), "uint16")
    image = Image(pixels)
    if not in_memory:
        image = Image.open(image.save(folder, "x"))
    assert np.array_equal(image.read(), pixels)
    assert np.array_equal(image.read((500, 400, 200, 150), band=2), pixels[400:550, 500:700, 2])
    for window in [(-1, 0, 5, 5), (0, 0, 701, 5), (0, 0, 0, 5)]:
        with pytest.raises(ValueError, match="isn't inside"):
            image.read(window)
    with pytest.raises(IndexError):
        image.read(band=7)
    with pytest.raises(IndexError, match="no band 1"):
        Image(pixels[..., 0]).read(band=1)


SIZES = [(1000, 1500), (333, 77), (1, 5000), (1024, 1024), (1025, 1024)]
SPLITS = [(512, 0), (256, 64), (1024, 100), (100, 75)]


@pytest.mark.parametrize(
    ("height", "width", "size", "overlap"),
    [*((h, w, s, o) for h, w in SIZES for s, o in SPLITS), (60, 70, 20, 19), (3, 3, 2, 1)],
)
def test_every_pixel_is_in_one_core(height: int, width: int, size: int, overlap: int) -> None:
    image = Image(np.zeros((height, width), "uint8"))
    seen = np.zeros((height, width), "uint8")
    for tile in image.tiles(size, overlap):
        assert (tile.width, tile.height) == (min(size, width), min(size, height))
        left, top, core_width, core_height = tile.core
        seen[top : top + core_height, left : left + core_width] += 1
        # The core keeps half of the overlap as distance from every edge that isn't the edge of the image.
        assert left == 0 or left - tile.left >= min(overlap, width - 1) // 2
        assert left + core_width == width or tile.left + tile.width - left - core_width >= min(overlap, width - 1) // 2
        assert tile.cut(image.read(tile)).shape == (core_height, core_width)
    assert (seen == 1).all()


def test_writing_in_tiles_equals_writing_at_once(folder) -> None:
    pixels = ramp(1300, 900)
    image = Image(pixels, pixel_size=PixelSize.of(2, "cm"))
    with Image.writer(like=image, dtype="float32") as out:
        for tile in image.tiles(400, 50):
            out.write(tile, image.read(tile) * 0.5)
    assert out.result.pixel_size == image.pixel_size
    assert np.array_equal(out.result.read(), (pixels * 0.5).astype("float32"))
    with Labels.writer(like=image, dtype="uint16", bands=1) as second:  # a second file, not the first one again
        second.write((0, 0), np.ones((1300, 900)))
    assert second.result.path != out.result.path and isinstance(second.result, Labels)


def test_labels_are_small_whole_numbers() -> None:
    assert Labels(np.array([[0, 255]])).dtype == np.uint8
    assert Labels(np.array([[0, 256]])).dtype == np.uint16
    assert Labels(np.array([[0, 70_000]])).dtype == np.uint32
    with pytest.raises(TypeError, match="whole numbers"):
        Labels(np.zeros((2, 2)))
    with pytest.raises(ValueError, match="negative"):
        Labels(np.array([[-1, 0]]))


def test_labels_know_how_many_objects_there_are(folder) -> None:
    pixels = np.array([[0, 1, 1], [5, 0, 70_000]])
    labels = Labels(pixels)
    labels.save(folder, "first")
    assert labels.info.objects == 3
    huge = Labels(np.array([[2**31, 0, 7]]))
    huge.save(folder, "second")
    assert huge.info.objects == 2
    # Whatever is made from them has another number, until somebody says or counts it.
    assert Labels(pixels, like=labels).info.objects is None
    assert Image(pixels, like=labels).info.objects is None
    assert labels.info.part(0, 0, 2, 1).objects is labels.info.resized(6, 4).objects is None
    for given in ({}, {"objects": 2}):
        with Labels.writer(like=labels, **given) as out:
            out.write((0, 0), pixels)
        assert out.result.info.objects == given.get("objects")


def test_labels_can_say_of_which_class_each_object_is(folder) -> None:
    """The objects of the first class have the lowest numbers, so one number for each class is enough."""
    pixels = np.array([[1, 1, 0], [2, 3, 4]])
    classes = {"crop": 2, "stone": 0, "weed": 2}
    labels = Labels(pixels, classes=classes)
    assert labels.classes == ("crop", "stone", "weed") and labels.info.objects == 4
    assert labels.class_of(pixels).tolist() == [[1, 1, 0], [1, 3, 3]]
    with Labels.writer(like=labels, classes=classes) as out:
        out.write((0, 0), pixels)
    assert out.result.info.classes == labels.info.classes and out.result.info.objects == 4
    again = Labels.open(labels.save(folder, "a"), RasterInfo.from_json(json.loads(json.dumps(labels.info.to_json()))))
    assert again.info == labels.info and again.classes == labels.classes
    # New pixels can be anything, until somebody says it.
    assert Labels(pixels, like=labels).classes == labels.info.part(0, 0, 2, 1).classes == ()
    assert not Labels(pixels).class_of([0]).any()
    with pytest.raises(ValueError, match="number 4, but the classes have 3"):
        Labels(pixels, classes={"crop": 3})


def test_a_description_from_a_newer_app() -> None:
    """A pack keeps its version of this package, so the app may know more than it does."""
    info = RasterInfo(100, 80, pixel_size=PixelSize.of(5, "cm"))
    assert RasterInfo.from_json({**info.to_json(), "something_new": 3}) == info


def test_parts_and_other_pixel_sizes_keep_their_place() -> None:
    info = RasterInfo(100, 80, pixel_size=PixelSize.of(5, "cm"), transform=(0.05, 0, 500, 0, -0.05, 900))
    part = info.part(20, 10, 30, 40)
    assert part.transform == pytest.approx((0.05, 0, 501, 0, -0.05, 899.5))
    half = info.resized(50, 40)
    assert half.pixel_size.value() == pytest.approx((10, 10))
    assert half.transform == pytest.approx((0.1, 0, 500, 0, -0.1, 900))
    assert RasterInfo.from_json(half.to_json()) == half


def test_png_and_jpeg(folder) -> None:
    pixels = np.random.default_rng(0).integers(0, 255, (30, 50, 3), "uint8")
    Pillow.fromarray(pixels).save(folder / "colour.png")
    Pillow.fromarray((pixels[..., 0].astype("uint16")) * 200).save(folder / "deep.png")
    Pillow.fromarray(pixels).quantize(8).save(folder / "palette.png")
    turned = Pillow.fromarray(pixels)
    exif = Pillow.Exif()
    exif[274] = 6  # the camera was held upright
    turned.save(folder / "turned.jpg", exif=exif)
    assert np.array_equal(Image.open(folder / "colour.png").read(), pixels)
    deep = Image.open(folder / "deep.png")
    assert deep.dtype == np.uint16 and deep.read((3, 4, 5, 6)).shape == (6, 5)
    assert Image.open(folder / "palette.png").bands == 3
    assert (Image.open(folder / "turned.jpg").width, Image.open(folder / "turned.jpg").height) == (30, 50)


def test_a_huge_image_is_never_loaded_at_once(folder, monkeypatch) -> None:
    monkeypatch.setattr(nodoscope_sdk.raster, "MOST_AT_ONCE", 1000)
    image = Image(np.zeros((40, 40), "uint8"))
    with pytest.raises(NodeError, match="too large to load at once") as error:
        image.read()
    assert "tiles" in error.value.hint
    assert image.read((0, 0, 20, 20)).size == 400


def test_pixel_size() -> None:
    assert str(PixelSize.of(0.65, "um")) == "0.65 µm"
    assert str(PixelSize.of(2, "cm", 3)) == "2 × 3 cm"
    written = {0.0159243: "1.592 cm", 0.3: "0.3 m", 0.1: "0.1 m", 0.004: "4 mm", 10: "10 m", 0.00065: "650 µm"}
    assert {size: str(PixelSize(size, size)) for size in written} == written
    for bad in [0, -1, float("nan"), float("inf")]:
        with pytest.raises(ValueError):
            PixelSize.of(bad, "m")
    with pytest.raises(ValueError, match="Unknown unit"):
        PixelSize.of(1, "inch")


def test_another_meaning_without_new_pixels(tmp_path) -> None:
    Image(np.arange(6, dtype="uint8").reshape(2, 3)).save(tmp_path, "a")
    image = Image.open(tmp_path / "a.tif")
    scaled = image.with_info(pixel_size=PixelSize.of(2, "cm"))
    assert image.pixel_size is None and str(scaled.pixel_size) == "2 cm"
    assert scaled.path == image.path and scaled.read().tolist() == image.read().tolist()
    assert not (tmp_path / "b.tif").exists() and scaled.save(tmp_path, "b") == image.path
    for wrong in ("width", "mask_band", "valid_pixels"):
        with pytest.raises(TypeError, match=f"{wrong} can't change"):
            image.with_info(**{wrong: 1})


# --- pixels without data ---

PIXELS = np.random.default_rng(1).integers(1, 200, (700, 600, 3), "uint8")
VALID = np.hypot(*np.mgrid[-350:350, -300:300]) < 260


def with_gaps(kind: str, folder) -> Image:
    """The same image from memory, and from files that say in different ways where there is no data."""
    dtype = "float32" if kind in ("nan", "nodata in decimals") else "uint8"
    pixels = np.where(VALID[..., None], PIXELS, 0).astype(dtype)
    if kind == "in memory":
        return Image(PIXELS, valid=VALID)
    if kind == "written":
        with Image.writer(RasterInfo(600, 700, 3), masked=True) as out:
            out.write((0, 0), PIXELS[:300], VALID[:300])
            out.write((0, 300), PIXELS[300:], VALID[300:])
        return out.result
    if kind == "png":
        Pillow.fromarray(np.dstack([PIXELS, VALID * np.uint8(255)])).save(folder / "a.png")
        return Image.open(folder / "a.png")
    info = {"nodata": 0.0}
    if kind == "mask in front":
        pixels, info = np.dstack([VALID * np.uint8(7), PIXELS]), {"mask_band": 0}
    elif kind != "nodata":
        pixels[~VALID] = np.nan if kind == "nan" else -9999
        info = {} if kind == "nan" else {"nodata": -9999.0}
    file = TiffWriter(folder / "a.tif", 600, 700, pixels.shape[2], dtype)
    file.write(0, 0, pixels)
    file.close()
    return Image.open(folder / "a.tif", RasterInfo(600, 700, 3, dtype, **info))


KINDS = ["in memory", "written", "png", "nodata", "mask in front", "nan", "nodata in decimals"]


@pytest.mark.parametrize("kind", KINDS)
def test_all_ways_to_say_no_data_look_alike(kind: str, folder) -> None:
    image = with_gaps(kind, folder)
    assert image.masked and image.bands == 3 and image.read().shape == (700, 600, 3)
    nothing = np.nan if image.dtype.kind == "f" else 0
    expected = np.where(VALID[..., None], PIXELS, nothing).astype(image.dtype)
    for window in (None, (100, 50, 300, 260), (0, 0, 40, 40), (250, 300, 90, 80)):
        left, top, width, height = window or (0, 0, 600, 700)
        place = slice(top, top + height), slice(left, left + width)
        pixels, valid = image.look(window)
        np.testing.assert_array_equal(pixels, expected[place])
        assert (valid is None) == VALID[place].all()
        np.testing.assert_array_equal(np.ones((height, width), bool) if valid is None else valid, VALID[place])
        np.testing.assert_array_equal(image.valid(window), VALID[place])
        np.testing.assert_array_equal(image.read(window, band=1), expected[place][..., 1])


@pytest.mark.parametrize("kind", KINDS)
def test_results_have_the_same_gaps_as_the_image(kind: str, folder) -> None:
    image = with_gaps(kind, folder)
    ones = np.ones((700, 600), "uint16")
    with Image.writer(like=image, dtype="uint16", bands=1) as out:
        out.write((0, 0), ones[:500])
        out.write((0, 500), ones[500:])
    for result in (Image(ones, like=image), out.result):
        opened = Image.open(result.save(folder, "again"), result.info)
        np.testing.assert_array_equal(opened.read(), VALID.astype(int))
        np.testing.assert_array_equal(opened.valid(), VALID)
        assert opened.info.valid_pixels == VALID.sum() and opened.bands == 1
    decimals = Image(ones.astype("float32"), like=image)
    assert np.isnan(decimals.read()[~VALID]).all() and decimals.info.mask_band is None


def test_labels_are_background_where_there_is_no_data(folder) -> None:
    image = with_gaps("in memory", folder)
    labels = Labels(np.ones((700, 600), "uint8"), like=image)
    np.testing.assert_array_equal(labels.read(), VALID)
    assert labels.info.mask_band is None and labels.info.valid_pixels == VALID.sum() and not labels.masked


def test_other_programs_see_the_gaps(folder) -> None:
    path = with_gaps("in memory", folder).save(folder, "a")
    with Pillow.open(path) as picture:
        assert picture.mode == "RGBA"
        np.testing.assert_array_equal(np.asarray(picture)[..., 3], VALID * 255)
    found = Image.open(path)
    assert found.info.mask_band == 3 and found.bands == 3


def test_a_number_that_was_counted_stays(folder) -> None:
    """Black pixels have no colour index, but they were photographed, so they belong to the area."""
    counted = Image(PIXELS[..., 0], valid=VALID)
    index = np.full((700, 600), np.nan, "float32")
    index[300, 300] = 1
    with Image.writer(like=counted, dtype="float32") as out:
        out.write((0, 0), index)
    for result in (Image(index, like=counted), out.result):
        assert result.info.valid_pixels == VALID.sum() and np.isfinite(result.read()).sum() == 1
        assert Labels(np.zeros((700, 600), "uint8"), like=result).info.valid_pixels == VALID.sum()


def test_images_without_gaps_have_no_mask(folder) -> None:
    whole = Image(PIXELS, valid=np.ones((700, 600), bool))
    assert not whole.masked and whole.info.mask_band is None and whole.info.valid_pixels == 700 * 600
    assert whole.valid().all() and whole.look()[1] is None
    with pytest.raises(ValueError, match="one value for each pixel"):
        Image(PIXELS, valid=VALID[:5])
    with pytest.raises(ValueError, match="masked=True"), Image.writer(like=whole) as out:
        out.write((0, 0), PIXELS, VALID)


def test_smaller_copies_in_the_file(folder) -> None:
    import tifffile

    half = PIXELS[::2, ::2]
    with tifffile.TiffWriter(folder / "map.tif") as file:
        for number, pixels in enumerate((PIXELS, half, half[::2, ::2])):
            file.write(pixels, photometric="rgb", tile=(128, 128), subfiletype=int(number > 0), metadata=None)
    image = Image.open(folder / "map.tif").with_info(pixel_size=PixelSize.of(2, "cm"))
    one, two = image.smaller()
    assert (one.width, one.height, two.width, two.height) == (300, 350, 150, 175)
    assert two.pixel_size.value() == pytest.approx((8, 8))
    np.testing.assert_array_equal(one.read((10, 20, 30, 40)), half[20:60, 10:40])
    np.testing.assert_array_equal(image.read(), PIXELS)
    assert Image(PIXELS).smaller() == []


@pytest.mark.parametrize("way", ["writer", "save"])
def test_large_results_bring_smaller_copies_along(way: str, folder, monkeypatch) -> None:
    pixels, valid = np.tile(PIXELS, (2, 2, 1)), np.tile(VALID, (2, 2))
    results = []
    for large in (10**9, 10**6):
        monkeypatch.setattr(nodoscope_sdk.raster, "LARGE", large)
        image = Image(pixels, valid=valid)
        if way == "save":
            image = Image.open(image.save(folder, f"saved {large}"), image.info)
        else:
            with Image.writer(RasterInfo(1200, 1400, 3), masked=True) as out:
                out.write((0, 0), pixels, valid)
            image = out.result
        results.append(image)
    without, with_copies = results
    assert without.smaller() == []
    (half,) = with_copies.smaller()
    assert (half.width, half.height, half.bands, half.masked) == (600, 700, 3, True)
    small, there = halved(pixels, valid)
    np.testing.assert_array_equal(half.valid(), there)
    np.testing.assert_array_equal(half.read(), np.where(there[..., None], small, 0))
    np.testing.assert_array_equal(with_copies.read(), without.read())


def test_copies_of_labels_hold_only_numbers_of_objects(folder, monkeypatch) -> None:
    monkeypatch.setattr(nodoscope_sdk.raster, "LARGE", 10**6)
    labels = Labels(np.random.default_rng(2).choice([0, 3, 70_000], (1300, 1100)), classes={"a": 3, "b": 69_997})
    (half,) = Labels.open(labels.save(folder, "a"), labels.info).smaller()
    assert isinstance(half, Labels) and np.unique(half.read()).tolist() == [0, 3, 70_000]
    assert half.classes == ("a", "b")


def test_parts_of_a_decimal_image_that_were_never_written_hold_no_data(folder) -> None:
    with Image.writer(RasterInfo(1200, 700, 1, "float32"), masked=True) as out:
        out.write((0, 0), np.zeros((700, 300), "float32"))
    assert out.result.info.valid_pixels == 700 * 300 == out.result.valid().sum()
