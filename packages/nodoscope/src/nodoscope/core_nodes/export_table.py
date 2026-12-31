from __future__ import annotations

import re
from typing import Annotated, Literal

import pyarrow as pa
from pyarrow import compute, csv

from nodoscope.core_nodes import _formats
from nodoscope.core_nodes._excel import write_excel
from nodoscope_sdk import Choices, Collection, Context, File, Label, Table, node


@node(id="core.export_table", version="1.1.0", name="Export table", category="Output", saves=True)
def export_table(
    ctx: Context,
    table: Collection[Table],
    name: Annotated[str, Label("File name")] = "table",
    kind: Annotated[
        Literal["xlsx", "csv"], Label("Format"), Choices(xlsx="Excel", csv="CSV, for other programs")
    ] = "xlsx",
) -> File:
    """One file with the rows of all images. The first column says to which image a row belongs.

    Objects on a map also get their longitude and latitude, in degrees (WGS 84). Outlines are left out. Use Export
    objects for them.

    An Excel file also opens in LibreOffice and Google Sheets. Its cells hold all digits of a number, even if fewer are
    shown. A CSV file is only text, which R, Python and most other programs read. But an Excel that writes 12,5 instead
    of 12.5 takes the numbers of a CSV file for texts or dates. A text that such a program would take for a formula gets
    a ' in front, for example '=A1.

    Args:
        name: Without an ending
        kind: Excel to look at the numbers yourself, CSV for a program that can't read Excel files
    """
    parts = []
    for item, part in ctx.each(table.items(), total=len(table)):
        rows = _formats.columns(part, places=True)
        if item != "all":  # the name of the only result of a node that ran once
            column = "item" if "item" not in rows.column_names else "source"
            rows = rows.add_column(0, column, pa.array([item] * len(rows), pa.string()))
        parts.append(rows)
    if not parts:
        ctx.warn("There are no tables, so the file is empty.")
        parts = [pa.table({"item": pa.array([], pa.string())})]
    rows = pa.concat_tables(parts, promote_options="permissive")
    file = File.new(f"{name.strip().removesuffix('.csv').removesuffix('.xlsx')}.{kind}")
    if kind == "xlsx":
        write_excel(rows, file.path)
    else:
        _write_csv(rows, file)
    return file


#: What a program for tables may take for a formula, which can do more than calculate. The name of a class or of a plot
#: can come from anybody. A number in a text is none.
FORMULA = r"^([=@\t\r]|[+-](?:[^0-9.]|.*[^0-9.eE+-]))"


def _harmless(rows: pa.Table) -> pa.Table:
    for at, field in enumerate(rows.schema):
        if pa.types.is_string(field.type):
            safe = compute.replace_substring_regex(rows.column(at), FORMULA, r"'\1")
            rows = rows.set_column(at, field, safe)
    return rows.rename_columns([re.sub(FORMULA, r"'\1", name) for name in rows.column_names])


def _write_csv(rows: pa.Table, file: File) -> None:
    rows = _harmless(rows)
    texts = [column for column in rows.columns if pa.types.is_string(column.type)]
    plain = all(compute.all(compute.string_is_ascii(column)).as_py() is not False for column in texts)
    with file.path.open("wb") as stream:
        if not plain:
            stream.write(b"\xef\xbb\xbf")  # tells Excel that the text is UTF-8
        csv.write_csv(rows, stream, csv.WriteOptions(quoting_style="needed"))
