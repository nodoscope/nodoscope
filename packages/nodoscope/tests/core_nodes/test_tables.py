"""Tables as people make them by hand: with titles, gaps, decimal commas and letters written in old ways."""

from __future__ import annotations

import zipfile
from datetime import date
from itertools import starmap, zip_longest
from pathlib import Path
from string import ascii_uppercase
from typing import Any
from xml.sax.saxutils import escape

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from nodoscope.core_nodes import _tables
from nodoscope.core_nodes._vector import pyogrio
from nodoscope.core_nodes.load_table import load_table
from nodoscope_sdk import File, NodeError, Table

NONE = float("nan")


def excel(path: Path, **sheets: list[list[Any]]) -> Path:
    """What Excel writes, without everything that can be left out."""

    def cell(value: Any, place: str) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return f'<c r="{place}" t="b"><v>{int(value)}</v></c>'
        if isinstance(value, date):
            return f'<c r="{place}" s="1"><v>{(value - date(1899, 12, 30)).days}</v></c>'
        if isinstance(value, str):
            return f'<c r="{place}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
        return f'<c r="{place}"><f>1+1</f><v>{value}</v></c>'

    def row(at: int, values: list[Any]) -> str:
        cells = (cell(value, f"{letter}{at}") for letter, value in zip(ascii_uppercase, values, strict=False))
        return f'<row r="{at}">{"".join(cells)}</row>'

    names = {f"xl/worksheets/sheet{at}.xml": name for at, name in enumerate(sheets, 1)}
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    package = 'xmlns="http://schemas.openxmlformats.org/package/2006'
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    kinds = {"xl/workbook.xml": "sheet.main", **dict.fromkeys(names, "worksheet")}
    known = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    types = "".join(f'<Override PartName="/{part}" ContentType="{known}.{kind}+xml"/>' for part, kind in kinds.items())
    listed = "".join(f'<sheet name="{name}" sheetId="{at}" r:id="r{at}"/>' for at, name in enumerate(sheets, 1))
    linked = "".join(
        f'<Relationship Id="r{at}" Type="{office}/worksheet" Target="/{name}"/>' for at, name in enumerate(names, 1)
    )
    styles = '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs>'
    with zipfile.ZipFile(path, "w") as file:
        file.writestr("[Content_Types].xml", f'<Types {package}/content-types">{types}</Types>')
        file.writestr("xl/_rels/workbook.xml.rels", f'<Relationships {package}/relationships">{linked}</Relationships>')
        file.writestr("xl/workbook.xml", f'<workbook {main} xmlns:r="{office}"><sheets>{listed}</sheets></workbook>')
        file.writestr("xl/styles.xml", f"<styleSheet {main}>{styles}</styleSheet>")
        for name, rows in zip(names, sheets.values(), strict=True):
            data = "".join(starmap(row, enumerate(rows, 1)))
            file.writestr(name, f"<worksheet {main}><sheetData>{data}</sheetData></worksheet>")
    return path


def columns(table: Table) -> dict[str, list]:
    return {name: table[name].tolist() for name in table.names}


@pytest.fixture
def load(call, tmp_path: Path):
    """The columns of a file with this text."""

    def loaded(text: str | bytes, name: str = "counts.csv") -> dict[str, list]:
        path = tmp_path / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return columns(call(load_table, File(path)))

    return loaded


@pytest.mark.parametrize(
    "text",
    [
        "plot,count,note\nA1,12,\nA2,0,wind\n",
        "plot;count;note\r\nA1;12;\r\nA2;0;wind",
        "plot\tcount\tnote\nA1\t12\t\nA2\t0\twind\n",
        "sep=;\nplot;count;note\nA1;12;\nA2;0;wind\n",
        '"plot" , count,note\n"A1", 12 ,NA\n A2,0,wind\n',
        "Plants per plot; counted in May\n\nplot,count,note\n,,\nA1,12\n,,\nA2,0,wind\n",
        "plot,count,note\nA1,12,,\nA2,0,wind,,\n",
    ],
)
def test_a_table_as_text(load, text: str) -> None:
    assert load(text) == {"plot": ["A1", "A2"], "count": [12, 0], "note": [None, "wind"]}


@pytest.mark.parametrize("how", ["utf-8", "utf-8-sig", "utf-16", "utf-16-be", "cp1252"])
def test_letters_written_in_different_ways(load, how: str) -> None:
    text = "Fläche;Höhe\nweiß;1,5\n"
    start = "\N{BYTE ORDER MARK}" if how == "utf-16-be" else ""
    assert load((start + text).encode(how)) == {"Fläche": ["weiß"], "Höhe": [1.5]}


@pytest.mark.parametrize(
    ("cells", "values", "kind"),
    [
        (["1", "-20", "+3", "\N{MINUS SIGN}4"], [1, -20, 3, -4], "whole"),
        (["1", "2.5", "1e3", ".5"], [1, 2.5, 1000, 0.5], "number"),
        (["1", "", "n/a", "3"], [1, NONE, NONE, 3], "whole"),
        (["1.5", "-", "NaN"], [1.5, NONE, NONE], "number"),
        (["True", "FALSE", "true"], [True, False, True], "switch"),
        (["007", "012"], ["007", "012"], "text"),
        (["1", "2", "3a"], ["1", "2", "3a"], "text"),
        (["none", "weeds"], ["none", "weeds"], "text"),
        (["2026-05-03", "2026-05-04"], ["2026-05-03", "2026-05-04"], "text"),
        (["1234567890123456789", "2"], ["1234567890123456789", "2"], "text"),  # a barcode, not rounded
        (["", "NA"], [None, None], "text"),
    ],
)
def test_what_is_a_number(call, tmp_path: Path, cells: list[str], values: list, kind: str) -> None:
    path = tmp_path / "counts.csv"
    path.write_text("\n".join(["row,value", *(f"r{at},{cell}" for at, cell in enumerate(cells))]), "utf-8")
    table = call(load_table, File(path))
    np.testing.assert_equal(table["value"].tolist(), values)
    assert table.describe()["columns"][1]["kind"] == kind


def test_decimal_commas(load, call) -> None:
    assert load("a;b;c\n1,5;1,234;1\n2;-0,5;2\n") == {"a": [1.5, 2], "b": [1.234, -0.5], "c": [1, 2]}
    assert load('a,b\n"1,5",x\n"12,25",y\n')["a"] == [1.5, 12.25]
    assert call.warnings == []
    assert load('a,b\n"1,234",x\n"2,000",y\n')["a"] == ["1,234", "2,000"]
    (warning,) = call.warnings
    assert '"a"' in warning and "1,234" in warning


def test_names_of_columns(load, call) -> None:
    assert load("a,a,,b\n1,2,3,\n4,5,6,\n") == {"a": [1, 4], "a (2)": [2, 5], "column 3": [3, 6], "b": [None, None]}
    assert load('"Height\n(cm)",  Plot  no.\n1,2\n') == {"Height (cm)": [1], "Plot no.": [2]}
    assert call.warnings == []
    assert load("1,2\n3,4\n") == {"column 1": [1, 3], "column 2": [2, 4]}
    assert call.warnings == ["The columns of counts.csv have no names. Write one above each of them."]


@pytest.mark.parametrize("text", ["", "\n\n", ",,\n,,\n", "plot,count\n", "plot,count\n,\n"])
def test_nothing_in_it(load, text: str) -> None:
    with pytest.raises(NodeError, match=r"counts\.csv (is empty|holds no rows)"):
        load(text)


def test_many_rows_and_columns_that_begin_later(load, monkeypatch) -> None:
    monkeypatch.setattr(_tables, "AT_ONCE", 3)
    text = "a,b\n" + "".join(f"{row}\n" for row in range(7)) + "7,late,more\n"
    late = [None] * 7
    assert load(text) == {"a": [*range(8)], "b": [*late, "late"], "column 3": [*late, "more"]}


def test_a_spreadsheet(call, tmp_path: Path) -> None:
    rows = [
        ["Stand counts of block A"],
        [],
        ["Plot", "Plants", "Height (cm)", "Date", None, "Lodged"],
        ["A1", 23, 12.5, date(2026, 5, 3), None, True],
        ["A2", 0, 1 / 3, date(2026, 12, 24), None, False],
        [],
        [101, None, 1e-7, None, None, None],
    ]
    path = excel(tmp_path / "counts.xlsx", Counts=rows, Plan=[["Plot", "Dose"], ["A1", 50]])
    found = columns(call(load_table, File(path)))
    np.testing.assert_equal(
        found,
        {
            "Plot": ["A1", "A2", "101"],
            "Plants": [23, 0, NONE],
            "Height (cm)": [12.5, 1 / 3, 1e-7],
            "Date": ["2026-05-03", "2026-12-24", None],
            "Lodged": [1, 0, NONE],
        },
    )
    assert [text for _, text in call.said] == [
        "This is the first sheet, Counts. The others are Plan.",
        "The names of the columns are in row 3. What is above them was left out.",
    ]
    assert columns(call(load_table, File(path), sheet=" plan ")) == {"Plot": ["A1"], "Dose": [50]}
    with pytest.raises(NodeError, match='no sheet "May"') as caught:
        call(load_table, File(path), sheet="May")
    assert caught.value.hint == "It has Counts, Plan."


def test_libreoffice(call, tmp_path: Path) -> None:
    path = tmp_path / "counts.ods"
    rows = [["Plot", "Plants"], ["A1", "23"], ["A2", None]]
    values = [np.array(column, object) for column in zip_longest(*rows)]
    pyogrio.raw.write(path, None, values, ["Field1", "Field2"], layer="May", driver="ODS")
    np.testing.assert_equal(columns(call(load_table, File(path))), {"Plot": ["A1", "A2"], "Plants": [23, NONE]})


def test_parquet(call, tmp_path: Path) -> None:
    table = pa.table(
        {
            "plot": pa.array(["A1", "A2"]).dictionary_encode(),
            "count": pa.array([3, None], pa.int16()),
            "day": pa.array([date(2026, 5, 3), None]),
            "corners": pa.array([[1, 2], []]),
        }
    )
    pq.write_table(table, tmp_path / "counts.parquet")
    found = columns(call(load_table, File(tmp_path / "counts.parquet")))
    np.testing.assert_equal(found, {"plot": ["A1", "A2"], "count": [3, NONE], "day": ["2026-05-03", None]})


def test_names_that_excel_writes_in_another_way(call, tmp_path: Path) -> None:
    """In its files, _x000D_ is a sign that XML can't hold. So names of tiles that look like this get a code as well."""
    names = ["map_x005F_x1024_y0", "map_x005F_x2048_y0", "map_x12_y0", "two_x000D_\nlines"]
    path = excel(tmp_path / "tiles.xlsx", Counts=[["item", "count"], *([name, 1] for name in names)])
    found = call(load_table, File(path))["item"].tolist()
    assert found == ["map_x1024_y0", "map_x2048_y0", "map_x12_y0", "two\r\nlines"]


@pytest.mark.parametrize("ending", [".xlsx", ".ods", ".parquet"])
def test_a_damaged_file(call, tmp_path: Path, ending: str) -> None:
    path = tmp_path / f"counts{ending}"
    path.write_text("This is a letter.", "utf-8")
    with pytest.raises(NodeError, match=r"^counts\.\w+ can't be read as a (table|Parquet file)\.$"):
        call(load_table, File(path))
