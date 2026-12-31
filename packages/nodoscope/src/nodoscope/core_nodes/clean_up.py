from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Annotated, Literal, NamedTuple

import numpy as np

from nodoscope.core_nodes._areas import Areas, edge_pixels, in_threads, smallest_type, windows
from nodoscope.core_nodes._scale import in_pixels
from nodoscope_sdk import Advanced, Choices, Context, Label, Labels, Number, node
from nodoscope_sdk.raster import Window

EXACT = 1 - 1e-9  # computers round every number


@node(
    id="core.clean_up",
    version="1.0.0",
    name="Clean up",
    category="Segment",
    method=(
        "[smallest!=0] Objects smaller than {smallest} {unit} were removed.",
        "[fill_holes] Holes in the objects were filled.",
        "[drop_cut] Objects that the edge of the image cuts were removed.",
    ),
)
def clean_up(
    ctx: Context,
    labels: Labels,
    smallest: Annotated[float, Label("Smallest object"), Number(min=0)] = 20,
    unit: Annotated[
        Literal["px", "um2", "mm2", "cm2", "m2"], Choices(px="px", um2="µm²", mm2="mm²", cm2="cm²", m2="m²")
    ] = "px",
    fill_holes: bool = True,
    drop_cut: Annotated[bool, Label("Remove objects cut by the edge"), Advanced] = False,
) -> Labels:
    """Remove specks and fill holes.

    Args:
        smallest: Objects with a smaller area are removed.
        unit: With a real area, the same setting suits images from any height or microscope.
        fill_holes: Fill holes that lie completely inside one object, also those that a removed speck leaves
        drop_cut: Useful for measuring sizes. For counting, better keep them.
    """
    across, down = in_pixels(1, unit.removesuffix("2"), labels)
    least = max(1, smallest * across * down * EXACT)
    holes = _Holes(ctx, labels) if fill_holes else None
    found = holes.objects if holes else list(in_threads(ctx, labels, _count, "Counting pixels"))
    sizes = np.zeros(1 + max(int(part.numbers.max(initial=0)) for part in found), "int64")
    for part in found:
        sizes[part.numbers] += part.sizes
    if holes:
        np.add.at(sizes, holes.owner, holes.sizes)
    sizes[0] = 0
    kept = sizes >= least
    if drop_cut:
        kept[np.concatenate([part.cut for part in found])] = False
    number = np.where(kept, np.cumsum(kept), 0).astype(smallest_type(kept.sum()))
    if not holes:
        done = in_threads(ctx, labels, lambda part, window: number[part.read(window)], "Writing")
    elif np.count_nonzero(sizes) == np.count_nonzero(kept):
        done = holes.filled(number)
    else:  # with some of the objects gone, there may be other holes
        done = _Holes(ctx, labels, number).filled()
    known = {"objects": int(kept.sum()), "classes": labels.count_classes(np.flatnonzero(kept))}
    with Labels.writer(like=labels, dtype=number.dtype, **known) as out:
        for window, pixels in zip(windows(labels), done, strict=True):
            out.write(window, pixels)
    return out.result


class _Objects(NamedTuple):
    """The objects in a window."""

    numbers: np.ndarray
    sizes: np.ndarray  # their pixels
    cut: np.ndarray  # the numbers of those at the edge of the image


def _count(labels: Labels, window: Window, pixels: np.ndarray | None = None) -> _Objects:
    pixels = labels.read(window) if pixels is None else pixels
    sizes = np.bincount(pixels.ravel())
    numbers = np.flatnonzero(sizes)
    return _Objects(numbers, sizes[numbers], np.unique(edge_pixels(labels, window, pixels)))


NOBODY = 2**32


class _Holes:
    """The empty areas of a label image, and for each of them the object that it is a hole of."""

    def __init__(self, ctx: Context, labels: Labels, number: np.ndarray | None = None) -> None:
        """`number`: another number for each object. Those that get 0 are gone."""
        self._number, self._last = number, threading.local()
        self._areas = Areas(ctx, labels, lambda *at: self._pixels(*at) == 0, corners=False, also=self._look)
        self.objects = [part[0] for part in self._areas.found if part[0]]
        self.sizes, low, high = (
            self._areas.joined([part[at] for part in self._areas.found], how, start)
            for at, (how, start) in enumerate(((np.add, 0), (np.minimum, NOBODY), (np.maximum, 0)), 1)
        )
        #: The only object beside it. 0: there are several, or it goes on at the edge of the image
        self.owner = np.where((low == high) & ~self._areas.at_edge, high, 0)

    def filled(self, number: np.ndarray | None = None) -> Iterator[np.ndarray]:
        """The pixels of each window. `number`: another number for each object."""
        owner = self.owner.astype(smallest_type(self.owner.max()))

        def work(labels: Labels, window: Window, areas: np.ndarray) -> np.ndarray:
            pixels = self._pixels(labels, window) + owner[areas]
            return pixels if number is None else number[pixels]

        return self._areas.each(work, "Writing")

    def _around(self, labels: Labels, window: Window) -> np.ndarray:
        """The objects of a window and one more pixel on each side, which is 0 outside of the image.

        A thread needs them several times, so it keeps them until it goes to another window.
        """
        if getattr(self._last, "window", None) != window:
            left, top, wide, tall = window
            x0, y0 = max(left - 1, 0), max(top - 1, 0)
            x1, y1 = min(left + wide + 1, labels.width), min(top + tall + 1, labels.height)
            pixels = labels.read((x0, y0, x1 - x0, y1 - y0))
            pixels = pixels if self._number is None else self._number[pixels]
            outside = (y0 - top + 1, top + tall + 1 - y1), (x0 - left + 1, left + wide + 1 - x1)
            self._last.window, self._last.pixels = window, np.pad(pixels, outside)
        return self._last.pixels

    def _pixels(self, labels: Labels, window: Window) -> np.ndarray:
        return self._around(labels, window)[1:-1, 1:-1]

    def _look(
        self, labels: Labels, window: Window, areas: np.ndarray
    ) -> tuple[_Objects | None, np.ndarray, np.ndarray, np.ndarray]:
        """The objects in it. For each area: its size, and the lowest and the highest number of an object beside it."""
        around = self._around(labels, window).ravel()
        sizes = np.bincount(areas.ravel())
        low, high = np.full(len(sizes), NOBODY), np.zeros(len(sizes), "int64")
        areas, full = np.pad(areas, 1).ravel(), around > 0
        for step in (1, window[2] + 2):  # to the right, and down
            at = np.flatnonzero(full[step:] != full[:-step])
            first = full[at]
            area, beside = areas[at + step * first], around[at + step * ~first]
            here = np.flatnonzero(area)  # the others belong to another window
            area, beside = area[here], beside[here].astype("int64")
            np.minimum.at(low, area, beside)
            np.maximum.at(high, area, beside)
        objects = _count(labels, window, self._pixels(labels, window)) if self._number is None else None
        return objects, sizes, low, high
