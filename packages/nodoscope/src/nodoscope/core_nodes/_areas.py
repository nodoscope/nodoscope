"""Number the connected areas of an image that may be too large for memory."""

from __future__ import annotations

import math
import threading
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, NamedTuple

import cv2
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from skimage.measure import label

from nodoscope_sdk import Context, Labels
from nodoscope_sdk.raster import Raster, Window

SIZE = 2048  # of the windows, in pixels
THREADS = 4  # more are hardly faster, but each needs memory for its window


def windows(raster: Raster, step: int = 0) -> list[Window]:
    """Windows that cover the image once, row by row. With `step`, each of them begins at a multiple of it."""
    if not step:
        return [tile.core for tile in raster.tiles(SIZE)]
    width, height = raster.width, raster.height
    starts = [(left, top) for top in range(0, height, step) for left in range(0, width, step)]
    return [(left, top, min(step, width - left), min(step, height - top)) for left, top in starts]


class Opened[R: Raster]:
    """An image for several threads. Each of them gets an open file of its own, which can only be read in one place."""

    def __init__(self, raster: R) -> None:
        self._raster, self._own = raster, threading.local()
        self._all: list[R] = []

    def __call__(self) -> R:
        if not hasattr(self._own, "raster"):
            self._own.raster = self._raster.again()
            self._all.append(self._own.raster)
        return self._own.raster

    def close(self) -> None:
        for each in self._all:
            each.close()


class Memory(threading.local):
    """Arrays that a thread uses again for each window. If all of it is new each time, threads wait for each other."""

    def __init__(self) -> None:
        self._all: dict[str, np.ndarray] = {}

    def __call__(self, name: str, shape: tuple[int, ...], dtype: str) -> np.ndarray:
        """With anything in it. What the thread got before under this name is gone."""
        size = math.prod(shape) * np.dtype(dtype).itemsize
        if name not in self._all or self._all[name].size < size:
            self._all[name] = np.empty(size, "uint8")
        return self._all[name][:size].view(dtype).reshape(shape)


def in_threads[R: Raster, Result](
    ctx: Context, raster: R, work: Callable[[R, Window], Result], text: str = "", over: list[Window] | None = None
) -> Iterator[Result]:
    """`work(raster, window)` for each window. The results come in the order of the windows, and few of them wait."""
    todo, waiting = over or windows(raster), deque[Future[Result]]()
    opened = Opened(raster)
    threads = max(1, min(THREADS, ctx.threads))
    ahead = threads + 1
    pool = ThreadPoolExecutor(threads)
    try:
        waiting.extend(pool.submit(lambda window: work(opened(), window), window) for window in todo[:ahead])
        for number in ctx.each(range(len(todo)), text=text):
            yield waiting.popleft().result()
            if number + ahead < len(todo):
                waiting.append(pool.submit(lambda window: work(opened(), window), todo[number + ahead]))
    finally:
        pool.shutdown(cancel_futures=True)
        opened.close()


#: Something about the pixels at the top, the bottom, on the left and on the right of a window: several rows of numbers
Lines = list[np.ndarray]


def seams(
    width: int, over: list[Window], lines: Iterable[Lines], corners: bool = True
) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    """What is known about pixels that touch each other, but are in different windows. Beyond the image there are zeros.

    `width` is that of the image, and `lines` belong to the windows, which go from left to right and then down.
    """
    shifts = (-1, 0, 1) if corners else (0,)
    above = below = side = np.zeros((0, 0), "int64")
    for (left, _, wide, high), (up, down, start, end) in zip(over, lines, strict=True):
        if not above.size:
            above, below = np.zeros((len(up), width + 2), "int64"), np.zeros((len(up), width + 2), "int64")
        for shift in shifts:
            yield above[:, left + 1 + shift : left + 1 + shift + wide], up
        if left:
            for shift in shifts:
                here = slice(max(0, -shift), high - max(0, shift))
                there = slice(max(0, shift), high + min(0, shift))
                yield side[:, there], start[:, here]
        side = end
        below[:, left + 1 : left + 1 + wide] = down
        if left + wide == width:
            above, below = below, np.zeros_like(below)


def smallest_type(most: int) -> str:
    return "uint8" if most < 2**8 else "uint16" if most < 2**16 else "uint32"


def edge_pixels(raster: Raster, window: Window, pixels: np.ndarray) -> np.ndarray:
    """Those pixels of a window that are at the edge of the whole image."""
    left, top, wide, high = window
    lines = [pixels[0]] * (top == 0) + [pixels[-1]] * (top + high == raster.height)
    lines += [pixels[:, 0]] * (left == 0) + [pixels[:, -1]] * (left + wide == raster.width)
    return np.concatenate([pixels[0, :0], *lines])


class _Part(NamedTuple):
    """What one window knows about its areas, which it numbers without looking at the others."""

    count: int
    first: np.ndarray  # for each area, where its first pixel is in the whole image, row by row
    lines: Lines  # values and numbers
    also: Any
    numbers: np.ndarray | None


class Areas[R: Raster]:
    """The areas of equal, nonzero values. `values(raster, window)` reads a window of whole or true/false numbers.

    Areas are numbered from 1 in the order in which they begin, row by row. So the size of the windows doesn't matter.
    Large images are read twice instead of being kept in memory.
    """

    def __init__(
        self,
        ctx: Context,
        raster: R,
        values: Callable[[R, Window], np.ndarray],
        *,
        corners: bool = True,
        also: Callable[[R, Window, np.ndarray], Any] | None = None,
    ) -> None:
        """`corners`: do pixels that touch only at a corner belong together?

        `also(raster, window, numbers)` can measure something in each window at the same time. The numbers are those of
        the window, and `joined` turns values for them into values for the whole areas. The results are in `found`.
        """
        self._ctx, self._raster, self._corners = ctx, raster, corners
        self._values = values
        self._windows = windows(raster)
        self._numbers: np.ndarray | None = None  # if there is only one window

        def look(part: R, window: Window) -> _Part:
            left, top, wide, _ = window
            found, numbers = self._number(part, window)
            count, first = first_pixels(numbers)
            edges = ((found[0], numbers[0]), (found[-1], numbers[-1]))
            edges += ((found[:, 0], numbers[:, 0]), (found[:, -1], numbers[:, -1]))
            lines = [np.stack([each.astype("int64") for each in line]) for line in edges]
            place = (top + first // wide) * raster.width + left + first % wide
            seen = also(part, window, numbers) if also else None
            return _Part(count, place, lines, seen, numbers if len(self._windows) == 1 else None)

        parts = list(in_threads(ctx, raster, look, "Finding areas"))
        if len(parts) == 1:
            self._numbers = parts[0].numbers
        self.found = [part.also for part in parts]
        self._ends = np.cumsum([0, *(part.count for part in parts)])  # of the areas, counted again in each window
        self._join([part.first for part in parts], [part.lines for part in parts])

    def _join(self, firsts: list[np.ndarray], lines: list[Lines]) -> None:
        """Which areas of different windows are one? From this follow the numbers that they get."""
        width, height, total = self._raster.width, self._raster.height, int(self._ends[-1])
        edges = [np.array([0])]
        for (left, top, wide, high), own, before in zip(self._windows, lines, self._ends[:-1], strict=True):
            for line in own:
                line[1] += np.where(line[1], before, 0)
            outside = (top == 0, top + high == height, left == 0, left + wide == width)
            edges += [np.unique(line[1]) for line, last in zip(own, outside, strict=True) if last]
        # Which areas go on in the window above, or in the one on the left?
        pairs = [_same(*both) for both in seams(width, self._windows, lines, self._corners)]
        one, other = np.concatenate(pairs, axis=1)
        links = coo_matrix((np.ones(len(one), bool), (one, other)), shape=(total + 1, total + 1))
        groups, group = connected_components(links, directed=False)
        begin = np.full(groups, width * height)
        np.minimum.at(begin, group, np.concatenate([[-1], *firsts]))
        self.count = groups - 1
        rank = np.empty(groups, smallest_type(self.count))
        rank[np.argsort(begin)] = np.arange(groups)
        self._final = rank[group]
        #: For each number: does the area reach the edge of the image?
        self.at_edge = np.zeros(groups, bool)
        self.at_edge[self._final[np.unique(np.concatenate(edges))]] = True
        self.at_edge[0] = False

    def _number(self, raster: R, window: Window) -> tuple[np.ndarray, np.ndarray]:
        """The values of a window, and the numbers that its areas have as long as nobody looks at the others."""
        found = self._values(raster, window)
        if found.dtype == bool:  # several times faster
            touching = 8 if self._corners else 4
            return found, cv2.connectedComponents(found.astype("uint8"), connectivity=touching)[1]
        numbers = label(found, connectivity=2 if self._corners else 1, background=0)
        return found, numbers.astype("int32", copy=False)

    def joined(self, values: Iterable[np.ndarray], how: np.ufunc, start: float) -> np.ndarray:
        """One value for each area, from those of its parts: one array for each window. The first value is for 0."""
        out = np.full(self.count + 1, start)
        how.at(out, self._final[1:], np.concatenate([part[1:] for part in values]))
        return out

    def each[Result](
        self, work: Callable[[R, Window, np.ndarray], Result], text: str = "Numbering areas"
    ) -> Iterator[Result]:
        """`work(raster, window, numbers)` for each window, with the numbers of its pixels."""
        ends = dict(zip(self._windows, zip(self._ends[:-1], self._ends[1:], strict=True), strict=True))

        def one(part: R, window: Window) -> Result:
            numbers = self._number(part, window)[1] if self._numbers is None else self._numbers
            before, after = ends[window]
            final = np.concatenate([self._final[:1], self._final[before + 1 : after + 1]])
            return work(part, window, final[numbers])

        return in_threads(self._ctx, self._raster, one, text)

    def __iter__(self) -> Iterator[tuple[Window, np.ndarray]]:
        """Each window with the numbers of its pixels."""
        return self.each(lambda _, window, numbers: (window, numbers))

    def sort(self, by: np.ndarray) -> None:
        """New numbers: the areas with the lowest value come first. Of equal ones, the order stays.

        `by` holds one value for each area, as `joined` gives them.
        """
        rank = np.zeros(self.count + 1, self._final.dtype)
        rank[1 + np.argsort(by[1:], kind="stable")] = np.arange(1, self.count + 1)
        self._final = rank[self._final]
        self.at_edge = self.at_edge[np.argsort(rank)]

    def labels(self, classes: Mapping[str, int] | None = None) -> Labels:
        known = {"objects": self.count, "classes": classes}
        with Labels.writer(like=self._raster, dtype=smallest_type(self.count), bands=1, **known) as out:
            for window, numbers in self:
                out.write(window, numbers)
        return out.result


def areas_of_classes(ctx: Context, kinds: Labels, names: Sequence[str]) -> Labels:
    """Every connected area of one class becomes an object. `kinds` says for each pixel which class it is, from 1."""

    def kind_of(part: Labels, window: Window, numbers: np.ndarray) -> np.ndarray:
        found = np.zeros(int(numbers.max()) + 1, "int64")
        found[numbers] = part.read(window)
        return found

    if len(names) == 1:  # true and false are faster than numbers
        areas = Areas(ctx, kinds, lambda part, window: part.read(window) > 0)
        return areas.labels({names[0]: areas.count})
    areas = Areas(ctx, kinds, Labels.read, also=kind_of)
    kind = areas.joined(areas.found, np.maximum, 0)
    areas.sort(kind)
    counts = np.bincount(kind[1:], minlength=len(names) + 1)[1:]
    return areas.labels(dict(zip(names, counts.tolist(), strict=True)))


def first_pixels(numbers: np.ndarray) -> tuple[int, np.ndarray]:
    """How many areas there are, and where each of them begins, row by row."""
    flat = numbers.ravel()
    begin = np.concatenate([[0], np.flatnonzero(flat[1:] != flat[:-1]) + 1])[::-1]
    first = np.zeros(int(numbers.max()) + 1, "int64")
    first[flat[begin]] = begin  # the last write wins
    return len(first) - 1, first[1:]


def _same(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    """Pairs of numbers of neighbouring pixels that have the same value. Each line holds values and numbers."""
    same = (one[0] == other[0]) & (one[0] != 0)
    return np.stack([one[1][same], other[1][same]])
