from __future__ import annotations

from typing import Annotated

import pyarrow as pa

from nodoscope.core_nodes import _match
from nodoscope_sdk import Advanced, Column, Context, Label, Regions, Table, node
from nodoscope_sdk.rows import SHAPE


@node(
    id="core.add_columns",
    version="1.0.0",
    name="Add columns to regions",
    category="Measure",
    method=("Columns of a table were added to the regions with the same names.",),
)
def add_columns(
    ctx: Context,
    regions: Regions,
    table: Table,
    columns: Annotated[list[str] | None, Column("table")] = None,
    names: Annotated[str | None, Label("Names in the table"), Column("table"), Advanced] = None,
) -> Regions:
    """Add what you know about your plots from a table, such as the treatment, the variety or the yield.

    Every row of the table belongs to the region with the same name: "Plot 01" and "plot-1" are the same. After Count
    per region, charts can compare the treatments, and pictures can show the regions in the colours of a column.

    Args:
        regions: Plots or other areas with names
        table: From Load table. The result of Compare with manual counts works as well, and shows where it is wrong
        columns: Empty means all
        names: The column with the names of the regions. Empty means the one with names that fit
    """
    known = _match.Names([ctx.key] * len(regions), regions["region"].tolist())
    others, used = _match.names_in(table, known, chosen=names)
    where = pa.array(_match.partners(known, others, "the table"), pa.int64())
    table.need(*columns or [])
    chosen = [name for name in columns or table.names if name not in used and name != SHAPE]
    new = {}
    for name in chosen:
        called = f"{name} (table)" if name in regions or name == _match.ITEM else name
        new[called] = table.table.column(name).take(where)
    ctx.log(f"The table has the names under {' and '.join(used)}. New: {', '.join(new)}.")
    if missing := [name for name, row in zip(known.regions, where.to_pylist(), strict=True) if row is None]:
        ctx.warn(f"The table says nothing about {_match.written(missing)}.")
    order = ["region", *new, *(name for name in regions.names if name != "region")]
    more = regions.with_columns(new)
    return Regions(more.table.select(order), regions.raster, name=regions.name)
