from __future__ import annotations

from typing import Annotated, NamedTuple

import numpy as np

from nodoscope.core_nodes import _counts
from nodoscope.core_nodes._match import ITEM, Names, partners, written
from nodoscope_sdk import (
    Advanced,
    Collection,
    Column,
    Context,
    File,
    Label,
    NodeError,
    Number,
    Table,
    node,
)


class Compared(NamedTuple):
    chart: File
    rows: Annotated[Table, Label("Side by side")]
    summary: Table


@node(
    id="core.compare_counts",
    version="1.0.0",
    name="Compare with manual counts",
    category="Check",
    saves=True,
    cite=("10.2307/2532051",),
    method=("The counts were compared with counts that a person had made.",),
)
def compare_counts(
    ctx: Context,
    found: Collection[Table],
    manual: Annotated[Collection[Table], Label("By hand")],
    column: Annotated[str | None, Label("Counts found"), Column("found", numbers=True), Advanced] = None,
    by_hand: Annotated[str | None, Label("Counts by hand"), Column("manual", numbers=True), Advanced] = None,
    names: Annotated[str | None, Label("Names by hand"), Column("manual"), Advanced] = None,
    title: str | None = None,
    name: Annotated[str, Label("File name")] = "counts compared",
    width: Annotated[int, Label("Picture width"), Number(min=60, max=400, unit="mm"), Advanced] = 100,
) -> Compared:
    """Compare what the computer counted with what a person counted, in plots, other regions or whole images.

    - **found** and **by_hand**: what the computer and what the person counted. The summary adds them up
    - **error**: by how much a count is off on average, whether too high or too low. **error_pct** is the same as a
      share of the mean count by hand
    - **bias**: the same with a sign. Below zero means too few. If only the bias is small, the total is right, but not
      the count of a single plot
    - **rmse**: like the error, but a few large mistakes weigh more
    - **r2**: how well both numbers rise and fall together. It can be 1 although every count is wrong, such as half of
      the real one
    - **agreement**: 1 means that all counts are right. It is lower if they are scattered, too high or too low (Lin's
      concordance)

    Regions and images are matched by name: "Plot 01" and "plot-1" are the same. Those that nobody counted stay out.
    Choose the settings with some plots, and report the result for others. Otherwise it looks better than it is.

    Args:
        found: The regions of Count per region, the result of Summarise, or objects, of which every row counts
        manual: From Load table or Count by hand
        column: Empty means count
        by_hand: Empty means count, or the only column with numbers
        names: The column with the names of the plots or images. Empty means the one with names that fit
        title: Written above the chart
        name: Without an ending
        width: A column in a journal is about 85 mm wide, and a page 180 mm
    """
    known, counts = _found(ctx, found, column)
    rows, real = _counts.by_hand(ctx, known, manual, by_hand, names, "Add Count per region, and connect its regions.")
    if empty := [row for row in rows if not np.isfinite(counts[row])]:
        ctx.warn(f"There is no value in the result for {written(known.shown[row] for row in empty)}.")
    kept = np.isfinite(counts[rows])
    rows, both = rows[kept], np.array([counts[rows], real])[:, kept]
    _counts.say_what_is_hidden(ctx, found, manual, {known.shown[row] for row in rows})
    if (both == np.rint(both)).all():
        both = both.astype("int64")
    _counts.say_what_stands_out(ctx, known, rows, both)
    summary = _counts.summary(both)
    about = _counts.in_words(summary, f"{'region' if known.of_regions else 'image'}{'' if len(rows) == 1 else 's'}")
    chart = _counts.chart(name, width, title, about, both, [known.shown[row] for row in rows])
    side = _counts.side_by_side(known, rows, both)
    return Compared(chart, Table(side), Table({key: [value] for key, value in summary.items()}))


def _found(ctx: Context, found: Collection[Table], column: str | None) -> tuple[Names, np.ndarray]:
    known, counts = Names([], []), []
    for item, table in ctx.each(found.items(), total=len(found)):
        if _counts.every_row_counts(table, column):
            known.add([item], [None])
            counts.append([len(table)])
            continue
        if ITEM not in table and "region" not in table and len(table) > 1:
            raise NodeError(
                "The counts that were found don't say to which region or image they belong.",
                hint="Connect the regions of Count per region, or the result of Summarise.",
            )
        known.add(
            table[ITEM].tolist() if ITEM in table else [item] * len(table),
            table["region"].tolist() if "region" in table else [None] * len(table),
        )
        source = column or _counts.with_counts(table, [ITEM, "region"], "the result", "Counts found")
        counts.append(_counts.numbers(table, source))
    partners(known, known, "the result")  # no name is there twice
    return known, np.concatenate(counts).astype("float64")
