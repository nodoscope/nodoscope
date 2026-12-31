"""Tables from other programs. What people make by hand is rarely tidy, so this looks closely."""

from __future__ import annotations

import codecs
import csv
import io
import itertools
import re
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pyarrow import compute

from nodoscope.core_nodes._regions import all_different
from nodoscope.core_nodes._vector import DataLayerError, DataSourceError, pyogrio
from nodoscope_sdk import Context, NodeError, Table

TEXTS, SHEETS = (".csv", ".tsv", ".txt"), (".xlsx", ".ods")
ENDINGS = (*TEXTS, *SHEETS, ".parquet")
LOOK = 30  # rows at the beginning, among which the names of the columns are
AT_ONCE = 50_000  # rows
#: What people write if there is no value. "none" isn't one of them, because it can be an answer
NOTHING = ["", "na", "n/a", "#n/a", "nan", "null", "-", "\N{EN DASH}", "\N{EM DASH}"]
WHOLE = r"^-?\d{1,18}$"
NUMBER = r"^-?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$"
COMMA = r"^-?(\d+,?\d*|,\d+)([eE][+-]?\d+)?$"
THOUSANDS = r"^-?\d{1,3},\d{3}$"  # or a number with three decimals
CODE = r"^-?(0\d|\d{19})"  # 007 is a name, and so is a number that is too long for a computer
CODED = re.compile("_x([0-9A-Fa-f]{4})_")


def read_table(ctx: Context, path: Path, sheet: str = "") -> Table:
    if path.suffix.lower() == ".parquet":
        return _from_parquet(path)
    comma = False
    if path.suffix.lower() in SHEETS:
        cells = _from_sheet(ctx, path, sheet)
    else:
        cells, comma = _from_text(path)
    cells = [_cleaned(column) for column in cells]
    first, names = _names(ctx, cells, path.name)
    called, columns, filled = [], [], None  # the last: rows with a value
    for number, (name, column) in enumerate(zip(names, cells, strict=True), 1):
        column = column.slice(first)
        there = compute.is_valid(column)
        if name or compute.any(there).as_py():
            called.append(name or f"column {number}")
            columns.append(column)
            filled = there if filled is None else compute.or_(filled, there)
    if filled is None or not compute.any(filled).as_py():
        raise NodeError(f"{path.name} holds no rows.", hint="Is it the right file, and the right sheet?")
    pairs = zip(all_different(called)[0], columns, strict=True)
    return Table({name: _typed(ctx, name, column.filter(filled), comma) for name, column in pairs}, name=path.name)


# --- files ---


def _from_parquet(path: Path) -> Table:
    try:
        table = pq.read_table(path)
    except (pa.ArrowInvalid, OSError) as error:
        raise NodeError(f"{path.name} can't be read as a Parquet file.") from error
    columns = {}
    for name, column in zip(table.column_names, table.columns, strict=True):
        kind = column.type
        if pa.types.is_dictionary(kind):
            column, kind = column.cast(kind.value_type), kind.value_type
        if pa.types.is_temporal(kind):
            column = column.cast(pa.string())
        if not pa.types.is_nested(kind):
            columns[name] = column
    return Table(pa.table(columns), name=path.name)


def _from_text(path: Path) -> tuple[list[pa.ChunkedArray], bool]:
    """Columns of texts. Also: is a comma more than a sign between them?"""
    text = decoded(path.read_bytes())
    said = re.match(r"sep=(.)\r?\n", text)  # Excel understands this first line
    if said:
        text = text[said.end() :]
    mark = said[1] if said else _separator(text)
    rows, parts = csv.reader(io.StringIO(text, newline=""), delimiter=mark), []
    try:
        for some in itertools.batched(rows, AT_ONCE):
            columns = [pa.array(column, pa.string()) for column in itertools.zip_longest(*some)]
            parts.append(pa.table(columns, names=[str(at) for at in range(len(columns))]))
    except csv.Error as error:
        raise NodeError(f"{path.name} is damaged at line {rows.line_num:,}.") from error
    return pa.concat_tables(parts, promote_options="default").columns if parts else [], mark == ";"


def decoded(data: bytes) -> str:
    """Programs rarely say how they write letters."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _separator(text: str) -> str:
    """The sign that divides most of the first lines into the same number of columns."""
    lines = [line for line in text[:100_000].splitlines() if line.strip()][:LOOK]

    def agree(mark: str) -> int:
        counts = [len(row) for row in csv.reader(lines, delimiter=mark) if len(row) > 1]
        return max(map(counts.count, counts), default=0)

    return max("\t;,", key=agree)  # of equal ones, the first


def _from_sheet(ctx: Context, path: Path, wanted: str) -> list[pa.ChunkedArray]:
    wanted = wanted.strip()
    try:
        sheets = [str(name) for name, _ in pyogrio.list_layers(path)]
        found = next((name for name in sheets if name.casefold() == wanted.casefold()), None) if wanted else None
        if wanted and found is None:
            raise NodeError(f'{path.name} has no sheet "{wanted}".', hint=f"It has {', '.join(sheets)}.")
        if not sheets:
            return []
        if not wanted and len(sheets) > 1:
            ctx.log(f"This is the first sheet, {sheets[0]}. The others are {', '.join(sheets[1:])}.")
        _, _, _, fields = pyogrio.raw.read(path, layer=found or sheets[0], read_geometry=False, datetime_as_string=True)
    except (DataSourceError, DataLayerError) as error:
        raise NodeError(
            f"{path.name} can't be read as a table.",
            hint="Open it in Excel or LibreOffice, and save it as .xlsx without a password, or as CSV.",
        ) from error
    decode = path.suffix.lower() == ".xlsx"
    return [
        pa.chunked_array([pa.array((_letters(values) if decode else values).tolist(), pa.string())])
        for values in map(_dates, fields)
    ]


def _letters(values: np.ndarray) -> np.ndarray:
    """Excel writes signs that XML can't hold with their number, and _x005F_ before a text that looks like one of them.
    So a tile with the name map_x1024_y0 is map_x005F_x1024_y0 in its files."""
    return np.array([value and CODED.sub(lambda found: chr(int(found[1], 16)), value) for value in values], object)


def _dates(values: np.ndarray) -> np.ndarray:
    """From 2026/05/03 to 2026-05-03."""
    return np.array([value and re.sub(r"^(\d{4})/(\d\d)/(\d\d)", r"\1-\2-\3", value) for value in values], object)


# --- cells ---


def _cleaned(column: pa.ChunkedArray) -> pa.ChunkedArray:
    column = compute.utf8_trim_whitespace(column)
    nothing = compute.is_in(compute.utf8_lower(column), pa.array(NOTHING))
    return compute.if_else(nothing, pa.scalar(None, pa.string()), column)


def _names(ctx: Context, cells: list[pa.ChunkedArray], file: str) -> tuple[int, list[str]]:
    """Where the values begin, and what the columns are called. A title may be above them, in an almost empty row."""
    rows = [*zip(*(column.slice(0, LOOK).to_pylist() for column in cells), strict=True)]
    filled = [sum(value is not None for value in row) for row in rows]
    if not any(filled):
        raise NodeError(f"{file} is empty.")
    at = next(at for at, count in enumerate(filled) if 2 * count > max(filled))
    if all(value is None or re.match(NUMBER, value) for value in rows[at]):
        ctx.warn(f"The columns of {file} have no names. Write one above each of them.")
        return at, [f"column {number}" for number in range(1, len(cells) + 1)]
    if at:
        ctx.log(f"The names of the columns are in row {at + 1}. What is above them was left out.")
    return at + 1, [" ".join((value or "").split()) for value in rows[at]]


def _typed(ctx: Context, name: str, column: pa.ChunkedArray, comma: bool) -> pa.ChunkedArray:
    """Numbers, yes and no, or texts. `comma`: a comma stands before the decimals."""
    written = compute.replace_substring_regex(column, r"^\+", "")
    written = compute.replace_substring_regex(written, "^\N{MINUS SIGN}", "-")

    def every(pattern: str) -> bool:
        return bool(compute.all(compute.match_substring_regex(written, pattern), min_count=1).as_py())

    if every("(?i)^(true|false)$"):
        return compute.equal(compute.utf8_lower(column), "true")
    if compute.any(compute.match_substring_regex(written, CODE)).as_py():
        return column
    if every(WHOLE):
        return written.cast(pa.int64())
    if every(NUMBER):
        return written.cast(pa.float64())
    if every(COMMA):
        if comma or not every(f"{THOUSANDS}|{WHOLE}"):
            return compute.replace_substring(written, ",", ".").cast(pa.float64())
        ctx.warn(
            f'Nobody knows if 1,234 under "{name}" is a little more than one or more than a thousand, so these values '
            "aren't used as numbers. Write them without a comma between thousands."
        )
    return column
