from __future__ import annotations

import math
from typing import Annotated, Any, NamedTuple

import numpy as np
import pyarrow as pa

from nodoscope.core_nodes import _counts, _regions
from nodoscope.core_nodes._checks import same_image
from nodoscope.core_nodes._match import Names, partners
from nodoscope.core_nodes._rows import short
from nodoscope_sdk import (
    Advanced,
    Collection,
    Column,
    Context,
    Expand,
    File,
    Label,
    NodeError,
    Number,
    Objects,
    Regions,
    Table,
    node,
)

MANY = 50  # objects, from which on a count is mostly followed, even if the difference could be chance
FEW = 0.05  # of the objects. If less are missing, nobody needs a warning


class Fitted(NamedTuple):
    objects: Expand[Objects]
    chart: File
    rows: Annotated[Table, Label("Side by side")]
    summary: Table


@node(
    id="core.fit_to_counts",
    version="1.0.0",
    name="Fit to counts by hand",
    category="Check",
    saves=True,
    passes=True,
    learns=("manual",),
    cite=("10.1111/j.2517-6161.1974.tb00994.x", "10.2307/2532051"),
    method=(
        "The lowest score of an object was fitted to counts that a person had made. The new score was only used if it "
        "brought these counts closer when each of them was left out once.",
    ),
)
def fit_to_counts(
    ctx: Context,
    objects: Collection[Objects],
    manual: Annotated[Collection[Table], Label("By hand")],
    unsure: Annotated[Collection[Objects] | None, Label("Less sure")] = None,
    regions: Collection[Regions] | None = None,
    by_hand: Annotated[str | None, Label("Counts by hand"), Column("manual", numbers=True), Advanced] = None,
    names: Annotated[str | None, Label("Names by hand"), Column("manual"), Advanced] = None,
    title: str | None = None,
    name: Annotated[str, Label("File name")] = "fitted to counts",
    width: Annotated[int, Label("Picture width"), Number(min=60, max=400, unit="mm"), Advanced] = 100,
) -> Fitted:
    """Count a few images by hand, and get better counts for all of them.

    A model gives each object a score, and only those above the lowest score count. But no score is right for every
    field: the same model can miss a third of the plants in one, and none in another. This node looks at the images
    that you have counted, and finds the score with which the numbers fit. Then it uses this score for all images.

    **Two or three images are enough** if they show many objects. Take them by chance, and not those that look wrong.
    Count what the model is asked to find: if it knows several kinds, choose yours under Only these in Detect objects.

    **It checks itself.** Each image is compared with a score that fits only the others. If that isn't better than
    the usual score, nothing changes. So the numbers here say how good the counts are in images that nobody has
    counted. To be sure of these numbers, count five images or more, because two can be right by chance.

    - **found**: how many objects an image has with a score that fits only the other counts
    - **before** and **now**: with the usual score, and in the result
    - **lowest_score**: the new one. It is empty if the usual one is still the best
    - The other numbers are explained in Compare with manual counts, which isn't needed after this node

    Until you have counted something, the objects go on as they are.

    Args:
        objects: From Detect objects
        manual: From Count by hand or Load table
        unsure: From Detect objects. If you count more than it has found, the best of these are added
        regions: If you have counted in plots or other regions, the same ones
        by_hand: Empty means count, or the only column with numbers
        names: The column with the names of the plots or images. Empty means the one with names that fit
        title: Written above the chart
        name: Without an ending
        width: A column in a journal is about 85 mm wide, and a page 180 mm
    """
    _need_scores(objects, unsure)
    known, areas = _places(objects, regions)
    rows, real = _counts.by_hand(ctx, known, manual, by_hand, names, "Connect these regions with this node as well.")
    if areas:
        _counts.say_what_is_hidden(ctx, regions, manual, {known.shown[row] for row in rows})
    counted = _counted(ctx, objects, unsure, areas, known, rows, real)
    _counts.say_what_stands_out(ctx, known, rows, np.array([counted.usual, real]))
    score, checked = counted.best()
    both = np.array([checked, real])
    if (both == np.rint(both)).all():
        both = both.astype("int64")
    summary = _summary(both, counted.usual, score)
    what = f"{'region' if areas else 'image'}{'' if len(rows) == 1 else 's'}"
    _say(ctx, counted, summary, what, unsure is None)
    before = None if score is None else counted.usual
    about, places = _counts.in_words(summary, what), [known.shown[row] for row in rows]
    chart = _counts.chart(name, width, title, about, both, places, before)
    side = _counts.side_by_side(known, rows, both) | {"before": counted.usual, "now": counted.found(score)}
    return Fitted(
        {item: _from(score, table, unsure.get(item) if unsure else None) for item, table in objects.items()},
        chart,
        Table(side),
        Table({key: [value] for key, value in summary.items()}),
    )


# --- the score ---


class Counted(NamedTuple):
    """What was found in the images or regions that a person has counted."""

    scores: np.ndarray  # of every object, the best first, also of those that are less sure
    place: np.ndarray  # where each of them is: 0, 1, 2 …
    usual: np.ndarray  # how many each place has with the score of Detect objects
    real: np.ndarray  # and how many the person has counted there

    def found(self, score: float | None) -> np.ndarray:
        """How many each place has from this score on. None: with the usual one."""
        if score is None:
            return self.usual
        return np.bincount(self.place[self.scores >= score], minlength=len(self.real))

    def fitted(self, without: int | None = None) -> float | None:
        """The score that gives as many objects as there should be, or None if that is the usual one.

        `without`: as if nobody had counted there."""
        kept = np.ones(len(self.real), bool)
        if without is not None:
            kept[without] = False
        scores = self.scores[kept[self.place]]
        now = int(self.usual[kept].sum())
        wanted = min(round(should_be(self.real[kept].sum(), now)), len(scores))
        if wanted == now:
            return None
        if wanted == len(scores):
            return math.floor(scores[-1] * 100) / 100
        return _between(scores[wanted], scores[wanted - 1])

    def left_out(self) -> np.ndarray:
        """How many each place has with the score that fits all the others."""
        return np.array([self.found(self.fitted(without=at))[at] for at in range(len(self.real))], int)

    def best(self) -> tuple[float | None, np.ndarray]:
        """The score to use, and how many each place has with a score that wasn't fitted to its own count.

        None: the usual score, if no other one is closer in this check."""
        left_out, score = self.left_out(), None
        if np.abs(left_out - self.real).sum() < np.abs(self.usual - self.real).sum():
            score = self.fitted()
        return score, self.usual if score is None else left_out


def should_be(real: float, now: float) -> float:
    """How many objects there should be, if `now` were found where a person has counted `real`.

    Not always `real`, because it is only a sample: two photos with 7 trees each say little about all the others. By
    chance alone, two numbers around n are apart by about the root of 2 n. A difference that is much larger is
    followed nearly to the end, and so is every one between large numbers. It is never less than 1, if something was
    found.
    """
    many, gap = max(real, now), real - now
    if not gap:
        return now
    return now + gap * max(many / (many + MANY), 1 - 2 * many / gap**2)


def _between(low: float, high: float) -> float:
    """A number that is easy to write: above `low`, and at most `high`."""
    for digits in range(1, 16):
        middle = round((low + high) / 2, digits)
        if low < middle <= high:
            return middle
    return float(high)


# --- what was counted ---


def _need_scores(objects: Collection[Objects], unsure: Collection[Objects] | None) -> None:
    for tables in (objects, unsure or {}):
        table = next(iter(tables.values()), None)
        if table is not None and "score" not in table:
            raise NodeError(
                "These objects have no score, so there is nothing to fit.",
                hint="This node is for the objects of Detect objects. Compare others with Compare with manual counts.",
            )


def _places(objects: Collection[Objects], regions: Collection[Regions] | None) -> tuple[Names, dict[str, Regions]]:
    """Every image, or every region of every image."""
    known, areas = Names([], []), {}
    for item in objects:
        if regions is None:
            known.add([item], [None])
            continue
        own = next(iter(regions.values())) if len(regions) == 1 else regions.get(item)
        if own is None:
            raise NodeError(f"There are no regions for {item}.", hint="Items are matched by name.")
        areas[item] = own
        known.add([item] * len(own), own["region"].tolist())
    partners(known, known, "the regions")  # no name is there twice
    return known, areas


def _counted(
    ctx: Context,
    objects: Collection[Objects],
    unsure: Collection[Objects] | None,
    areas: dict[str, Regions],
    known: Names,
    rows: np.ndarray,
    real: np.ndarray,
) -> Counted:
    """`rows`: those of `known` that a person has counted."""
    place = np.full(len(known.images), -1)
    place[rows] = np.arange(len(rows))
    usual, start = np.zeros(len(rows), int), 0
    scores, places = [np.zeros(0)], [np.zeros(0, int)]
    for item in ctx.each(objects, total=len(objects)):
        own = areas.get(item)
        end = start + (1 if own is None else len(own))
        here, start = place[start:end], end
        if (here < 0).all():
            continue
        for table in (objects[item], unsure.get(item) if unsure else None):
            if table is None:
                continue
            if own is None:
                at, inside = np.arange(len(table)), np.zeros(len(table), int)
            else:
                same_image(table.raster, own.raster, "objects and the regions")
                at, inside = _regions.holding(table["x"], table["y"], own.shapes)
            at, inside = at[here[inside] >= 0], here[inside][here[inside] >= 0]
            scores.append(_scores(table)[at])
            places.append(inside)
            if table is objects[item]:
                usual += np.bincount(inside, minlength=len(rows))
    scores, places = np.concatenate(scores), np.concatenate(places)
    order = np.argsort(-scores, kind="stable")
    return Counted(scores[order], places[order], usual, real)


def _scores(table: Objects) -> np.ndarray:
    """All with the same precision, so that the same objects count in both places."""
    return table["score"].astype("float64")


# --- the result ---


def _from(score: float | None, sure: Objects, unsure: Objects | None) -> Objects:
    """The objects from this score on. None: those that are sure."""
    if score is None:
        return sure
    tables = [each.where(_scores(each) >= score).table for each in (sure, unsure) if each is not None]
    if any(table.schema.names != tables[0].schema.names for table in tables):
        raise NodeError(
            "The objects and the less sure ones don't have the same columns.",
            hint="Connect both with the same Detect objects, and measure or filter the objects after this node.",
        )
    together = Objects(pa.concat_tables(tables, promote_options="permissive"), sure.raster, name=sure.name)
    order = np.lexsort((together["left"], together["top"]))
    together = Objects(together.table.take(order), sure.raster, name=sure.name)
    return together.with_columns({"object": np.arange(1, len(together) + 1)})


def _summary(both: np.ndarray, usual: np.ndarray, score: float | None) -> dict[str, Any]:
    summary = _counts.summary(both)
    if not summary["compared"]:
        return summary
    before = _counts.summary(np.array([usual, both[1]]))
    mine = {"compared": summary.pop("compared"), "lowest_score": score}
    return mine | summary | {"error_before": before["error"], "error_before_pct": before["error_pct"]}


def _say(ctx: Context, counted: Counted, summary: dict[str, Any], what: str, alone: bool) -> None:
    if not summary["compared"]:
        ctx.warn("Nobody has counted in these images, so the lowest score stays as it is.")
        return
    if summary["compared"] == 1:
        ctx.warn(f"There is a count for only one {what}, so nobody can check a new score. Count in at least two.")
        return
    real, most = counted.real.sum(), len(counted.scores)
    if should_be(real, counted.usual.sum()) - most > FEW * real:
        ctx.warn(
            f"You have counted {short(real)} objects, and only {most:,} were found. "
            + (
                "Connect Less sure of Detect objects with this node, so that the best of those can be added."
                if alone
                else "That is with the less sure ones. Set a lower score in Detect objects, or look for a model that "
                "suits these images."
            )
        )
    if summary["lowest_score"] is None:
        ctx.log("The lowest score stays as it is, because no other one brings the counts closer.")
        return
    ctx.log(
        f"The lowest score is {summary['lowest_score']:g} now. A count is off by {short(summary['error'])} on average, "
        f"and before by {short(summary['error_before'])}."
    )
