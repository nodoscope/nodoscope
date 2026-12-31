"""Rows and outlines of a table, a part at a time. Runs in the view process, never in the server."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from pyarrow import csv

from nodoscope_sdk import Context, NodeError, Table
from nodoscope_sdk.rows import BOX, SHAPE
from nodoscope_sdk.worker import KINDS

STEP = 10_000  # objects whose outlines are read at once
LARGEST_SHEET = 12_000_000  # bytes of an Excel file. One with 100,000 rows and 13 columns has 11 MB and takes 5 s


def open_table(artifact: dict[str, Any]) -> Table:
    """Everything but the outlines, which need most of the memory. They have a class of their own below."""
    path, kind = Path(artifact["path"]), KINDS[artifact["type"]]
    if issubclass(kind, Table):
        return kind.open(path, artifact["name"], [name for name in pq.read_schema(path).names if name != SHAPE])
    ending = path.suffix.lower()
    if ending == ".csv":  # a node wrote it for other programs
        return Table(csv.read_csv(path))
    if ending == ".xlsx":
        if path.stat().st_size > LARGEST_SHEET:
            raise NodeError(f"{artifact['name']} is too large to show it here. Open it with another program.")
        from nodoscope.core_nodes._tables import read_table  # only now, because it needs half a second

        return read_table(Context(path.parent, send=lambda *_, **__: None), path)
    raise NodeError(f"{artifact['name']} isn't a table.")


def rows(
    table: Table, offset: int, limit: int, sort: str | None, down: bool, around: int | None = None
) -> dict[str, Any]:
    """Empty cells always come last. `around` is the number of a row, and gives the page that it is on."""
    numbers = pa.array(np.arange(len(table)))
    if sort is not None:
        table.need(sort)
        numbers = pc.sort_indices(table.table, sort_keys=[(sort, "descending" if down else "ascending", "at_end")])
    if around is not None:
        offset = max(0, pc.index(numbers, around).as_py()) // limit * limit
    numbers = numbers.slice(offset, limit)
    shown = table.table.take(numbers)
    columns = [[_plain(value) for value in column.to_pylist()] for column in shown.columns]
    return {
        "total": len(table),
        "offset": offset,
        "columns": table.describe()["columns"],
        "rows": [list(row) for row in zip(*columns, strict=True)],
        "numbers": numbers.to_pylist(),
    }


def _plain(value: Any) -> Any:
    if isinstance(value, float):
        return value if np.isfinite(value) else None
    return value if value is None or isinstance(value, str | int | bool) else str(value)


def column(table: Table, name: str) -> dict[str, Any]:
    """Every value of one column, for colours in the viewer."""
    table.need(name)
    return {"values": [_plain(value) for value in table.table.column(name).to_pylist()]}


def places(table: Table) -> np.ndarray | None:
    """x and y of every row, as numbers of 4 bytes. NaN means that a row has no place."""
    return np.column_stack([table["x"], table["y"]]).astype("<f4") if "x" in table and "y" in table else None


class Outlines:
    """All outlines of a table as flat lists, so that those in a part of the image are found at once.

    An object with holes or in pieces has several outlines, one after the other.
    """

    def __init__(self, path: Path) -> None:
        bounds, centres, points, lengths, rings = [], [], [], [], []
        for geometries in _geometries(path):
            parts, whole = shapely.get_parts(geometries, return_index=True)
            outlines, part = shapely.get_rings(parts, return_index=True)
            xy, ring = shapely.get_coordinates(outlines, return_index=True)
            middle = shapely.centroid(geometries)
            bounds.append(shapely.bounds(geometries).astype("<f4"))
            centres.append(np.column_stack([shapely.get_x(middle), shapely.get_y(middle)]).astype("<f4"))
            points.append(xy.astype("<f4"))
            lengths.append(np.bincount(ring, minlength=len(outlines)))
            rings.append(np.bincount(whole[part], minlength=len(geometries)))
        self._bounds = np.concatenate(bounds or [np.empty((0, 4), "<f4")])
        self.centres = np.concatenate(centres or [np.empty((0, 2), "<f4")])
        self._xy = np.concatenate(points or [np.empty((0, 2), "<f4")])
        self._points = _edges(np.concatenate(lengths or [[]]))  # where the points of each outline begin
        self._rings = _edges(np.concatenate(rings or [[]]))  # where the outlines of each object begin

    @property
    def bytes(self) -> int:
        return sum(each.nbytes for each in (self._bounds, self.centres, self._xy, self._points, self._rings))

    def part(self, box: Sequence[float] | None, limit: int) -> bytes:
        """The outlines that touch the box, or all of them.

        One line of JSON and three lists of numbers with 4 bytes: the row of each outline, where its points begin (and
        the end of the last), and x and y of all points.
        """
        chosen = np.arange(len(self._bounds))
        if box is not None:
            left, top, right, bottom = box
            west, north, east, south = self._bounds.T
            chosen = np.flatnonzero((west <= right) & (east >= left) & (north <= bottom) & (south >= top))
        more, chosen = len(chosen) > limit, chosen[:limit]
        rings, owners = _ranges(self._rings, chosen)
        points, _ = _ranges(self._points, rings)
        starts = _edges(self._points[rings + 1] - self._points[rings])
        head = json.dumps({"rings": len(rings), "points": len(points), "more": bool(more)}).encode()
        head = head.ljust(-(-(len(head) + 1) // 4) * 4 - 1) + b"\n"  # so that the numbers start at a multiple of 4
        rows = chosen[owners]
        return head + rows.astype("<u4").tobytes() + starts.astype("<u4").tobytes() + self._xy[points].tobytes()


def _geometries(path: Path) -> Iterator[np.ndarray]:
    """In portions, because geometries need far more memory than lists of numbers."""
    with pq.ParquetFile(path) as file:
        names = file.schema_arrow.names
        if SHAPE in names:
            for batch in file.iter_batches(STEP, columns=[SHAPE]):
                yield shapely.from_wkb(np.array(batch.column(0).to_pylist(), object))
        elif all(side in names for side in BOX):
            for batch in file.iter_batches(STEP, columns=BOX):
                yield shapely.box(*(batch.column(side).to_numpy(zero_copy_only=False) for side in BOX))
        else:
            yield np.full(file.metadata.num_rows, None)


def _edges(lengths: np.ndarray) -> np.ndarray:
    """Where each of several lists begins, if they are written one after the other, and where the last one ends."""
    return np.concatenate([[0], np.cumsum(lengths)]).astype("int64")


def _ranges(edges: np.ndarray, chosen: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The places of everything in the chosen lists, and which of these lists each place belongs to."""
    lengths = edges[chosen + 1] - edges[chosen]
    which = np.repeat(np.arange(len(chosen)), lengths)
    return (edges[chosen] - _edges(lengths)[:-1])[which] + np.arange(len(which)), which
