from __future__ import annotations

import math
from dataclasses import replace
from typing import Annotated, Literal

import numpy as np

from nodoscope.core_nodes._areas import in_threads, windows
from nodoscope.core_nodes._gaps import averaged, where_data
from nodoscope.core_nodes._scale import in_pixels, new_length, rescaling
from nodoscope_sdk import Choices, Context, Image, Label, NodeError, Number, PixelSize, RasterInfo, node
from nodoscope_sdk.raster import Window

SIZE = 2048  # about how many old pixels a thread reads at once, across and down
LEAST = 0.5  # so much of a new pixel has to hold data
HALF = 0.501  # goes up, also if it is a little less than 0.5 now, because computers round every number
SAME = 1.001  # pixels that would hardly become larger stay as they are


@node(
    id="core.resize",
    version="1.0.0",
    name="Resize to pixel size",
    category="Prepare",
    method=(
        "[unit!=px] The pixels were made larger, to {size} {unit}, by averaging.",
        "[unit=px] The pixels were made {size} times as wide and high, by averaging.",
    ),
)
def resize(
    ctx: Context,
    image: Image,
    size: Annotated[float, Label("Pixel size"), Number(min=0)] = 2,
    unit: Annotated[
        Literal["nm", "um", "mm", "cm", "m", "px"],
        Choices(nm="nm", um="µm", mm="mm", cm="cm", m="m", px="old pixels"),
    ] = "px",
) -> Image:
    """Make the pixels of an image larger, so that there are fewer of them.

    Large maps become faster to work with. And images from different heights or microscopes get the same pixel size, so
    that the same settings suit all of them.

    A new pixel is the mean of the old ones that it covers. Those without data have no influence. Where they are more
    than half, there is no data afterwards. Pixels never become smaller, because that wouldn't show more.

    Args:
        size: How wide and high a new pixel is
        unit: On the ground or in the sample. With old pixels, 2 means twice as wide and high as before
    """
    if not size > 0:
        raise NodeError("A pixel needs a size above 0.")
    across, down = in_pixels(size, unit, image, "old pixels")
    if max(across, down) < SAME:
        if max(across, down) < 1 / SAME:
            ctx.warn(f"The pixels of {image.name} are larger already ({image.pixel_size}), so they stay as they are.")
        return image
    across, down = max(across, 1), max(down, 1)
    info = _larger(image.info, across, down)
    exact = "float32" if image.dtype.name in ("uint8", "int8", "float32") else "float64"

    def shrunk(part: Image, window: Window) -> tuple[Window, np.ndarray, np.ndarray | None]:
        old, mean = rescaling(window, (across, down), (image.width, image.height))
        pixels, valid = part.look(old)
        found, share = averaged(mean, pixels.astype(exact), where_data(pixels, valid))
        if pixels.dtype.kind == "f":
            if share is not None:
                found[share < LEAST] = np.nan  # a single channel can be missing
            return window, found, None
        whole = np.floor(np.nan_to_num(found) + HALF)
        return window, whole, None if share is None else share.reshape(whole.shape[:2]) >= LEAST

    step = 2 ** max(0, int(math.log2(SIZE / max(across, down))))
    with Image.writer(like=info, name=image.name, masked=image.masked) as out:
        for window, found, valid in in_threads(ctx, image, shrunk, over=windows(info, step)):
            out.write(window, found, valid)
    return out.result


def _larger(info: RasterInfo, across: float, down: float) -> RasterInfo:
    """What the new image is."""
    width, height = new_length(info.width, across), new_length(info.height, down)
    size, place = info.pixel_size, info.transform
    if size:
        size = PixelSize(size.x * across, size.y * down, size.unit)
    if place:
        a, b, c, d, e, f = place
        place = (a * across, b * down, c, d * across, e * down, f)
    return replace(info.resized(width, height), pixel_size=size, transform=place)
