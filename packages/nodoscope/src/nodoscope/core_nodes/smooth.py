from __future__ import annotations

import math
from typing import Annotated, Literal

import cv2
import numpy as np
from scipy import ndimage

from nodoscope.core_nodes._gaps import averaged, where_data
from nodoscope.core_nodes._scale import in_pixels
from nodoscope_sdk import Choices, Context, Image, NodeError, Slider, node
from nodoscope_sdk.units import WRITTEN

SIZE = 2048
#: Pixels. Beyond that, it takes too long
MOST = {"gaussian": 200, "median": 20}


@node(
    id="core.smooth",
    version="1.1.0",
    name="Smooth",
    category="Prepare",
    method=(
        "[method=gaussian] The images were smoothed with a Gaussian filter (sigma {size} {unit}).",
        "[method=median] The images were smoothed with a median filter (radius {size} {unit}).",
    ),
)
def smooth(
    ctx: Context,
    image: Image,
    method: Annotated[Literal["gaussian", "median"], Choices(gaussian="Blur (Gaussian)", median="Median")] = "gaussian",
    size: Annotated[float, Slider(0.5, 20, 0.5)] = 1.0,
    unit: Annotated[Literal["px", "um", "mm", "cm"], Choices(px="px", um="µm", mm="mm", cm="cm")] = "px",
) -> Image:
    """Remove noise. Edges get softer as well, so use as little as possible. Pixels without data have no influence.

    Args:
        method: Blur suits camera noise. Median removes single bright or dark pixels and keeps edges sharper.
        size: Sigma of the blur, or how far the median looks in each direction, which is at least one pixel
        unit: With a real length, the same setting suits images from any height or microscope.
    """
    sizes = in_pixels(size, unit, image)
    if max(sizes) > MOST[method]:
        raise NodeError(
            f"{size:g} {WRITTEN[unit]} are {max(sizes):,.0f} pixels of {image.name}, and this method can use up to "
            f"{MOST[method]}.",
            hint="Choose a smaller size. Or make the pixels larger before, with Resize to pixel size.",
        )
    reach = tuple(math.ceil(4 * each) if method == "gaussian" else max(1, round(each)) for each in sizes)
    with Image.writer(like=image) as out:
        for tile in ctx.each(image.tiles(max(SIZE, 4 * max(reach)), overlap=2 * max(reach))):
            pixels, valid = image.look(tile)
            there = where_data(pixels, valid)
            if method == "gaussian":
                found = _blur(pixels, there, sizes, reach)
            else:
                found = _median(pixels if there is None else _balanced(pixels, there, tile.left + tile.top), reach)
            if there is not None and found.dtype.kind == "f":
                found[~there] = np.nan  # a single channel can be missing
            out.write(tile, found)
    return out.result


def _blur(
    pixels: np.ndarray, there: np.ndarray | None, sizes: tuple[float, float], reach: tuple[int, ...]
) -> np.ndarray:
    kind = pixels.dtype  # OpenCV is less exact with whole numbers
    sides = tuple(2 * each + 1 for each in reach)
    across, down = sizes

    def blur(values: np.ndarray) -> np.ndarray:
        return cv2.GaussianBlur(values, sides, sigmaX=across, sigmaY=down, borderType=cv2.BORDER_REFLECT_101)

    exact = "float32" if kind.itemsize <= 2 or kind == "float32" else "float64"
    found, _ = averaged(blur, pixels.astype(exact), there)
    return (np.rint(np.nan_to_num(found, copy=False)) if kind.kind in "ui" else found).astype(kind, copy=False)


def _balanced(pixels: np.ndarray, there: np.ndarray, start: int) -> np.ndarray:
    """What is missing becomes a chessboard of the lowest and the highest value, so that it doesn't move the median."""
    low, high = (-np.inf, np.inf)
    if pixels.dtype.kind in "ui":
        low, high = np.iinfo(pixels.dtype).min, np.iinfo(pixels.dtype).max
    rows, columns = pixels.shape[:2]
    black = (np.arange(start, start + rows)[:, None] + np.arange(columns)) % 2 > 0
    board = np.where(black, np.array(low, pixels.dtype), np.array(high, pixels.dtype))
    return np.where(there, pixels, board if pixels.ndim == 2 else board[..., None])


def _median(pixels: np.ndarray, reach: tuple[int, ...]) -> np.ndarray:
    across, down = (2 * each + 1 for each in reach)
    if across == down and (pixels.dtype == "uint8" or (across <= 5 and pixels.dtype.name in ("uint16", "float32"))):
        return cv2.medianBlur(np.ascontiguousarray(pixels), across)  # the same result as below, only faster
    window = (down, across, 1)[: pixels.ndim]
    return ndimage.median_filter(pixels, size=window, mode="nearest")
