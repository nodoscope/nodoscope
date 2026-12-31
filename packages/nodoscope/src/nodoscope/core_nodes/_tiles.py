"""Objects that were found in overlapping parts of an image, each of them once.

Every place belongs to one tile, the one in which it is farthest from the edge. A tile counts an object if the middle of
its box is there. So most objects count once, whatever their neighbours see. What is left are those close to the line
between two tiles, because no network draws the same box twice, and those that are too large for a tile.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

import numpy as np
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from nodoscope.core_nodes._networks import Found, shared
from nodoscope_sdk import Tile

UNSURE = 0.15  # so much of its size, a box may be in another place when the same object is seen in another tile
CLOSE = 2.0  # and at least so many pixels. A box that ends so close to the edge of a tile may have been cut off there
SAME = 0.4  # two whole boxes from different tiles that share more than this are one object
CUT = 0.5  # the same for those parts of them that both tiles can see, if one is cut off
WHOLE = 0.85  # a tile that shows so much of all pieces together shows the whole object, as good as it can
OTHER_KIND = 0.7  # and if the network calls them different things


class Once(NamedTuple):
    found: Found
    joined: int  # so many objects are made of pieces, because no tile has seen them whole
    largest: float  # the longest side of these


def once(
    parts: Sequence[tuple[Tile, Found]], width: int, height: int, overlap: float | None = None, sure: float = 0
) -> Once:
    """All objects of an image from those of its tiles, in pixels of the image. `width` and `height` are its size.

    `overlap`: from how much on the network itself takes two boxes for the same object, if it says so. `sure`: objects
    with a lower score come last. So they change nothing about the others, and count only where there is none of them.
    """
    if not parts:
        return Once(Found(np.zeros((0, 4)), np.zeros(0, "int64"), np.zeros(0), None), 0, 0)
    boxes = np.concatenate([found.boxes + np.tile([tile.left, tile.top], 2) for tile, found in parts])
    kinds, scores = (np.concatenate([getattr(found, name) for _, found in parts]) for name in ("kinds", "scores"))
    shapes = None
    if all(found.shapes is not None for _, found in parts):
        moved = [
            shapely.transform(found.shapes, lambda points, by=(tile.left, tile.top): points + by)
            for tile, found in parts
        ]
        shapes = np.concatenate(moved)
    whole = Found(boxes, kinds, scores, shapes)
    if not len(boxes):
        return Once(whole, 0, 0)

    number = np.repeat(np.arange(len(parts)), [len(found.boxes) for _, found in parts])
    window = np.array([_corners(tile.window) for tile, _ in parts], "float64")[number]
    core = np.array([_corners(tile.core) for tile, _ in parts], "float64")[number]
    size, middle = boxes[:, 2:] - boxes[:, :2], (boxes[:, :2] + boxes[:, 2:]) / 2
    slack = np.maximum(UNSURE * size, CLOSE)
    own = ((middle >= core[:, :2] - slack) & (middle <= core[:, 2:] + slack)).all(axis=1)
    cut = (boxes[:, :2] <= window[:, :2] + slack) & (window[:, :2] > 0)
    cut |= (boxes[:, 2:] >= window[:, 2:] - slack) & (window[:, 2:] < (width, height))
    cut = cut.any(axis=1)

    same = _Same(_pairs(boxes, kinds, number, window, cut, SAME if overlap is None else min(SAME, overlap)), len(boxes))
    chosen: list[int] = []
    joined, largest = 0, 0.0
    for now in (scores >= sure, scores < sure):
        for each in _best_first(np.flatnonzero(now & own & ~cut), scores):
            if not same.known[each]:
                chosen.append(each)
                same.remember(each)
        for group in same.groups(np.flatnonzero(now & own & cut), scores):
            if same.known[group].any():  # another tile has seen it whole
                continue
            near = np.concatenate([same.of(each) for each in group])
            others = near[now[near] & ~cut[near] & ~same.known[near]]
            if len(others):
                best = _best_first(others, scores)[0]
            else:
                best = group[0]
                together = np.concatenate([boxes[group, :2].min(axis=0), boxes[group, 2:].max(axis=0)])
                if scores[best] >= sure and shared(boxes[group], together).max() < WHOLE:
                    joined += 1
                    largest = max(largest, float((together[2:] - together[:2]).max()))
                boxes[best] = together
                if shapes is not None and len(group) > 1:
                    shapes[best] = shapely.union_all(shapes[group])
            chosen.append(best)
            same.remember(best)
    return Once(whole.where(np.array(chosen, "int64")), joined, largest)


class _Same:
    """Which objects are most likely the same one, seen from different tiles."""

    def __init__(self, pairs: np.ndarray, count: int) -> None:
        both = np.concatenate([pairs, pairs[::-1]], axis=1)
        order = np.argsort(both[0], kind="stable")
        self._pairs, self._others = pairs, both[1][order]
        self._begin = np.searchsorted(both[0][order], np.arange(count + 1))
        #: Has one of its other views been chosen already, or the object itself?
        self.known = np.zeros(count, bool)

    def of(self, each: int) -> np.ndarray:
        return self._others[self._begin[each] : self._begin[each + 1]]

    def remember(self, each: int) -> None:
        self.known[each] = True
        self.known[self.of(each)] = True

    def groups(self, pieces: np.ndarray, scores: np.ndarray) -> list[np.ndarray]:
        """Pieces that belong to one object. The best is first, in each group and among them."""
        if not len(pieces):
            return []
        place = np.full(len(self.known), -1)
        place[pieces] = np.arange(len(pieces))
        one, other = place[self._pairs]
        linked = (one >= 0) & (other >= 0)
        links = coo_matrix((np.ones(linked.sum(), bool), (one[linked], other[linked])), shape=(len(pieces),) * 2)
        group = connected_components(links, directed=False)[1]
        pieces = pieces[order := np.lexsort((-scores[pieces], group))]
        found = np.split(pieces, np.flatnonzero(np.diff(group[order])) + 1)
        return sorted(found, key=lambda members: -scores[members[0]])


def _pairs(
    boxes: np.ndarray, kinds: np.ndarray, number: np.ndarray, window: np.ndarray, cut: np.ndarray, most: float
) -> np.ndarray:
    """Two lines with the numbers of objects that are the same one."""
    shapes = shapely.box(*boxes.T)
    one, other = shapely.STRtree(shapes).query(shapes, predicate="intersects")
    different = (one < other) & (number[one] != number[other])
    one, other = one[different], other[different]
    cut = cut[one] | cut[other]
    # What a tile can't see doesn't count, so both boxes are cut off where the other one is.
    low = np.where(cut[:, None], np.maximum(window[one, :2], window[other, :2]), -np.inf)
    high = np.where(cut[:, None], np.minimum(window[one, 2:], window[other, 2:]), np.inf)
    seen = [np.concatenate([np.maximum(boxes[at, :2], low), np.minimum(boxes[at, 2:], high)], 1) for at in (one, other)]
    limit = np.where(kinds[one] != kinds[other], OTHER_KIND, np.where(cut, CUT, most))
    same = shared(*seen) > limit
    return np.stack([one[same], other[same]])


def _best_first(numbers: np.ndarray, scores: np.ndarray) -> np.ndarray:
    return numbers[np.argsort(-scores[numbers], kind="stable")]


def _corners(window: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    left, top, width, height = window
    return left, top, left + width, top + height
