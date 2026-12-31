"""What a network sees of an image. The rules are in documentation/spec/models.md, under "What the network gets"."""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import NamedTuple

import cv2
import numpy as np
import shapely
from PIL import Image as Pillow

from nodoscope.core_nodes._areas import in_threads
from nodoscope.core_nodes._channels import GREY, find
from nodoscope.core_nodes._gaps import averaged, where_data
from nodoscope.core_nodes._look import SAMPLE, shown_range
from nodoscope.core_nodes._networks import Found
from nodoscope.core_nodes._scale import new_length, rescaling
from nodoscope_sdk import Context, Image, Model, NodeError, PixelSize
from nodoscope_sdk.raster import Tile, Window, tiles

LARGE = 2**26  # an image with more pixels doesn't have to fit into memory
STRIP = 512  # rows of the image that are read at once, for the same reason
LEAST = 0.5  # so much of a pixel, or of an object, has to hold data
ALIKE = 1.1  # pixels that differ by less than this don't have to change their size
SMALL = 4  # an image that is made so many times smaller loses its small objects
COARSEST = 4  # so many times larger than the largest that it knows, pixels show too little for a network
GAP = 16  # pixels. Where an image has no data, narrower gaps get the colours next to them


class Seen(NamedTuple):
    """What the network gets, and where the image is in it."""

    picture: np.ndarray  # channels x rows x columns
    there: np.ndarray | None  # which pixels of the image hold data. None: all of them
    left: int  # where the image begins
    top: int
    width: int  # of the image. The rest is filled
    height: int

    def only(self, found: Found) -> Found:
        """What the network has found on the image itself, in pixels from its corner."""
        boxes, there = self.inside(found.boxes)
        shapes = found.shapes
        if shapes is not None and (self.left or self.top):
            shapes = shapely.transform(shapes, lambda points: points - (self.left, self.top))
        return found._replace(boxes=boxes, shapes=shapes).where(there)

    def inside(self, boxes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Boxes in pixels from the corner of the image instead of the picture, and which of them aren't empty."""
        moved = boxes - np.tile([self.left, self.top], 2)
        moved = np.clip(moved, 0, np.tile([self.width, self.height], 2))
        left, top, right, bottom = moved.T
        full = (right > left) & (bottom > top)
        if self.there is None or not full.any():
            return moved, full
        total = cv2.integral(self.there.astype("uint8"))
        (x0, y0), (x1, y1) = np.floor([left, top]).astype("int64"), np.ceil([right, bottom]).astype("int64")
        count = total[y1, x1] - total[y0, x1] - total[y1, x0] + total[y0, x0]
        return moved, full & (count >= LEAST * (x1 - x0) * (y1 - y0))


class Eyes:
    """Makes pictures for a network, with everything that its card asks for."""

    def __init__(self, ctx: Context, image: Image, model: Model) -> None:
        self._wants = wants = model.card["input"]
        self.width, self.height = wants["width"], wants["height"]
        self._bands, self._mix = _channels(image, wants["channels"], model.name)
        self._low, self._high = (0.0, 255.0) if image.dtype == "uint8" else self._range(ctx, image)

    def whole(self, ctx: Context, image: Image) -> Seen:
        """All of the image, as small as the input of the network."""
        width, height, left, top = self.width, self.height, 0, 0
        if self._wants["fit"] == "pad":
            by = min(width / image.width, height / image.height)
            width, height = (max(1, round(length * by)) for length in (image.width, image.height))
            # Half a pixel goes to the right and to the bottom, as in the programs that train YOLO models.
            left, top = round((self.width - width) / 2 - 0.1), round((self.height - height) / 2 - 0.1)
        pixels, there = self._all(ctx, image)
        if there is not None:  # now, so that nothing else gets into the edge when it becomes smaller
            pixels = _filled(pixels, there)
        if pixels.dtype != "uint8":
            pixels = self._light(pixels)
        values = np.stack([self._resized(band, width, height) for band in np.moveaxis(pixels, 2, 0)], axis=2)
        if pixels.dtype == "uint8":
            values = self._light(values)
        if there is not None:
            there = cv2.resize(there.astype("float32"), (width, height), interpolation=cv2.INTER_AREA) >= LEAST
        return Seen(self._picture(values, left, top), there, left, top, width, height)

    def part(self, image: Image, window: Window, by: tuple[float, float]) -> Seen | None:
        """A window of the image as it would be with other pixels, `by` old ones wide and high. None if it is empty."""
        values, there = self._scaled(image, window, by)
        if there is not None:
            if not there.any():
                return None
            values = _filled(values, there)
        return Seen(self._picture(self._light(values), 0, 0), there, 0, 0, *window[2:])

    def parts(self, ctx: Context, image: Image, by: tuple[float, float], overlap: int) -> Iterator[tuple[Tile, Seen]]:
        """All parts of the image that hold data, in larger pixels. `overlap` is in percent of a part."""
        size, share = (self.width, self.height), overlap / 100
        whole = new_length(image.width, by[0]), new_length(image.height, by[1])
        every = list(tiles(*whole, size, (round(size[0] * share), round(size[1] * share))))

        def read(part: Image, window: Window) -> Seen | None:
            return self.part(part, window, by)

        text = "Looking at parts of the image"
        pictures = in_threads(ctx, image, read, text, over=[tile.window for tile in every])
        for tile, seen in zip(every, pictures, strict=True):
            if seen:
                yield tile, seen

    # --- reading ---

    def _all(self, ctx: Context, image: Image) -> tuple[np.ndarray, np.ndarray | None]:
        """The whole image. If it is large, with larger pixels."""
        by = math.ceil(math.sqrt(image.width * image.height / LARGE))
        if by <= 1:
            pixels, valid = image.look()
            pixels = self._chosen(pixels)
            there = where_data(pixels, valid)
            return pixels, None if there is None else there.all(axis=2)
        width, height = new_length(image.width, by), new_length(image.height, by)
        step = max(1, STRIP // by)
        strips = [(0, top, width, min(step, height - top)) for top in range(0, height, step)]
        values = np.empty((height, width, len(self._bands)), "float32")
        there = np.ones((height, width), bool)

        def read(part: Image, window: Window) -> tuple[Window, np.ndarray, np.ndarray | None]:
            return window, *self._scaled(part, window, (by, by))

        for (_, top, _, high), found, valid in in_threads(ctx, image, read, "Reading the image", over=strips):
            values[top : top + high] = found
            if valid is not None:
                there[top : top + high] = valid
        return values, None if there.all() else there

    def _scaled(self, image: Image, window: Window, by: tuple[float, float]) -> tuple[np.ndarray, np.ndarray | None]:
        """A window with pixels of another size, as decimals, and where it holds data. Elsewhere it has NaN."""
        left, top, wide, high = window
        values, there = np.empty((high, wide, len(self._bands)), "float32"), np.ones((high, wide), bool)
        step = max(1, int(STRIP / by[1]))
        for at in range(0, high, step):
            strip = left, top + at, wide, min(step, high - at)
            old, mean = rescaling(strip, by, (image.width, image.height))
            pixels, valid = image.look(old)
            pixels = self._chosen(pixels)
            found, share = averaged(mean, pixels.astype("float32"), where_data(pixels, valid))
            if share is not None:
                there[at : at + step] = share.min(axis=2) >= LEAST
            values[at : at + step] = found
        if there.all():
            return values, None
        values[~there] = np.nan
        return values, there

    def _chosen(self, pixels: np.ndarray) -> np.ndarray:
        """Rows x columns x those bands that the network needs."""
        if pixels.ndim == 2:
            return pixels[..., None]
        return pixels if self._bands == [*range(pixels.shape[2])] else pixels[..., self._bands]

    def _range(self, ctx: Context, image: Image) -> tuple[float, float]:
        """Black and white, if an image has other numbers than 0 to 255. From pixels that are evenly spread over it."""
        step = max(1, math.isqrt(image.width * image.height // SAMPLE))

        def some(part: Image, window: Window) -> np.ndarray:
            pixels, valid = part.look(window)
            pixels = self._chosen(pixels)[::step, ::step]
            return (pixels if valid is None else pixels[valid[::step, ::step]]).ravel()

        return shown_range(np.concatenate(list(in_threads(ctx, image, some, "Measuring the brightness"))))

    # --- what the network gets ---

    def _light(self, values: np.ndarray) -> np.ndarray:
        """From 0 to 1."""
        return np.clip((values.astype("float32", copy=False) - self._low) / max(self._high - self._low, 1e-9), 0, 1)

    def _resized(self, band: np.ndarray, width: int, height: int) -> np.ndarray:
        band = np.ascontiguousarray(band)
        if self._wants["resample"] == "linear":
            return cv2.resize(band, (width, height), interpolation=cv2.INTER_LINEAR)
        return np.asarray(Pillow.fromarray(band).resize((width, height), Pillow.Resampling.BILINEAR))

    def _picture(self, values: np.ndarray, left: int, top: int) -> np.ndarray:
        """Channels x rows x columns, as large as the input."""
        wants, (height, width), values = self._wants, values.shape[:2], values @ self._mix.T
        picture = np.empty((self.height, self.width, len(self._mix)), "float32")
        if (height, width) != (self.height, self.width):
            picture[:] = values.mean(axis=(0, 1)) if wants["fill"] is None else wants["fill"]
        picture[top : top + height, left : left + width] = values
        picture = (picture * wants["white"] - np.array(wants["mean"] or 0, "float32")) / np.array(
            wants["sd"] or 1, "float32"
        )
        return np.ascontiguousarray(picture.transpose(2, 0, 1), "float32")


def _filled(values: np.ndarray, there: np.ndarray) -> np.ndarray:
    """Where an image has no data, it gets the mean colour of the rest, and small gaps get the colours next to them.

    Black looks like a shadow, or like the night. A network that sees much of it can go wrong everywhere in the picture.
    Small gaps are mostly white: some files say that white stands for no data, and bright rocks and roofs are white too.
    """
    if not there.any():
        return np.zeros_like(values)
    gone = (~there).astype("uint8")
    small = (gone > 0) & (cv2.morphologyEx(gone, cv2.MORPH_OPEN, np.ones((GAP, GAP), "uint8")) == 0)
    there = there[..., None]
    filled = np.where(there, values, values.mean(axis=(0, 1), dtype="float64", where=there).astype(values.dtype))
    if small.any():
        nearest = cv2.distanceTransformWithLabels(gone, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)[1]
        place = np.empty(nearest.max() + 1, "int64")
        place[nearest[gone == 0]] = np.flatnonzero(gone == 0)
        filled[small] = values.reshape(-1, values.shape[2])[place[nearest[small]]]
    return filled


def say_how_small(ctx: Context, image: Image, by: tuple[float, float]) -> None:
    """If a network looks at the whole image at once."""
    if max(by) > SMALL:
        ctx.log(
            f"{image.name} was made {max(by):.0f} times smaller for the model. If small objects are missing, look at "
            "one part after the other."
        )


def factors(ctx: Context, image: Image, model: Model) -> tuple[float, float]:
    """How many pixels of the image one pixel of the training is wide and high."""
    size, known = model.card["pixel_size"], image.pixel_size
    if not size:
        return 1, 1
    trained = PixelSize(size, size, model.card["unit"])
    if not known:
        ctx.warn(
            f"{model.name} was trained with pixels of {trained}, and nobody knows how large those of {image.name} are, "
            "so they stay as they are. Add Set scale after loading the image, or Scale from flight height for drone "
            "photos."
        )
        return 1, 1
    coarsest = model.card.get("coarsest")
    most = f"pixels up to {PixelSize(coarsest, coarsest, model.card['unit'])}" if coarsest else trained
    about = f"The pixels of {image.name} are {known}, and {model.name} was trained with {most}"
    if min(known.x, known.y) > COARSEST * (coarsest or size):
        raise NodeError(
            f"{about}.",
            hint="Such an image shows too little for this model. It needs one from closer to the ground or the sample.",
        )
    by = size / known.x, size / known.y
    if all(1 / ALIKE <= each <= ALIKE for each in by):
        return 1, 1
    if max(known.x, known.y) > ALIKE * (coarsest or size):
        ctx.warn(f"{about}, so it will miss small objects.")
    return by


def _channels(image: Image, wanted: list[str], model: str) -> tuple[list[int], np.ndarray]:
    """Which bands of the image are read, and how much of each goes into every channel that the network wants."""
    if image.bands == 1:
        return [0], np.ones((len(wanted), 1), "float32")
    parts = [("red", "green", "blue") if name == "grey" else (name,) for name in wanted]
    needed = list(dict.fromkeys(name for part in parts for name in part))
    places = dict(zip(needed, find(image, needed, model), strict=True))
    bands = sorted(set(places.values()))
    mix = np.zeros((len(wanted), len(bands)), "float32")
    for row, part in zip(mix, parts, strict=True):
        for name, share in zip(part, GREY if len(part) > 1 else (1,), strict=True):
            row[bands.index(places[name])] += share
    return bands, mix
