from __future__ import annotations

from typing import Annotated, Any

from nodoscope.core_nodes._rows import averages, counted
from nodoscope_sdk import Collection, Column, Context, Label, NodeError, Objects, Table, node
from nodoscope_sdk.units import METRES, unit_of

#: The areas for which the density is given, by the unit of the pixel size, and how many m² they have. Maps have two,
#: because a trial counts wheat per m², and a grower counts trees per hectare.
PER = {
    "nm": {"mm2": 1e-6},
    "um": {"mm2": 1e-6},
    "mm": {"cm2": 1e-4},
    "cm": {"m2": 1.0},
    "m": {"m2": 1.0, "ha": 1e4},
}


@node(
    id="core.summarise",
    version="1.2.0",
    name="Summarise",
    category="Measure",
    method=("The objects were counted and summarised for each image.",),
)
def summarise(
    ctx: Context,
    objects: Collection[Objects],
    columns: Annotated[list[str] | None, Label("Averages of"), Column("objects", numbers=True)] = None,
    by: Annotated[str | None, Label("Count separately"), Column("objects")] = None,
) -> Table:
    """One row per image: how many objects it has, how dense they are, how much they cover, and average values.

    The density needs a pixel size. Empty parts, such as those around a map, don't belong to the area. The standard
    deviation (sd) is that of the objects in the image.

    Args:
        columns: Mean, median and standard deviation of these. Empty means the area.
        by: A column with groups, such as class. Then there is also a count for each of them
    """
    groups = counted(value for found in objects.values() for value in _groups(found, by)) if by else {}
    rows = []
    for item, found in ctx.each(objects.items(), total=len(objects)):
        own = counted(_groups(found, by)) if by else {}
        rows.append(_row(item, found, columns, {name: len(own.get(name, ())) for name in groups}))
    names = dict.fromkeys(name for row in rows for name in row)
    return Table({name: [row.get(name) for row in rows] for name in names})


def _groups(found: Objects, by: str) -> list[Any]:
    """An image without objects doesn't have to know the columns of the others."""
    return found[by].tolist() if len(found) else []


def _row(item: str, found: Objects, columns: list[str] | None, counts: dict[str, int]) -> dict[str, Any]:
    row: dict[str, Any] = {"item": item, "count": len(found), **counts}
    size, pixels = found.raster.pixel_size, found.raster.valid_pixels or found.raster.width * found.raster.height
    if size:
        area = pixels * size.x * size.y
        row |= {f"density_per_{per}": len(found) * square / area for per, square in PER[size.unit].items()}
    area = next((name for name in found.names if name.startswith("area_")), None)
    if area:
        unit = unit_of(area)
        pixel = size.x * size.y / METRES[unit[:-1]] ** 2 if size and unit != "px" else 1.0
        row["cover_pct"] = 100 * float(found[area].sum()) / (pixels * pixel)
    for name in columns or filter(None, [area]):
        try:
            values = found[name]
        except NodeError as error:
            raise NodeError(f"{item}: {error.message}", hint=error.hint) from None
        row |= averages(name, values)
    return row
