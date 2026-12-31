"""Lengths and units. Lengths are kept in metres. The unit only says how people want to read them."""

from __future__ import annotations

import math
from dataclasses import dataclass

METRES = {"nm": 1e-9, "um": 1e-6, "mm": 1e-3, "cm": 1e-2, "m": 1.0}
#: How a unit is written for people. A column name can only use plain letters.
WRITTEN = {
    **{unit: unit.replace("um", "µm") for unit in METRES},
    **{f"{unit}2": unit.replace("um", "µm") + "²" for unit in METRES},
    "ha": "ha",
    "px": "px",
    "pct": "%",
    "deg": "°",
}


def unit_of(column: str) -> str | None:
    """The unit at the end of a column name: "area_um2" gives "um2", and "density_per_mm2" gives "per_mm2"."""
    before, _, ending = column.rpartition("_")
    if not before or ending not in WRITTEN:
        return None
    return f"per_{ending}" if before.endswith("_per") else ending


@dataclass(frozen=True)
class PixelSize:
    x: float
    y: float
    unit: str = "m"

    def __post_init__(self) -> None:
        if self.unit not in METRES:
            raise ValueError(f"Unknown unit {self.unit!r}. Use one of {', '.join(METRES)}.")
        if not (math.isfinite(self.x) and math.isfinite(self.y) and self.x > 0 and self.y > 0):
            raise ValueError("A pixel size must be greater than zero.")

    @classmethod
    def of(cls, size: float, unit: str, height: float | None = None) -> PixelSize:
        """`PixelSize.of(0.65, "um")` is a square pixel of 0.65 µm."""
        if unit not in METRES:
            raise ValueError(f"Unknown unit {unit!r}. Use one of {', '.join(METRES)}.")
        return cls(size * METRES[unit], (size if height is None else height) * METRES[unit], unit)

    def value(self) -> tuple[float, float]:
        """Width and height in the unit for reading."""
        return self.x / METRES[self.unit], self.y / METRES[self.unit]

    def __str__(self) -> str:
        """In the unit for reading, or in a smaller one if the number would be hard to read, such as 0.016 m."""
        units, size = list(METRES), max(self.x, self.y)
        at = units.index(self.unit)
        if size / METRES[self.unit] < 0.1:
            while at and size / METRES[units[at]] < 1:
                at -= 1
        x, y = self.x / METRES[units[at]], self.y / METRES[units[at]]
        size = f"{x:.4g}" if math.isclose(x, y, rel_tol=1e-3) else f"{x:.4g} × {y:.4g}"
        return f"{size} {WRITTEN[units[at]]}"
