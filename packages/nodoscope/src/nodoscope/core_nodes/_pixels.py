"""Networks that say of every pixel what it is.

The rules are in documentation/spec/models.md, under "A class for each pixel".
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from nodoscope.core_nodes._networks import Network, NotNumbers, finished
from nodoscope.core_nodes._sight import Seen
from nodoscope_sdk import Model, NodeError

FURTHEST = 1e30  # instead of infinity, with which nobody can calculate
FAR = 20.0  # softmax: a class that is so far behind the best one doesn't change its share any more


class Sorter:
    """A network, and what its card says about its answers."""

    def __init__(self, network: Network, model: Model) -> None:
        self._network, self._name, self._output = network, model.name, model.card["output"]
        self._count = len(model.classes)

    def __call__(self, seen: Seen) -> Answer:
        return self.read(seen, *self._network(seen.picture, [self._output["scores"]]))

    def read(self, seen: Seen, found: np.ndarray) -> Answer:
        """What this answer of the network means."""
        values = found[0] if found.ndim > 2 and len(found) == 1 else found
        if values.ndim == 3 and self._count > 1 and 1 in (values.shape[0], values.shape[2]):
            values = values[0] if values.shape[0] == 1 else values[..., 0]
        if values.ndim == 2:  # nothing for each class, so either there is only one, or these are their numbers
            values = self._numbers(values) if self._count > 1 else values[None]
            return self._answer(seen, values)
        if values.ndim == 3 and values.shape[2] == self._count != values.shape[0]:  # as in networks from Keras
            values = np.moveaxis(values, 2, 0)
        if values.ndim != 3 or len(values) != self._count:
            raise NodeError(
                f"The network of {self._name} gives {' x '.join(map(str, found.shape))} numbers for the pixels, not "
                f"{self._count} for each of them.",
                hint=f"Its card doesn't fit to the file. It names {self._count} classes. If the network also has one "
                "for the background, add an empty name for it.",
            )
        return self._answer(seen, values)

    def _answer(self, seen: Seen, values: np.ndarray) -> Answer:
        if values.dtype.kind == "f":
            least, most = values.min(), values.max()
            if np.isnan(least):
                raise NotNumbers(self._name)
            if np.isinf([least, most]).any():
                values = np.clip(values.astype("float32", copy=False), -FURTHEST, FURTHEST)
        return Answer(seen, values, self._output["finish"])

    def _numbers(self, values: np.ndarray) -> np.ndarray:
        if np.isnan(values.max()):
            raise NotNumbers(self._name)
        most = int(values.max())
        if values.min() < 0 or most >= self._count:
            raise NodeError(
                f"{self._name} has found something with the number {most}, but its card has only {self._count} "
                "classes.",
                hint="Correct the list of classes. The first one has the number 0.",
            )
        return np.rint(values).astype("int16")


class Answer:
    """What a network says about an image, or about a part of it. It can be asked about any place in there.

    Its own pixels are often larger than those that it got. The numbers of the classes are enlarged first, and compared
    then, as in the programs that train such networks. So the edge between two classes isn't a staircase.
    """

    def __init__(self, seen: Seen, values: np.ndarray, finish: str) -> None:
        """`values`: classes x rows x columns, or rows x columns with the number of a class for each pixel."""
        self.numbers = values.ndim == 2
        self._values, self._finish = values if self.numbers else values.astype("float32", copy=False), finish
        high, wide = seen.picture.shape[1:]
        self._rows = _Line(values.shape[-2] / high, seen.top, seen.height)
        self._columns = _Line(values.shape[-1] / wide, seen.left, seen.width)

    def best(self, x: np.ndarray, y: np.ndarray, sure: bool = True) -> tuple[np.ndarray, np.ndarray | None]:
        """For each row of `y` and each column of `x`: the most likely class, and with `sure`, its score from 0 to 1.

        The places are in pixels that the network got, from the corner of what it has seen of the image, and in order.
        The middle of the first pixel is at 0.5.
        """
        if self.numbers:
            found = self._values[self._rows.nearest(y)[:, None], self._columns.nearest(x)]
            return found, np.ones(found.shape, "float32") if sure else None
        rows, columns = self._rows.between(y), self._columns.between(x)
        here = self._values[:, rows.needed, columns.needed]
        # Between its neighbours, a value is never larger or smaller than all of them. So most classes can't win here.
        most, least = here.max(axis=(1, 2)), here.min(axis=(1, 2)).max()
        possible = np.flatnonzero(most >= least)
        shape = len(y), len(x)
        if len(possible) == 1 and not sure:
            return np.full(shape, possible[0], "int16"), None
        kind, best = np.full(shape, possible[0], "int16"), _enlarged(here[possible[0]], rows, columns)
        for each in possible[1:]:
            value = _enlarged(here[each], rows, columns)
            better = value > best
            np.copyto(best, value, where=better)
            np.copyto(kind, np.int16(each), where=better)
        if not sure:
            return kind, None
        if self._finish != "softmax":
            return kind, finished(best, self._finish)
        total = np.zeros(shape, "float32")
        for each in np.flatnonzero(most >= least - FAR):
            total += np.exp(_enlarged(here[each], rows, columns) - best)
        return kind, 1 / total


class _Between(NamedTuple):
    """Where some places are among the numbers of an answer: behind which one, and how close to the next."""

    needed: slice  # of all numbers. The others count from where this begins
    first: np.ndarray
    second: np.ndarray
    share: np.ndarray


class _Line:
    """The columns of an answer, or its rows.

    Only those count that show the image. A picture can be filled around it, and nothing of that may get inside.
    """

    def __init__(self, share: float, begin: int, count: int) -> None:
        """`share`: how many there are for each pixel that the network got. The image has `count` of these pixels."""
        self._share, self._begin = share, begin
        self._low = round(begin * share)
        self._high = max(self._low, round((begin + count) * share) - 1)

    def nearest(self, places: np.ndarray) -> np.ndarray:
        return np.clip(np.floor((places + self._begin) * self._share).astype("int64"), self._low, self._high)

    def between(self, places: np.ndarray) -> _Between:
        places = np.clip((places + self._begin) * self._share - 0.5, self._low, self._high)
        first = np.minimum(places.astype("int64"), max(self._low, self._high - 1))
        start, stop = int(first[0]), min(self._high, int(first[-1]) + 1) + 1
        near, share = first - start, (places - first).astype("float32")
        return _Between(slice(start, stop), near, np.minimum(near + 1, stop - start - 1), share)


def _enlarged(values: np.ndarray, rows: _Between, columns: _Between) -> np.ndarray:
    lines = values[rows.first]
    if rows.share.any():
        lines = lines + rows.share[:, None] * (values[rows.second] - lines)
    found = lines[:, columns.first]
    if columns.share.any():
        found = found + columns.share * (lines[:, columns.second] - found)
    return found
