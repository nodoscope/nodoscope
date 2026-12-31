from __future__ import annotations

import math
import tempfile
from typing import Annotated, Literal

import cv2
import numpy as np

from nodoscope.core_nodes._areas import SIZE, in_threads, windows
from nodoscope.core_nodes._gaps import averaged, where_data
from nodoscope.core_nodes._scale import in_pixels
from nodoscope_sdk import Choices, Context, Image, NodeError, Slider, node
from nodoscope_sdk.raster import Window
from nodoscope_sdk.units import WRITTEN

IN_MEMORY = 2**28  # bytes. A larger copy is kept on disk


@node(
    id="core.subtract_background",
    version="1.1.0",
    name="Subtract background",
    category="Prepare",
    method=(
        "[objects=bright] The background, estimated with a morphological opening (radius {radius} {unit}), was "
        "subtracted.",
        "[objects=dark] The background, estimated with a morphological closing (radius {radius} {unit}), was "
        "subtracted.",
    ),
)
def subtract_background(
    ctx: Context,
    image: Image,
    radius: Annotated[float, Slider(5, 500, 5)] = 50,
    unit: Annotated[Literal["px", "um", "mm", "cm"], Choices(px="px", um="µm", mm="mm", cm="cm")] = "px",
    objects: Annotated[Literal["bright", "dark"], Choices(bright="Brighter", dark="Darker")] = "bright",
) -> Image:
    """Even out uneven light, so that one threshold fits the whole image. The background becomes black behind bright
    objects, and white behind dark ones.

    Check the result: in images without objects, this also makes noise easier to mistake for objects.

    Args:
        radius: Larger than the largest object. Everything smaller than this stays.
        unit: With a real length, the same setting suits images from any height or microscope.
        objects: Are the objects brighter or darker than the background?
    """
    wide = max(in_pixels(radius, unit, image))
    if unit != "px" and wide > max(image.width, image.height):
        raise NodeError(
            f"{radius:g} {WRITTEN[unit]} are {wide:,.0f} pixels, and {image.name} has only "
            f"{image.width:,} × {image.height:,}.",
            hint="Choose a smaller radius or another unit.",
        )
    white = np.iinfo(image.dtype).max if image.dtype.kind == "u" else 0  # other numbers can go below zero
    shrink = max(1, round(wide / 10))  # the background changes slowly, so a small copy is enough
    reach = max(1, round(wide / shrink))
    parts = windows(image, shrink * math.ceil(SIZE / shrink))  # each begins where a pixel of the small copy begins
    small = _small_copy(ctx, image, shrink, parts)
    with Image.writer(like=image) as out:
        for window in ctx.each(parts, text="Subtracting the background"):
            pixels = image.read(window).reshape(window[3], window[2], -1)
            found = np.empty(pixels.shape, image.dtype)
            for band in range(image.bands):
                sign = 1 if objects == "bright" else -1
                plane = sign * pixels[..., band].astype("float32")
                plane = np.maximum(plane - _ground(small[..., band], sign, window, shrink, reach), 0)
                found[..., band] = np.rint(np.nan_to_num(plane)) if image.dtype.kind in "ui" else plane
                if objects == "dark":
                    found[..., band] = white - found[..., band]
            out.write(window[:2], found)
    return out.result


def _small_copy(ctx: Context, image: Image, shrink: int, parts: list[Window]) -> np.ndarray:
    """The mean of each square of `shrink` x `shrink` pixels, and NaN where there is no data."""
    shape = -(-image.height // shrink), -(-image.width // shrink), image.bands
    if math.prod(shape) * 4 <= IN_MEMORY:
        small = np.empty(shape, "float32")
    else:  # a file that disappears by itself
        small = np.memmap(tempfile.TemporaryFile(dir=ctx.folder), "float32", "w+", shape=shape)

    def shrunk(part: Image, window: Window) -> np.ndarray:
        pixels, valid = part.look(window)
        there = where_data(pixels, valid)
        pixels = pixels.reshape(window[3], window[2], -1).astype("float32")
        rows, columns = -(-window[3] // shrink), -(-window[2] // shrink)
        missing = rows * shrink - window[3], columns * shrink - window[2]
        if any(missing):  # the last squares reach beyond the image, where there is no data
            there = np.ones((*pixels.shape[:2], 1), bool) if there is None else there.reshape(*pixels.shape[:2], -1)
            beyond = (0, missing[0]), (0, missing[1]), (0, 0)
            pixels, there = np.pad(pixels, beyond), np.pad(there, beyond)
        elif there is not None:
            there = there.reshape(*pixels.shape[:2], -1)
        return averaged(lambda values: _means(values, (columns, rows)), pixels, there)[0]

    for (left, top, _, _), found in zip(parts, in_threads(ctx, image, shrunk, "Shrinking", parts), strict=True):
        y, x = top // shrink, left // shrink
        small[y : y + found.shape[0], x : x + found.shape[1]] = found
    return small


def _means(pixels: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """Another width and height, for any number of channels. OpenCV takes at most four at a time."""
    parts = [
        cv2.resize(pixels[..., at : at + 4], size, interpolation=cv2.INTER_AREA).reshape(size[1], size[0], -1)
        for at in range(0, pixels.shape[2], 4)
    ]
    return parts[0] if len(parts) == 1 else np.concatenate(parts, axis=2)


def _ground(small: np.ndarray, sign: int, window: Window, shrink: int, reach: int) -> np.ndarray:
    """The brightness of the background in a window: what is left without all bright things that are smaller."""
    left, top, width, height = window
    x, y, right, bottom = left // shrink, top // shrink, -(-(left + width) // shrink), -(-(top + height) // shrink)
    margin = 4 * reach + 1  # as far as the filters below look, and one more for the space between two pixels
    x0, y0 = max(0, x - margin), max(0, y - margin)
    values = sign * np.array(small[y0 : bottom + margin, x0 : right + margin])
    there = np.isfinite(values)
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1))
    values = cv2.erode(np.where(there, values, np.inf).astype("float32"), disc)
    values = cv2.dilate(np.where(there, values, -np.inf).astype("float32"), disc)

    def blur(values: np.ndarray) -> np.ndarray:
        return cv2.GaussianBlur(values, (4 * reach + 1, 4 * reach + 1), reach / 2, borderType=cv2.BORDER_CONSTANT)

    values, _ = averaged(blur, values, there if not there.all() else np.ones_like(there))
    x1, y1 = max(x0, x - 1), max(y0, y - 1)  # one pixel more on each side, if there is one
    values = values[y1 - y0 : bottom + 1 - y0, x1 - x0 : right + 1 - x0]
    large = values.shape[1] * shrink, values.shape[0] * shrink
    values = cv2.resize(np.nan_to_num(values), large, interpolation=cv2.INTER_LINEAR)
    return values[top - y1 * shrink :, left - x1 * shrink :][:height, :width]
