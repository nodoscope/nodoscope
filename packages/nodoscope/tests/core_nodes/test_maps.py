"""Maps from other programs: where they are, how large a pixel is on the ground, and which parts are empty."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import rasterio
import tifffile
from affine import Affine
from PIL import Image as Pillow

from nodoscope.core_nodes import _areas, _maps, _open
from nodoscope.core_nodes.load_images import load_images
from nodoscope_sdk import File, Image, NodeError, PixelSize, RasterInfo

RANDOM = np.random.default_rng(3)
WIDTH, HEIGHT = 700, 500
COLOURS = RANDOM.integers(1, 256, (HEIGHT, WIDTH, 3), "uint8")
SEEN = np.hypot(*np.mgrid[-250:250, -350:350]) < 300
MAP = np.dstack([np.where(SEEN[..., None], COLOURS, 0), SEEN * np.uint8(255)])
UTM = {"crs": "EPSG:32630", "transform": Affine(0.05, 0, 500000, 0, -0.05, 4600000)}


def write(path: Path, pixels: np.ndarray, **options: Any) -> Path:
    pixels = pixels.reshape(*pixels.shape[:2], -1)
    height, width, count = pixels.shape
    names = options.pop("names", None)
    mask = options.pop("mask", None)
    with rasterio.open(
        path, "w", driver="GTiff", width=width, height=height, count=count, dtype=pixels.dtype, **options
    ) as file:
        file.write(np.moveaxis(pixels, 2, 0))
        file.descriptions = names or file.descriptions
        if mask is not None:
            file.write_mask(mask)
    return path


@pytest.mark.parametrize("compress", ["lzw", "deflate", "none"])
@pytest.mark.parametrize("size", [100, 2048])
def test_like_opendronemap_writes_it(compress: str, size: int, tmp_path, call, monkeypatch) -> None:
    """The fourth band of an orthophoto says where the map is. It isn't a colour."""
    monkeypatch.setattr(_areas, "SIZE", size)
    options = {"photometric": "RGB", "alpha": "yes", "tiled": True, "blockxsize": 256, "blockysize": 256}
    path = write(tmp_path / "odm_orthophoto.tif", MAP, compress=compress, **options, **UTM)
    image = call(load_images, File(path))
    assert (image.path == path) == (compress != "lzw") and not call.warnings
    assert image.bands == 3 and image.info.band_names == ("red", "green", "blue")
    assert image.info.crs == "EPSG:32630" and image.info.transform == (0.05, 0, 500000, 0, -0.05, 4600000)
    assert str(image.pixel_size) == "5 cm" and image.info.valid_pixels == SEEN.sum()
    np.testing.assert_array_equal(image.read(), MAP[..., :3])
    np.testing.assert_array_equal(image.valid((100, 50, 200, 90)), SEEN[50:140, 100:300])


def test_a_mask_in_an_image_of_its_own(tmp_path, call) -> None:
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        path = write(tmp_path / "a.tif", COLOURS, photometric="RGB", mask=SEEN, **UTM)
    image = call(load_images, File(path))
    np.testing.assert_array_equal(image.valid(), SEEN)
    np.testing.assert_array_equal(image.read(), MAP[..., :3])
    assert image.info.valid_pixels == SEEN.sum() and not call.warnings


def test_a_value_that_stands_for_no_data(tmp_path, call) -> None:
    heights = np.where(SEEN, COLOURS[..., 0] / 7, -9999).astype("float32")
    image = call(load_images, File(write(tmp_path / "dsm.tif", heights, nodata=-9999, compress="deflate", **UTM)))
    np.testing.assert_array_equal(image.read(), np.where(SEEN, heights, np.nan))
    assert image.info.valid_pixels == SEEN.sum()
    # Black is "no data" here, but only if all three colours are 0.
    colours = np.where(SEEN[..., None], COLOURS, 0)
    colours[250, 350] = (0, 9, 9)
    image = call(load_images, File(write(tmp_path / "rgb.tif", colours, nodata=0, photometric="RGB", **UTM)))
    np.testing.assert_array_equal(image.valid(), SEEN)
    np.testing.assert_array_equal(image.read(), colours)
    # A map with a value for "no data" that has none.
    image = call(load_images, File(write(tmp_path / "full.tif", COLOURS, nodata=0, photometric="RGB", **UTM)))
    assert image.info.valid_pixels == WIDTH * HEIGHT and not image.masked


def test_an_empty_map(tmp_path, call) -> None:
    path = write(tmp_path / "a.tif", 0 * COLOURS, nodata=0, photometric="RGB", **UTM)
    with pytest.raises(NodeError, match=r"a\.tif is empty"):
        call(load_images, File(path))


def test_channels_of_a_multispectral_map(tmp_path, call) -> None:
    names = ("Blue", "Green", "Red", "NIR", "RedEdge")
    pixels = RANDOM.random((HEIGHT, WIDTH, 5), "float32")
    pixels[~SEEN] = np.nan
    image = call(load_images, File(write(tmp_path / "a.tif", pixels, names=names, **UTM)))
    assert image.info.band_names == names and image.info.valid_pixels == SEEN.sum()
    np.testing.assert_array_equal(image.read(band=3), pixels[..., 3])


def test_the_user_says_what_the_channels_are(tmp_path, call) -> None:
    path = write(tmp_path / "a.tif", RANDOM.random((HEIGHT, WIDTH, 5), "float32"), **UTM)
    assert call(load_images, File(path)).info.band_names == ("c1", "c2", "c3", "c4", "c5")
    image = call(load_images, File(path), channels="Blue, green,red ,NIR, Red edge")
    assert image.info.band_names == ("Blue", "green", "red", "NIR", "Red edge")
    with pytest.raises(NodeError, match=r"a\.tif has 5 channels, but 2 names were given") as error:
        call(load_images, File(path), channels="red, green")
    assert error.value.hint == "Change Channels on the node. It has 1 (c1), 2 (c2), 3 (c3), 4 (c4), 5 (c5)."
    with pytest.raises(NodeError, match="Two channels have the same name"):
        call(load_images, File(path), channels="a, b, a, c, d")


def test_very_wide_strips_are_unpacked(tmp_path, call) -> None:
    """Each row would have to be read as a whole for every window."""
    pixels = np.arange(9000 * 40, dtype="uint32").reshape(40, 9000).astype("uint16")
    image = call(load_images, File(write(tmp_path / "a.tif", pixels, **UTM)))
    assert image.path != tmp_path / "a.tif"
    np.testing.assert_array_equal(image.read((8000, 7, 900, 30)), pixels[7:37, 8000:8900])
    assert image.info.crs == "EPSG:32630" and str(image.pixel_size) == "5 cm"


# --- how large a pixel is ---


def opened(call, tmp_path: Path, crs: str, *place: float) -> Image:
    path = write(tmp_path / "a.tif", COLOURS[..., 0], crs=crs, transform=Affine(*place))
    return call(load_images, File(path))


def test_surveyors_projections_keep_the_size_in_the_file(tmp_path, call) -> None:
    assert opened(call, tmp_path, "EPSG:25830", 0.0159243, 0, 341000, 0, -0.0159243, 4589000).pixel_size == PixelSize(
        0.0159243, 0.0159243, "m"
    )
    # A foot of the US is 0.3048006 m.
    feet = opened(call, tmp_path, "EPSG:2229", 0.1, 0, 6500000, 0, -0.1, 1850000).pixel_size
    assert (feet.x, feet.y) == pytest.approx((0.03048006, 0.03048006), rel=1e-6)


def test_web_maps_are_stretched(tmp_path, call) -> None:
    """In Madrid, 40.4 degrees north, their metre is only 76 cm long on the ground."""
    size = opened(call, tmp_path, "EPSG:3857", 0.1, 0, -412000, 0, -0.1, 4926000).pixel_size
    assert size.x == pytest.approx(0.1 * math.cos(math.radians(40.42)), rel=3e-3)
    assert size.y == pytest.approx(size.x, rel=5e-3)


def test_degrees_are_measured_on_the_ground(tmp_path, call) -> None:
    size = opened(call, tmp_path, "EPSG:4326", 1e-6, 0, 10, 0, -1e-6, 45).pixel_size
    assert (size.x, size.y) == pytest.approx((0.078847, 0.111132), rel=1e-4)  # known lengths of a degree at 45 north
    assert size.x == pytest.approx(opened(call, tmp_path, "EPSG:4326", 1e-6, 0, 179.9999, 0, -1e-6, 45).pixel_size.x)


def test_a_map_that_is_turned(tmp_path, call) -> None:
    turned = Affine.translation(500000, 4600000) @ Affine.rotation(30) @ Affine.scale(0.05, -0.05)
    image = opened(call, tmp_path, "EPSG:32630", *tuple(turned)[:6])
    assert (image.pixel_size.x, image.pixel_size.y) == pytest.approx((0.05, 0.05), rel=1e-6)


def test_photos_without_gps(tmp_path, call) -> None:
    """OpenDroneMap makes up coordinates of its own then. A metre is still a metre."""
    local = 'LOCAL_CS["Arbitrary",UNIT["metre",1]]'
    image = opened(call, tmp_path, local, 0.05, 0, 3, 0, -0.05, 9)
    assert str(image.pixel_size) == "5 cm" and "Arbitrary" in image.info.crs
    assert _maps.longitude_latitude(image.info, np.array([1.0]), np.array([1.0])) is None


def test_coordinates_without_a_projection(tmp_path, call) -> None:
    Pillow.fromarray(COLOURS).save(tmp_path / "a.tif")
    (tmp_path / "a.tfw").write_text("0.05\n0\n0\n-0.05\n500000\n4600000\n")
    image = call(load_images, File(tmp_path / "a.tif"))
    assert image.pixel_size is None and image.info.crs is None
    assert "doesn't say in which projection" in call.warnings[0]


def test_an_ordinary_tiff_file_is_no_map(tmp_path, call) -> None:
    tifffile.imwrite(tmp_path / "a.tif", COLOURS, photometric="rgb")
    image = call(load_images, File(tmp_path / "a.tif"))
    assert image.info.crs is None and image.info.transform is None and not call.warnings


def test_places_on_the_ground(tmp_path, call) -> None:
    """Compared with the usual series for the length of a degree and of a meridian (WGS 84)."""

    def from_the_equator(latitude: float) -> float:
        wave = [math.sin(math.radians(times * latitude)) for times in (2, 4, 6)]
        return 111132.95255 * latitude - 16038.50841 * wave[0] + 16.8322 * wave[1] - 0.0218 * wave[2]

    image = opened(call, tmp_path, "EPSG:32630", 0.05, 0, 500000, 0, -0.05, 4600000)
    longitude, latitude = _maps.longitude_latitude(image.info, np.array([0.0, WIDTH]), np.array([0.0, HEIGHT]))
    assert [0.9996 * from_the_equator(each) for each in latitude] == pytest.approx([4600000, 4599975], abs=0.02)
    wide = 111412.84 * math.cos(math.radians(latitude[1])) - 93.5 * math.cos(math.radians(3 * latitude[1]))
    assert longitude == pytest.approx([-3, -3 + 35 / 0.9996 / wide], abs=1e-8)  # 500,000 m is the middle of the zone
    assert _maps.longitude_latitude(image.info, np.zeros(0), np.zeros(0))[0].shape == (0,)


def test_unpacking_large_files_in_parts(tmp_path, call, monkeypatch) -> None:
    monkeypatch.setattr(_open, "AT_ONCE", 2**22)
    pixels = RANDOM.integers(0, 255, (2500, 3000, 2), "uint16").astype("int16") - 100
    path = write(tmp_path / "a.tif", pixels, compress="lzw", tiled=True, blockxsize=512, blockysize=512, nodata=-100)
    image = call(load_images, File(path))
    missing = (pixels == -100).all(axis=2)
    np.testing.assert_array_equal(image.valid(), ~missing)
    np.testing.assert_array_equal(image.read(), np.where(missing[..., None], 0, pixels))


@pytest.mark.parametrize(
    ("crs", "place"),
    [
        ("EPSG:32630", Affine(0.5, 0, 500000, 0, -0.5, 4600000)),  # upright
        ("EPSG:32630", Affine(0.4, 0.3, 500000, 0.3, -0.4, 4600000)),  # turned
        ("EPSG:4326", Affine(1e-4, 0, 179.98, 0, -1e-4, 10)),  # across the date line
        ("EPSG:32760", Affine(10, 0, 760000, 0, -10, 8000000)),  # 500 km to the south
    ],
)
def test_places_between_those_that_the_viewer_knows(crs: str, place: Affine) -> None:
    info = RasterInfo(5000, 4000, crs=crs, transform=tuple(place)[:6])
    places = np.array(_maps.some_places(info)).reshape(17, 17, 2)
    x, y = RANDOM.uniform(0, 5000, 50), RANDOM.uniform(0, 4000, 50)
    across, down = np.divmod(x / 5000 * 16, 1), np.divmod(y / 4000 * 16, 1)
    row, column = down[0].astype(int), across[0].astype(int)
    (low, right) = (each[:, None] for each in (down[1], across[1]))
    found = (places[row, column] * (1 - right) + places[row, column + 1] * right) * (1 - low) + (
        places[row + 1, column] * (1 - right) + places[row + 1, column + 1] * right
    ) * low
    longitude, latitude = _maps.longitude_latitude(info, x, y)
    away = np.abs((found[:, 0] - longitude + 180) % 360 - 180), np.abs(found[:, 1] - latitude)
    assert max(map(np.max, away)) * 111_000 < 0.2  # metres
    assert np.abs(np.diff(places[..., 0], axis=1)).max() < 1


def test_images_that_are_nowhere() -> None:
    made_up = 'LOCAL_CS["unnamed",UNIT["metre",1]]'
    for crs, place in ((None, None), ("EPSG:4326", None), (made_up, (1, 0, 0, 0, 1, 0))):
        assert _maps.some_places(RasterInfo(10, 10, crs=crs, transform=place)) is None
