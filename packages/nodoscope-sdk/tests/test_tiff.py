"""Large images, piece by piece. Every file is also read back with tifffile's own reader."""

from __future__ import annotations

import numpy as np
import pytest
import tifffile

from nodoscope_sdk.smaller import halved
from nodoscope_sdk.tiff import SMALLEST, TILE, TiffReader, TiffWriter


def picture(height: int, width: int, bands: int, dtype: str) -> np.ndarray:
    random = np.random.default_rng(3)
    if np.dtype(dtype).kind == "f":
        return random.normal(size=(height, width, bands)).astype(dtype)
    limits = np.iinfo(dtype)
    return random.integers(limits.min, limits.max, (height, width, bands), dtype=dtype, endpoint=True)


def pieces(height: int, width: int, step: int) -> list[tuple[int, int]]:
    return [(top, left) for top in range(0, height, step) for left in range(0, width, step)]


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "int16", "uint32", "int32", "float32", "float64", "uint64"])
@pytest.mark.parametrize("bands", [1, 3, 4])
def test_round_trip(tmp_path, dtype: str, bands: int) -> None:
    pixels = picture(700, 1100, bands, dtype)
    path = tmp_path / "ä b.tif"
    writer = TiffWriter(path, 1100, 700, bands, dtype)
    order = pieces(700, 1100, 300)  # doesn't fit the blocks of the file, and arrives in random order
    np.random.default_rng(1).shuffle(order)
    for top, left in order:
        writer.write(left, top, pixels[top : top + 300, left : left + 300])
    writer.close()
    assert np.array_equal(tifffile.imread(path).reshape(pixels.shape), pixels)
    reader = TiffReader(path)
    assert (reader.width, reader.height, reader.bands, reader.dtype) == (1100, 700, bands, np.dtype(dtype))
    assert reader.supported and reader.quick
    assert np.array_equal(reader.read(450, 333, 640, 200), pixels[333:533, 450:1090])
    assert np.array_equal(reader.read(1099, 699, 1, 1), pixels[699:, 1099:])


def test_colour_is_marked_as_colour(tmp_path) -> None:
    path = tmp_path / "rgba.tif"
    writer = TiffWriter(path, 10, 10, 4, "uint8", description='{"a": "ä"}')
    writer.write(0, 0, picture(10, 10, 4, "uint8"))
    writer.close()
    page = tifffile.TiffFile(path).pages[0]
    assert page.photometric == 2 and page.is_tiled and page.tags[338].value == (0,)
    assert page.tags[270].value == '{"a": "ä"}'


def test_missing_pixels_are_zero_and_cost_nothing(tmp_path) -> None:
    path = tmp_path / "mostly_empty.tif"
    writer = TiffWriter(path, 20_000, 20_000)
    writer.write(5, 5, np.full((3, 3), 9, "uint8"))
    writer.close()
    assert path.stat().st_size < 100_000  # 400 million pixels
    reader = TiffReader(path)
    assert reader.read(0, 0, 12, 12)[..., 0].sum() == 81
    assert not reader.read(19_000, 19_000, 1000, 1000).any()


@pytest.mark.parametrize(("dtype", "nothing"), [("uint32", 0), ("float32", np.nan), ("float32", 0)])
def test_empty_blocks_are_written_once(tmp_path, dtype: str, nothing: float) -> None:
    """Most of a map can be empty, and a node writes that too. A measured zero in decimals isn't empty."""
    pixels = np.full((9 * TILE, 9 * TILE), nothing, dtype)
    pixels[700, 800] = 5
    writer = TiffWriter(tmp_path / "map.tif", *pixels.shape, 1, dtype)
    writer.write(0, 0, pixels)
    writer.close()
    offsets = tifffile.TiffFile(tmp_path / "map.tif").pages[0].dataoffsets
    assert len(set(offsets)) == (81 if dtype == "float32" and nothing == 0 else 2)
    np.testing.assert_array_equal(TiffReader(tmp_path / "map.tif").read(0, 0, *pixels.shape)[..., 0], pixels)
    np.testing.assert_array_equal(tifffile.imread(tmp_path / "map.tif"), pixels)


def test_missing_decimals_arent_a_measured_zero(tmp_path) -> None:
    path = tmp_path / "index.tif"
    writer = TiffWriter(path, 3000, 3000, dtype="float32", copies=True)
    writer.write(5, 5, np.zeros((3, 3), "float32"))
    writer.close()
    assert path.stat().st_size < 30_000  # on a Mac, an empty block takes more than elsewhere
    found = TiffReader(path).read(0, 0, 3000, 3000)[..., 0]
    assert np.isfinite(found).sum() == 9 and np.isfinite(found[5:8, 5:8]).all()
    small = TiffReader(path, copy=1).read(0, 0, 1500, 1500)[..., 0]
    assert np.isfinite(small).sum() == 3 and np.isnan(small[2, 2])  # pixel (5, 5) is alone in its square


def smaller_by_hand(pixels: np.ndarray, valid: np.ndarray | None, numbers: bool) -> list[np.ndarray]:
    """All of it at once: each copy from the one before."""
    found, bands = [], pixels.shape[2]
    while max(pixels.shape[:2]) > SMALLEST:
        pixels, valid = halved(pixels, valid, numbers=numbers)
        there = np.ones(pixels.shape[:2], bool) if valid is None else valid
        found.append(np.dstack([pixels, there]).astype(pixels.dtype).reshape(*there.shape, bands + 1))
    return found


KINDS = [("uint8", 3, True), ("uint8", 1, False), ("uint16", 6, True), ("float32", 2, False), ("uint32", 1, False)]


@pytest.mark.parametrize(("dtype", "bands", "alpha"), KINDS)
@pytest.mark.parametrize(("width", "height"), [(4500, 1701), (1025, 300), (2048, 4096)])
@pytest.mark.parametrize("step", [700, 1024])
def test_smaller_copies(tmp_path, dtype: str, bands: int, alpha: bool, width: int, height: int, step: int) -> None:
    """Made block by block while the image arrives, they are the same as if they were made at the end."""
    numbers, path = dtype == "uint32", tmp_path / "map.tif"
    pixels, valid = picture(height, width, bands, dtype), None
    if alpha or dtype == "float32":
        valid = np.random.default_rng(4).random((height, width)) > 0.3
        valid[:, : width // 3] = False
        pixels[~valid] = np.nan if dtype == "float32" else 0
    writer = TiffWriter(path, width, height, bands, dtype, alpha=alpha, copies=True, numbers=numbers)
    order = pieces(height, width, step)
    np.random.default_rng(1).shuffle(order)
    for top, left in order:
        part = slice(top, top + step), slice(left, left + step)
        writer.write(left, top, pixels[part], None if valid is None else valid[part])
    writer.close()
    expected = smaller_by_hand(pixels, valid, numbers)
    reader = TiffReader(path)
    assert reader.copies == [(each.shape[1], each.shape[0]) for each in expected] and len(expected) >= 1
    assert (reader.width, reader.height) == (width, height)
    np.testing.assert_array_equal(reader.read(0, 0, width, height)[..., :bands], pixels)
    for number, copy in enumerate(expected, 1):
        found = TiffReader(path, copy=number).read(0, 0, copy.shape[1], copy.shape[0])
        np.testing.assert_array_equal(found[..., :bands], copy[..., :bands])
        if alpha:
            np.testing.assert_array_equal(found[..., -1] > 0, copy[..., -1] > 0)


def test_other_programs_find_the_copies(tmp_path) -> None:
    rasterio = pytest.importorskip("rasterio", reason="comes with the app")
    path = tmp_path / "map.tif"
    writer = TiffWriter(path, 5000, 3000, 3, "uint8", alpha=True, copies=True)
    pixels = picture(3000, 5000, 3, "uint8")
    writer.write(0, 0, pixels, np.ones((3000, 5000), bool))
    writer.close()
    with tifffile.TiffFile(path) as file:
        assert len(file.series) == 1 and [level.shape[:2] for level in file.series[0].levels] == [
            (3000, 5000), (1500, 2500), (750, 1250), (375, 625)
        ]  # fmt: skip
    with rasterio.open(path) as file:
        assert file.overviews(1) == [2, 4, 8] and file.count == 4
        assert file.colorinterp[3].name == "alpha"
        found = file.read(out_shape=(4, 1500, 2500))
    np.testing.assert_array_equal(found[:3].transpose(1, 2, 0), halved(pixels)[0])


def test_small_images_have_no_copies(tmp_path) -> None:
    writer = TiffWriter(tmp_path / "a.tif", SMALLEST, 20, copies=True)
    writer.write(0, 0, np.ones((20, SMALLEST), "uint8"))
    writer.close()
    assert TiffReader(tmp_path / "a.tif").copies == []


def test_mistakes_are_noticed(tmp_path) -> None:
    writer = TiffWriter(tmp_path / "x.tif", TILE, TILE)
    with pytest.raises(ValueError, match="beyond the image"):
        writer.write(1, 0, np.zeros((TILE, TILE), "uint8"))
    with pytest.raises(ValueError, match="1 band"):
        writer.write(0, 0, np.zeros((4, 4), "uint16"))
    writer.write(0, 0, np.zeros((TILE, TILE), "uint8"))
    with pytest.raises(ValueError, match="written twice"):
        writer.write(0, 0, np.zeros((4, 4), "uint8"))
    writer.abort()
    with pytest.raises(TypeError, match="complex"):
        TiffWriter(tmp_path / "y.tif", 4, 4, 1, "complex64")


PACKED = [
    ("uint16", False, False),
    ("uint16", True, False),
    ("uint8", True, True),
    ("int16", True, True),
    ("float32", True, False),
]


@pytest.mark.parametrize(("dtype", "compressed", "differences"), PACKED)
@pytest.mark.parametrize("blocks", [{}, {"rowsperstrip": 7}, {"tile": (32, 48)}])
@pytest.mark.parametrize("planar", ["contig", "separate"])
@pytest.mark.parametrize("order", ["<", ">"])
def test_files_of_other_programs(
    tmp_path, dtype: str, compressed: bool, differences: bool, blocks: dict, planar: str, order: str
) -> None:
    pixels = picture(90, 130, 3, dtype)
    path = tmp_path / "other.tif"
    stored = pixels if planar == "contig" else pixels.transpose(2, 0, 1)
    packed = {"compression": "zlib" if compressed else None, "predictor": differences}
    tifffile.imwrite(path, stored, photometric="rgb", planarconfig=planar, byteorder=order, **packed, **blocks)
    reader = TiffReader(path)
    assert np.array_equal(reader.read(20, 30, 77, 41), pixels[30:71, 20:97])
    assert np.array_equal(reader.read(0, 0, 130, 90), pixels)


def test_a_truncated_file_is_an_error(tmp_path) -> None:
    path = tmp_path / "cut.tif"
    tifffile.imwrite(path, picture(200, 200, 1, "uint8")[..., 0], rowsperstrip=50)
    data = path.read_bytes()
    at = tifffile.TiffFile(path).pages[0].dataoffsets[-1]
    path.write_bytes(data[: at + 100])
    with pytest.raises(OSError, match="ends too early"):
        TiffReader(path).read(0, 0, 200, 200)


def test_a_damaged_file_is_an_error(tmp_path) -> None:
    path = tmp_path / "bad.tif"
    tifffile.imwrite(path, picture(200, 200, 1, "uint8")[..., 0], compression="zlib")
    data = bytearray(path.read_bytes())
    at = tifffile.TiffFile(path).pages[0].dataoffsets[0]
    data[at : at + 40] = bytes(40)
    path.write_bytes(data)
    with pytest.raises(OSError, match="damaged"):
        TiffReader(path).read(0, 0, 200, 200)
