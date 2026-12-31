"""Outlines of objects, along the edges of their pixels, and which pixels are inside of an outline."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import shapely
from skimage.measure import label

from nodoscope_sdk.raster import Window

# An outline goes around a piece with the piece on its right: east above a pixel, south on its right side, west below
# it, and north on its left side. The numbers of these directions are 0 to 3, so a turn to the right adds 1.
CORNERS = np.array([(0, 0), (1, 0), (1, 1), (0, 1)])  # of a pixel, where the line on each of its sides begins


def outlines(pixels: np.ndarray, goes_on: Sequence[bool] = (False,) * 4) -> tuple[np.ndarray, np.ndarray]:
    """The number of each piece, and its outline as a polygon, in pixels from the corner of `pixels`.

    Pixels that touch only at a corner belong to different pieces, so every polygon is valid: its line never touches
    itself. A hole can touch the outline at a corner.

    `goes_on`: is there more of the image at the top, on the right, at the bottom, and on the left? There an outline
    gets a point at every pixel, so that it has the same ones as its neighbour. `merged` needs that.
    """
    pieces, count = label(pixels, connectivity=1, background=0, return_num=True)
    if not count:
        return np.zeros(0, pixels.dtype), np.zeros(0, object)
    wide = pixels.shape[1] + 2  # with one empty pixel around
    flat = np.pad(pieces.astype("int32"), 1).ravel()
    ahead = (1, wide, -1, -wide)  # from one pixel to the next in each direction
    above = np.flatnonzero(flat[wide:] != flat[:-wide])  # pixels that differ from the one below them
    before = np.flatnonzero(flat[1:] != flat[:-1])  # and from the one on their right

    # A line runs straight on for some pixels and then turns. These are its first pixels, its last ones, and the turns.
    firsts, lasts, turns = [], [], []
    for way, at in enumerate((above + wide, before, above, before + 1)):
        at = at[flat[at] > 0]
        if way % 2:  # up and down: column by column
            at = at[np.argsort(at % wide, kind="stable")]
        if way >= 2:
            at = at[::-1]
        own, after = flat[at], at + ahead[way]
        turn = np.where(flat[after + ahead[way - 1]] == own, -1, np.where(flat[after] == own, 0, 1))
        ends = turn != 0
        if goes_on[way]:
            ends |= (at // wide == 1, at % wide == wide - 2, at // wide == pixels.shape[0], at % wide == 1)[way]
        ends = np.flatnonzero(ends)
        firsts.append(at[np.concatenate([[0], ends[:-1] + 1])])
        lasts.append(at[ends])
        turns.append(turn[ends])

    # After a turn, which line comes next?
    begin = np.cumsum([0, *map(len, firsts)])
    line_at, following = np.empty(flat.size, "int32"), np.empty(begin[-1], "int32")
    for way in range(4):
        line_at[firsts[way]] = np.arange(begin[way], begin[way + 1])
        for old, turn in (((way + 1) % 4, -1), ((way - 1) % 4, 1)):
            chosen = np.flatnonzero(turns[old] == turn)
            to = ahead[old] + ahead[old - 1] if turn < 0 else 0
            following[begin[old] + chosen] = line_at[lasts[old][chosen] + to]
        straight = begin[way] + np.flatnonzero(turns[way] == 0)
        following[straight] = straight + 1
    order, starts = _around(following.tolist())

    first = np.concatenate(firsts)
    corner = np.repeat(CORNERS, np.diff(begin), axis=0) + np.stack([first % wide - 1, first // wide - 1], axis=1)
    points = corner[order].astype("float64")
    ring = np.repeat(np.arange(len(starts)), np.diff([*starts, len(order)]))
    rings = shapely.linearrings(points, indices=ring)
    after = np.arange(1, len(order) + 1)
    after[np.append(starts[1:], len(order)) - 1] = starts
    (x, y), (next_x, next_y) = points.T, points[after].T
    outside = np.add.reduceat(x * next_y - next_x * y, starts) > 0  # around a hole, the line goes the other way
    pixel = first[order[starts]]
    piece = flat[pixel] - 1
    rank = np.lexsort((~outside, piece))  # for each piece the line around it, and then its holes
    own = pixel[rank][outside[rank]]
    return pixels[own // wide - 1, own % wide - 1], shapely.polygons(rings[rank], indices=piece[rank])


def merged(outlines: np.ndarray) -> np.ndarray:
    """The outlines of one object in several windows, without the borders between them."""
    whole = shapely.coverage_union_all(outlines)
    return shapely.get_parts(shapely.simplify(whole, 0, preserve_topology=False))  # leaves out points on straight lines


def inside(shapes: np.ndarray, window: Window) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The pixels of a window whose centre is in a shape, as lines: which shape, the row, where it starts and ends."""
    left, top, width, height = window
    parts, whole = shapely.get_parts(shapes, return_index=True)
    rings, part = shapely.get_rings(parts, return_index=True)
    points, ring = shapely.get_coordinates(rings, return_index=True)
    joined = ring[1:] == ring[:-1]
    one, other, own = points[:-1][joined].T, points[1:][joined].T, whole[part[ring[1:][joined]]]
    # Which rows does each side of an outline cross? The middle of row 0 is at 0.5.
    first, last = (
        np.clip(np.ceil(y - top - 0.5), 0, height) for y in (np.minimum(one[1], other[1]), np.maximum(one[1], other[1]))
    )
    count = (last - first).astype("int64")
    side = np.repeat(np.arange(len(count)), count)
    row = first.astype("int64")[side] + np.arange(len(side)) - np.repeat(np.cumsum(count) - count, count)
    slope = np.divide(other[0] - one[0], other[1] - one[1], out=np.zeros(len(count)), where=count > 0)
    x = one[0][side] + (row + top + 0.5 - one[1][side]) * slope[side]
    column = np.clip(np.ceil(x - left - 0.5), 0, width).astype("int64")
    own = own[side]
    order = np.lexsort((column, row, own))  # a row goes in and out in turns
    return own[order][::2], row[order][::2], column[order][::2], column[order][1::2]


def _around(following: list[int]) -> tuple[np.ndarray, np.ndarray]:
    """Follow the lines until each of them was used once: their order, and where in it a new outline begins."""
    new, order, starts = bytearray(b"\1") * len(following), [], []
    for start in range(len(following)):
        if new[start]:
            starts.append(len(order))
            line = start
            while new[line]:
                new[line] = 0
                order.append(line)
                line = following[line]
    return np.array(order), np.array(starts)
