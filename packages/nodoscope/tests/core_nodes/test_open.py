"""Every kind of file gives the pixels that another program sees in it, and the pixel size only if one was measured."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
import rasterio
import tifffile
from affine import Affine
from PIL import Image as Pillow

from nodoscope.core_nodes import _areas
from nodoscope.core_nodes._open import ENDINGS
from nodoscope.core_nodes.load_images import load_images
from nodoscope.core_nodes.load_labels import load_labels
from nodoscope_sdk import File, NodeError
from nodoscope_sdk.raster import TIFF_ENDINGS

RANDOM = np.random.default_rng(0)
GREY = RANDOM.integers(0, 256, (40, 60), "uint8")
DEEP = RANDOM.integers(0, 2**16, (40, 60), "uint16")
COLOUR = RANDOM.integers(0, 256, (40, 60, 3), "uint8")
SMOOTH = np.dstack([np.add.outer(np.arange(48), np.arange(64)) * 2] * 3).astype("uint8")


def opened(call, path: Path, **settings):
    before = path.read_bytes()
    image = call(load_images, File(path), **settings)
    assert path.read_bytes() == before and image.name == path.name
    return image


@pytest.mark.parametrize(
    ("pixels", "options"),
    [
        (GREY, {}),
        (DEEP, {"rowsperstrip": 7}),
        (DEEP.astype("float32") / 7, {"tile": (32, 16)}),
        (DEEP.astype("int32") - 30000, {"compression": "zlib", "predictor": True}),
        (DEEP.astype("float64"), {"byteorder": ">"}),
        (COLOUR, {"photometric": "rgb"}),
        (np.moveaxis(COLOUR, 2, 0), {"photometric": "rgb", "planarconfig": "separate"}),
    ],
)
def test_tiff_files_are_linked(pixels, options, tmp_path, call) -> None:
    path = tmp_path / "bild ü.tif"
    tifffile.imwrite(path, pixels, **options)
    image = opened(call, path)
    assert image.path == path
    expected = np.moveaxis(pixels, 0, 2) if options.get("planarconfig") else pixels
    np.testing.assert_array_equal(image.read(), expected)
    assert image.info.band_names == (("red", "green", "blue") if image.bands == 3 else ())
    assert image.pixel_size is None and image.info.mask_band is None


@pytest.mark.parametrize("compression", ["tiff_lzw", "packbits", "jpeg", "tiff_adobe_deflate"])
def test_tiff_files_with_other_compression(compression: str, tmp_path, call) -> None:
    path = tmp_path / "a.tiff"
    Pillow.fromarray(SMOOTH).save(path, compression=compression)
    image = opened(call, path)
    np.testing.assert_allclose(image.read().astype(int), SMOOTH, atol=8 if compression == "jpeg" else 0)
    assert image.info.band_names == ("red", "green", "blue")


def test_one_huge_strip_becomes_tiles(tmp_path, call) -> None:
    path = tmp_path / "a.tif"
    pixels = np.arange(2100 * 2100, dtype="uint32").reshape(2100, 2100)
    tifffile.imwrite(path, pixels, rowsperstrip=2100, compression="zlib")
    image = opened(call, path)
    assert image.path != path
    np.testing.assert_array_equal(image.read((2000, 2040, 100, 60)), pixels[2040:, 2000:])


def test_black_and_white_and_palettes(tmp_path, call) -> None:
    mask = GREY > 128
    Pillow.fromarray(mask).save(tmp_path / "1.tif")
    tifffile.imwrite(tmp_path / "2.tif", GREY, photometric="miniswhite")
    table = RANDOM.integers(0, 256, (3, 256), "uint8")
    tifffile.imwrite(tmp_path / "3.tif", GREY, photometric="palette", colormap=table.astype("uint16") * 257)
    np.testing.assert_array_equal(opened(call, tmp_path / "1.tif").read() > 0, mask)
    np.testing.assert_array_equal(opened(call, tmp_path / "2.tif").read(), 255 - GREY)
    image = opened(call, tmp_path / "3.tif")
    np.testing.assert_array_equal(image.read(), table.T[GREY])
    assert image.info.band_names == ("red", "green", "blue")


def test_transparency_is_not_a_channel(tmp_path, call) -> None:
    pixels = np.dstack([COLOUR, np.where(GREY > 60, GREY, 0)])
    colours, grey = ("red", "green", "blue"), pixels[..., [0, 3]]
    Pillow.fromarray(pixels).save(tmp_path / "1.png")
    Pillow.fromarray(grey, "LA").save(tmp_path / "2.png")
    tifffile.imwrite(tmp_path / "3.tif", pixels, photometric="rgb", extrasamples=["unassalpha"])
    tifffile.imwrite(tmp_path / "4.tif", grey, photometric="minisblack", extrasamples=["unassalpha"])
    Pillow.fromarray(pixels).save(tmp_path / "5.tif", compression="tiff_lzw")  # has to be unpacked
    tifffile.imwrite(tmp_path / "6.tif", pixels, photometric="rgb", extrasamples=["unspecified"])
    for name, names in [("1.png", colours), ("2.png", ()), ("3.tif", colours), ("4.tif", ()), ("5.tif", colours)]:
        image = opened(call, tmp_path / name)
        assert image.info.band_names == names and image.info.valid_pixels == (GREY > 60).sum(), name
        shown = pixels[..., : image.bands] if names else pixels[..., 0]
        np.testing.assert_array_equal(image.valid(), GREY > 60)
        np.testing.assert_array_equal(image.read()[GREY > 60], shown[GREY > 60])
        assert not image.read()[GREY <= 60].any()
    image = opened(call, tmp_path / "6.tif")  # nobody says that the fourth channel is a mask
    assert image.info.band_names == (*colours, "c4") and image.info.valid_pixels is None
    np.testing.assert_array_equal(image.read(), pixels)


def test_a_mask_that_hides_everything(tmp_path, call) -> None:
    Pillow.fromarray(np.dstack([COLOUR, 0 * GREY])).save(tmp_path / "a.png")
    with pytest.raises(NodeError, match=r"a\.png is empty. All of its pixels are marked as transparent"):
        opened(call, tmp_path / "a.png")


def test_png_files_keep_16_bits(tmp_path, call) -> None:
    deep = RANDOM.integers(0, 2**16, (40, 60, 4), "uint16")
    for name, pixels in [("1", DEEP), ("2", deep[..., :3]), ("3", deep)]:
        order = [2, 1, 0, 3][: pixels.shape[2]] if pixels.ndim == 3 else ...
        cv2.imencode(".png", pixels[..., order] if pixels.ndim == 3 else pixels)[1].tofile(tmp_path / f"{name}.png")
        image = opened(call, tmp_path / f"{name}.png")
        there = pixels[..., 3] > 0 if name == "3" else np.ones(pixels.shape[:2], bool)
        np.testing.assert_array_equal(image.valid(), there)
        np.testing.assert_array_equal(image.read()[there], (pixels[..., :3] if name == "3" else pixels)[there])


def test_photos_are_turned_upright(tmp_path, call) -> None:
    exif = Pillow.Exif()
    exif[274] = 6  # turn by 90 degrees
    Pillow.fromarray(SMOOTH).save(tmp_path / "a.JPG", exif=exif, dpi=(72, 72))
    image = opened(call, tmp_path / "a.JPG")
    assert (image.width, image.height) == (48, 64) and image.pixel_size is None


# --- several planes in one file ---


def test_channels_and_planes(tmp_path, call) -> None:
    planes = RANDOM.integers(0, 2**16, (3, 2, 40, 60), "uint16")
    tifffile.imwrite(
        tmp_path / "1.ome.tif",
        planes,
        metadata={
            "axes": "ZCYX",
            "Channel": {"Name": ["DAPI", "GFP"]},
            "PhysicalSizeX": 325,
            "PhysicalSizeXUnit": "nm",
            "PhysicalSizeY": 325,
            "PhysicalSizeYUnit": "nm",
        },
    )
    image = opened(call, tmp_path / "1.ome.tif")
    assert image.info.band_names == ("z1 DAPI", "z1 GFP", "z2 DAPI", "z2 GFP", "z3 DAPI", "z3 GFP")
    assert str(image.pixel_size) == "325 nm"
    np.testing.assert_array_equal(image.read(band=3), planes[1, 1])

    metadata = {"unit": "micron", "axes": "CYX"}
    tifffile.imwrite(tmp_path / "2.tif", planes[0], imagej=True, resolution=(2.0, 4.0), metadata=metadata)
    image = opened(call, tmp_path / "2.tif")
    assert image.info.band_names == ("c1", "c2") and image.pixel_size.value() == pytest.approx((0.5, 0.25))
    np.testing.assert_array_equal(image.read(band=1), planes[0, 1])

    with tifffile.TiffWriter(tmp_path / "3.tif") as writer:
        for plane in (COLOUR, 255 - COLOUR):
            writer.write(plane, photometric="rgb", metadata=None)
    image = opened(call, tmp_path / "3.tif")
    assert image.info.band_names == ("p1 red", "p1 green", "p1 blue", "p2 red", "p2 green", "p2 blue")
    np.testing.assert_array_equal(image.read()[..., 3:], 255 - COLOUR)

    pictures = [Pillow.fromarray(GREY), Pillow.fromarray(255 - GREY)]
    pictures[0].save(tmp_path / "4.tif", compression="tiff_lzw", save_all=True, append_images=pictures[1:])
    np.testing.assert_array_equal(opened(call, tmp_path / "4.tif").read(), np.dstack([GREY, 255 - GREY]))


def test_too_many_planes(tmp_path, call) -> None:
    metadata = {"axes": "TZYX"}
    tifffile.imwrite(tmp_path / "a.tif", np.zeros((10, 7, 8, 8), "uint8"), imagej=True, metadata=metadata)
    with pytest.raises(NodeError, match="holds 10 time points, 7 focus planes"):
        opened(call, tmp_path / "a.tif")


def test_images_of_different_sizes(tmp_path, call) -> None:
    with tifffile.TiffWriter(tmp_path / "a.tif") as writer:
        writer.write(GREY)
        writer.write(GREY[::2, ::2], subfiletype=1)  # a smaller copy for zooming out
    np.testing.assert_array_equal(opened(call, tmp_path / "a.tif").read(), GREY)
    assert not call.warnings
    with tifffile.TiffWriter(tmp_path / "b.tif") as writer:
        writer.write(GREY)
        writer.write(DEEP[:20])
    np.testing.assert_array_equal(opened(call, tmp_path / "b.tif").read(), GREY)
    assert "Only the first one is used" in call.warnings[0]


# --- pixel size ---


def test_pixel_size_of_metaseries(tmp_path, call) -> None:
    for state, expected in (("on", "0.645 µm"), ("off", "None")):
        entries = {
            "spatial-calibration-state": ("bool", state),
            "spatial-calibration-x": ("float", "0.645"),
            "spatial-calibration-y": ("float", "0.645"),
            "spatial-calibration-units": ("string", "um"),
        }
        text = "".join(f'<prop id="{name}" type="{kind}" value="{value}"/>' for name, (kind, value) in entries.items())
        path = tmp_path / f"{state}.tif"
        description = f"<MetaData><PlaneInfo>{text}</PlaneInfo></MetaData>"
        tifffile.imwrite(path, GREY, description=description, software="MetaSeries", metadata=None)
        assert str(opened(call, path).pixel_size) == expected


@pytest.mark.parametrize("unit", ["pixel", "inch", "", "parsec"])
def test_other_units_are_not_guessed(unit: str, tmp_path, call) -> None:
    tifffile.imwrite(tmp_path / "a.tif", GREY, imagej=True, resolution=(72, 72), metadata={"unit": unit})
    assert opened(call, tmp_path / "a.tif").pixel_size is None


def test_print_resolution_is_not_a_size(tmp_path, call) -> None:
    tifffile.imwrite(tmp_path / "a.tif", GREY, resolution=(300, 300), resolutionunit="inch")
    Pillow.fromarray(GREY).save(tmp_path / "b.png", dpi=(300, 300))
    assert opened(call, tmp_path / "a.tif").pixel_size is None and opened(call, tmp_path / "b.png").pixel_size is None


# --- files that can't be read ---


@pytest.mark.parametrize("ending", [".tif", ".png", ".jpg", ".bmp"])
def test_damaged_files(ending: str, tmp_path, call) -> None:
    whole = tmp_path / f"whole{ending}"
    Pillow.fromarray(COLOUR).save(whole)
    content = whole.read_bytes()
    for name, data in {"empty": b"", "text": b"Dear all,\n", "cut": content[: len(content) // 2]}.items():
        path = tmp_path / f"{name}{ending}"
        path.write_bytes(data)
        with pytest.raises(NodeError, match=f"{name}{ending} (can't be read as an image|ends too early)") as error:
            opened(call, path)
        assert "damaged" in error.value.hint


# --- labels ---


def test_labels(tmp_path, call) -> None:
    """Two touching areas of different colours, and one colour that is used twice."""
    pixels = np.zeros((6, 9, 4), "uint8")
    pixels[..., 3] = 255
    pixels[1:3, 1:3, 0] = 200
    pixels[1:3, 3:5, 0] = 100
    pixels[4:, 6:, 0] = 200
    Pillow.fromarray(pixels).save(tmp_path / "a.png")
    labels = call(load_labels, File(tmp_path / "a.png"))
    assert labels.read()[1].tolist() == [0, 1, 1, 2, 2, 0, 0, 0, 0] and labels.read()[5, 8] == 3
    labels = call(load_labels, File(tmp_path / "a.png"), objects="values")
    assert len(np.unique(labels.read())) == 3 and labels.read()[1, 1] == labels.read()[5, 8]


def test_label_images_keep_their_numbers(tmp_path, call) -> None:
    numbers = np.zeros((50, 50), "int32")
    numbers[5:10, 5:10], numbers[20:30, 5:10], numbers[40:45, 5:10] = 7, 70000, 7
    metadata = {"unit": "um", "axes": "YX"}
    tifffile.imwrite(tmp_path / "a.tif", numbers.astype("uint16"), imagej=True, resolution=(2, 2), metadata=metadata)
    assert str(call(load_labels, File(tmp_path / "a.tif"), objects="values").pixel_size) == "0.5 µm"
    tifffile.imwrite(tmp_path / "b.tif", numbers)
    np.testing.assert_array_equal(call(load_labels, File(tmp_path / "b.tif"), objects="values").read(), numbers)
    assert call(load_labels, File(tmp_path / "b.tif")).read().max() == 3


def test_labels_of_a_map(tmp_path, call) -> None:
    """QGIS calls the background "no data". It was photographed all the same."""
    numbers = np.zeros((1, 50, 70), "uint16")
    numbers[0, 5:10, 5:10], numbers[0, 20:30, 5:10] = 300, 9
    place = {"crs": "EPSG:32630", "transform": Affine(0.02, 0, 500000, 0, -0.02, 4600000)}
    for nodata in (0, 65535, None):
        with rasterio.open(
            tmp_path / "a.tif", "w", width=70, height=50, count=1, dtype="uint16", nodata=nodata, **place
        ) as file:
            file.write(np.where(np.arange(70) < 30, numbers, nodata or 0).astype("uint16"))
        for objects in ("areas", "values"):
            labels = call(load_labels, File(tmp_path / "a.tif"), objects=objects)
            assert labels.info.crs == "EPSG:32630" and str(labels.pixel_size) == "2 cm" and labels.info.objects == 2
            assert labels.info.valid_pixels == (1500 if nodata else None)
            assert (labels.read() > 0).sum() == 75 and labels.read().max() == (2 if objects == "areas" else 300)


def test_labels_without_objects(tmp_path, call) -> None:
    tifffile.imwrite(tmp_path / "a.tif", 0 * GREY)
    for objects in ("areas", "values"):
        labels = call(load_labels, File(tmp_path / "a.tif"), objects=objects)
        assert labels.info.objects == 0 and not labels.read().any()


@pytest.mark.parametrize("size", [20, 2048])
def test_colours_of_many_bits(size: int, tmp_path, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    pixels = np.zeros((50, 60, 3), "uint16")
    pixels[5:10, 5:50], pixels[20:30, 5:50] = (60000, 0, 1), (60000, 0, 2)
    tifffile.imwrite(tmp_path / "a.tif", pixels, photometric="rgb")
    labels = call(load_labels, File(tmp_path / "a.tif"), objects="values")
    assert labels.read()[7, 7] == 1 and labels.read()[25, 7] == 2 and labels.info.objects == 2


def test_files_that_are_no_labels(tmp_path, call) -> None:
    Pillow.fromarray(COLOUR).save(tmp_path / "a.jpg")
    tifffile.imwrite(tmp_path / "b.tif", GREY.astype("float32"))
    tifffile.imwrite(tmp_path / "c.tif", GREY.astype("int16") - 5)
    for name, message in [("a.jpg", "JPEG"), ("b.tif", "decimals"), ("c.tif", "negative")]:
        with pytest.raises(NodeError, match=message):
            call(load_labels, File(tmp_path / name), objects="values")


def test_endings() -> None:
    assert set(TIFF_ENDINGS) < set(ENDINGS) and all(ending == ending.lower() for ending in ENDINGS)
