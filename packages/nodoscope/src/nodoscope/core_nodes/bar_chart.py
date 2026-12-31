from __future__ import annotations

from typing import Annotated

import numpy as np
from matplotlib.figure import Figure

from nodoscope.core_nodes import _charts as charts
from nodoscope.core_nodes._rows import ITEM, Rows, Values, short
from nodoscope_sdk import Advanced, Collection, Column, Context, File, Label, NodeError, Number, Table, node

MOST = 40  # bars with names. More would make the picture longer than a page


@node(id="core.bar_chart", version="1.0.0", name="Bar chart", category="Output", saves=True)
def bar_chart(
    ctx: Context,
    table: Collection[Table],
    values: Annotated[str | None, Column("table", numbers=True)] = None,
    names: Annotated[str | None, Column("table")] = None,
    title: str | None = None,
    name: Annotated[str, Label("File name")] = "bar chart",
    width: Annotated[int, Label("Picture width"), Number(min=60, max=400, unit="mm"), Advanced] = 120,
) -> File:
    """A chart with a bar for each image or group, for example the count of each image. A PNG file for slides or papers.

    From a table with one row for each image, a bar shows a value of that row. Without values, a bar shows how many rows
    have the same name: connect objects to count them for each image, or for each class.

    Args:
        values: How long the bars are. Empty means the count
        names: What the bars are called. Empty means the images, or the regions if an image has several
        title: Written above the chart
        name: Without an ending
        width: A column in a journal is about 85 mm wide, and a page 180 mm
    """
    rows = Rows(ctx, table)
    named = names or (ITEM if rows.items or not rows.all else rows.words())
    called = rows.names(named) if named else [f"{row}" for row in range(1, len(rows) + 1)]
    if named and not names and rows.what == "regions" and len(set(called)) < len(called):
        regions = rows.names("region")
        called = (
            [f"{at}: {name}" for at, name in zip(called, regions, strict=True)] if len(set(called)) > 1 else regions
        )
    ordered = named in (None, ITEM)
    if values is None and (rows.objects or len(set(called)) < len(called)):
        groups = rows.groups(named) if named else {}
        what = f"Number of {rows.what}"
        length = Values(what, None, np.array([len(part) for part in groups.values()], float), whole=True)
        called = list(groups)
        if not ordered:  # classes have no order of their own, so the largest is first
            order = np.argsort(-length.values, kind="stable")
            length = Values(what, None, length.values[order], whole=True)
            called = [called[at] for at in order]
    else:
        length = rows.numbers(values or rows.usual())
        if len(set(called)) < len(called):
            twice = next(one for one in called if called.count(one) > 1)
            raise NodeError(
                f'{called.count(twice)} rows are called "{twice}", so it isn\'t clear how long its bar should be.',
                hint="Leave Values empty to count the rows, add Summarise before this node, or use a Histogram.",
            )
        if missing := int(np.isnan(length.values).sum()):
            ctx.warn(f"There is no {length.column} in {missing:,} of {len(called):,} rows.")
    if not called:
        ctx.warn("There are no rows, so the chart is empty.")
    about = rows.counted(len(rows))
    if len(called) > MOST and not ordered:
        ctx.warn(f"There are {len(called)} groups. The chart shows the first {MOST}.")
        about = f"{about}. Shown: the first {MOST} of {len(called)} groups"
        called, length = called[:MOST], Values(length.column, length.unit, length.values[:MOST], length.whole)
    if len(called) <= MOST:
        slot = 16 if len(called) <= 20 else 12.5
        height = 22 + slot * max(1, len(called))
        return charts.save_chart(name, width, height, title, about, lambda figure: _named(figure, called, length))
    height = 0.45 * width / 25.4 * 72
    return charts.save_chart(name, width, height, title, about, lambda figure: _many(figure, len(called), length))


def _named(figure: Figure, names: list[str], length: Values) -> None:
    """Bars from left to right, each with its name and its value. So no axis is needed."""
    axes = figure.add_subplot()
    known = np.nan_to_num(length.values)
    lowest, highest = min(0, known.min(initial=0)), max(0, known.max(initial=0))
    if lowest == highest:
        highest = 1
    axes.set_ylim(max(1, len(names)) - 0.5, -0.5)
    axes.set_yticks(range(len(names)), charts.shortened(names, 0.45 * 72 * figure.get_figwidth()))
    axes.tick_params(axis="y", labelcolor=charts.INK, labelsize=8)
    axes.set_xticks([])
    axes.spines["bottom"].set_visible(False)
    axes.set_xlabel(length.title)
    axes.set_xlim(lowest, highest)
    charts.settle(figure)
    texts = [short(value) if np.isfinite(value) else "no value" for value in length.values]
    wide = charts.points(axes)[0] * (highest - lowest)
    room = (
        min(max(map(charts.long, texts), default=0) + 8, wide / 3) * (highest - lowest) / wide
    )  # for the values at the ends
    axes.set_xlim(lowest - (1.5 * room if lowest < 0 else 0), highest + room)
    charts.settle(figure)
    slot = charts.points(axes)[1]
    half = min(0.35, 9 / abs(slot))
    at = np.arange(len(names))
    charts.bars(axes, at - half, at + half, length.values, across=True)
    axes.axvline(0, color=charts.BASE, linewidth=charts.HAIR)
    for row, (value, text) in enumerate(zip(known, texts, strict=True)):
        axes.annotate(
            text,
            (value, row),
            xytext=(-4 if value < 0 else 4, 0),
            textcoords="offset points",
            ha="right" if value < 0 else "left",
            va="center_baseline",
            color=charts.INK if text != "no value" else charts.SOFT,
        )
    if not names:
        charts.nothing(axes)


def _many(figure: Figure, count: int, length: Values) -> None:
    """Too many bars for names. They stand side by side, in the order of the table."""
    axes = figure.add_subplot()
    axes.set_axisbelow(True)
    axes.grid(axis="y")
    known = np.nan_to_num(length.values)
    lowest, highest = min(0, known.min()), max(0, known.max())
    axes.set_xlim(0, count)
    axes.set_ylim(lowest * 1.03, highest * 1.03 or 1)
    axes.set_xticks([])
    charts.ticks(axes.yaxis, 130, length.whole)
    axes.set_ylabel(length.title)
    axes.set_xlabel("In the order of the table")
    charts.settle(figure)
    charts.bars(axes, np.arange(count), np.arange(count) + 1, length.values)
