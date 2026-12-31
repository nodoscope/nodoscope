from __future__ import annotations

from typing import Annotated, Any, NamedTuple

import numpy as np
import pyarrow as pa
import shapely

from nodoscope.core_nodes import _regions
from nodoscope.core_nodes._checks import same_image, several
from nodoscope.core_nodes._rows import averages, counted
from nodoscope.core_nodes.summarise import PER
from nodoscope_sdk import Advanced, Column, Context, Label, NodeError, Objects, Regions, node


class Counted(NamedTuple):
    regions: Regions
    objects: Objects


@node(
    id="core.count_per_region",
    version="1.1.0",
    name="Count per region",
    category="Measure",
    method=("The objects in each region were counted. An object belongs to the region that holds its centre.",),
)
def count_per_region(
    ctx: Context,
    objects: Objects,
    regions: Regions,
    columns: Annotated[list[str] | None, Label("Averages of"), Column("objects", numbers=True)] = None,
    by: Annotated[str | None, Label("Count separately"), Column("objects")] = None,
    outside: Annotated[bool, Label("Keep those outside"), Advanced] = False,
) -> Counted:
    """How many objects each plot or other region has, how dense they are there, and average values.

    An object belongs to the region that holds its centre, so none is cut in two. The density refers to the part of a
    region that the image shows, and needs a pixel size. A region without any object has the count 0.

    The second result is the objects that were counted. Each has the name of its region and what is known about the
    region, such as its treatment. So a chart can compare treatments.

    Args:
        regions: From Draw regions by hand or Load regions
        columns: Mean, median and standard deviation of these for each region. Empty means the area.
        by: A column with groups, such as class. Then every region also has a count for each of them
        outside: Then the second result also has the objects outside of all regions, without the name of one
    """
    same_image(objects.raster, regions.raster, "objects and the regions")
    if not len(regions):
        raise NodeError("There are no regions.")
    shapes, share = regions.shapes, _regions.seen_share(regions)
    rows, inside = _regions.holding(objects["x"], objects["y"], shapes)
    counts = np.bincount(inside, minlength=len(regions))
    results: dict[str, Any] = {"count": counts}
    if by and len(objects):
        for name, own in counted(objects[by].tolist()).items():
            results[name] = np.bincount(inside[np.isin(rows, own)], minlength=len(regions))
    size = objects.raster.pixel_size or regions.raster.pixel_size
    if size:
        area = shapely.area(shapes) * share * size.x * size.y
        dense = np.divide(counts, area, out=np.full(len(area), np.nan), where=area > 0)
        results |= {f"density_per_{per}": dense * square for per, square in PER[size.unit].items()}
    parts = np.split(rows[np.argsort(inside, kind="stable")], np.cumsum(counts)[:-1])
    for name in columns or [name for name in objects.names if name.startswith("area_")][:1]:
        values = objects[name]
        found = [averages(name, values[part]) for part in parts]
        results |= {column: [row[column] for row in found] for column in found[0]}
    _say(ctx, objects, rows, regions)
    return Counted(_regions.with_results(regions, results), _named(objects, rows, inside, regions, outside))


def _say(ctx: Context, objects: Objects, rows: np.ndarray, regions: Regions) -> None:
    times = np.bincount(rows, minlength=len(objects))
    if len(objects) and not len(rows):
        ctx.warn("None of the objects is in a region.")
    elif outside := np.count_nonzero(times == 0):
        ctx.log(f"Outside of all regions: {outside:,} of {len(objects):,} objects.")
    if shared := np.count_nonzero(times > 1):
        ctx.warn(f"Some regions overlap, so {several(shared, 'object is', 'objects are')} counted in more than one.")


def _named(objects: Objects, rows: np.ndarray, inside: np.ndarray, regions: Regions, outside: bool) -> Objects:
    """The name of the region for each object, and what is known about it. If there are several, the first one."""
    first = np.full(len(objects), -1)
    first[rows[::-1]] = inside[::-1]
    where = pa.array(first, mask=first < 0)
    names = ["region", *(name for name in _regions.about(regions) if name not in objects)]
    named = objects.with_columns({name: regions.table.column(name).take(where) for name in names})
    return named if outside else named.where(first >= 0)
