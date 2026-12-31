"""Cut objects where they are narrow, also in an image that is too large for memory.

The depth of a pixel is its distance to the nearest pixel outside of its object. Whoever goes from a pixel to the
deepest one around it, again and again, ends at a peak. All pixels that lead to the same peak are a basin. Each round
part of an object has one, and so does every bump of its outline. The way from a peak to a higher one leads through a
pass. If the pass is hardly less deep than the peak, both basins belong to the same part.

A watershed that begins where the depth stands out by more than this gives the same parts. But here, each window of the
image does most of the work alone. A way that leads out of the window ends there for now, as if there were a peak. The
pass from there to the next window is as deep as this last pixel, so the two basins become one again.
"""

from __future__ import annotations

import itertools
import math
import threading
from collections import defaultdict
from collections.abc import Iterator
from contextlib import nullcontext
from typing import NamedTuple

import cv2
import numpy as np
from isal import isal_zlib

from nodoscope.core_nodes._areas import Lines, Memory, first_pixels, in_threads, seams, smallest_type, windows
from nodoscope_sdk import Context, Labels
from nodoscope_sdk.raster import Window

SMOOTH = 1  # pixels. Outlines are never smoother than that
SPARE = 128  # pixels around a window that are read at first. Thick objects need more
WIDE = 512  # pixels around it that only one window at a time may have, because of the memory
DEEPEST = 2000  # pixels. Whatever is farther from the outline counts as being this far
STRIP = 64  # rows that are worked on at a time. They fit into the memory next to the processor, a window doesn't
_PLACES = 41  # bits for the place of a pixel in the image. The other 22 are for its squared depth


class _Look(NamedTuple):
    """What one window knows about its basins. It numbers them from 1, and the first value of each list is for 0."""

    peaks: np.ndarray  # how high they are
    owners: np.ndarray  # the object that each belongs to
    firsts: np.ndarray  # where each begins in the image, row by row
    passes: np.ndarray  # as rows: two basins, the lower one of the pixels where they meet, and the higher one
    lines: Lines  # objects, basins and heights
    pixels: bytes  # the basin of each pixel


class Parts:
    """The parts of all objects, numbered from 1: first those of the first object, in the order in which they begin."""

    def __init__(self, ctx: Context, labels: Labels, narrower: float) -> None:
        """`narrower`: how much narrower a connection has to be than the smaller part. 0.1 is 10 %."""
        self._ctx, self._labels, self._narrower = ctx, labels, narrower
        self._windows, self._alone, self._memory = windows(labels), threading.Lock(), Memory()
        looks = list(in_threads(ctx, labels, self._look, "Finding round parts"))
        ends = np.cumsum([0, *(len(look.peaks) - 1 for look in looks)])  # they are counted again in each window
        passes = []
        for look, before in zip(looks, ends[:-1], strict=True):
            look.passes[:2] += before
            for line in look.lines:
                line[1] += np.where(line[1], before, 0)
            passes.append(look.passes)
        passes += [_passes(*both) for both in seams(labels.width, self._windows, [look.lines for look in looks])]
        peaks, owners, firsts = (
            np.concatenate([[0], *(each[1:] for each in lists)])
            for lists in zip(*((look.peaks, look.owners, look.firsts) for look in looks), strict=True)
        )
        part, _ = _join(peaks, np.concatenate(passes, axis=1), narrower)
        begin = np.full(len(part), labels.width * labels.height)
        np.minimum.at(begin, part, firsts)
        kept = np.unique(part)[1:]
        kept = kept[np.lexsort((begin[kept], owners[kept]))]
        self.count = len(kept)
        self._classes = labels.count_classes(owners[kept])
        rank = np.zeros(len(part), smallest_type(self.count))
        rank[kept] = np.arange(1, self.count + 1)
        final = rank[part]
        #: For each window its pixels, and the numbers of the parts that its basins belong to
        self._found = {
            window: (look.pixels, np.concatenate([final[:1], final[before + 1 : after + 1]]))
            for window, look, (before, after) in zip(self._windows, looks, itertools.pairwise(ends), strict=True)
        }

    def labels(self) -> Labels:
        def numbers(_: Labels, window: Window) -> tuple[Window, np.ndarray]:
            pixels, final = self._found[window]
            basins = np.frombuffer(isal_zlib.decompress(pixels), smallest_type(len(final) - 1))
            return window, final[basins].reshape(window[3], window[2])

        known = {"objects": self.count, "classes": self._classes}
        with Labels.writer(like=self._labels, dtype=smallest_type(self.count), bands=1, **known) as out:
            for window, pixels in in_threads(self._ctx, self._labels, numbers, "Cutting"):
                out.write(window, pixels)
        return out.result

    def _look(self, labels: Labels, window: Window) -> _Look:
        left, top, wide, high = window
        objects, layers = self._depths(labels, window)
        if not layers:
            none, lines = np.zeros(1, "int64"), [np.zeros((3, length), "int64") for length in (wide, wide, high, high)]
            return _Look(none, none, none, np.zeros((4, 0), "int64"), lines, isal_zlib.compress(bytes(wide * high), 1))
        shape, depths, peaks = objects.shape, layers[0].ravel(), [np.zeros(0, "int64")]
        basins = self._memory("basins", (objects.size,), "int32")
        basins[:] = 0
        for number, layer in enumerate(layers):
            peaks.append(self._number(layer, basins, before=sum(map(len, peaks))))
            if number:
                depths += layer.ravel()

        def place(at: np.ndarray) -> np.ndarray:
            """In the whole image, row by row. Here, all arrays have a ring of one pixel around the window."""
            down, right = np.divmod(at.astype("int64"), wide + 2)
            return (top + down - 1) * labels.width + left + right - 1

        def heights(at: np.ndarray) -> np.ndarray:
            """A deeper pixel is higher. If two are equally deep, the later one is. So there is always an order."""
            return (depths[at].astype("int64") << _PLACES) | place(at)

        def known(at: np.ndarray) -> np.ndarray:
            return np.stack([objects.ravel()[at], basins[at], heights(at)], dtype="int64")

        borders = _borders(*shape)
        ends = [top == 0, top + high == labels.height, left == 0, left + wide == labels.width]
        # Only the next window knows whether these basins go on there, and how high.
        unsure = np.concatenate([[0], *(basins[at] for at, end in zip(borders, ends, strict=True) if not end)])
        one, other = self._meetings(basins.reshape(shape))
        height = np.concatenate([[0], heights(np.concatenate(peaks))])
        part, passes = _join(height, _passes(known(one), known(other)), self._narrower, unsure)

        kept = np.unique(part)  # with 0
        rank = np.zeros(len(part), "int32")
        rank[kept] = np.arange(len(kept))
        passes[:2] = rank[passes[:2]]
        passes = _highest(passes)
        rank = rank[part]
        for rows in _strips(0, objects.size, STRIP * shape[1]):
            basins[rows] = rank[basins[rows]]
        first = np.concatenate([[0], first_pixels(basins)[1]])
        pixels = basins.reshape(shape)[1:-1, 1:-1].astype(smallest_type(len(kept) - 1))
        return _Look(
            peaks=height[kept],
            owners=objects.ravel()[first].astype("int64"),
            firsts=place(first),
            passes=passes,
            lines=[known(at) for at in borders],
            pixels=isal_zlib.compress(pixels, 1),
        )

    def _depths(self, labels: Labels, window: Window) -> tuple[np.ndarray, list[np.ndarray]]:
        """The objects of a window, and the squared depth of each pixel. Objects that touch are in different layers.

        With a ring of one pixel around the window, which is empty where the image ends. Without objects, no layers.
        """
        left, top, wide, high = window
        margin = SPARE
        while True:
            x, y = max(0, left - margin), max(0, top - margin)
            right, bottom = min(labels.width, left + wide + margin), min(labels.height, top + high + margin)
            here = slice(max(0, top - 1) - y, top + high + 1 - y), slice(max(0, left - 1) - x, left + wide + 1 - x)
            with self._alone if margin > WIDE else nullcontext():
                objects = labels.read((x, y, right - x, bottom - y))
                if not objects[here].any():
                    return objects, []
                layers = [
                    self._ringed(f"depths {number}", self._squared_depths(mask)[here], window)
                    for number, mask in enumerate(self._apart(objects))
                ]
                objects = self._ringed("objects", objects[here], window)
            # What is beyond the margin could be nearer than anything that was found.
            deepest = math.sqrt(max(layer.max() for layer in layers))
            everything = (right - x, bottom - y) == (labels.width, labels.height)
            if deepest < margin or margin > DEEPEST or everything:
                return objects, layers
            margin = min(math.ceil(deepest), DEEPEST) + 1

    def _ringed(self, name: str, pixels: np.ndarray, window: Window) -> np.ndarray:
        """A copy of the pixels of a window and of those around it. They are 0 where the image ends."""
        left, top, wide, high = window
        out = self._memory(name, (high + 2, wide + 2), pixels.dtype.str)
        out[0] = out[-1] = out[:, 0] = out[:, -1] = 0
        down, right = int(top == 0), int(left == 0)
        out[down : down + pixels.shape[0], right : right + pixels.shape[1]] = pixels
        return out

    def _squared_depths(self, mask: np.ndarray) -> np.ndarray:
        """Whole numbers, so that nothing depends on the window. Beyond the edge of the image, objects go on."""
        depths = self._memory("depths", mask.shape, "float32")
        cv2.distanceTransform(mask.view("uint8"), cv2.DIST_L2, cv2.DIST_MASK_PRECISE, dst=depths)
        np.minimum(depths, DEEPEST, out=depths)
        return np.rint(np.square(depths, out=depths), out=depths)

    def _apart(self, objects: np.ndarray) -> list[np.ndarray]:
        """Masks that together show all objects. In each of them, pixels that touch belong to the same object."""
        inside = np.not_equal(objects, 0, out=self._memory("inside", objects.shape, "bool"))
        beside = defaultdict(set)
        pairs = np.stack([objects.ravel()[at] for at in self._meetings(objects)])
        for one, other in np.unique(np.sort(pairs, axis=0), axis=1).T.tolist():
            beside[one].add(other)
            beside[other].add(one)
        if not beside:
            return [inside]
        layer: dict[int, int] = {}
        for one in sorted(beside):
            taken = {layer.get(other) for other in beside[one]}
            layer[one] = next(number for number in itertools.count() if number not in taken)
        names = np.array(sorted(layer), objects.dtype)
        at = np.searchsorted(names, objects).clip(max=len(names) - 1)
        layers = np.where(names[at] == objects, np.array([layer[name] for name in names.tolist()])[at], 0)
        return [inside & (layers == number) for number in range(max(layer.values()) + 1)]

    def _meetings(self, numbers: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The places of all pairs of pixels that touch each other and have different numbers, but not 0."""
        high, wide = numbers.shape
        found = [np.zeros((2, 0), "int64")]
        for rows in _strips(0, high):
            for down, right in ((0, 1), (1, -1), (1, 0), (1, 1)):
                here = numbers[rows.start : min(rows.stop, high - down), max(0, -right) : wide - max(0, right)]
                there = numbers[rows.start + down : rows.stop + down, max(0, right) : wide + min(0, right)]
                meet = np.not_equal(here, there, out=self._memory("some", here.shape, "bool"))
                meet &= np.not_equal(here, 0, out=self._memory("others", here.shape, "bool"))
                meet &= np.not_equal(there, 0, out=self._memory("others", here.shape, "bool"))
                at, across = np.divmod(np.flatnonzero(meet), here.shape[1])
                if len(at):
                    one = (rows.start + at) * wide + across + max(0, -right)
                    found.append(np.stack([one, one + down * wide + right]))
        return tuple(np.concatenate(found, axis=1))

    def _number(self, depths: np.ndarray, basins: np.ndarray, before: int) -> np.ndarray:
        """Write the number of its basin to each pixel that has a depth, and return the places of the peaks.

        The ring around the window only shows whether the way up leads out of it. Then the way ends at its last pixel.
        """
        high, wide = depths.shape
        deepest = self._memory("depths", depths.shape, "float32")  # nobody needs what was there before
        cv2.dilate(depths, np.ones((3, 3), "uint8"), dst=deepest)
        way = self._memory("way", depths.shape, "int32")
        for rows in _strips(1, high - 1):
            most = deepest[rows, 1:-1]
            for down, right in itertools.product((-1, 0, 1), repeat=2):
                there = depths[rows.start + down : rows.stop + down, 1 + right : wide - 1 + right]
                equal = np.equal(there, most, out=self._memory("some", most.shape, "bool"))
                np.copyto(way[rows, 1:-1], down * wide + right, where=equal)  # the last one of several counts
        way += np.arange(wide, dtype="int32")
        way += np.arange(0, high * wide, wide, dtype="int32")[:, None]
        way = way.ravel()
        for edge in _borders(high, wide):
            down, right = np.divmod(way[edge], wide)
            out = edge[(down == 0) | (down == high - 1) | (right == 0) | (right == wide - 1)]
            way[out] = out
        depths[0] = depths[-1] = depths[:, 0] = depths[:, -1] = 0

        inside = np.flatnonzero(depths)
        peaks = inside[way[inside] == inside]
        moving = inside
        while moving.size:
            next_one = way[moving]
            farther = way[next_one]
            moves = farther != next_one
            moving = moving[moves]
            way[moving] = farther[moves]
        number = deepest.view("int32").ravel()  # the same memory again
        number[peaks] = np.arange(before + 1, before + 1 + len(peaks))
        basins[inside] = number[way[inside]]
        return peaks


def _strips(begin: int, end: int, rows: int = STRIP) -> Iterator[slice]:
    for start in range(begin, end, rows):
        yield slice(start, min(start + rows, end))


def _borders(high: int, wide: int) -> list[np.ndarray]:
    """The first and last pixels of a window, inside of the ring around it: at the top, the bottom, left and right."""
    across, down = np.arange(1, wide - 1), np.arange(1, high - 1) * wide
    return [across + wide, across + (high - 2) * wide, down + 1, down + wide - 2]


def _passes(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    """Where basins of one object meet. Of each of the two pixels, the object, the basin and the height are known."""
    meet = (one[0] == other[0]) & (one[0] != 0) & (one[1] != other[1])
    one, other = one[:, meet], other[:, meet]
    return np.stack([one[1], other[1], np.minimum(one[2], other[2]), np.maximum(one[2], other[2])])


def _highest(passes: np.ndarray) -> np.ndarray:
    """Of all passes between two basins only the one that counts. A long border has thousands, and they need memory."""
    low, high = np.sort(passes[:2], axis=0)
    order = np.lexsort((passes[3], passes[2], high, low))
    low, high = low[order], high[order]
    last = np.ones(len(order), bool)
    last[:-1] = (low[1:] != low[:-1]) | (high[1:] != high[:-1])
    return passes[:, order[last]]


def _join(
    peaks: np.ndarray, passes: np.ndarray, narrower: float, unsure: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """For each basin the one with the highest peak of its part. And the passes between different parts.

    `unsure` basins stay, because not all of their passes are known. Others may join them.
    """
    itself = np.arange(len(peaks))
    part = itself
    while True:
        best = np.zeros(len(peaks), "int64")
        for side in (0, 1):
            np.maximum.at(best, passes[side], passes[2])
        # The way out of each basin, over its highest pass. If several begin at the same pixel, the steepest one counts.
        ways = [passes[np.ix_((side, 1 - side, 3), np.flatnonzero(passes[2] == best[passes[side]]))] for side in (0, 1)]
        one, other, step = np.concatenate(ways, axis=1)
        order = np.argsort(step)
        to = itself.copy()
        to[one[order]] = other[order]
        peak, pass_ = (np.sqrt(height >> _PLACES) for height in (peaks, best))
        joins = (peaks[to] > peaks) & (peak - pass_ <= np.maximum(SMOOTH, narrower * peak))
        if unsure is not None:
            joins[unsure] = False
        to = np.where(joins, to, itself)
        if not joins.any():
            return part, passes
        while (to[to] != to).any():
            to = to[to]
        part = to[part]
        passes[:2] = to[passes[:2]]
        passes = passes[:, passes[0] != passes[1]]
