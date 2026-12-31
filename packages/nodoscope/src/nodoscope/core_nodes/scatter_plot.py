from __future__ import annotations

from typing import Annotated

import numpy as np
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from nodoscope.core_nodes import _charts as charts
from nodoscope.core_nodes._rows import Rows
from nodoscope_sdk import Advanced, Collection, Column, Context, File, Label, Number, Table, node

#: Up to how many points, how wide they are, how wide the white ring around each is, and how much a point covers what is
#: below it. The more points, the smaller, so that one still sees where many are.
SIZES = [(150, 6, 1.5, 1), (1000, 4, 0.75, 1), (5000, 3, 0, 0.5), (30_000, 2, 0, 0.3), (np.inf, 1.5, 0, 0.12)]


@node(id="core.scatter_plot", version="1.0.0", name="Scatter plot", category="Output", saves=True)
def scatter_plot(
    ctx: Context,
    table: Collection[Table],
    x: Annotated[str, Label("x axis"), Column("table", numbers=True)],
    y: Annotated[str, Label("y axis"), Column("table", numbers=True)],
    groups: Annotated[str | None, Column("table")] = None,
    title: str | None = None,
    name: Annotated[str, Label("File name")] = "scatter plot",
    width: Annotated[int, Label("Picture width"), Number(min=60, max=400, unit="mm"), Advanced] = 120,
) -> File:
    """A chart with a point for each row, to see how two values belong together. A PNG file for slides or papers.

    r says how close the points are to a straight line (Pearson's correlation): 1 or -1 on the line, 0 without any line.
    With groups, there is a small chart for each one, and the points of the other groups are grey.

    Args:
        x: The values from left to right
        y: The values from bottom to top
        groups: A small chart for each group. Choose item to compare images
        title: Written above the chart
        name: Without an ending
        width: A column in a journal is about 85 mm wide, and a page 180 mm
    """
    rows = Rows(ctx, table)
    across, up = rows.numbers(x), rows.numbers(y)
    known = np.isfinite(across.values) & np.isfinite(up.values)
    if missing := int((~known).sum()):
        ctx.warn(f"Not in the chart, because one of the two values is missing: {missing:,} of {len(rows):,} rows.")
    if not known.any():
        ctx.warn("There are no values, so the chart is empty.")
    parts = {"": np.arange(len(rows))} if groups is None else rows.groups(groups)
    about = rows.counted(int(known.sum())) + _r(across.values[known], up.values[known])
    parts, about = charts.largest(ctx, {name: at[known[at]] for name, at in parts.items()}, about)
    columns = charts.side_by_side(len(parts), 1, width)
    lines = -(-len(parts) // columns)
    wide = width / 25.4 * 72
    height = 0.75 * wide if groups is None else 24 + lines * (0.8 * wide / columns)

    def draw(figure: Figure) -> None:
        panels = charts.small_charts(figure, max(1, len(parts)), columns)
        first = panels[0]
        for axis, values, room in ((first.xaxis, across, wide / columns), (first.yaxis, up, height / lines)):
            inside = values.values[known] if known.any() else np.array([0.0, 1.0])
            first.set(**{f"{axis.axis_name}lim": charts.limits(inside.min(), inside.max(), margin=0.04)})
            charts.ticks(axis, room - 40, values.whole)
        charts.label(figure, across.title, up.title)
        if groups is not None:
            facts = [f"n = {len(at):,}" + _r(across.values[at], up.values[at]) for at in parts.values()]
            charts.headings(panels, list(parts), facts, wide / columns - 40)
        for axes, at in zip(panels, parts.values(), strict=False):
            axes.grid(axis="both")
            if groups is not None:
                rest = np.setdiff1d(np.flatnonzero(known), at)
                _points(axes, across.values[rest], up.values[rest], charts.FAINT, len(rows))
            _points(axes, across.values[at], up.values[at], charts.BLUE, len(rows))
            if not len(at):
                charts.nothing(axes, alone=groups is None)

    return charts.save_chart(name, width, height, title, about, draw)


def _points(axes: Axes, x: np.ndarray, y: np.ndarray, colour: str, among: int) -> None:
    if not len(x):
        return
    size, ring, cover = next(rest for most, *rest in SIZES if among <= most)
    axes.plot(x, y, "o", color=colour, markersize=size + ring, markeredgecolor="white" if ring else "none",
              markeredgewidth=ring, alpha=cover, clip_on=False)  # fmt: skip


def _r(x: np.ndarray, y: np.ndarray) -> str:
    """Only if there are enough points for it to mean anything."""
    if len(x) < 3 or not x.std() or not y.std():
        return ""
    return f", r = {np.corrcoef(x, y)[0, 1]:.2f}".replace("-", "\N{MINUS SIGN}")
