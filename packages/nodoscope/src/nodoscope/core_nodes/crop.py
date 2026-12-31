from __future__ import annotations

import math
from typing import Annotated, Literal, NamedTuple

import numpy as np
import shapely

from nodoscope.core_nodes._areas import in_threads, windows
from nodoscope.core_nodes._checks import same_image
from nodoscope.core_nodes._outlines import inside
from nodoscope_sdk import Choices, Context, Image, Label, NodeError, Regions, node
from nodoscope_sdk.raster import Window
from nodoscope_sdk.rows import POSITION

STEP = 2048  # of the windows, in pixels


class Cropped(NamedTuple):
    image: Image
    regions: Regions


@node(
    id="core.crop",
    version="1.0.0",
    name="Crop to regions",
    category="Prepare",
    method=(
        "[count=1] The image was cropped to the regions.",
        "[count!=1] The images were cropped to the regions.",
    ),
)
def crop(
    ctx: Context,
    image: Image,
    regions: Regions,
    outside: Annotated[
        Literal["empty", "keep"], Label("Around them"), Choices(empty="Leave empty", keep="Keep the image")
    ] = "empty",
) -> Cropped:
    """Keep only the part of an image that holds your regions.

    Then a workflow on a large map is ready much sooner. Draw a rectangle around a small piece, find good settings with
    it, and then bypass this node to run everything on the whole map.

    Objects at the edge of a region are cut in two. To count in plots, let Count per region work on the whole map.

    The new image keeps its place on the ground. The second result is the regions again, for nodes that need them on
    the new image.

    Args:
        regions: From Draw regions by hand or Load regions
        outside: Empty parts aren't measured and don't count for the density. Or keep what is between and beside them
    """
    same_image(image.info, regions.raster, "image and the regions")
    if not len(regions):
        raise NodeError("There are no regions.")
    shapes = regions.shapes
    left, top, width, height = _around(shapes, image)
    info, tree = image.info.part(left, top, width, height), shapely.STRtree(shapes)

    def cut(part: Image, window: Window) -> tuple[Window, np.ndarray, np.ndarray | None]:
        wide, high = window[2:]
        x, y = left + window[0], top + window[1]  # in the whole image
        pixels, valid = part.look((x, y, wide, high))
        if outside == "empty":
            near = shapes[tree.query(shapely.box(x, y, x + wide, y + high))]
            seen = _covered(near, (x, y, wide, high))
            valid = seen if valid is None else valid & seen
        return window, pixels, valid

    with Image.writer(like=info, name=image.name, masked=image.masked or outside == "empty") as out:
        for window, pixels, valid in in_threads(ctx, image, cut, over=windows(info, STEP)):
            out.write(window, pixels, valid)
    moved = shapely.transform(shapes, lambda points: points - (left, top))
    places = {name: regions[name] - (left if name in ("x", "left", "right") else top) for name in POSITION}
    return Cropped(out.result, Regions(regions.with_columns(places).table, out.result, moved, name=regions.name))


def _around(shapes: np.ndarray, image: Image) -> Window:
    """The smallest window with all regions, as far as they are on the image."""
    left, top, right, bottom = shapely.total_bounds(shapes)
    left, top = max(0, math.floor(left)), max(0, math.floor(top))
    return left, top, min(image.width, math.ceil(right)) - left, min(image.height, math.ceil(bottom)) - top


def _covered(shapes: np.ndarray, window: Window) -> np.ndarray:
    """True for each pixel of the window whose centre is in one of the shapes."""
    _, _, width, height = window
    steps = np.zeros((height, width + 1), "int32")  # +1 where a shape begins, and -1 after its end
    if len(shapes):
        _, row, start, end = inside(shapes, window)
        np.add.at(steps, (row, start), 1)
        np.add.at(steps, (row, end), -1)
    return np.cumsum(steps, axis=1)[:, :width] > 0
