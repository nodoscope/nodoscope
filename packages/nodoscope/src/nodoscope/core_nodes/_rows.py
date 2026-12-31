"""The rows of all images together, for the charts."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np

from nodoscope.core_nodes._regions import listed
from nodoscope_sdk import Collection, Context, NodeError, Objects, Regions, Table
from nodoscope_sdk.rows import POSITION
from nodoscope_sdk.units import WRITTEN, unit_of

ITEM = "item"  # says to which image a row belongs, as in Export table
NOTHING = "\N{EN DASH}"  # where a table has no value
NAMES = {*POSITION, "object", "truth"}  # numbers that say which object it is or where, not how large


@dataclass(frozen=True)
class Values:
    """A column with numbers. NaN where there is none."""

    column: str
    unit: str | None
    values: np.ndarray
    whole: bool

    @property
    def title(self) -> str:
        return titled(self.column, self.unit)

    def text(self, value: float) -> str:
        """ "356 µm²" """
        return f"{short(value)}{'' if self.unit == 'deg' else ' '}{_written(self.unit)}" if self.unit else short(value)


def averages(column: str, values: np.ndarray) -> dict[str, float | None]:
    """Mean, median and standard deviation of those objects that have a value."""
    if values.dtype.kind not in "uif":
        raise NodeError(f"{column} holds no numbers.", hint="Choose measured columns.")
    values = values[np.isfinite(values.astype("float64"))]
    return {
        f"mean_{column}": float(values.mean()) if len(values) else None,
        f"median_{column}": float(np.median(values)) if len(values) else None,
        f"sd_{column}": float(values.std(ddof=1)) if len(values) > 1 else None,
    }


def counted(values: Iterable[Any]) -> dict[str, np.ndarray]:
    """For each group, such as a class: the name of a column with counts, and which rows belong to it."""
    rows: dict[str, list[int]] = {}
    values = list(values)
    for row in sorted(range(len(values)), key=lambda row: _order(values[row])):
        name = _name(values[row])
        column = f"count_{name}"
        rows.setdefault(f"count ({name})" if unit_of(column) else column, []).append(row)  # "count_m" isn't in metres
    return {name: np.array(own) for name, own in rows.items()}


class Rows:
    def __init__(self, ctx: Context, tables: Collection[Table]) -> None:
        self.tables: dict[str, Table] = dict(ctx.each(tables.items(), total=len(tables)))
        self.all = list(self.tables.values())
        self.objects = bool(self.all) and all(isinstance(table, Objects) for table in self.all)
        self.first = next((table for table in self.all if len(table)), self.all[0] if self.all else Table({}))
        #: Is there something that says to which image a row belongs?
        self.items = ITEM in self.first or list(self.tables) not in (["all"], [])

    def __len__(self) -> int:
        return sum(map(len, self.all))

    @property
    def what(self) -> str:
        """What a row stands for. A table with items has one row for each image."""
        if self.objects:  # their column "region" says where each of them is
            return "regions" if isinstance(self.first, Regions) else "objects"
        return "regions" if "region" in self.first else "images" if ITEM in self.first else "rows"

    def counted(self, rows: int) -> str:
        """ "547 objects in 5 images" """
        what = f"{rows:,} {self.what[:-1] if rows == 1 else self.what}"
        return f"{what} in {len(self.all):,} images" if len(self.all) > 1 else what

    def usual(self) -> str:
        """The column that most people want to see: an area, or else a count."""
        kinds = {column["name"]: column["kind"] for column in self.first.describe()["columns"]}
        names = [name for name, kind in kinds.items() if kind in ("whole", "number") and name not in NAMES]
        if not names:
            raise NodeError("This table has no column with measured numbers.", hint="Add Measure objects before it.")
        return next((name for name in names if name.startswith("area_")), "count" if "count" in names else names[0])

    def words(self) -> str | None:
        """The first column with texts, which are most likely names."""
        return next((column["name"] for column in self.first.describe()["columns"] if column["kind"] == "text"), None)

    def numbers(self, column: str) -> Values:
        def read(table: Table) -> np.ndarray:
            values = table[column]
            if values.dtype == object and all(value is None for value in values):
                return np.full(len(table), np.nan)
            if values.dtype.kind not in "uif":
                raise NodeError(f"{column} holds no numbers.", hint="Choose a measured column.")
            return values

        parts = self._parts(column, read)
        values = np.concatenate([part.astype("float64") for part in parts]) if parts else np.zeros(0)
        values[~np.isfinite(values)] = np.nan
        whole = all(part.dtype.kind in "ui" for part in parts)
        return Values(column, self.first.unit(column) if self.all else unit_of(column), values, whole)

    def groups(self, column: str) -> dict[str, np.ndarray]:
        """The rows of each group, by the name of the group. Also images without any rows."""
        if column == ITEM and ITEM not in self.first:
            ends = np.cumsum([0, *map(len, self.all)])
            return {
                item: np.arange(start, end) for item, start, end in zip(self.tables, ends[:-1], ends[1:], strict=True)
            }
        parts = self._parts(column, lambda table: table[column])
        values = [value for part in parts for value in part.tolist()]
        found: dict[str, list[int]] = {}
        for row in sorted(range(len(values)), key=lambda row: _order(values[row])):
            found.setdefault(_name(values[row]), []).append(row)
        return {name: np.array(rows) for name, rows in found.items()}

    def names(self, column: str) -> list[str]:
        """What each row is called."""
        if column == ITEM and ITEM not in self.first:
            return [item for item, table in self.tables.items() for _ in range(len(table))]
        return [_name(value) for part in self._parts(column, lambda table: table[column]) for value in part.tolist()]

    def _parts(self, column: str, read: Callable[[Table], np.ndarray]) -> list[np.ndarray]:
        parts = []
        for item, table in self.tables.items():
            if not len(table):  # an image without objects doesn't have to know the columns of the others
                continue
            try:
                parts.append(read(table))
            except NodeError as error:
                if unknown := self._without_scale(column):
                    raise NodeError(
                        "Some images have no pixel size, so their sizes can't be put together with those of the "
                        f"others: {listed(unknown)}.",
                        hint="If all images have the same scale, add Set scale after loading. If not, leave them out.",
                    ) from None
                where = f"{item}: " if len(self.all) > 1 else ""
                raise NodeError(f"{where}{error.message}", hint=error.hint) from None
        return parts

    def _without_scale(self, column: str) -> list[str]:
        """The images in which this is measured in pixels, if others have it in a real unit."""
        size = column.rpartition("_")[0]
        units = {
            item: {unit_of(name) for name in table.names if name.rpartition("_")[0] == size}
            for item, table in self.tables.items()
            if len(table)
        }
        if not unit_of(column) or not any(found - {"px", None} for found in units.values()):
            return []
        return [item for item, found in units.items() if "px" in found]


def titled(column: str, unit: str | None) -> str:
    """ "area_um2" becomes "Area (µm²)", as in the editor."""
    words = (column.removesuffix(f"_{unit}") if unit else column).replace("_", " ").strip()
    words = words[:1].upper() + words[1:] if len(words) > 1 else words
    return f"{words} ({_written(unit)})" if unit else words


def _written(unit: str | None) -> str:
    if not unit:
        return ""
    return f"per {WRITTEN[unit[4:]]}" if unit.startswith("per_") else WRITTEN[unit]


def _name(value: object) -> str:
    if value is None or value != value:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return f"{value:.12g}" if isinstance(value, float) else str(value)


def _order(value: object) -> tuple:
    """Numbers by size, texts by the alphabet with "plot 2" before "plot 10", and nothing at the end."""
    if value is None or value != value:
        return (2,)
    if isinstance(value, (int, float)):
        return 0, value
    parts = re.split(r"(\d+)", str(value).casefold())
    return 1, [(0, int(part), "") if part.isdecimal() else (1, 0, part) for part in parts if part]


def short(value: float) -> str:
    """Three digits that say something, and all digits before the point: 0.0123, 45.6, 7,890."""
    digits = max(0, 2 - int(np.floor(np.log10(abs(value))))) if value else 0
    text = f"{value:,.{digits}f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return text.replace("-", "\N{MINUS SIGN}")


def evenly(values: np.ndarray, grouped: bool = True) -> list[str]:
    """Numbers for a column of a table. All have as many decimals as the middle one needs for three digits that count.

    Only a much smaller one has more. `grouped`: 7,890 instead of 7890, which would look odd for a year.
    """
    there = np.abs(values[np.isfinite(values) & (values != 0)])
    digits = 0 if values.dtype.kind in "ui" else 2 - int(np.floor(np.log10(np.median(there)))) if len(there) else 0
    digits, comma = min(max(digits, 0), 6), "," if grouped else ""

    def text(value: float) -> str:
        if not np.isfinite(value):
            return NOTHING
        if value and (abs(value) < 1e-6 or abs(value) >= 1e15):
            return f"{value:.2e}"
        small = 0 < abs(value) < 10 ** (1 - digits) and values.dtype.kind not in "ui"
        return short(value) if small else f"{value:{comma}.{digits}f}"

    return [text(value).replace("-", "\N{MINUS SIGN}") for value in values.tolist()]
