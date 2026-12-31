"""An image as it would be with larger or smaller pixels.

A larger pixel is the mean of the old ones that it covers, which is what a camera farther away would have seen. Smaller
ones lie between the old ones, and show nothing new.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from scipy.sparse import csr_matrix

from nodoscope_sdk import Image, Labels, NodeError
from nodoscope_sdk.raster import Window
from nodoscope_sdk.units import METRES


def in_pixels(length: float, unit: str, image: Image | Labels, plain: str = "px") -> tuple[float, float]:
    """How many pixels a length is, across and down. `plain`: what the node calls the unit that is no real one."""
    if unit == "px":
        return length, length
    size = image.pixel_size
    if not size:
        raise NodeError(
            f"Nobody knows how large a pixel of {image.name} is.",
            hint="Add Set scale after Load images, or Scale from flight height for drone photos. Or choose "
            f"{plain} as the unit.",
        )
    return length * METRES[unit] / size.x, length * METRES[unit] / size.y


def new_length(length: int, by: float) -> int:
    """How many pixels there are then. Half a pixel or more at the end counts as one, and less is left out."""
    return max(1, int(length / by + 0.5))


def rescaling(
    window: Window, by: tuple[float, float], size: tuple[int, int]
) -> tuple[Window, Callable[[np.ndarray], np.ndarray]]:
    """What a window of new pixels needs: the window of old ones, and a function that turns their values into new ones.

    A new pixel is `by` old ones wide and high. `size` is the width and height of the image in old pixels. The function
    takes rows x columns, with or without channels, of decimals.
    """
    left, top, wide, high = window
    columns, x, width = _shares(left, wide, by[0], size[0])
    rows, y, height = _shares(top, high, by[1], size[1])

    def new_values(values: np.ndarray) -> np.ndarray:
        found = (rows @ values.reshape(height, -1)).reshape(high, width, -1)
        found = (columns @ found.transpose(1, 0, 2).reshape(width, -1)).reshape(wide, high, -1)
        return found.transpose(1, 0, 2).reshape(high, wide, *values.shape[2:])

    return (x, y, width, height), new_values


def _shares(first: int, count: int, by: float, length: int) -> tuple[csr_matrix, int, int]:
    """How much each old pixel adds to a new one, for some new ones in a row. And which old ones these are.

    A new pixel is `by` old ones wide, and one at the end can reach beyond the image, which is `length` pixels long.
    """
    if by < 1:
        return _between(first, count, by, length)
    begin = np.arange(first, first + count) * by
    end = np.minimum(begin + by, length)
    low, high = np.floor(begin).astype("int64"), np.ceil(end).astype("int64")
    many = high - low
    new = np.repeat(np.arange(count), many)
    old = np.arange(len(new)) - np.repeat(np.cumsum(many) - many - low, many)
    share = (np.minimum(old + 1, end[new]) - np.maximum(old, begin[new])) / (end - begin)[new]
    return _matrix(share, new, old, count, int(low[0]), int(high[-1]))


def _between(first: int, count: int, by: float, length: int) -> tuple[csr_matrix, int, int]:
    """Smaller pixels: each lies between the middles of two old ones."""
    middle = np.clip((np.arange(first, first + count) + 0.5) * by - 0.5, 0, length - 1)
    low = np.minimum(np.floor(middle).astype("int64"), max(0, length - 2))
    high = np.minimum(low + 1, length - 1)
    new = np.arange(count)
    share = np.concatenate([1 - (middle - low), middle - low])
    old = np.concatenate([low, high])
    return _matrix(share, np.concatenate([new, new]), old, count, int(low[0]), int(high[-1]) + 1)


def _matrix(
    share: np.ndarray, new: np.ndarray, old: np.ndarray, count: int, start: int, stop: int
) -> tuple[csr_matrix, int, int]:
    return csr_matrix((share.astype("float32"), (new, old - start)), (count, stop - start)), start, stop - start
