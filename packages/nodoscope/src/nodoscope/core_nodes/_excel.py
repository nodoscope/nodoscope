"""Tables as Excel files, with one sheet.

In them, a number stays a number. A CSV file with "12.5" becomes a text or the 12th of May if somebody opens it with an
Excel that writes "12,5", as in most of Europe and Latin America.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
import pyarrow as pa
from pyarrow import compute

from nodoscope_sdk import NodeError

MOST_ROWS, MOST_COLUMNS = 1_048_576, 16_384  # of a sheet, with the names of the columns
LONGEST = 32_767  # letters in a cell
MOST_DIGITS = 15  # of a number. Excel would change the others to zeros
AT_ONCE = 50_000  # rows
NARROW, WIDE = 9, 50  # letters
#: So many places after the point show where something is to a centimetre
PLACES = {"longitude": 7, "latitude": 7}
DECIMALS = 9  # at most
BOLD, DIGITS = 1, 2  # styles: the names of the columns, and numbers without decimals. Those with more come after it

LONG = pa.large_string()  # the usual kind holds at most 2 GB

XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
KIND = "application/vnd.openxmlformats-officedocument.spreadsheetml"
LINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SHEET = "xl/worksheets/sheet1.xml"
#: An empty place at the end of the file. engine/carry.py writes the workflow into it when the result is saved
CARRIED = "customXml/item1.xml"
STANDARD = "https://github.com/nodoscope/nodoscope/blob/main/docs/spec/workflow.md"  # what the text in there follows
EMPTY = f'{XML}<workflow xmlns="{STANDARD}"></workflow>'

PARTS = {
    "[Content_Types].xml": f'<Types xmlns="{PACKAGE}/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    f'<Override PartName="/xl/workbook.xml" ContentType="{KIND}.sheet.main+xml"/>'
    f'<Override PartName="/xl/styles.xml" ContentType="{KIND}.styles+xml"/>'
    f'<Override PartName="/{SHEET}" ContentType="{KIND}.worksheet+xml"/></Types>',
    "_rels/.rels": f'<Relationships xmlns="{PACKAGE}/relationships">'
    f'<Relationship Id="rId1" Type="{LINK}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PACKAGE}/relationships">'
    f'<Relationship Id="rId1" Type="{LINK}/worksheet" Target="worksheets/sheet1.xml"/>'
    f'<Relationship Id="rId2" Type="{LINK}/styles" Target="styles.xml"/>'
    f'<Relationship Id="rId3" Type="{LINK}/customXml" Target="../{CARRIED}"/></Relationships>',
    "xl/styles.xml": f'<styleSheet xmlns="{MAIN}"><numFmts count="{DECIMALS + 1}">'
    + "".join(f'<numFmt numFmtId="{164 + n}" formatCode="0{"." * bool(n)}{"0" * n}"/>' for n in range(DECIMALS + 1))
    + '</numFmts><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/>'
    '<name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill>'
    '<patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1">'
    f'<xf/></cellStyleXfs><cellXfs count="{DIGITS + DECIMALS + 1}"><xf/><xf fontId="1" applyFont="1"/>'
    + "".join(f'<xf numFmtId="{164 + n}" applyNumberFormat="1"/>' for n in range(DECIMALS + 1))
    + '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
}


class _Column(NamedTuple):
    before: str  # of every value, in the file
    values: pa.ChunkedArray  # as they are written
    after: str
    letters: int  # that fit beside each other


def write_excel(rows: pa.Table, path: Path) -> None:
    """All values keep all of their digits, even if fewer are shown. What has no value stays empty."""
    if len(rows) >= MOST_ROWS or rows.num_columns > MOST_COLUMNS:
        raise NodeError(
            f"This table has {len(rows):,} rows. Excel can't hold more than {MOST_ROWS - 1:,}."
            if len(rows) >= MOST_ROWS
            else f"This table has {rows.num_columns:,} columns. Excel can't hold more than {MOST_COLUMNS:,}.",
            hint="Choose CSV as the format.",
        )
    columns = [_column(name, values) for name, values in zip(rows.column_names, rows.columns, strict=True)]
    names = _plain(pa.array(rows.column_names, pa.string())).to_pylist()
    corner = f"{_letters(rows.num_columns)}{len(rows) + 1}"
    with ZipFile(path, "w", ZIP_DEFLATED, compresslevel=4) as file:
        for name, text in PARTS.items():
            file.writestr(_entry(name), XML + text)
        title = _title(path.stem)
        file.writestr(
            _entry("xl/workbook.xml"),
            f'{XML}<workbook xmlns="{MAIN}" xmlns:r="{LINK}"><sheets><sheet name="{title}" sheetId="1" r:id="rId1"/>'
            '</sheets><definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
            f"'{title.replace("'", "''")}'!$A$1:{re.sub(r'([A-Z]+)(\d+)', r'$\1$\2', corner)}"
            "</definedName></definedNames></workbook>",
        )
        with file.open(_entry(SHEET), "w", force_zip64=True) as sheet:
            widths = (
                f'<col min="{at}" max="{at}" width="{column.letters + 2}" customWidth="1"/>'
                for at, column in enumerate(columns, 1)
            )
            head = "".join(_text(name, BOLD) for name in names)
            sheet.write(
                f'{XML}<worksheet xmlns="{MAIN}"><sheetViews><sheetView tabSelected="1" workbookViewId="0">'
                '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                f"<cols>{''.join(widths)}</cols><sheetData><row>{head}</row>".encode()
            )
            for first in range(0, len(rows), AT_ONCE):
                sheet.write(
                    _written([column._replace(values=column.values.slice(first, AT_ONCE)) for column in columns])
                )
            sheet.write(f'</sheetData><autoFilter ref="A1:{corner}"/></worksheet>'.encode())
        file.writestr(_entry(CARRIED), EMPTY)  # the last one, so that it can be replaced


def _entry(name: str) -> ZipInfo:
    """Without a time, so that the same table always becomes the same file."""
    entry = ZipInfo(name)
    entry.compress_type = ZIP_DEFLATED
    return entry


def _written(columns: list[_Column]) -> memoryview:
    """Some rows, as they are in the file."""
    cells = []
    for before, values, after, _ in columns:
        cell = _joined(before, values.combine_chunks().cast(LONG), after)
        cells.append(compute.fill_null(cell, pa.scalar("<c/>", LONG)))
    lines = _joined("<row>", *cells, "</row>")
    whole = pa.LargeListArray.from_arrays(pa.array([0, len(lines)], pa.int64()), lines)
    return memoryview(compute.binary_join(whole, pa.scalar("", LONG))[0].as_buffer())


def _joined(*parts: str | pa.Array) -> pa.Array:
    """Without a value if one of them has none."""
    parts = [pa.scalar(part, LONG) if isinstance(part, str) else part for part in parts]
    return compute.binary_join_element_wise(*parts, pa.scalar("", LONG))


def _column(name: str, values: pa.ChunkedArray) -> _Column:
    kind = values.type
    if pa.types.is_boolean(kind):
        ones = compute.if_else(values, "1", "0")
        return _Column('<c t="b"><v>', ones, "</v></c>", _width(name, 5))
    if pa.types.is_integer(kind) or pa.types.is_floating(kind):
        numbers = values if pa.types.is_integer(kind) else _finite(values)
        known = numbers.drop_null().to_numpy().astype(float)
        whole = pa.types.is_integer(kind)
        if not (whole and len(known) and np.abs(known).max() >= 10**MOST_DIGITS):
            decimals = PLACES.get(name.casefold(), _decimals(known))
            style = f' s="{DIGITS + decimals}"' if decimals is not None else ""
            longest = len(f"{np.abs(known).max(initial=0):.{decimals or 0}f}") + 1 if decimals is not None else 12
            return _Column(f"<c{style}><v>", numbers.cast(pa.string()), "</v></c>", _width(name, longest))
        values = numbers  # a long number, such as that of a barcode, is a name
    texts = _plain(values.cast(pa.string()))
    longest = compute.max(compute.utf8_length(texts.slice(0, 1000))).as_py() or 0
    before, after = _text("\0", 0).split("\0")
    return _Column(before, texts, after, _width(name, longest))


def _finite(values: pa.ChunkedArray) -> pa.ChunkedArray:
    return compute.if_else(compute.is_finite(values), values, pa.scalar(None, values.type))


def _width(name: str, longest: int) -> int:
    return min(max(NARROW, len(name) + 2, longest), WIDE)  # there is a small button beside the name


def _decimals(known: np.ndarray) -> int | None:
    """How many show about four digits of a usual value. None leaves it to Excel."""
    if not len(known) or (known == np.round(known)).all():
        return 0 if np.abs(known).max(initial=0) < 10**MOST_DIGITS else None
    usual = np.median(np.abs(known[known != 0]))
    decimals = max(3 - int(np.floor(np.log10(usual))), 0)
    return decimals if decimals <= DECIMALS and usual < 1e9 else None


def _plain(texts: pa.Array | pa.ChunkedArray) -> pa.Array | pa.ChunkedArray:
    """What XML and Excel would take for something else."""
    texts = compute.utf8_slice_codeunits(texts, 0, LONGEST)
    texts = compute.replace_substring_regex(texts, r"\r\n?", "\n")
    texts = compute.replace_substring_regex(texts, "[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "")
    texts = compute.replace_substring_regex(texts, "_(x[0-9A-Fa-f]{4}_)", r"_x005F_\1")
    for sign, written in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")):
        texts = compute.replace_substring(texts, sign, written)
    return texts


def _text(text: str, style: int) -> str:
    look = f' s="{style}"' if style else ""
    return f'<c{look} t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _title(name: str) -> str:
    """Of the sheet. Excel doesn't open a file in which it is too long, or has one of these signs."""
    name = re.sub(r"[\[\]:*?/\\\x00-\x1f]", " ", name)[:31].strip("' ") or "Table"
    name = "Table" if name.casefold() == "history" else name
    return name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _letters(column: int) -> str:
    """A for the first one, and AA after Z."""
    name = ""
    while column:
        column, rest = divmod(column - 1, 26)
        name = chr(65 + rest) + name
    return name
