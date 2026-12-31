"""Pages of a table, and outlines for the viewer."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pyarrow as pa
import pytest
import shapely

from nodoscope.core_nodes._excel import write_excel
from nodoscope.view import tables
from nodoscope_sdk import NodeError, Objects, RasterInfo, Table

INFO = RasterInfo(100, 80)


@pytest.fixture
def outlined(tmp_path: Path) -> Callable[[Table], tables.Outlines]:
    """They are read from the file of a table."""
    return lambda table: tables.Outlines(table.save(tmp_path, f"table {len(list(tmp_path.iterdir()))}"))


def unpack(data: bytes) -> tuple[dict, list[tuple[int, np.ndarray]]]:
    """The other half of `Outlines.part`, which the editor has in TypeScript."""
    line, _, _ = data.partition(b"\n")
    head = json.loads(line)
    assert (len(line) + 1) % 4 == 0
    rest = memoryview(data)[len(line) + 1 :]
    n = head["rings"]
    owners = np.frombuffer(rest[: 4 * n], "<u4")
    starts = np.frombuffer(rest[4 * n : 4 * (2 * n + 1)], "<u4")
    xy = np.frombuffer(rest[4 * (2 * n + 1) :], "<f4").reshape(-1, 2)
    assert starts[-1] == len(xy) == head["points"]
    return head, [(int(owner), xy[a:b]) for owner, a, b in zip(owners, starts, starts[1:], strict=False)]


def test_pages_and_sorting() -> None:
    table = Table({"item": ["a", "b", "c", "d"], "area_px": [3.0, np.nan, 1.0, 2.0], "count": [1, 2, 3, 4]})
    page = tables.rows(table, 0, 2, None, False)
    assert page["total"] == 4 and page["rows"] == [["a", 3.0, 1], ["b", None, 2]] and page["numbers"] == [0, 1]
    assert [column["name"] for column in page["columns"]] == ["item", "area_px", "count"]
    assert tables.rows(table, 0, 9, "area_px", True)["numbers"] == [0, 3, 2, 1]  # what isn't known comes last
    assert tables.rows(table, 0, 9, "area_px", False)["numbers"] == [2, 3, 0, 1]
    assert tables.rows(table, 1, 1, "area_px", False)["numbers"] == [3]
    assert tables.rows(table, 9, 5, None, False)["rows"] == []
    for around, offset, numbers in (
        (3, 0, [2, 3]),
        (1, 2, [0, 1]),
    ):  # the page with a row that was clicked in the image
        page = tables.rows(table, 0, 2, "area_px", False, around)
        assert (page["offset"], page["numbers"]) == (offset, numbers)
    assert tables.rows(table, 0, 2, None, False, 2)["offset"] == 2
    assert tables.rows(table, 0, 2, None, False, 99)["offset"] == 0  # there is no such row
    with pytest.raises(NodeError, match="no column"):
        tables.rows(table, 0, 9, "length", False)


def test_everything_can_be_written_as_json() -> None:
    table = Table({"x": np.array([1.5, np.inf], "float32"), "ok": [True, None], "word": ["a", None]})
    page = tables.rows(table, 0, 9, None, False)
    assert json.loads(json.dumps(page, allow_nan=False))["rows"] == [[1.5, True, "a"], [None, None, None]]
    assert tables.column(table, "word") == {"values": ["a", None]}


def test_outlines(outlined, tmp_path: Path) -> None:
    ring = shapely.Point(20, 20).buffer(10, quad_segs=4)
    hole = shapely.Polygon(ring.exterior, [shapely.box(18, 18, 22, 22).exterior])
    pair = shapely.MultiPolygon([shapely.box(50, 50, 60, 60), shapely.box(70, 50, 80, 60)])
    table = Objects({"object": [1, 2, 3]}, INFO, [hole, pair, shapely.box(0, 70, 5, 80)])
    outlines = outlined(table)
    head, rings = unpack(outlines.part(None, 100))
    assert [owner for owner, _ in rings] == [0, 0, 1, 1, 2] and head["more"] is False
    assert np.allclose(rings[4][1], shapely.get_coordinates(shapely.box(0, 70, 5, 80)))
    _, rings = unpack(outlines.part((65, 40, 100, 80), 100))
    assert {owner for owner, _ in rings} == {1}
    head, rings = unpack(outlines.part(None, 1))
    assert {owner for owner, _ in rings} == {0} and head["more"] is True
    opened = tables.open_table({"type": "Objects", "path": str(table.path), "name": "photo"})
    assert opened.names == ["object"] and opened.raster == INFO  # the outlines would need most of the memory


def test_any_part_of_many_outlines(outlined, monkeypatch) -> None:
    monkeypatch.setattr(tables, "STEP", 70)
    random = np.random.default_rng(3)
    shapes: list = []
    for x, y, size in random.uniform((0, 0, 1), (100, 80, 9), (300, 3)):
        disc = shapely.Point(x, y).buffer(size, quad_segs=2)
        ring = disc.difference(shapely.Point(x, y).buffer(size / 2, quad_segs=1))
        shapes.append([disc, ring, shapely.union(disc, shapely.box(x + 20, y, x + 22, y + 3)), None][len(shapes) % 4])
    table = Objects({"object": np.arange(300)}, INFO, shapes)
    outlines = outlined(table)
    for left, top, right, bottom in random.uniform(0, 80, (20, 4)):
        box = (left, top, left + right / 3, top + bottom / 3)
        inside = [
            row
            for row, shape in enumerate(table.shapes)
            if shape is not None and shapely.box(*shape.bounds).intersects(shapely.box(*box))
        ]
        _, rings = unpack(outlines.part(box, 1000))
        expected = [
            (row, shapely.get_coordinates(ring))
            for row in inside
            for part in shapely.get_parts(shapes[row])
            for ring in shapely.get_rings(part)
        ]
        assert [row for row, _ in rings] == [row for row, _ in expected]
        assert all(np.allclose(a, b, atol=1e-4) for (_, a), (_, b) in zip(rings, expected, strict=True))
    middles = [(np.nan, np.nan) if shape is None else shape.centroid.coords[0] for shape in shapes]
    assert np.allclose(outlines.centres, middles, atol=1e-4, equal_nan=True)  # nobody moves up to an empty place


def test_boxes_and_points_are_enough(outlined) -> None:
    boxes = Objects({"left": [1.0], "top": [2.0], "right": [3.0], "bottom": [5.0]}, INFO)
    _, ((owner, xy),) = unpack(outlined(boxes).part(None, 9))
    assert owner == 0 and (xy.min(0).tolist(), xy.max(0).tolist()) == ([1, 2], [3, 5])
    points = Objects({"x": [1.0, np.nan], "y": [2.0, 3.0]}, INFO)
    assert unpack(outlined(points).part(None, 9))[1] == []
    found = tables.places(points)
    assert found[0].tolist() == [1, 2] and np.isnan(found[1, 0]) and found.dtype == "<f4"
    assert tables.places(boxes) is None and outlined(boxes).centres.tolist() == [[2, 3.5]]
    for empty in (Objects({"object": []}, INFO, []), Objects({"object": []}, INFO), Table({"count": [1, 2]})):
        found = outlined(empty)
        assert unpack(found.part((0, 0, 9, 9), 9))[1] == [] and found.centres.shape == (len(empty), 2)


def test_a_csv_file_is_a_table(tmp_path: Path) -> None:
    (tmp_path / "counts.csv").write_text('image,area_um2\n"a, b",1.5\nc,\n', encoding="utf-8")
    table = tables.open_table({"type": "File", "path": str(tmp_path / "counts.csv"), "name": "counts.csv"})
    page = tables.rows(table, 0, 9, None, False)
    assert page["rows"] == [["a, b", 1.5], ["c", None]]
    assert [(column["name"], column["unit"]) for column in page["columns"]] == [("image", None), ("area_um2", "um2")]


def test_an_excel_file_is_a_table(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "counts.xlsx"
    write_excel(pa.table({"image": ["a, b", "0123"], "area_um2": [1.5, None], "count": [12, 3]}), path)
    artifact = {"type": "File", "path": str(path), "name": path.name}
    page = tables.rows(tables.open_table(artifact), 0, 9, "count", False)
    assert page["rows"] == [["0123", None, 3], ["a, b", 1.5, 12]]
    assert [column["unit"] for column in page["columns"]] == [None, "um2", None]
    monkeypatch.setattr(tables, "LARGEST_SHEET", 100)
    with pytest.raises(NodeError, match=r"^counts\.xlsx is too large to show it here"):
        tables.open_table(artifact)
