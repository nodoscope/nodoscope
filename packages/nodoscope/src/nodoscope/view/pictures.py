"""Images and labels as tiles and small pictures. Runs in the view process, never in the server."""

from __future__ import annotations

import itertools
import math
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import tifffile
from PIL import Image as Pillow
from PIL import ImageOps, UnidentifiedImageError

from nodoscope.core_nodes._drawing import class_colours
from nodoscope.core_nodes._gdal import ColorInterp, rasterio
from nodoscope.core_nodes._look import (
    Look,
    colour_bands,
    halved,
    reduced,
    shown,
    shown_range,
    smaller_size,
    some,
)
from nodoscope.core_nodes._maps import some_places
from nodoscope_sdk import Labels
from nodoscope_sdk.raster import MOST_AT_ONCE, PICTURES, TIFF_ENDINGS, Raster
from nodoscope_sdk.tiff import ALONE

TILE = 512
WHOLE = 192 * 2**20  # bytes of an image that is kept in memory at full size
BINS = 64
PAGES = 16  # of a file, to look for smaller copies of the first one

# Colours for labels: neighbours in this list look different, also for people with colour blindness.
PALETTE = np.array(
    [
        (86, 180, 233), (230, 159, 0), (0, 158, 115), (240, 228, 66), (204, 121, 167), (213, 94, 0), (160, 200, 255),
        (150, 220, 120), (255, 190, 170), (120, 140, 255), (255, 140, 60), (100, 220, 210), (220, 160, 255),
    ],
    "uint8",
)  # fmt: skip


class Sizes:
    """An image in several sizes. Level 0 is the image itself, and each level has half the width of the one before.

    The file is closed again after reading, because its owner may want to move it.
    """

    def __init__(self, raster: Raster) -> None:
        self.info, self.labels = raster.info, isinstance(raster, Labels)
        self._raster, self._lock = raster, threading.Lock()
        self.first = 0  # the largest level that is kept in memory
        while raster.in_parts and self._size(self.first) > WHOLE:
            self.first += 1
        largest = max(self.info.width, self.info.height)
        self.levels = max(self.first + 1, math.ceil(math.log2(max(1, largest / TILE))) + 1)
        self._kept: dict[int, Look] = {}
        self._ranges: dict[tuple[int, ...], tuple[float, float]] = {}
        # Many maps bring smaller copies along.
        shapes = {self.shape(level): level for level in range(self.levels)}
        copies = raster.smaller() if self.first else []
        raster.close()
        self._copies = {shapes[size]: copy for copy in copies if (size := (copy.width, copy.height)) in shapes}

    def _size(self, level: int) -> int:
        width, height = self.shape(level)
        return width * height * self.info.bands * np.dtype(self.info.dtype).itemsize

    @property
    def bytes(self) -> int:
        """What it needs when all sizes were asked for. The smaller ones together are a third of the largest."""
        return self._size(self.first) * 4 // 3

    def shape(self, level: int) -> tuple[int, int]:
        return smaller_size(self.info, level)

    def level(self, number: int) -> Look:
        """All pixels of a level that fits into memory."""
        with self._lock:
            if not self._kept:
                raster = self._raster.again()
                try:
                    self._kept[self.first] = reduced(raster, self.first)
                finally:
                    raster.close()
            for each in range(self.first + 1, number + 1):
                if each not in self._kept and each in self._copies:
                    self._kept[each] = reduced(self._copies[each], 0)
                elif each not in self._kept:
                    self._kept[each] = halved(*self._kept[each - 1], numbers=self.labels)
            return self._kept[number]

    def part(self, level: int, left: int, top: int, width: int, height: int) -> Look:
        """Pixels of a level. The place is given in pixels of that level, and has to be inside."""
        if level >= self.first:
            pixels, valid = self.level(level)
            place = slice(top, top + height), slice(left, left + width)
            return pixels[place], None if valid is None else valid[place]
        copy = max((each for each in self._copies if each <= level), default=0)
        raster, times = (self._copies[copy] if copy else self._raster).again(), level - copy
        try:
            x, y = left << times, top << times
            right, bottom = min(raster.width, x + (width << times)), min(raster.height, y + (height << times))
            pixels, valid = raster.look((x, y, right - x, bottom - y))
        finally:
            raster.close()
        pixels = pixels if pixels.ndim == 3 else pixels[..., None]
        for _ in range(times):
            pixels, valid = halved(pixels, valid, numbers=self.labels)
        return pixels, valid

    def area(self, level: int, left: int, top: int, width: int, height: int) -> Look:
        """Like `part`, but of any size. If its pixels come from the file, they are read a tile at a time."""
        if level >= self.first:
            return self.part(level, left, top, width, height)
        rows = [
            [
                self.part(level, x, y, min(TILE, left + width - x), min(TILE, top + height - y))
                for x in range(left, left + width, TILE)
            ]
            for y in range(top, top + height, TILE)
        ]
        pixels = np.concatenate([np.concatenate([each for each, _ in row], axis=1) for row in rows])
        if all(valid is None for row in rows for _, valid in row):
            return pixels, None
        whole = [[np.ones(each.shape[:2], bool) if valid is None else valid for each, valid in row] for row in rows]
        return pixels, np.concatenate([np.concatenate(row, axis=1) for row in whole])

    def classes(self, numbers: np.ndarray) -> np.ndarray | None:
        """The class of each of these pixels, if they decide its colour.

        With a single one, it is more useful to see where an object ends.
        """
        return self._raster.class_of(numbers) if len(self.info.classes) > 1 else None

    def range(self, bands: list[int]) -> tuple[float, float]:
        """Black and white for the whole image, so that all of its tiles look alike."""
        wanted = tuple(bands)
        if wanted not in self._ranges:
            self._ranges[wanted] = shown_range(self.sample()[:, bands])
        return self._ranges[wanted]

    def sample(self) -> np.ndarray:
        """Pixels from all parts of the image that hold data: one row each, and one column for each channel."""
        return some(*self.level(self.first))


# --- what the editor asks for ---


def describe(sizes: Sizes) -> dict[str, Any]:
    info = sizes.info
    bands = colour_bands(info.bands, info.band_names)
    colour = len(bands) == 3 and not sizes.labels
    return {
        "width": info.width, "height": info.height, "tile": TILE, "levels": sizes.levels, "colour": colour,
        "gaps": not sizes.labels and sizes.level(sizes.first)[1] is not None, "places": some_places(info),
        "channels": [] if sizes.labels else _channels(sizes, bands if colour else []),
        "classes": _classes(info.classes) if len(info.classes) > 1 else [],
    }  # fmt: skip


def _classes(classes: Sequence[tuple[str, int]]) -> list[dict[str, Any]]:
    return [
        {"name": name, "objects": objects, "colour": colour}
        for (name, objects), colour in zip(classes, colours_of_classes(len(classes)), strict=True)
    ]


def colours_of_classes(count: int) -> list[list[int]]:
    """Of the first ones, in the order of the model."""
    return class_colours(np.arange(count) + 1).tolist()


def _channels(sizes: Sizes, together: list[int]) -> list[dict[str, Any]]:
    """How bright each channel is. Red, green and blue have one range `together`, or their colour would change."""
    info, sample = sizes.info, sizes.sample()
    joint = (0.0, 255.0) if together and info.dtype == "uint8" else sizes.range(together) if together else None
    channels = []
    for band in range(info.bands):
        values = sample[:, band].astype("float32")
        values = values[np.isfinite(values)]
        least, most = (float(values.min()), float(values.max())) if values.size else (0.0, 1.0)
        low, high = joint if joint and band in together else sizes.range([band])
        counts, _ = np.histogram(values, BINS, (least, most if most > least else least + 1))
        name = info.band_names[band] if band < len(info.band_names) else ""
        channels.append(
            {"name": name, "least": least, "most": most, "low": low, "high": high, "counts": counts.tolist()}
        )
    return channels


def tile(
    sizes: Sizes,
    level: int,
    x: int,
    y: int,
    channel: int | None = None,
    low: float | None = None,
    high: float | None = None,
    hide: Sequence[int] = (),
) -> tuple[str, bytes]:
    """One tile of a level. For labels, `hide` has the numbers of classes that aren't shown, and 1 is the first."""
    width, height = sizes.shape(level)
    left, top = x * TILE, y * TILE
    if not (0 <= left < width and 0 <= top < height):
        raise IndexError("This tile is outside the image.")
    size = min(TILE, width - left), min(TILE, height - top)
    if sizes.labels:
        # One more pixel on each side, so that outlines are right at the seams.
        x0, y0, x1, y1 = max(0, left - 1), max(0, top - 1), min(width, left + TILE + 1), min(height, top + TILE + 1)
        numbers = sizes.part(level, x0, y0, x1 - x0, y1 - y0)[0][..., 0]
        painted = paint_labels(numbers, sizes.classes(numbers), hide=hide)
        return png(painted[top - y0 : top - y0 + size[1], left - x0 : left - x0 + size[0]])
    painted = paint(sizes, sizes.part(level, left, top, *size), channel, low, high)
    return png(painted) if level == 0 else photo(painted)  # nothing may be lost where single pixels are visible


def preview(sizes: Sizes, size: int, part: Sequence[float] | None = None) -> tuple[str, bytes]:
    """The whole image, at most `size` pixels wide and high. Or a part: left, top, right and bottom, from 0 to 1."""
    left, top, right, bottom = part or (0, 0, 1, 1)

    def window(level: int) -> tuple[int, int, int, int]:
        width, height = sizes.shape(level)
        x, y = min(int(left * width), width - 1), min(int(top * height), height - 1)
        return x, y, max(1, math.ceil(right * width) - x), max(1, math.ceil(bottom * height) - y)

    level = 0
    while level + 1 < sizes.levels and max(window(level + 1)[2:]) >= size:
        level += 1
    if part is None:
        level = max(level, sizes.first)  # the largest that is in memory is good enough
    pixels, valid = sizes.area(level, *window(level))
    if sizes.labels:
        step = max(1.0, max(pixels.shape[:2]) / size)
        rows, columns = (np.arange(max(1, round(length / step))) * step for length in pixels.shape[:2])
        numbers = pixels[rows.astype(int)][:, columns.astype(int), 0]
        return png(paint_labels(numbers, sizes.classes(numbers), inside=170))
    return photo(fit(paint(sizes, (pixels, valid), None, None, None), size))


def fit(pixels: np.ndarray, size: int) -> np.ndarray:
    """At most `size` pixels wide and high."""
    height, width = pixels.shape[:2]
    factor = size / max(height, width)
    if factor >= 1:
        return pixels
    wanted = max(1, round(width * factor)), max(1, round(height * factor))
    return cv2.resize(pixels, wanted, interpolation=cv2.INTER_AREA)


def paint(sizes: Sizes, look: Look, channel: int | None, low: float | None, high: float | None) -> np.ndarray:
    """Grey, or red, green and blue. Transparent where there is no data."""
    pixels, valid = look
    bands = [channel] if channel is not None else colour_bands(sizes.info.bands, sizes.info.band_names)
    values = pixels[..., bands]
    if low is None or high is None:
        if values.dtype == "uint8" and len(bands) == 3:
            low, high = 0.0, 255.0
        else:
            low, high = sizes.range(bands)
    plain = values.dtype == "uint8" and len(bands) == 3 and (low, high) == (0, 255)
    painted = values if plain else shown(values, low, high)
    if values.dtype.kind == "f":  # a single channel can be missing
        there = np.isfinite(values).any(axis=2)
        valid = None if there.all() else there
    if valid is None:
        return painted
    colours = painted if painted.shape[2] == 3 else np.repeat(painted[..., :1], 3, axis=2)
    return np.dstack([colours, np.where(valid, 255, 0).astype("uint8")])


def paint_labels(
    labels: np.ndarray, kinds: np.ndarray | None = None, *, inside: int = 100, hide: Sequence[int] = ()
) -> np.ndarray:
    """A colour for each object, or for each class if `kinds` names them, stronger at its edge. The rest is clear."""
    painted = np.zeros((*labels.shape, 4), "uint8")
    if kinds is None:
        number = labels.astype("uint32")
        painted[..., :3] = PALETTE[(number * np.uint32(2654435761) >> np.uint32(16)) % len(PALETTE)]
    else:
        painted[..., :3] = class_colours(kinds)
    edge = np.zeros(labels.shape, bool)
    across, down = labels[:, 1:] != labels[:, :-1], labels[1:] != labels[:-1]
    edge[:, 1:] |= across
    edge[:, :-1] |= across
    edge[1:] |= down
    edge[:-1] |= down
    painted[..., 3] = np.where(edge, 255, inside)
    painted[labels == 0 if kinds is None else np.isin(kinds, [0, *hide])] = 0
    return painted


# --- files on this computer ---


def thumbnail(path: Path, size: int) -> tuple[str, bytes]:
    """A small picture of a file that the user may choose, or of a picture that a node made."""
    if path.suffix.lower() in TIFF_ENDINGS:
        with rasterio.open(f"GTIFF_DIR:{_small_page(path, size)}:{path}") as source:
            factor = min(1.0, size / max(source.width, source.height))
            shape = max(1, round(source.height * factor)), max(1, round(source.width * factor))
            bands = [band + 1 for band in colour_bands(source.count)]
            if source.count == 4 and source.colorinterp[3] == ColorInterp.alpha and source.dtypes[0] == "uint8":
                bands.append(4)
            pixels = np.moveaxis(source.read(bands, out_shape=(len(bands), *shape)), 0, -1)
        return photo(pixels if pixels.dtype == "uint8" and len(bands) > 1 else shown(pixels, *_ends(pixels)))
    with Pillow.open(path, formats=PICTURES) as picture:
        if picture.width * picture.height > MOST_AT_ONCE:
            raise ValueError(f"{path.name} is too large")
        picture.draft("RGB", (size, size))  # a JPEG file can be read at a smaller size, which is much faster
        picture = ImageOps.exif_transpose(picture)
        if picture.mode.startswith("I") or picture.mode == "F":  # more than 8 bits, which Pillow can't make smaller
            pixels = np.asarray(picture)[..., None]
            return photo(fit(shown(pixels, *_ends(pixels)), size))
        clear = picture.mode in ("RGBA", "LA", "PA") or "transparency" in picture.info
        picture.thumbnail((size, size))
        return photo(np.asarray(picture.convert("RGBA" if clear else "RGB")))


def _small_page(path: Path, size: int) -> str:
    """GDAL's name for the smallest page that is large enough. Many maps hold smaller copies of themselves.

    rasterio finds them too, but it also follows references to other files. It doesn't if it gets one page.
    """
    try:
        with tifffile.TiffFile(path, **ALONE) as tiff:
            first, pages = tiff.pages.first, itertools.islice(tiff.pages, 1, PAGES)
            named = [(str(number), page) for number, page in enumerate(pages, start=2)]
            # Those further inside have no number. On Windows, GDAL can't count beyond 2 GB.
            inside = itertools.islice(first.pages or (), PAGES)
            named += [(f"off:{page.offset}", page) for page in inside if page.offset < 2**31]
            sizes = {"1": first.imagewidth * first.imagelength}
            for name, page in named:
                if page.is_reduced and not page.is_mask and max(page.imagewidth, page.imagelength) >= size:
                    sizes[name] = page.imagewidth * page.imagelength
            return min(sizes, key=sizes.__getitem__)
    except (OSError, MemoryError):
        raise
    except Exception as error:  # a damaged file can cause any
        raise UnidentifiedImageError(f"{path.name} is no TIFF file") from error


def _ends(pixels: np.ndarray) -> tuple[float, float]:
    return shown_range(some(pixels))


# --- files for the browser ---


def _swapped(pixels: np.ndarray) -> np.ndarray:
    """OpenCV wants blue first."""
    if pixels.ndim == 2 or pixels.shape[2] == 1:
        return np.ascontiguousarray(pixels)
    return np.ascontiguousarray(pixels[..., [2, 1, 0, 3][: pixels.shape[2]]])


def png(pixels: np.ndarray) -> tuple[str, bytes]:
    return "image/png", cv2.imencode(".png", _swapped(pixels), [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes()


def photo(pixels: np.ndarray) -> tuple[str, bytes]:
    """Smaller than PNG, and faster to make. JPEG has no transparency, so such images become WebP."""
    if pixels.ndim == 3 and pixels.shape[2] == 4:
        return "image/webp", cv2.imencode(".webp", _swapped(pixels), [cv2.IMWRITE_WEBP_QUALITY, 88])[1].tobytes()
    # With all colours. The usual half of them blurs the red and blue of fluorescence images.
    full = [cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444]
    return "image/jpeg", cv2.imencode(".jpg", _swapped(pixels), [cv2.IMWRITE_JPEG_QUALITY, 90, *full])[1].tobytes()
