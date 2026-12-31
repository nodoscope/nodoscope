"""Tables, objects and regions, kept as Parquet files."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from nodoscope_sdk.context import NodeError
from nodoscope_sdk.raster import Raster, RasterInfo
from nodoscope_sdk.units import unit_of

META = b"nodoscope"
SHAPE = "shape"
#: Where an object is, in pixels of its image.
BOX = ("left", "top", "right", "bottom")
POSITION = ("x", "y", *BOX)
T = TypeVar("T", bound="Table")


def _kind(kind: pa.DataType) -> str:
    if pa.types.is_boolean(kind):
        return "switch"
    if pa.types.is_integer(kind):
        return "whole"
    if pa.types.is_floating(kind) or pa.types.is_decimal(kind):
        return "number"
    return "shape" if pa.types.is_binary(kind) or pa.types.is_large_binary(kind) else "text"


class Table:
    """Columns of equal length. A measured column ends in its unit: `area_um2`, `length_cm`, `area_px`."""

    wire = "Table"

    def __init__(
        self, columns: Mapping[str, Any] | pa.Table, *, name: str = "", raster: RasterInfo | None = None
    ) -> None:
        self.table = columns if isinstance(columns, pa.Table) else pa.table({k: _array(v) for k, v in columns.items()})
        self.name, self.raster = name, raster
        self.path: Path | None = None

    @classmethod
    def open(cls: type[T], path: str | Path, name: str = "", columns: Sequence[str] | None = None) -> T:
        """A table on disk, or only some of its columns."""
        table = pq.read_table(path, columns=columns)
        meta = json.loads((table.schema.metadata or {}).get(META, b"{}"))
        raster = RasterInfo.from_json(meta["raster"]) if meta.get("raster") else None
        self = cls.__new__(cls)
        self.table, self.name, self.raster = table, name or Path(path).name, raster
        self.path = Path(path)
        return self

    # --- reading ---

    @property
    def names(self) -> list[str]:
        return self.table.column_names

    def __len__(self) -> int:
        return self.table.num_rows

    def __contains__(self, column: object) -> bool:
        return column in self.names

    def __getitem__(self, column: str) -> np.ndarray:
        """One column as a numpy array. Missing numbers are NaN."""
        self.need(column)
        values = self.table.column(column).combine_chunks()
        return values.to_numpy(zero_copy_only=False)

    def need(self, *columns: str) -> None:
        """Say clearly which column is missing, and what to do about it."""
        for column in columns:
            if column in self.names:
                continue
            base = column.rpartition("_")[0]
            similar = [name for name in self.names if base and name.rpartition("_")[0] == base]
            hint = f"It has {', '.join(similar or self.names)}."
            if similar and similar[0].endswith("_px"):
                hint += " The image has no pixel size, so sizes are in pixels. Add a Set scale node after loading."
            elif similar and column.endswith("_px"):
                hint += " The image has a pixel size, so sizes are in real units."
            raise NodeError(f'There is no column "{column}" in this table.', hint=hint)

    # --- changing, always as a new table ---

    def _new(self: T, table: pa.Table) -> T:
        other = type(self).__new__(type(self))
        other.table, other.name, other.raster, other.path = table, self.name, self.raster, None
        return other

    def where(self: T, keep: Any) -> T:
        """Only the rows where `keep` is true."""
        return self._new(self.table.filter(pa.array(np.asarray(keep, bool))))

    def with_columns(self: T, columns: Mapping[str, Any]) -> T:
        """Add columns, or replace those with the same name."""
        table = self.table
        for name, values in columns.items():
            values = _array(values)
            at = table.schema.get_field_index(name)
            table = table.append_column(name, values) if at < 0 else table.set_column(at, name, values)
        return self._new(table)

    # --- the app ---

    def unit(self, column: str) -> str | None:
        """The unit of a measured column, from the end of its name."""
        return unit_of(column)

    def describe(self) -> dict[str, Any]:
        return {
            "count": len(self),
            "columns": [
                {"name": field.name, "kind": _kind(field.type), "unit": self.unit(field.name), "label": ""}
                for field in self.table.schema
            ],
            "raster": self.raster and self.raster.to_json(),
        }

    def save(self, folder: Path, name: str) -> Path:
        if self.path is None:
            meta = {"type": self.wire, "raster": self.raster and self.raster.to_json()}
            self.path = folder / f"{name}.parquet"
            pq.write_table(self.table.replace_schema_metadata({META: json.dumps(meta)}), self.path, compression="zstd")
        return self.path

    def __repr__(self) -> str:
        return f"<{self.wire} {self.name!r}: {len(self)} rows, {', '.join(self.names)}>"


def _array(values: Any) -> pa.Array | pa.ChunkedArray:
    if isinstance(values, (pa.Array, pa.ChunkedArray)):
        return values
    values = np.asarray(values) if not isinstance(values, np.ndarray) else values
    if values.dtype == object or values.dtype.kind in "US":
        return pa.array(values.tolist())
    return pa.array(values, from_pandas=values.dtype.kind == "f")  # NaN becomes "missing"


class Objects(Table):
    """One row per object of one image. Positions are in pixels from its top left corner.

    Usual columns: object, x, y, left, top, right, bottom, class, score, and `shape` for outlines. Without `shape`,
    nobody knows more than the boxes.
    """

    wire = "Objects"

    def __init__(
        self,
        columns: Mapping[str, Any] | pa.Table,
        image: Raster | RasterInfo,
        shapes: Iterable[Any] | None = None,
        *,
        name: str = "",
    ) -> None:
        """`shapes` are shapely geometries, one per row, in pixels."""
        raster = image.info if isinstance(image, Raster) else image
        super().__init__(columns, name=name or (image.name if isinstance(image, Raster) else ""), raster=raster)
        if shapes is not None:
            import shapely

            encoded = shapely.to_wkb(np.asarray(list(shapes), dtype=object))
            self.table = self.with_columns({SHAPE: pa.array(encoded.tolist(), pa.binary())}).table

    def unit(self, column: str) -> str | None:
        return "px" if column in POSITION else super().unit(column)

    @property
    def shapes(self) -> np.ndarray:
        """The outlines as shapely geometries. Where there are none, the boxes."""
        import shapely

        if SHAPE not in self and all(side in self for side in BOX):
            return shapely.box(*(self[side] for side in BOX))
        self.need(SHAPE)
        return shapely.from_wkb(np.array(self.table.column(SHAPE).to_pylist(), dtype=object))


class Regions(Objects):
    """Named areas of one image, such as plots or wells, in the columns `region` and `shape`."""

    wire = "Regions"
