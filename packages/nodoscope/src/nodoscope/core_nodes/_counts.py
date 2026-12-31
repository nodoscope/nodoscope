"""Counts by a person beside those of the computer: which belong together, how far apart they are, and a chart."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from nodoscope.core_nodes import _charts as charts
from nodoscope.core_nodes._match import ITEM, Names, image_key, names_in, partners, written
from nodoscope.core_nodes._regions import listed
from nodoscope.core_nodes._rows import short
from nodoscope_sdk import Collection, Context, File, NodeError, Objects, Regions, Table

WORST = 3  # points of the chart can have a name
MOST = 95  # percent of a region. If the image shows less, it can't have all that a person counted outside
FAR, LEAST = 5, 10  # A count is far off if it is so many times too high or too low, and by so many objects


# --- which counts belong together ---


def by_hand(
    ctx: Context, known: Names, manual: Collection[Table], column: str | None, names: str | None, advice: str
) -> tuple[np.ndarray, np.ndarray]:
    """The rows of the result that somebody counted, and those counts. What was forgotten is no zero.

    `advice`: what to do if the counts are for regions, but the result isn't.
    """
    others, counts = Names([], []), [np.zeros(0)]
    images = {image_key(image) for image in known.images}
    for item, table in manual.items():
        here = item if image_key(item) in images else None  # one table for each image
        if every_row_counts(table, column):
            others.add([item], [None])
            counts.append(np.array([len(table)]))
            continue
        if here and "region" in table and not known.of_regions:
            raise NodeError("The counts by hand are for regions, but the result is for whole images.", hint=advice)
        alone = here and not known.of_regions
        more, used = (Names([here], [None]), []) if alone else names_in(table, known, here, names)
        source = column or with_counts(table, used, f'"{item}"', "Counts by hand")
        if not here:
            ctx.log(f'"{item}" has the names under {" and ".join(used)}, and the counts under {source}.')
        others.add(*more)
        counts.append(numbers(table, source))
    real = np.concatenate(counts).astype("float64")
    if not len(real):  # such as a run for one image that nobody has counted
        return np.zeros(0, int), real
    pairs = partners(known, others, "the counts by hand")
    rows = [row for row, at in enumerate(pairs) if at is not None and np.isfinite(real[at])]
    chosen = [pairs[row] for row in rows]
    if left := sorted(set(np.flatnonzero(np.isfinite(real)).tolist()) - set(chosen)):
        ctx.warn(f"Counted by hand, but not in the result: {written(others.shown[at] for at in left)}.")
    if len(rows) < len(pairs):
        ctx.log(f"Not checked, for lack of a count by hand: {len(pairs) - len(rows):,} of {len(pairs):,}.")
    if len(set(chosen)) < len(chosen):
        ctx.log("The counts by hand don't say for which image they are, so they are used for all.")
    return np.array(rows, int), real[chosen]


def every_row_counts(table: Table, column: str | None) -> bool:
    """Objects, or points that were set by hand. Regions have a row for each plot instead."""
    return column is None and isinstance(table, Objects) and not isinstance(table, Regions)


def with_counts(table: Table, names: list[str], where: str, setting: str) -> str:
    """The column that holds the counts, if there can be no doubt."""
    kinds = {column["name"]: column["kind"] for column in table.describe()["columns"]}
    possible = [name for name, kind in kinds.items() if kind in ("whole", "number") and name not in names]
    exact = [name for name in possible if name.casefold() == "count"]
    likely = exact or [name for name in possible if "count" in name.casefold()] or possible
    if not likely:
        raise NodeError(f"There are no counts in {where}.", hint=f"It has the columns {listed(table.names)}.")
    if len(likely) > 1:
        raise NodeError(
            f"Which column of {where} holds the counts? It has {listed(likely)}.",
            hint=f"Choose it under {setting}, in More settings.",
        )
    return likely[0]


def numbers(table: Table, column: str) -> np.ndarray:
    values = table[column]
    if values.dtype.kind not in "uif":
        raise NodeError(f"{column} holds no numbers.", hint="Choose another column, in More settings.")
    return values


def say_what_is_hidden(ctx: Context, regions: Collection[Table], manual: Collection[Table], names: set[Any]) -> None:
    """In the field, a person sees all of a plot. `names`: of the regions that were compared."""
    if any(item in regions for item in manual):
        return
    cut = [
        name
        for table in regions.values()
        if "data_pct" in table and "region" in table
        for name, share in zip(table["region"], table["data_pct"], strict=True)
        if name in names and share < MOST
    ]
    if cut:
        ctx.warn(f"The image shows only a part of {written(cut)}. Do the counts by hand mean the same part?")


def say_what_stands_out(ctx: Context, known: Names, rows: np.ndarray, both: np.ndarray) -> None:
    """One click on a photo or a plot that nobody wanted to count makes its count 1, and a typed number can lack a
    digit. The user should look at it again, because a single one of them spoils the whole comparison."""
    far = np.flatnonzero(far_apart(*both))
    if len(far):
        places = [f"{known.shown[rows[at]]} ({short(both[1][at])} by hand, {short(both[0][at])} found)" for at in far]
        why = ", because the other counts are much closer" if len(rows) > 1 else ""
        ctx.warn(f"Look again at {written(places)}{why}. If a point was set there by mistake, delete it.")


# --- how far apart they are ---


def far_apart(found: np.ndarray, real: np.ndarray) -> np.ndarray:
    """Which counts are much further off than the others. If a model finds three times too many everywhere, none is."""
    ratio = np.log((found + 1) / (real + 1))
    usual = _of_the_others(ratio)
    further = (np.abs(ratio - usual) >= np.log(FAR)) & (np.abs(ratio) > np.abs(usual))
    return further & (np.abs(found - real * np.exp(usual)) >= LEAST)


def _of_the_others(values: np.ndarray) -> np.ndarray:
    """For each value the median of all others, or 0 if there are none."""
    if len(values) < 2:
        return np.zeros(len(values))
    order = np.argsort(values, kind="stable")
    place, ordered = np.argsort(order), values[order]
    low, high = (len(values) - 2) // 2, (len(values) - 1) // 2  # without a value, those after it move up
    return (ordered[low + (place <= low)] + ordered[high + (place <= high)]) / 2


def side_by_side(known: Names, rows: np.ndarray, both: np.ndarray) -> dict[str, Any]:
    """The names of the places, both counts, and the difference. `both`: what was found, and what a person counted."""
    side: dict[str, Any] = {}
    if not known.of_regions or len(set(known.images)) > 1:
        side[ITEM] = [known.images[row] for row in rows]
    if known.of_regions:
        side["region"] = [known.regions[row] for row in rows]
    difference = both[0] - both[1]
    share = np.divide(100 * difference, both[1], out=np.full(len(rows), np.nan), where=both[1] != 0)
    return side | {"found": both[0], "by_hand": both[1], "difference": difference, "difference_pct": share}


def summary(both: np.ndarray) -> dict[str, Any]:
    found, real = both
    if not len(real):
        return {"compared": 0}
    difference, mean = found - real, float(real.mean())
    error, bias = float(np.abs(difference).mean()), float(difference.mean())
    together = float(((found - found.mean()) * (real - mean)).mean())
    spread = float(found.var()), float(real.var())
    enough = len(real) > 2 and spread[1] > 0
    return {
        "compared": len(real),
        "found": found.sum().item(),
        "by_hand": real.sum().item(),
        "error": error,
        "error_pct": 100 * error / mean if mean else None,
        "bias": bias,
        "bias_pct": 100 * bias / mean if mean else None,
        "rmse": float(np.sqrt((difference.astype("float64") ** 2).mean())),
        "r2": together**2 / (spread[0] * spread[1]) if enough and spread[0] else None,
        "agreement": 2 * together / (sum(spread) + bias**2) if enough else None,
    }


def in_words(summary: dict[str, Any], what: str) -> str:
    """For the chart. A picture is often all that others get to see. `what` was compared, such as "images"."""
    if not summary["compared"]:
        return "Nothing to compare"

    def share(name: str, words: str = "") -> str:
        value = summary[f"{name}_pct"]
        return f" ({abs(value):.1f} %{words})" if value else ""

    side = " too many" if summary["bias"] > 0 else " too few"
    text = f"{summary['compared']:,} {what}: {short(summary['found'])} found, {short(summary['by_hand'])} by hand"
    text += f"{share('bias', side)}. A single count is off by {short(summary['error'])} on average{share('error')}"
    if summary["r2"] is not None:
        text += f". R² = {summary['r2']:.2f}"
    if summary["agreement"] is not None:
        text += f", agreement = {summary['agreement']:.2f}".replace("-", "\N{MINUS SIGN}")
    if summary.get("lowest_score") is not None:  # it was fitted to these counts
        before = f"{short(summary['error_before'])}{share('error_before')}"
        text += f". Before, it was off by {before}. The lowest score is {summary['lowest_score']:g} now"
    return text


# --- the chart ---


def chart(
    name: str,
    width: float,
    title: str | None,
    about: str,
    both: np.ndarray,
    names: Sequence[Any],
    before: np.ndarray | None = None,
) -> File:
    """Points on the line are right. Both axes have the same scale, so the line goes from corner to corner.

    `before`: what was found before something was changed. Then every place has a second point.
    """
    side = width / 25.4 * 72
    shown = both if before is None else np.array([*both, before])

    def draw(figure: Figure) -> None:
        axes = figure.add_subplot(aspect="equal")
        if not both.size:
            charts.nothing(axes)
            return
        ends = charts.limits(shown.min(), shown.max(), margin=0.05)
        axes.set(xlim=ends, ylim=ends, xlabel="Counted by hand", ylabel="Found")
        axes.set_axisbelow(True)
        axes.grid(axis="both")
        for axis, room in ((axes.xaxis, 1.3 * (side - 60)), (axes.yaxis, 0.85 * (side - 60))):  # the same numbers
            charts.ticks(axis, room, whole=shown.dtype.kind == "i")
        axes.plot(ends, ends, color=charts.SOFT, linewidth=1)
        words = {"color": charts.SOFT, "transform": axes.transAxes, "zorder": 1}  # above the grid, below the points
        words["bbox"] = {"facecolor": "white", "linewidth": 0, "pad": 1}
        axes.text(0.02, 0.98, "too many", va="top", **words)
        axes.text(0.98, 0.02, "too few", ha="right", **words)
        dots = {"linestyle": "", "marker": "o", "markersize": 6, "clip_on": False}
        if before is not None:
            axes.plot(both[1], before, markerfacecolor="none", markeredgecolor=charts.SOFT, label="Before", **dots)
        axes.plot(both[1], both[0], color=charts.BLUE, alpha=0.6, markeredgewidth=0, label="After", **dots)
        if before is not None:
            above = {"loc": "lower left", "bbox_to_anchor": (0, 1), "borderaxespad": 0, "borderpad": 0.2}
            axes.legend(ncols=2, frameon=False, handletextpad=0, columnspacing=1.2, labelcolor=charts.SOFT, **above)
        _name_the_worst(axes, both, names)

    return charts.save_chart(name, width, side, title, about, draw)


def _name_the_worst(axes: Axes, both: np.ndarray, names: Sequence[Any]) -> None:
    """The names of the points that are much further off than the others, on the side that is away from the line."""
    off = (both[0] - both[1]).astype("float64")
    for row in np.argsort(-np.abs(off), kind="stable")[:WORST]:
        if abs(off[row]) > 2 * np.sqrt((off**2).mean()):
            above = off[row] > 0
            side = {"ha": "right", "va": "bottom"} if above else {"ha": "left", "va": "top"}
            shift, place = (-4, 4) if above else (4, -4), (both[1][row], both[0][row])
            axes.annotate(written([names[row]]), place, xytext=shift, textcoords="offset points", size=7.5, **side)
