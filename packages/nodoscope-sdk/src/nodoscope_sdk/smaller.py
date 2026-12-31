"""Make an image half as wide and high, to look at it. The copies in large files and in the viewer come from here."""

from __future__ import annotations

import numpy as np

STEP = 512  # rows and columns at once. They fit into the fast memory of the processor
#: In what the sum of four numbers of each kind fits
SUMS = {"uint8": "uint16", "int8": "int16", "uint16": "uint32", "int16": "int32", "float16": "float32"}
SUMS |= {"float32": "float32"}


def halved(
    pixels: np.ndarray, valid: np.ndarray | None = None, *, numbers: bool = False
) -> tuple[np.ndarray, np.ndarray | None]:
    """Rows x columns x bands, and where there is data. None: everywhere.

    Each new pixel is the mean of up to four, and needs at least two that hold data. So the edge of a map doesn't become
    dark, and a few missing pixels don't grow to large holes. The `numbers` of objects aren't mixed, because the mean of
    two would be a third object.
    """
    if numbers:
        return pixels[::2, ::2], None
    height, width, bands = pixels.shape
    small = np.empty((-(-height // 2), -(-width // 2), bands), pixels.dtype)
    there = np.ones(small.shape[:2], bool)
    for top in range(0, height, STEP):
        for left in range(0, width, STEP):
            place = slice(top, top + STEP), slice(left, left + STEP)
            to = slice(top // 2, (top + STEP) // 2), slice(left // 2, (left + STEP) // 2)
            found = _halved(pixels[place], None if valid is None else valid[place], small[to])
            if found is not None:
                there[to] = found
    return small, None if there.all() else there


def _halved(pixels: np.ndarray, valid: np.ndarray | None, out: np.ndarray) -> np.ndarray | None:
    height, width = pixels.shape[:2]
    if height % 2 or width % 2:  # the last row or column counts twice
        more = (0, height % 2), (0, width % 2)
        pixels = np.pad(pixels, (*more, (0, 0)), "edge")
        valid = None if valid is None else np.pad(valid, more, "edge")
    decimals = pixels.dtype.kind == "f"
    there = valid if valid is None else valid[..., None]
    if decimals:  # a single channel can be missing
        there = np.isfinite(pixels)
    if there is None or there.all():
        total = _sums(pixels, SUMS.get(pixels.dtype.name, "float64"))
        if decimals:
            np.multiply(total, 0.25, out=out, casting="same_kind")
        elif total.dtype.kind == "f":
            out[...] = np.rint(total / 4)
        else:
            out[...] = (total + 2) >> 2
        return None
    if not there.any():
        out[...] = np.nan if decimals else 0
        return np.zeros(out.shape[:2], bool)
    exact = "float32" if pixels.dtype.name in SUMS else "float64"
    count = _sums(there, "uint8")
    found = _sums(np.where(there, pixels, 0), exact) / np.maximum(count, 1)
    kept = count >= 2
    out[...] = np.where(kept, found if decimals else np.rint(found), np.nan if decimals else 0)
    return kept.any(axis=2)


def _sums(values: np.ndarray, kind: str) -> np.ndarray:
    """Of each square of 2 x 2 pixels. First over two rows, because their numbers lie side by side in memory."""
    rows = np.add(values[::2], values[1::2], dtype=kind)
    sums = np.empty((rows.shape[0], rows.shape[1] // 2, rows.shape[2]), kind)
    for band in range(rows.shape[2]):
        np.add(rows[:, ::2, band], rows[:, 1::2, band], out=sums[..., band])
    return sums
