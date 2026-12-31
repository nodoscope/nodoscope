"""Half as wide and high: compared with a plain way to say the same, pixel by pixel."""

from __future__ import annotations

import warnings

import numpy as np
import pytest

from nodoscope_sdk.smaller import STEP, halved

RANDOM = np.random.default_rng(5)


def picture(height: int, width: int, bands: int, dtype: str) -> np.ndarray:
    if np.dtype(dtype).kind == "f":
        return RANDOM.normal(size=(height, width, bands)).astype(dtype)
    limits = np.iinfo(dtype)
    return RANDOM.integers(limits.min, limits.max, (height, width, bands), dtype=dtype, endpoint=True)


def slowly(pixels: np.ndarray, valid: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
    """The rule as it is written: the mean of those of four pixels that hold data, if there are at least two."""
    height, width, bands = pixels.shape
    more = (0, height % 2), (0, width % 2)
    there = np.ones((height, width), bool) if valid is None else valid
    there = np.repeat(np.pad(there, more, "edge")[..., None], bands, axis=2)
    values = np.pad(pixels, (*more, (0, 0)), "edge").astype("float64")
    values[~there] = np.nan
    squares = np.stack([values[y::2, x::2] for y in (0, 1) for x in (0, 1)])
    enough = np.isfinite(squares).sum(axis=0) >= 2
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # squares without any data
        return np.where(enough, np.nanmean(squares, axis=0), np.nan), enough.any(axis=2)


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "int16", "uint32", "int32", "float32", "float64"])
@pytest.mark.parametrize("bands", [1, 3, 4, 6])
@pytest.mark.parametrize("gaps", [False, True])
@pytest.mark.parametrize(("height", "width"), [(40, 60), (41, 61), (1, 7), (1, 1), (2 * STEP + 3, STEP + 1)])
def test_means_of_four_pixels(dtype: str, bands: int, gaps: bool, height: int, width: int) -> None:
    pixels, valid = picture(height, width, bands, dtype), None
    if gaps:
        valid = RANDOM.random((height, width)) > 0.4
        valid[: height // 3] = False
        pixels[~valid] = np.nan if pixels.dtype.kind == "f" else 0
    small, there = halved(pixels, valid)
    expected, enough = slowly(pixels, valid)
    assert small.dtype == pixels.dtype and small.shape == (-(-height // 2), -(-width // 2), bands)
    np.testing.assert_array_equal(np.ones(small.shape[:2], bool) if there is None else there, enough)
    if pixels.dtype.kind == "f":
        np.testing.assert_allclose(small, expected, rtol=1e-5, atol=1e-6)
    else:
        assert np.abs(small[enough] - expected[enough]).max(initial=0) <= 0.51 + 1e-6 * np.abs(expected[enough]).max(
            initial=0
        )
        assert not small[~enough].any()


def test_a_channel_can_be_missing_in_decimals() -> None:
    pixels = np.ones((2, 2, 2), "float32")
    pixels[:, 0, 1], pixels[0, 1, 1] = np.nan, np.nan  # one of four is left in the second channel
    small, there = halved(pixels)
    assert there is None and small[0, 0, 0] == 1 and np.isnan(small[0, 0, 1])


def test_numbers_of_objects_arent_mixed() -> None:
    labels = picture(41, 60, 1, "uint32")
    small, there = halved(labels, numbers=True)
    assert there is None and small.shape == (21, 30, 1) and np.isin(small, labels).all()
