"""How an image is shown. Used for pictures and by the viewer, never for a measurement."""

from __future__ import annotations

import math
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from nodoscope.core_nodes._channels import places
from nodoscope_sdk import Image, Labels, RasterInfo, smaller
from nodoscope_sdk.raster import Raster, Window

SAMPLE = 3_000_000  # values are enough to know the brightness of an image
GAMMA = 0.7  # makes dark parts brighter, because that is where the eye looks for faint objects
COLOURS = ("red", "green", "blue")

BLOCK = 2048  # a large image is made smaller in blocks of this size
READERS = 4  # blocks that are read at the same time
ENLARGED = 4  # times, at most, if a picture may be larger than its image

Look = tuple[np.ndarray, np.ndarray | None]  # rows x columns x channels, and where there is data. None: everywhere


def colour_bands(bands: int, names: Sequence[str] = ()) -> list[int]:
    """Red, green and blue. Without these names the first three channels, or only the first one if there are less."""
    known = places(names)
    if set(COLOURS) <= known.keys():
        return [known[name] for name in COLOURS]
    return [0, 1, 2] if bands >= 3 else [0]


def some(pixels: np.ndarray, valid: np.ndarray | None = None) -> np.ndarray:
    """Evenly spread pixels of a large image, in a row. Pixels without data aren't among them."""
    step = max(1, math.isqrt(pixels.size // SAMPLE))
    chosen = pixels[::step, ::step]
    return chosen.reshape(-1, chosen.shape[-1]) if valid is None else chosen[valid[::step, ::step]]


def shown_range(values: np.ndarray) -> tuple[float, float]:
    """Black and white, so that neither a hot pixel nor an empty background decides."""
    values = values.astype("float32", copy=False)
    values = values[np.isfinite(values)]
    if not values.size:
        return 0.0, 1.0
    low, high = np.percentile(values, (0.2, 99.8))
    return float(low), float(high)


def shown(pixels: np.ndarray, low: float, high: float, gamma: float = GAMMA) -> np.ndarray:
    """From any numbers to 0 ... 255."""
    values = (np.nan_to_num(pixels.astype("float32")) - low) / max(high - low, 1e-9)
    return (np.clip(values, 0, 1) ** gamma * 255).astype("uint8")


def halved(pixels: np.ndarray, valid: np.ndarray | None, *, numbers: bool = False) -> Look:
    """Half as wide and high, as in the copies that large files bring along. See `nodoscope_sdk.smaller`."""
    height, width, channels = pixels.shape
    if numbers or valid is not None or pixels.dtype.name not in ("uint8", "uint16") or height % 2 or width % 2:
        return smaller.halved(pixels, valid, numbers=numbers)
    # The usual photo. OpenCV gives the same numbers, and is about ten times as fast. It takes four channels at most.
    size = width // 2, height // 2
    parts = [
        cv2.resize(pixels[..., at : at + 4], size, interpolation=cv2.INTER_AREA).reshape(size[1], size[0], -1)
        for at in range(0, channels, 4)
    ]
    return parts[0] if len(parts) == 1 else np.concatenate(parts, axis=2), None


def reduced(raster: Raster, times: int, bands: list[int] | None = None) -> Look:
    """The whole image, halved so many times. A large one is read in blocks, and starts from a copy in its file."""
    numbers, best, left = isinstance(raster, Labels), raster, times
    for copy in raster.smaller() if times else []:
        step = round(math.log2(max(1, raster.width / copy.width)))
        if step <= times and (copy.width, copy.height) == smaller_size(raster, step):
            best, left = copy, times - step

    def shrunk(part: Raster, window: Window | None) -> Look:
        pixels, valid = part.look(window)
        pixels = pixels if pixels.ndim == 3 else pixels[..., None]
        if bands is not None and len(bands) < pixels.shape[2]:
            pixels = pixels[..., bands]
        for _ in range(left):
            pixels, valid = halved(pixels, valid, numbers=numbers)
        return pixels, valid

    if not best.in_parts or (best.width <= BLOCK and best.height <= BLOCK):
        part = best.again()
        try:
            return shrunk(part, None)
        finally:
            part.close()
    width, height = smaller_size(best, left)
    whole = np.empty((height, width, best.bands if bands is None else len(bands)), best.dtype)
    there = np.ones((height, width), bool)

    def row(top: int) -> None:
        part = best.again()
        try:
            for at in range(0, best.width, BLOCK):
                window = at, top, min(BLOCK, best.width - at), min(BLOCK, best.height - top)
                pixels, valid = shrunk(part, window)
                y, x = top >> left, at >> left
                place = slice(y, y + pixels.shape[0]), slice(x, x + pixels.shape[1])
                whole[place] = pixels
                if valid is not None:
                    there[place] = valid
        finally:
            part.close()

    with ThreadPoolExecutor(READERS) as threads:
        list(threads.map(row, range(0, best.height, BLOCK)))
    return whole, None if there.all() else there


def smaller_size(raster: Raster | RasterInfo, times: int) -> tuple[int, int]:
    """Width and height after it was halved so many times."""
    return -(-raster.width >> times), -(-raster.height >> times)


# --- a picture for people ---


def fitting(raster: Raster, longest: int) -> float:
    """How large a picture is, compared to its image: less than 1 to fit, or a whole number if the image is small."""
    factor = longest / max(raster.width, raster.height)
    return min(ENLARGED, math.floor(factor)) if factor > 1 else factor


def sized(raster: Raster, factor: float) -> tuple[int, int]:
    """Width and height of the picture."""
    return max(1, round(raster.width * factor)), max(1, round(raster.height * factor))


def halvings(factor: float) -> int:
    """How many times an image can be halved, so that it is still as large as the picture."""
    return max(0, math.floor(-math.log2(factor)))


def picture_of(image: Image, factor: float) -> np.ndarray:
    """Red, green and blue from 0 to 255. Black where there is no data. Dim images are made brighter."""
    bands = colour_bands(image.bands, image.info.band_names)
    pixels, valid = reduced(image, halvings(factor), bands)
    colour = len(bands) == 3
    if pixels.dtype != "uint8" or not colour:
        pixels = shown(pixels, *shown_range(some(pixels, valid)))
        if valid is not None:
            pixels[~valid] = 0
    if (size := sized(image, factor)) != (image.width, image.height):
        pixels = cv2.resize(pixels, size, interpolation=cv2.INTER_AREA if factor < 1 else cv2.INTER_LINEAR)
    return np.ascontiguousarray(pixels) if colour else cv2.cvtColor(pixels, cv2.COLOR_GRAY2RGB)
