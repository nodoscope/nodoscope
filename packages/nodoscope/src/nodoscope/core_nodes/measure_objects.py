from __future__ import annotations

import math
import re
from contextlib import closing
from dataclasses import replace
from typing import Annotated, Any, Literal, NamedTuple

import numpy as np
import pyarrow as pa
import shapely

from nodoscope.core_nodes._areas import Opened, in_threads
from nodoscope.core_nodes._checks import same_size, sizes_in
from nodoscope.core_nodes._outlines import merged, outlines
from nodoscope_sdk import Advanced, Choices, Context, Image, Label, Labels, Objects, node
from nodoscope_sdk.raster import Window
from nodoscope_sdk.units import unit_of


@node(
    id="core.measure_objects",
    version="1.1.0",
    name="Measure objects",
    category="Measure",
    method=(
        "[!image] The size and shape of each object were measured.",
        "[image] The size, shape and brightness of each object were measured.",
    ),
)
def measure_objects(
    ctx: Context,
    labels: Labels,
    image: Image | None = None,
    unit: Annotated[
        Literal["auto", "nm", "um", "mm", "cm", "m"],
        Label("Sizes in"),
        Choices(auto="As the pixel size", nm="nm", um="µm", mm="mm", cm="cm", m="m"),
        Advanced,
    ] = "auto",
) -> Objects:
    """Size, shape and brightness of each object. Sizes are in real units if the pixel size is known, otherwise in px.

    - **class**: what it is, if a model has said it
    - **area**: number of pixels times the area of a pixel
    - **diameter**: of a circle with the same area
    - **length** and **width**: of the ellipse that fits the object best
    - **roundness**: 1 for a circle, close to 0 for a line. Area divided by the area of a circle as wide as the length
    - **solidity**: 1 if the outline has no dents. Area divided by the area inside a rubber band around the object
    - **mean, sd, min, max, total**: brightness of its pixels, for each channel. The background isn't subtracted, and
      pixels without data don't count.

    Args:
        image: Connect it to measure brightness as well.
        unit: For example cm for small plants on a map, which has metres
    """
    if image is not None:
        same_size(image, labels)
    size = labels.pixel_size or (image and image.pixel_size)
    unit, across, down = sizes_in(unit, size)
    channels = _channels(image) if image else {}
    with closing(Opened(image or labels)) as images:

        def look(part: Labels, window: Window) -> _Part | None:
            return _look(part, window, images() if image else None)

        parts = [part for part in in_threads(ctx, labels, look, "Measuring") if part]
    there, sums, light = _together(parts, len(channels))
    n, x, y, xx, yy, xy = sums
    x, y = x / n, y / n
    shapes = _whole(there, parts)
    left, top, right, bottom = shapely.bounds(shapes).T if len(shapes) else np.zeros((4, 0))
    # The spread of the pixels gives the ellipse. A pixel is a small square, which adds 1/12.
    spread_x = (xx / n - x * x + 1 / 12) * across**2
    spread_y = (yy / n - y * y + 1 / 12) * down**2
    tilt = np.hypot((spread_x - spread_y) / 2, (xy / n - x * y) * across * down)
    length = 4 * np.sqrt((spread_x + spread_y) / 2 + tilt)
    width = 4 * np.sqrt(np.maximum((spread_x + spread_y) / 2 - tilt, 0))
    area = n * across * down
    hull = shapely.area(shapely.convex_hull(shapes))
    measured: dict[str, Any] = {
        "object": there,
        "x": x,
        "y": y,
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
        **({"class": pa.array(_classes(labels, there), pa.string())} if labels.classes else {}),
        f"area_{unit}{'2' if size else ''}": area if size else n.astype("int64"),
        f"diameter_{unit}": np.sqrt(4 * area / math.pi),
        f"length_{unit}": length,
        f"width_{unit}": width,
        "roundness": area / (math.pi / 4 * length**2),
        "solidity": n / hull,
    }
    for band, name in channels.items():
        measured |= _brightness(name, light[band])
    # Labels from another program may not know how much of the map there is.
    seen = labels.info.valid_pixels if image is None or labels.info.valid_pixels else image.info.valid_pixels
    about = replace(labels.info, pixel_size=size, valid_pixels=seen)
    return Objects(measured, about, shapes, name=image.name if image else labels.name)


def _classes(labels: Labels, objects: np.ndarray) -> list[str]:
    return [labels.classes[number - 1] for number in labels.class_of(objects)]


class _Part(NamedTuple):
    """What one window knows about the objects in it."""

    objects: np.ndarray  # their numbers
    sums: np.ndarray  # of 1, x, y, x * x, y * y and x * y of their pixels
    light: np.ndarray  # channels x 5 x objects: number of values, sum, sum of squares, lowest, highest
    owners: np.ndarray  # for each outline the number of its object
    outlines: np.ndarray
    cut: np.ndarray  # does the outline reach a neighbouring window?


def _look(labels: Labels, window: Window, image: Image | None) -> _Part | None:
    left, top, wide, high = window
    pixels = labels.read(window)
    # Each row consists of lines of equal pixels. An empty column at the end keeps two rows apart.
    flat = np.pad(pixels, ((0, 0), (0, 1))).ravel()
    ends = np.append(np.flatnonzero(flat[1:] != flat[:-1]) + 1, flat.size)
    begins = np.insert(ends[:-1], 0, 0)
    lines = np.flatnonzero(flat[begins])
    if not len(lines):
        return None
    objects, own = np.unique(flat[begins[lines]], return_inverse=True)
    most = len(objects)
    row, start = np.divmod(begins[lines], wide + 1)
    count = ends[lines] - begins[lines]
    sums = _sums(own, most, row, start, count, left, top)
    light = np.zeros((0, 5, most))
    if image is not None:
        at, own = np.flatnonzero(pixels), np.repeat(own, count)
        seen, valid = image.look(window)
        values = seen.reshape(wide * high, image.bands)[at]
        if valid is not None:
            there = valid.ravel()[at]
            values, own = values[there], own[there]
        light = np.stack([_light(own, values[:, band].astype("float64"), most) for band in range(image.bands)])
    goes_on = (top > 0, left + wide < labels.width, top + high < labels.height, left > 0)
    owners, shapes = outlines(pixels, goes_on)
    x0, y0, x1, y1 = shapely.bounds(shapes).T
    cut = (np.stack([y0 == 0, x1 == wide, y1 == high, x0 == 0], axis=1) & goes_on).any(axis=1)
    corner = np.array([left, top])
    return _Part(objects, sums, light, owners, shapely.transform(shapes, lambda points: points + corner), cut)


def _sums(
    own: np.ndarray, most: int, row: np.ndarray, start: np.ndarray, count: np.ndarray, left: int, top: int
) -> np.ndarray:
    """The sums of 1, x, y, x * x, y * y and x * y over the pixels of each object, from lines of pixels.

    Whole numbers have no rounding errors, so this first adds up 2x and 2y, which are odd numbers.
    """
    end, y = start + count, 2 * row + 1
    x = end**2 - start**2
    squares = (end * (4 * end**2 - 1) - start * (4 * start**2 - 1)) // 3
    n, x, y, xx, yy, xy = (
        np.bincount(own, weights, most) for weights in (count, x, count * y, squares, count * y**2, x * y)
    )
    right, down = 2 * left, 2 * top  # from the window to the image
    xx, yy = xx + 2 * right * x + n * right**2, yy + 2 * down * y + n * down**2
    xy = xy + right * y + down * x + n * right * down
    return np.stack([n, (x + n * right) / 2, (y + n * down) / 2, xx / 4, yy / 4, xy / 4])


def _light(own: np.ndarray, values: np.ndarray, most: int) -> np.ndarray:
    there = np.isfinite(values)
    if not there.all():
        own, values = own[there], values[there]
    low, high = np.full(most, np.inf), np.full(most, -np.inf)
    np.minimum.at(low, own, values)
    np.maximum.at(high, own, values)
    return np.stack([np.bincount(own, weights, most) for weights in (None, values, values * values)] + [low, high])


def _together(parts: list[_Part], channels: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The numbers of all objects, their sums, and those of the brightness."""
    there = np.unique(np.concatenate([part.objects for part in parts])) if parts else np.zeros(0, "int64")
    sums, light = np.zeros((6, len(there))), np.zeros((channels, 5, len(there)))
    light[:, 3], light[:, 4] = np.inf, -np.inf
    for part in parts:
        at = np.searchsorted(there, part.objects)  # each object is in a window only once
        sums[:, at] += part.sums
        light[:, :3, at] += part.light[:, :3]
        light[:, 3, at] = np.minimum(light[:, 3, at], part.light[:, 3])
        light[:, 4, at] = np.maximum(light[:, 4, at], part.light[:, 4])
    return there, sums, light


def _whole(there: np.ndarray, parts: list[_Part]) -> np.ndarray:
    """One outline for each object. It has several parts if some of its pixels touch the others only at a corner."""
    if not parts:
        return np.zeros(0, object)
    owners, shapes, cut = (
        np.concatenate([getattr(part, name) for part in parts]) for name in ("owners", "outlines", "cut")
    )
    if cut.any():  # pieces on both sides of a border are one. All others touch at corners at most
        rows = np.flatnonzero(cut)
        rows = rows[np.argsort(owners[rows], kind="stable")]
        groups = np.split(rows, np.flatnonzero(np.diff(owners[rows])) + 1)
        joined = [merged(shapes[group]) for group in groups]
        owners = np.concatenate(
            [owners[~cut], *(np.full(len(new), owners[group[0]]) for new, group in zip(joined, groups, strict=True))]
        )
        shapes = np.concatenate([shapes[~cut], *joined])
    order = np.argsort(owners, kind="stable")
    at, shapes = np.searchsorted(there, owners[order]), shapes[order]
    alone = np.bincount(at, minlength=len(there)) == 1
    out = np.empty(len(there), object)
    out[alone] = shapes[alone[at]]
    several = np.flatnonzero(~alone)
    if len(several):
        out[several] = shapely.multipolygons(shapes[~alone[at]], indices=np.searchsorted(several, at[~alone[at]]))
    return out


def _channels(image: Image) -> dict[int, str]:
    """Band numbers, and names that can be part of a column name."""
    names: dict[int, str] = {}
    for band in range(image.bands):
        given = image.info.band_names[band] if image.info.band_names else ""
        name = re.sub(r"\W+", "_", given.casefold()).strip("_") or (f"c{band + 1}" if image.bands > 1 else "brightness")
        if unit_of(f"mean_{name}"):  # a channel called "nm" isn't a length
            name += "_channel"
        names[band] = name if name not in names.values() else f"{name}_{band + 1}"
    return names


def _brightness(name: str, light: np.ndarray) -> dict[str, np.ndarray]:
    count, total, squares, low, high = light
    none = count == 0
    count = np.where(none, np.nan, count)
    mean = total / count
    return {
        f"mean_{name}": mean,
        f"sd_{name}": np.sqrt(np.maximum(squares / count - mean**2, 0)),
        f"min_{name}": np.where(none, np.nan, low),
        f"max_{name}": np.where(none, np.nan, high),
        f"total_{name}": np.where(none, np.nan, total),
    }
