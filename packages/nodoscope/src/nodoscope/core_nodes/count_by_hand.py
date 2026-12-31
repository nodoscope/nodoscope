from __future__ import annotations

from typing import Annotated, NamedTuple

import numpy as np
import shapely

from nodoscope.core_nodes import _regions
from nodoscope.core_nodes._checks import same_image
from nodoscope.core_nodes._drawn import on_image
from nodoscope_sdk import Context, Draw, Image, Objects, Regions, Table, node


class Counted(NamedTuple):
    objects: Objects
    counts: Table


@node(
    id="core.count_by_hand",
    version="1.0.0",
    name="Count by hand",
    category="Check",
    method=(
        "[count=1] The objects in one image were counted by hand.",
        "[count!=1] The objects in {count} images were counted by hand.",
    ),
)
def count_by_hand(
    ctx: Context, image: Image, points: Annotated[list, Draw("points", on="image")], regions: Regions | None = None
) -> Counted:
    """Click on every object that you see. Then you know how well the computer counts.

    You don't need to do all images. It takes only those on which you have set points, or on which you have said that
    there is nothing. The same goes for regions: count in some plots, and the others stay out. One point is enough to
    make a count, so take away those that you have set by mistake.

    - **Counts**: one row for the image, or for each region in which you have counted

    Args:
        image: The map or the photo to count on
        points: Opens the viewer, where you count
        regions: Plots or other areas that are counted one by one
    """
    places = [on_image(sheet["points"], sheet, image) for sheet in points if sheet.get("points")]
    x, y = np.concatenate([*places, np.zeros((0, 2))]).T
    columns = {"object": np.arange(1, len(x) + 1), "x": x, "y": y}
    if not regions:
        return Counted(Objects(columns, image, shapely.points(x, y)), Table({"count": [len(x)]}, name=image.name))
    same_image(image.info, regions.raster, "image and the regions")
    rows, inside = _regions.holding(x, y, regions.shapes)
    names, counts = regions["region"], np.bincount(inside, minlength=len(regions))
    looked = (counts > 0) | np.isin(names, [name for sheet in points for name in sheet.get("none", [])])
    if outside := len(x) - len(np.unique(rows)):
        ctx.warn(f"Outside of all regions, so not counted: {outside:,} of {len(x):,} points.")
    if not looked.all():
        others = _regions.listed(list(names[~looked]))
        ctx.log(f"Not counted yet: {others}. If there is nothing in a region, you can say so in the viewer.")
    first = np.full(len(x), None, object)
    first[rows[::-1]] = names[inside[::-1]]
    objects = Objects({**columns, "region": first}, image, shapely.points(x, y))
    return Counted(objects, Table({"region": names[looked], "count": counts[looked]}, name=image.name))
