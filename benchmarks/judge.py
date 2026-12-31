"""How good are boxes, compared with those that people have drawn? As usual for the photos of COCO."""

from __future__ import annotations

import numpy as np

from nodoscope.core_nodes._networks import shared

SAME = 0.5  # a box is right if it shares so much of the joint area with an object

#: For each photo: the scores of the boxes, which of them are right, and how many objects there are
Judged = tuple[np.ndarray, np.ndarray, int]


def judged(boxes: np.ndarray, scores: np.ndarray, there: np.ndarray) -> Judged:
    """The best box is the first to choose, among those objects that are still free.

    So, the answer for all boxes above any score is the same as if there were no others.
    """
    good, free = np.zeros(len(boxes), bool), np.ones(len(there), bool)
    if len(there):
        for number in np.argsort(-scores, kind="stable"):
            overlap = shared(boxes[number], there) * free
            if overlap.max() >= SAME:
                free[overlap.argmax()] = False
                good[number] = True
    return scores, good, len(there)


def values(photos: list[Judged], score: float = 0) -> np.ndarray:
    """F1, precision, recall, by how much the count is off in total, and in a photo (mean, without its direction)."""
    hits, number, there = np.array([(good[s >= score].sum(), (s >= score).sum(), n) for s, good, n in photos]).T
    precision, recall = hits.sum() / max(number.sum(), 1), hits.sum() / there.sum()
    f1 = 2 * hits.sum() / (number.sum() + there.sum())
    return np.array([f1, precision, recall, number.sum() / there.sum() - 1, np.abs(number / there - 1).mean()])


def average_precision(photos: list[Judged]) -> float:
    """AP50: the mean precision at 101 values of the recall, whatever score is chosen."""
    scores, good = (np.concatenate([each[part] for each in photos]) for part in (0, 1))
    hits = np.cumsum(good[np.argsort(-scores, kind="stable")])
    recall, precision = hits / sum(each[2] for each in photos), hits / np.arange(1, len(hits) + 1)
    best = np.append(np.maximum.accumulate(precision[::-1])[::-1], 0)
    return float(best[np.searchsorted(recall, np.linspace(0, 1, 101))].mean())


def head(*first: str) -> None:
    cells = *first, "F1", "Precision", "Recall", "Count", "Off by, for each photo"
    print(f"\n| {' | '.join(cells)} |\n{'|---' * len(cells)}|")


def line(*first: object, of: np.ndarray, strong: bool = False) -> None:
    f1, precision, recall, count, off = of
    cells = *first, f"{f1:.3f}", f"{precision:.3f}", f"{recall:.3f}", f"{count:+.1%}", f"{off:.1%}"
    print("| " + " | ".join(f"**{cell}**" if strong else str(cell) for cell in cells) + " |", flush=True)
