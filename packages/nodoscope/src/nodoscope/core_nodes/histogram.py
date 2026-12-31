from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

import numpy as np
from matplotlib.figure import Figure

from nodoscope.core_nodes import _charts as charts
from nodoscope.core_nodes._rows import Rows, Values
from nodoscope_sdk import Advanced, Collection, Column, Context, File, Label, NodeError, Number, Table, node

FEWEST, MOST = 8, 60  # bars, if the user doesn't say how wide they are


@dataclass(frozen=True)
class Bins:
    """Bars of the same width that begin at round numbers. Whole numbers are in the middle of a bar, or fill it."""

    step: float
    shift: float
    first: int
    count: int

    @classmethod
    def of(cls, values: np.ndarray, whole: bool, step: float | None) -> Bins:
        if not len(values):
            return cls(1, 0, 0, 1)
        low, high = float(values.min()), float(values.max())
        if not step:
            spread = float(np.subtract(*np.percentile(values, [75, 25])))
            wanted = 2 * spread / len(values) ** (1 / 3)  # by Freedman and Diaconis
            wanted = min(max(wanted, (high - low) / MOST), (high - low) / FEWEST) or abs(high) / 10 or 1
            step = _round(wanted, (1, 2, 5, 10) if whole else (1, 2, 2.5, 5, 10))
            step = max(1.0, step) if whole else step
        elif (high - low) / step > 2000:
            raise NodeError(
                f"Bars of {step:g} are too narrow: there would be {(high - low) / step:,.0f}.",
                hint=f"The values go from {low:,.4g} to {high:,.4g}. Choose a larger width.",
            )
        open_end = cls(step, 0.5 if whole and step == int(step) else 0, 0, 0)
        first, last = open_end.place(np.array([low, high]))
        return cls(step, open_end.shift, int(first), int(last - first) + 1)

    @property
    def edges(self) -> np.ndarray:
        return (self.first + np.arange(self.count + 1)) * self.step - self.shift

    def place(self, values: np.ndarray) -> np.ndarray:
        """In which bar each value is. One that is right between two belongs to the upper one, in spite of rounding."""
        return np.floor((values + self.shift) / self.step + 1e-9).astype("int64") - self.first

    def counts(self, values: np.ndarray) -> np.ndarray:
        return np.bincount(self.place(values), minlength=self.count).astype(float)


def _round(value: float, steps: tuple[float, ...]) -> float:
    """The nearest round number."""
    power = 10 ** np.floor(np.log10(value))
    return float(min(steps, key=lambda step: abs(np.log(step * power / value))) * power)


@node(id="core.histogram", version="1.0.0", name="Histogram", category="Output", saves=True)
def histogram(
    ctx: Context,
    table: Collection[Table],
    values: Annotated[str | None, Column("table", numbers=True)] = None,
    groups: Annotated[str | None, Column("table")] = None,
    title: str | None = None,
    name: Annotated[str, Label("File name")] = "histogram",
    step: Annotated[float | None, Label("Width of a bar"), Number(min=0), Advanced] = None,
    width: Annotated[int, Label("Picture width"), Number(min=60, max=400, unit="mm"), Advanced] = 120,
) -> File:
    """A chart of how often each value occurs, for example the sizes of all nuclei. A PNG file for slides or papers.

    The dashed line is the median: half of the values are below it. All images are put together. With groups, there is a
    small chart for each one, and its bars show percent, so that groups with few and with many objects can be compared.

    Args:
        values: Empty means the area or, in a table without areas, the count
        groups: A small chart for each group. Choose item to compare images
        title: Written above the chart
        name: Without an ending
        step: In the unit of the values. Empty means that it is chosen by how much the values differ
        width: A column in a journal is about 85 mm wide, and a page 180 mm
    """
    rows = Rows(ctx, table)
    shown = rows.numbers(values or rows.usual())
    known = np.isfinite(shown.values)
    if missing := int((~known).sum()):
        ctx.warn(f"Not in the chart, because {shown.column} is missing: {missing:,} of {len(rows):,} rows.")
    if not known.any():
        ctx.warn("There are no values, so the chart is empty.")
    bins = Bins.of(shown.values[known], shown.whole, step)
    parts = {"": np.arange(len(rows))} if groups is None else rows.groups(groups)
    about = rows.counted(int(known.sum()))
    parts, about = charts.largest(ctx, parts, about)
    parts = {name: shown.values[at][known[at]] for name, at in parts.items()}
    columns = charts.side_by_side(len(parts), 4, width)
    lines = -(-len(parts) // columns)
    height = 0.6 * width / 25.4 * 72 if groups is None else 24 + 82 * lines

    def draw(figure: Figure) -> None:
        _draw(figure, parts, shown, bins, columns, rows.what, groups is not None)

    return charts.save_chart(name, width, height, title, about, draw)


def _draw(
    figure: Figure,
    parts: dict[str, np.ndarray],
    shown: Values,
    bins: Bins,
    columns: int,
    what: str,
    grouped: bool,
) -> None:
    counts, edges = {name: bins.counts(part) for name, part in parts.items()}, bins.edges
    if grouped:
        counts = {name: 100 * count / max(1, count.sum()) for name, count in counts.items()}
    highest = max((count.max(initial=0) for count in counts.values()), default=0) or 1
    panels = charts.small_charts(figure, max(1, len(parts)), columns)
    first = panels[0]
    empty = (5 - len(edges)) * (edges[1] - edges[0]) / 2  # a single bar shouldn't fill the whole chart
    first.set_xlim(charts.limits(edges[0] - max(0, empty), edges[-1] + max(0, empty)))
    first.set_ylim(0, highest)
    room = 72 * figure.get_figwidth() / columns - 40
    charts.ticks(first.xaxis, room, shown.whole)
    charts.ticks(first.yaxis, 72 if grouped else 144, not grouped)
    charts.label(figure, shown.title, f"Share of the {what} (%)" if grouped else f"Number of {what}")
    for axes in panels:
        axes.grid(axis="y")
    if grouped:
        charts.headings(panels, list(parts), [f"n = {len(part):,}" for part in parts.values()], room)
    charts.settle(figure)
    tall = charts.points(first)[1] * highest
    first.set_ylim(0, highest * tall / max(tall - 13, tall / 2))  # room for the name of the median
    charts.settle(figure)
    for axes, name in zip(panels, parts, strict=False):
        if not len(parts[name]):
            charts.nothing(axes, alone=not grouped)
            continue
        charts.bars(axes, edges[:-1], edges[1:], counts[name])
        _median(axes, float(np.median(parts[name])), shown)


def _median(axes, value: float, shown: Values) -> None:
    axes.axvline(value, color=charts.SOFT, linewidth=1.1, dashes=(4, 2.7))
    low, high = axes.get_xlim()
    left = value > (low + high) / 2
    axes.annotate(
        f"Median {shown.text(value)}",
        (value, 1),
        xycoords=("data", "axes fraction"),
        xytext=(-4 if left else 4, 0),
        textcoords="offset points",
        ha="right" if left else "left",
        va="top",
        bbox={"facecolor": "white", "linewidth": 0, "pad": 1},
    )
