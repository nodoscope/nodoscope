"""Scale, channels, smoothing and background."""

from __future__ import annotations

from fractions import Fraction

import cv2
import numpy as np
import pytest
import shapely
from scipy import ndimage
from skimage.color import rgb2lab

from nodoscope.core_nodes import _areas, _channels, _regions
from nodoscope.core_nodes import resize as resizing
from nodoscope.core_nodes import smooth as smoothing
from nodoscope.core_nodes import subtract_background as ground_of
from nodoscope.core_nodes.colour_index import colour_index
from nodoscope.core_nodes.crop import crop
from nodoscope.core_nodes.resize import resize
from nodoscope.core_nodes.select_channel import select_channel
from nodoscope.core_nodes.set_scale import set_scale
from nodoscope.core_nodes.smooth import smooth
from nodoscope.core_nodes.subtract_background import subtract_background
from nodoscope_sdk import Image, NodeError, PixelSize, Regions

RANDOM = np.random.default_rng(0)
COLOURS = RANDOM.integers(0, 256, (90, 130, 3), "uint8")
SEEN = np.hypot(*np.mgrid[-45:45, -65:65]) < 50  # a round map
SEEN[40:44, 60:64] = False
PHOTO = Image(COLOURS, valid=SEEN, band_names=("red", "green", "blue"))


def test_set_scale(call) -> None:
    image = Image(np.zeros((5, 5), "uint8"), name="a.tif")
    scaled = call(set_scale, image, 0.65, "um")
    assert str(scaled.pixel_size) == "0.65 µm" and image.pixel_size is None and not call.warnings
    assert call(set_scale, image, 2, "cm", 3).pixel_size == PixelSize(0.02, 0.03, "cm")
    call(set_scale, scaled, 0.65, "um")
    assert not call.warnings
    call(set_scale, scaled, 0.65, "mm")
    assert call.warnings == ["The file says 0.65 µm per pixel. Now 0.65 mm is used."]


@pytest.mark.parametrize("size", [40, 2048])
def test_select_channel(size: int, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    pixels = PHOTO.read()
    for channel, expected in [("2", 1), ("green", 1), (" Blue ", 2)]:
        found = call(select_channel, PHOTO, channel)
        np.testing.assert_array_equal(found.read(), pixels[..., expected])
        np.testing.assert_array_equal(found.valid(), SEEN)
        assert found.info.band_names == (PHOTO.info.band_names[expected],) and found.bands == 1
    np.testing.assert_array_equal(call(select_channel, PHOTO, "max").read(), pixels.max(2))
    grey = call(select_channel, PHOTO)
    np.testing.assert_allclose(grey.read(), cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY).astype(int), atol=1)
    assert grey.info.valid_pixels == SEEN.sum()


NAMES = ("Blue-444", "Blue", "green_560", "R", "RedEdge-717", "Near infrared", "LWIR")


def test_names_of_channels_are_understood(call) -> None:
    """Cameras, stitching programs and people write them in many ways."""
    assert _channels.places(NAMES) == {"blue": 1, "green": 2, "red": 3, "rededge": 4, "nir": 5, "lwir": 6}
    image = Image(RANDOM.integers(0, 255, (9, 8, 7), "uint16"), band_names=NAMES)
    for channel, expected in [
        ("red", 3),
        ("NIR", 5),
        ("red edge", 4),
        ("RE", 4),
        ("blue-444", 0),
        ("blue", 1),
        ("3", 2),
    ]:
        np.testing.assert_array_equal(call(select_channel, image, channel).read(), image.read(band=expected))
    grey = call(select_channel, image).read()
    np.testing.assert_allclose(grey, image.read()[..., [3, 2, 1]] @ (0.299, 0.587, 0.114), atol=0.51)


def test_the_highest_value_of_channels_that_are_missing_in_places(call) -> None:
    pixels = np.array([[[1, 5], [np.nan, 3], [np.nan, np.nan]]], "float32")
    found = call(select_channel, Image(pixels), "max")
    np.testing.assert_array_equal(found.read(), [[5, 3, np.nan]])


def test_channels_that_do_not_exist(call) -> None:
    for channel in ("4", "0", "DAPI", "-1", "alpha", ""):
        with pytest.raises(NodeError, match="has no channel") as error:
            call(select_channel, PHOTO, channel)
        assert error.value.hint == "It has 1 (red), 2 (green), 3 (blue)."
    with pytest.raises(NodeError, match="isn't a colour photo"):
        call(select_channel, Image(np.zeros((5, 5, 2), "uint8")), "grey")


def test_an_image_with_one_channel_stays_as_it_is(call) -> None:
    image = Image(np.zeros((5, 5), "uint16"), band_names=("DAPI",))
    assert all(call(select_channel, image, channel) is image for channel in ("grey", "1", "max"))


# --- colour index ---

LEAF, SOIL, BLACK = (60, 120, 40), (120, 90, 60), (0, 0, 0)


@pytest.mark.parametrize(
    ("index", "leaf", "soil"),
    [  # worked out by hand from the formulas in the papers
        ("exg", (240 - 60 - 40) / 220, (180 - 120 - 60) / 270),
        ("exgr", (240 - 100) / 220 - (84 - 120) / 220, 0 - (168 - 90) / 270),
        ("gli", 140 / 340, 0),
        ("ngrdi", 60 / 180, -30 / 210),
        ("vari", 60 / 140, -30 / 150),
    ],
)
@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32", "float64"])
def test_colour_index(index: str, leaf: float, soil: float, dtype: str, call) -> None:
    image = Image(np.array([[LEAF, SOIL, BLACK]], dtype), band_names=("red", "green", "blue"), name="plot.jpg")
    found = call(colour_index, image, index)
    assert (found.bands, found.dtype) == (1, "float32") and found.info.band_names == (found.info.band_names[0],)
    np.testing.assert_allclose(found.read(), [[leaf, soil, np.nan]], rtol=1e-6, atol=1e-6)


def test_greenness(call) -> None:
    """The channel a* of CIE Lab as scikit-image makes it, with the other sign. A green plant is above 0."""
    steps = np.arange(0, 256, 5, "uint8")
    pixels = np.stack(np.meshgrid(steps, steps, steps, indexing="ij"), -1).reshape(len(steps), -1, 3)
    found = call(colour_index, Image(pixels[..., ::-1], band_names=("blue", "green", "red")))  # a channel has a name
    assert (found.bands, found.dtype, found.info.band_names) == (1, "float32", ("Greenness",))
    np.testing.assert_allclose(found.read(), -rgb2lab(pixels)[..., 1], atol=0.01)
    grey = Image(np.repeat(np.arange(256, dtype="uint8")[None, :, None], 3, 2), band_names=("red", "green", "blue"))
    np.testing.assert_allclose(call(colour_index, grey).read(), 0, atol=1e-3)
    leaf, soil = call(colour_index, Image(np.array([[LEAF, SOIL]], "uint8"), band_names=grey.info.band_names)).read()[0]
    assert leaf > 30 and soil < -5


def test_greenness_needs_the_colours_of_a_photo(call) -> None:
    """How bright white is isn't known for other numbers, and the result depends on it."""
    image = Image(COLOURS.astype("uint16"), band_names=("red", "green", "blue"), name="field.tif")
    with pytest.raises(NodeError, match=r"needs colours from 0 to 255.*field\.tif has other numbers") as error:
        call(colour_index, image)
    assert "ExG" in error.value.hint


@pytest.mark.parametrize("index", ["lab", "exg"])
def test_a_colour_index_of_a_map(index: str, call, monkeypatch) -> None:
    """Where nothing was photographed there is no value. A black pixel is as green as grey, and has no ratio."""
    monkeypatch.setattr(_areas, "SIZE", 40)
    pixels = np.where(SEEN[..., None], np.maximum(COLOURS, 1), 0).astype("uint8")
    pixels[30, 30] = 0
    image = Image(pixels, valid=SEEN, band_names=("red", "green", "blue"), pixel_size=PixelSize.of(2, "cm"))
    found = call(colour_index, image, index)
    there = SEEN.copy()
    there[30, 30] = index == "lab"
    np.testing.assert_array_equal(np.isfinite(found.read()), there)
    assert found.info.valid_pixels == SEEN.sum() and found.pixel_size == image.pixel_size
    red, green, blue = np.moveaxis(pixels[there].astype(float), 1, 0)
    if index == "lab":
        assert abs(found.read()[30, 30]) < 1e-3
        expected = -rgb2lab(pixels[there])[:, 1]
    else:
        expected = (2 * green - red - blue) / (red + green + blue)
    np.testing.assert_allclose(found.read()[there], expected, atol=0.01 if index == "lab" else 1e-6)


def test_near_infrared(call) -> None:
    names = ("Blue", "Green", "Red", "NIR", "RedEdge")
    image = Image(np.array([[[9, 9, 0.1, 0.5, 0.3], [9, 9, -0.2, 0.1, 0.1]]], "float32"), band_names=names)
    np.testing.assert_allclose(call(colour_index, image, "ndvi").read(), [[0.4 / 0.6, np.nan]], rtol=1e-6)
    np.testing.assert_allclose(call(colour_index, image, "ndre").read(), [[0.2 / 0.8, 0]], atol=1e-6)


def test_values_beyond_the_scale_are_noise(call) -> None:
    """VARI divides by a number that can be close to 0, so a few blue pixels would decide about a threshold."""
    image = Image(np.array([[(10, 90, 99), (90, 10, 99), (10, 20, 200)]], "uint8"), band_names=("red", "green", "blue"))
    np.testing.assert_array_equal(call(colour_index, image, "vari").read(), [[1, -1, np.nan]])


def test_a_channel_that_is_missing_for_an_index(call) -> None:
    photo = Image(COLOURS, band_names=("red", "green", "blue"), name="photo.jpg")
    with pytest.raises(
        NodeError, match=r"NDVI needs near infrared, and photo\.jpg has no channel with this name"
    ) as error:
        call(colour_index, photo, "ndvi")
    assert "It has 1 (red), 2 (green), 3 (blue)." in error.value.hint and "Load images" in error.value.hint
    with pytest.raises(NodeError, match="ExG needs red, green and blue"):
        call(colour_index, Image(COLOURS, name="a.tif"), "exg")


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "int32", "float32", "float64"])
@pytest.mark.parametrize("method", ["gaussian", "median"])
def test_smooth(method: str, dtype: str, call, monkeypatch) -> None:
    pixels = RANDOM.integers(0, 200, (150, 170), "uint8").astype(dtype)
    if method == "gaussian":
        expected = ndimage.gaussian_filter(pixels.astype(float), 2, mode="mirror", truncate=4)
    else:
        expected = ndimage.median_filter(pixels, size=5, mode="nearest")
    for size in (2048, 40):  # in one piece, and in tiles
        monkeypatch.setattr(smoothing, "SIZE", size)
        found = call(smooth, Image(pixels), method, 2)
        assert found.dtype == dtype
        rounding = 0 if method == "median" else 0.501 if dtype[0] != "f" else 0.001
        np.testing.assert_allclose(found.read(), expected, atol=rounding)


def test_large_medians_do_not_depend_on_the_kind_of_number(call) -> None:
    pixels = RANDOM.integers(0, 200, (60, 70, 3), "uint8")
    small = call(smooth, Image(pixels), "median", 4).read()
    np.testing.assert_array_equal(call(smooth, Image(pixels.astype("uint16")), "median", 4).read(), small)


@pytest.mark.parametrize("method", ["gaussian", "median"])
def test_a_real_length_suits_every_pixel_size(method: str, call) -> None:
    """Also of pixels that aren't square."""
    pixels = RANDOM.integers(0, 200, (60, 70), "uint8")
    image = Image(pixels, name="field.tif", pixel_size=PixelSize.of(2, "cm"))
    np.testing.assert_array_equal(call(smooth, image, method, 4, "cm").read(), call(smooth, image, method, 2).read())
    if method == "gaussian":
        expected = ndimage.gaussian_filter(pixels.astype(float), (2, 4), mode="mirror", truncate=4)
    else:
        expected = ndimage.median_filter(pixels, size=(5, 9), mode="nearest")
    flat = image.with_info(pixel_size=PixelSize(0.02, 0.04, "m"))
    np.testing.assert_allclose(call(smooth, flat, method, 8, "cm").read(), expected, atol=0.501)


def test_a_length_that_an_image_does_not_have(call) -> None:
    pixels = np.zeros((60, 70), "uint8")
    cells = Image(pixels, name="cells", pixel_size=PixelSize.of(1, "um"))
    for node, setting in ((smooth, "size"), (subtract_background, "radius")):
        with pytest.raises(NodeError, match="how large a pixel of b is") as error:
            call(node, Image(pixels, name="b"), unit="cm", **{setting: 5})
        assert "Set scale" in error.value.hint and "px as the unit" in error.value.hint
    with pytest.raises(NodeError, match="2 mm are 2,000 pixels of cells, and this method can use up to 200"):
        call(smooth, cells, size=2, unit="mm")
    with pytest.raises(NodeError, match="5 mm are 5,000 pixels, and cells has only 70 × 60"):
        call(subtract_background, cells, 5, "mm")


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32"])
def test_pixels_without_data_do_not_change_their_neighbours(dtype: str, call, monkeypatch) -> None:
    """Compared with the definition: a weighted mean, and a median, of those pixels that are there."""
    pixels = np.where(SEEN, COLOURS[..., 0], 0).astype(dtype)

    def neighbours(reach: int, border: str) -> list[np.ndarray]:
        padded = (np.pad(each.astype(float), reach, mode=border) for each in (pixels, SEEN))
        return [np.lib.stride_tricks.sliding_window_view(each, (2 * reach + 1,) * 2) for each in padded]

    weights = cv2.getGaussianKernel(9, 1) @ cv2.getGaussianKernel(9, 1).T
    around, there = neighbours(4, "reflect")
    blurred = (around * weights).sum((2, 3)) / np.maximum((there * weights).sum((2, 3)), 1e-9)
    around, there = (each.reshape(*SEEN.shape, 25) for each in neighbours(2, "edge"))
    ordered = np.sort(np.where(there > 0, around, np.inf), axis=-1)
    for size in (2048, 40):  # in one piece, and in tiles
        monkeypatch.setattr(smoothing, "SIZE", size)
        found = call(smooth, Image(pixels, valid=SEEN), "gaussian", 1)
        np.testing.assert_array_equal(found.valid(), SEEN)
        np.testing.assert_allclose(found.read()[SEEN], blurred[SEEN], atol=0.51 if dtype != "float32" else 0.001)
        found = call(smooth, Image(pixels, valid=SEEN), "median", 2)
        np.testing.assert_array_equal(found.valid(), SEEN)
        # What is missing is replaced by as many high values as low ones, so the rank can be off a little.
        values, count = found.read()[SEEN], there[SEEN].sum(-1).astype(int)
        middle, slack = (count - 1) / 2, np.where(count < 25, 2, 0)
        low = np.take_along_axis(ordered[SEEN], np.maximum(middle - slack, 0).astype(int)[:, None], 1)[:, 0]
        high = np.take_along_axis(ordered[SEEN], np.minimum(np.ceil(middle) + slack, count - 1).astype(int)[:, None], 1)
        assert ((values >= low) & (values <= high[:, 0])).all()


def test_smooth_keeps_missing_channels_missing(call) -> None:
    pixels = COLOURS.astype("float32")
    pixels[10:20, 10:20, 1] = np.nan  # the other channels are there
    for method in ("gaussian", "median"):
        found = call(smooth, Image(pixels), method, 2).read()
        np.testing.assert_array_equal(np.isnan(found), np.isnan(pixels))


@pytest.mark.parametrize("objects", ["bright", "dark"])
@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32"])
def test_uneven_light_disappears(objects: str, dtype: str, call) -> None:
    y, x = np.mgrid[:300, :400]
    ground = 60 + x / 8 + y / 10
    spots = sum(np.hypot(x - cx, y - cy) < 8 for cx, cy in [(50, 50), (200, 150), (350, 250), (60, 260)])
    pixels = (ground + 40 * spots * (1 if objects == "bright" else -1)).astype(dtype)
    found = call(subtract_background, Image(pixels), 40, objects=objects)
    assert found.dtype == dtype
    scaled = Image(pixels, pixel_size=PixelSize.of(0.5, "um"))
    np.testing.assert_array_equal(call(subtract_background, scaled, 20, "um", objects).read(), found.read())
    values = depth(found.read(), objects)
    np.testing.assert_allclose(values[spots > 0], 40, atol=7)
    assert np.percentile(values[spots == 0], 99) < 6


def depth(found: np.ndarray, objects: str) -> np.ndarray:
    """By how much each pixel differs from the background, which is black behind bright objects and white behind dark
    ones. So a threshold for dark objects works before and after."""
    values = found.astype(float)
    return values if objects == "bright" else (0 if found.dtype.kind == "f" else np.iinfo(found.dtype).max) - values


@pytest.mark.parametrize("objects", ["bright", "dark"])
@pytest.mark.parametrize("dtype", ["uint8", "float32"])
def test_the_background_near_the_edge_of_a_map(objects: str, dtype: str, call) -> None:
    """Without data outside, the rest looks the same as with it."""
    y, x = np.mgrid[:400, :500]
    ground = 80 + x / 10 + y / 10
    spots = sum(np.hypot(x - cx, y - cy) < 8 for cx, cy in [(250, 45), (95, 200), (250, 200), (400, 210)])
    pixels = (ground + 40 * spots * (1 if objects == "bright" else -1)).astype(dtype)
    seen = np.hypot(x - 250, y - 200) < 170
    found = call(subtract_background, Image(pixels, valid=seen), 40, objects=objects)
    np.testing.assert_array_equal(found.valid(), seen)
    values = depth(found.read(), objects)
    np.testing.assert_allclose(values[seen & (spots > 0)], 40, atol=8)
    assert np.percentile(values[seen & (spots == 0)], 99) < 6


@pytest.mark.parametrize("radius", [5, 23, 60])
@pytest.mark.parametrize("dtype", ["uint16", "float32"])
def test_the_background_does_not_depend_on_the_tiles(radius: float, dtype: str, call, monkeypatch) -> None:
    pixels = cv2.GaussianBlur(RANDOM.random((333, 517), "float32") * 60000, (0, 0), 3).astype(dtype)
    seen = np.ones(pixels.shape, bool)
    seen[100:180, 200:330], seen[:, 480:] = False, False
    whole = call(subtract_background, Image(pixels, valid=seen), radius).read()
    assert np.nanmax(whole) > 2000
    monkeypatch.setattr(ground_of, "SIZE", 64)
    monkeypatch.setattr(ground_of, "IN_MEMORY", 1000)  # the small copy is on disk
    found = call(subtract_background, Image(pixels, valid=seen), radius)
    np.testing.assert_allclose(found.read(), whole, atol=1 if dtype == "uint16" else 0.02)
    assert not [path for path in found.path.parent.iterdir() if path != found.path]


# --- larger pixels ---


def slowly_resized(pixels: np.ndarray, seen: np.ndarray, by: Fraction) -> tuple[np.ndarray, np.ndarray]:
    """Each old pixel becomes several equal ones. Then a new pixel holds a whole number of them."""
    fine = [each.repeat(by.denominator, 0).repeat(by.denominator, 1).astype(float) for each in (pixels, seen)]
    high, wide = (max(1, int(length / by + Fraction(1, 2))) for length in seen.shape)
    values, share = np.full((high, wide, 3), np.nan), np.zeros((high, wide))
    for row, column in np.ndindex(high, wide):
        at = tuple(slice(place * by.numerator, (place + 1) * by.numerator) for place in (row, column))
        part, there = fine[0][at], fine[1][at]
        share[row, column] = there.mean()
        if share[row, column] >= 0.5:
            values[row, column] = (part * there[..., None]).sum((0, 1)) / there.sum()
    return values, share >= 0.5


@pytest.mark.parametrize("size", [40, 2048])
@pytest.mark.parametrize("by", [Fraction(3), Fraction(5, 2), Fraction(9, 8), Fraction(200)])
def test_a_larger_pixel_is_the_mean_of_those_it_covers(by: Fraction, size: int, call, monkeypatch) -> None:
    monkeypatch.setattr(resizing, "SIZE", size)
    expected, seen = slowly_resized(COLOURS, SEEN, by)
    found = call(resize, PHOTO, float(by))
    np.testing.assert_array_equal(found.valid(), seen)
    np.testing.assert_array_equal(found.read(), np.floor(np.nan_to_num(expected) + 0.5 + 1e-9))
    assert found.info.valid_pixels == seen.sum() and found.info.band_names == PHOTO.info.band_names
    exact = call(resize, Image(np.where(SEEN[..., None], COLOURS, np.nan).astype("float32")), float(by))
    np.testing.assert_allclose(exact.read(), expected, rtol=1e-5)


def test_large_numbers_and_images_without_gaps_stay_exact(call) -> None:
    for dtype in ("uint16", "uint32"):
        pixels = RANDOM.integers(0, np.iinfo(dtype).max, (60, 60), dtype, endpoint=True)
        found = call(resize, Image(pixels), 2)
        np.testing.assert_array_equal(found.read(), np.floor(pixels.reshape(30, 2, 30, 2).mean((1, 3)) + 0.5))
    assert not found.masked and call(resize, Image(np.full((7, 5), 9, "uint8")), 4).read().tolist() == [[9], [9]]


def test_pixels_of_a_map_get_the_wanted_size_and_stay_in_place(call) -> None:
    place = (0.04, 0.0, 420000.0, 0.0, -0.05, 4580000.0)
    field = Image(COLOURS, name="field", crs="EPSG:32630", transform=place, pixel_size=PixelSize(0.04, 0.05, "m"))
    found = call(resize, field, 10, "cm")
    assert (found.width, found.height, found.name) == (52, 45, "field")
    assert found.info.transform == pytest.approx((0.1, 0, 420000, 0, -0.1, 4580000))
    assert found.info.crs == field.info.crs and str(found.pixel_size) == "0.1 m"
    assert call(resize, field, 4.5, "cm").info.transform[4] == -0.05  # never smaller, not even in one direction
    assert call(resize, field, 5, "cm").height == field.height


def test_pixels_never_become_smaller(call) -> None:
    image = Image(COLOURS, name="a", pixel_size=PixelSize.of(2, "um"))
    assert call(resize, image, 1, "um") is image
    assert call.warnings == ["The pixels of a are larger already (2 µm), so they stay as they are."]
    assert call(resize, image, 2, "um") is image and not call.warnings
    with pytest.raises(NodeError, match="how large a pixel of b is"):
        call(resize, Image(COLOURS, name="b"), 1, "um")
    with pytest.raises(NodeError, match="above 0"):
        call(resize, image, 0)


# --- a part of an image ---


def regions_on(image: Image, *shapes: shapely.Geometry) -> Regions:
    names = [chr(ord("a") + at) for at in range(len(shapes))]
    columns = _regions.described(image.info, names, np.array(shapes), np.ones(len(shapes)), {"kind": np.array(names)})
    return Regions(columns, image, shapes, name="plots")


def test_crop(call, monkeypatch) -> None:
    place = (0.04, 0.0, 420000.0, 0.0, -0.05, 4580000.0)
    field = PHOTO.with_info(crs="EPSG:32630", transform=place, pixel_size=PixelSize(0.04, 0.05, "m"))
    shapes = [shapely.box(30, 20, 50, 40), shapely.box(45, 30, 70, 44), shapely.Point(80, 50).buffer(9)]
    regions = regions_on(field, *shapes)
    inside = np.array(
        [[shapely.union_all(shapes).contains(shapely.Point(x + 0.5, y + 0.5)) for x in range(130)] for y in range(90)]
    )
    part = slice(20, 59), slice(30, 89)
    for size in (16, 2048):
        monkeypatch.setattr("nodoscope.core_nodes.crop.STEP", size)
        found = call(crop, field, regions)
        np.testing.assert_array_equal(found.image.valid(), (SEEN & inside)[part])
        np.testing.assert_array_equal(found.image.read(), (COLOURS * (SEEN & inside)[..., None])[part])
        assert found.image.info.valid_pixels == (SEEN & inside).sum()
        kept = call(crop, field, regions, "keep").image
        np.testing.assert_array_equal(kept.read(), (COLOURS * SEEN[..., None])[part])
    assert found.image.info.transform == pytest.approx((0.04, 0, 420001.2, 0, -0.05, 4579999))
    assert found.image.pixel_size == field.pixel_size and found.image.info.band_names == field.info.band_names


def test_the_regions_come_along(call) -> None:
    regions = regions_on(PHOTO, shapely.box(30, 20, 50, 40), shapely.box(60, 40, 200, 60))  # one goes over the edge
    image, moved = call(crop, PHOTO, regions)
    assert (image.width, image.height) == (100, 40)
    assert moved["region"].tolist() == ["a", "b"] and moved["kind"].tolist() == ["a", "b"]
    assert shapely.bounds(moved.shapes).tolist() == [[0, 0, 20, 20], [30, 20, 170, 40]]
    np.testing.assert_array_equal(np.stack([moved[name] for name in ("left", "top", "right", "bottom")], 1),
                                  shapely.bounds(moved.shapes))  # fmt: skip
    assert moved["x"].tolist() == [10, 100] and moved["area_px"].tolist() == regions["area_px"].tolist()
    assert (moved.raster.width, moved.raster.height) == (100, 40) and moved.name == "plots"
    again = call(crop, image, moved)
    assert again.image.read().tolist() == image.read().tolist()


def test_a_crop_needs_regions_of_the_same_image(call) -> None:
    regions = regions_on(PHOTO, shapely.box(30, 20, 50, 40))
    with pytest.raises(NodeError, match="different images"):
        call(crop, Image(COLOURS[:50]), regions)
    with pytest.raises(NodeError, match="no regions"):
        call(crop, PHOTO, regions.where([False]))
