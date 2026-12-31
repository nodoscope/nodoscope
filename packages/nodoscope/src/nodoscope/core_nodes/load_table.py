from __future__ import annotations

from typing import Annotated

from nodoscope.core_nodes import _tables
from nodoscope_sdk import Advanced, Context, File, Label, Picker, Table, node


@node(
    id="core.load_table",
    version="1.0.0",
    name="Load table",
    category="Input",
    method=("A table was loaded from a file.",),
)
def load_table(
    ctx: Context,
    source: Annotated[File, Label("Table"), Picker(*_tables.ENDINGS, many=True)],
    sheet: Annotated[str, Advanced] = "",
) -> Table:
    """Open a table, such as your counts by hand or the plan of a field trial.

    The first row should hold the names of the columns. A title above them is left out, and so are empty rows. Decimal
    commas are understood.

    Args:
        source: From Excel (.xlsx), LibreOffice (.ods), or as CSV or Parquet. Several files become one item each
        sheet: The name of a sheet. If it is empty, the first one is used
    """
    return _tables.read_table(ctx, source.path, sheet)
