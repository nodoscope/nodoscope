from __future__ import annotations

from typing import Annotated

import numpy as np
import shapely

from nodoscope.core_nodes import _regions
from nodoscope.core_nodes._drawn import Plot, on_image, plots
from nodoscope_sdk import Context, Draw, Image, Label, NodeError, Regions, node


@node(
    id="core.draw_regions",
    version="1.0.0",
    name="Draw regions by hand",
    category="Input",
    method=("Regions were drawn by hand on the image.",),
)
def draw_regions(
    ctx: Context, image: Image, areas: Annotated[list, Label("Regions"), Draw("areas", on="image")]
) -> Regions:
    """Plots, blocks, wells or other areas that you draw on the image yourself.

    A rectangle can be divided into plots, in rows and columns with gaps between them. On a map, a drawing keeps its
    place on the ground. So it fits the map of the next flight as well, whatever its pixel size and projection.

    - **area**: of the whole region, on the ground
    - **data**: how much of it the image shows. A plot at the edge of a map can be cut off

    Args:
        image: The map or the photo to draw on
        areas: Opens the viewer, where you draw
    """
    size, found, number = image.info.pixel_size, [], 1
    for sheet in areas:
        drawn = [{**area, "corners": on_image(area["corners"], sheet, image)} for area in sheet.get("areas", [])]
        on_ground = "crs" in sheet and size
        found += plots(drawn, (size.x, size.y) if on_ground else (1.0, 1.0), number)
        number += len(drawn)
    if not found:
        raise NodeError(f"Nothing is drawn on {ctx.key} yet.", hint='Press "Draw" on the node to do it.')
    shapes = _regions.mended(np.array([shapely.Polygon(plot.corners) for plot in found], object))
    flat = shapely.area(shapes) <= 0  # all corners are on one line
    if flat.any():
        ctx.warn(f"Left out, because they have no area: {_regions.listed([p.name for p in _only(found, flat)])}.")
        found, shapes = _only(found, ~flat), shapes[~flat]
    if not found:
        raise NodeError(f"What is drawn on {ctx.key} has no area.", hint="Draw it again.")
    return _regions.on_this_image(ctx, image, [plot.name for plot in found], shapes, _where(found))


def _only(found: list[Plot], wanted: np.ndarray) -> list[Plot]:
    return [plot for plot, there in zip(found, wanted, strict=True) if there]


def _where(found: list[Plot]) -> dict[str, np.ndarray]:
    """For plots: the area that they are a part of, and their row and column in it."""
    divided = [plot.row is not None for plot in found]
    if not any(divided):
        return {}
    kind = "int64" if all(divided) else "float64"  # an area that isn't divided has no row
    columns = {
        name: np.array([getattr(plot, name) if there else np.nan for plot, there in zip(found, divided, strict=True)])
        for name in ("row", "column")
    }
    blocks = [plot.area for plot in found]
    named = {"block": np.array(blocks, object)} if any(blocks) else {}
    return {**named, **{name: values.astype(kind) for name, values in columns.items()}}
