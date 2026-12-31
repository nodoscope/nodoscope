from __future__ import annotations

import math
from typing import Annotated, Literal

import numpy as np

from nodoscope.core_nodes._areas import Areas, in_threads
from nodoscope.core_nodes._checks import one_channel
from nodoscope_sdk import Choices, Context, Image, Labels, NodeError, Slider, node
from nodoscope_sdk.raster import Window

MOST = 0.5  # of an image. An object that covers more, and reaches its edge, is most likely the background


@node(
    id="core.threshold",
    version="1.1.0",
    name="Threshold",
    category="Segment",
    cite=(
        "[method=otsu] 10.1109/TSMC.1979.4310076",
        "[method=li] 10.1016/S0167-8655(98)00057-9",
        "[method=triangle] 10.1177/25.7.70454",
    ),
    method=(
        "[method=otsu] Objects were separated from the background with the threshold of Otsu for each image.",
        "[method=li] Objects were separated from the background with the threshold of Li for each image, which has the "
        "minimum cross entropy.",
        "[method=triangle] Objects were separated from the background with the triangle threshold for each image.",
        "[method=fixed] [objects=bright] Pixels above {value} counted as objects.",
        "[method=fixed] [objects=dark] Pixels up to {value} counted as objects.",
        "[method!=fixed] [adjust!=1] This threshold was multiplied by {adjust}.",
        "[method!=fixed] [objects=bright] It was never lower than {limit}.",
        "[method!=fixed] [objects=dark] It was never higher than {limit}.",
    ),
)
def threshold(
    ctx: Context,
    image: Image,
    method: Annotated[
        Literal["otsu", "li", "triangle", "fixed"],
        Choices(otsu="Otsu", li="Li", triangle="Triangle", fixed="Fixed value"),
    ] = "otsu",
    adjust: Annotated[float, Slider(0.1, 3, 0.05)] = 1.0,
    value: float | None = None,
    limit: float | None = None,
    objects: Annotated[Literal["bright", "dark"], Choices(bright="Brighter", dark="Darker")] = "bright",
) -> Labels:
    """Separate objects from the background by their brightness. Each connected area gets its own number.

    An automatic threshold finds something in every image, even in an empty one. If some of your images may be empty,
    set a limit.

    Args:
        method: Otsu suits objects that are clearly brighter than the rest. Li also finds dim ones. Triangle suits
            images with few objects. Fixed value uses the same threshold for all images.
        adjust: Multiplies the automatic threshold. For bright objects, less than 1 finds more.
        value: The threshold, for the method Fixed value
        limit: For bright objects the threshold never goes below this, and for dark objects never above
        objects: Are the objects brighter or darker than the background?
    """
    one_channel(image)
    if method == "fixed":
        if value is None:
            raise NodeError("The method Fixed value needs a value.", hint="Set it on the node.")
        level = value
    else:
        level = METHODS[method](*_histogram(ctx, image)) * adjust
        if limit is not None:
            level = max(level, limit) if objects == "bright" else min(level, limit)
    ctx.log(f"Threshold: {level:.5g}")
    if image.dtype.kind in "ui":
        level = math.floor(level)  # the same for whole numbers, and faster

    def chosen(part: Image, window: Window) -> np.ndarray:
        pixels, valid = part.look(window)
        found = pixels > level if objects == "bright" else pixels <= level
        return found if valid is None else found & valid

    areas = Areas(ctx, image, chosen, also=lambda part, window, numbers: np.bincount(numbers.ravel()))
    if not areas.count:
        ctx.warn(f"Nothing in {image.name} is {'above' if objects == 'bright' else 'below'} {level:.5g}.")
    elif method != "fixed":  # whoever sets a value has looked at the image
        largest = areas.joined(areas.found, np.add, 0)[areas.at_edge].max(initial=0)
        if largest > MOST * (image.info.valid_pixels or image.width * image.height):
            other = "Darker" if objects == "bright" else "Brighter"
            ctx.warn(
                f"One object covers more than half of the image. If that is the background, set Objects to {other}."
            )
    return areas.labels()


def _histogram(ctx: Context, image: Image) -> tuple[np.ndarray, np.ndarray]:
    """The values in the image, in order, and how often each occurs. Other kinds of numbers are put into 65,536 bins."""
    bins = 2**8 if image.dtype == "uint8" else 2**16

    def count(part: Image, window: Window) -> np.ndarray:
        return np.bincount(_values(part, window), minlength=bins)

    def ends(part: Image, window: Window) -> tuple[float, float]:
        found = _values(part, window)
        return (float(found.min()), float(found.max())) if found.size else (math.inf, -math.inf)

    def count_in_bins(part: Image, window: Window) -> np.ndarray:
        found = _values(part, window).astype("float64")
        at = ((found - low) / max(high - low, 1e-300) * (bins - 1)).astype("int64")
        return np.stack([np.bincount(at, minlength=bins), np.bincount(at, found, bins)])

    text = "Counting brightness"
    if image.dtype.name in ("uint8", "uint16"):
        counts = sum(in_threads(ctx, image, count, text))
        values = np.arange(bins, dtype="float64")
    else:
        lows, highs = zip(*in_threads(ctx, image, ends, "Looking for the darkest and the brightest pixel"), strict=True)
        low, high = min(lows), max(highs)
        if low > high:  # there are none
            low = high = 0.0
        counts, totals = sum(in_threads(ctx, image, count_in_bins, text))
        values = totals / np.maximum(counts, 1)  # the mean of each bin, so whole numbers stay whole
    there = counts > 0
    if not there.any():
        raise NodeError(f"{image.name} has no valid pixels.")
    return values[there], counts[there].astype("int64")


def _values(part: Image, window: Window) -> np.ndarray:
    """All that hold data, in a row."""
    pixels, valid = part.look(window)
    if pixels.dtype.kind == "f":
        valid = np.isfinite(pixels)
    return pixels.ravel() if valid is None else pixels[valid]


# --- the methods. Each gets the values and their counts. Objects are above the level that it returns. ---


def otsu(values: np.ndarray, counts: np.ndarray) -> float:
    """Make both groups as uniform as possible. The level is halfway between them.

    With the highest value of the background instead, `adjust` below 1 would turn an image with few different values
    into a single object.
    """
    if len(values) == 1:
        return float(values[0])
    below = np.cumsum(counts)[:-1]
    above = counts.sum() - below
    total = np.cumsum(counts * values)
    difference = total[:-1] / below - (total[-1] - total[:-1]) / above
    at = np.argmax(below.astype("float64") * above * difference**2)
    return float(values[at] + values[at + 1]) / 2


def li(values: np.ndarray, counts: np.ndarray) -> float:
    """Minimum cross entropy, found step by step."""
    if len(values) == 1:
        return float(values[0])
    offset = values[0]
    levels = values - offset
    count, total = np.cumsum(counts), np.cumsum(counts * levels)
    close = np.diff(levels).min() / 2
    level, step = total[-1] / count[-1], math.inf
    while abs(step) > close:
        at = np.searchsorted(levels, level, side="right") - 1
        back = total[at] / count[at]
        front = (total[-1] - total[at]) / (count[-1] - count[at])
        if back == 0:
            break
        step = (back - front) / (math.log(back) - math.log(front)) - level
        level += step
    return float(level + offset)


def triangle(values: np.ndarray, counts: np.ndarray) -> float:
    """The value farthest below a line from the peak of the histogram to the end of its longer side."""
    if len(values) == 1:
        return float(values[0])
    close = np.diff(values).min()
    steps = (values[-1] - values[0]) / close
    width = max(1, math.ceil((steps + 1) / 256)) * close  # whole numbers need bins of a whole width
    edges = values[0] - close / 2 + width * np.arange(math.ceil((steps + 1) * close / width) + 1)
    bars = np.histogram(values, edges, weights=counts)[0]
    peak, used = int(np.argmax(bars)), np.flatnonzero(bars)
    right = used[-1] - peak >= peak - used[0]
    end = used[-1] if right else used[0]
    between = np.arange(min(peak, end), max(peak, end) + 1)
    line = np.interp(between, *zip(*sorted([(peak, bars[peak]), (end, bars[end])]), strict=True))
    at = between[np.argmax(line - bars[between])]
    return float(edges[at] + edges[at + 1]) / 2


METHODS = {"otsu": otsu, "li": li, "triangle": triangle}
