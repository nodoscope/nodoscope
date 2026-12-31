from __future__ import annotations

import numpy as np
import shapely

from nodoscope.core_nodes import _regions
from nodoscope.core_nodes._areas import smallest_type
from nodoscope.core_nodes._checks import same_image
from nodoscope_sdk import Context, Labels, Regions, node
from nodoscope_sdk.units import METRES

MANY = 20  # classes. A table with so many columns can hardly be read


@node(
    id="core.measure_cover",
    version="1.0.0",
    name="Measure cover",
    category="Measure",
    method=(
        "[regions] The share of each region that is covered was measured.",
        "[!regions] The share of each image that is covered was measured.",
    ),
)
def measure_cover(ctx: Context, labels: Labels, regions: Regions | None = None) -> Regions:
    """How much of each plot or other region is covered, for example by plants. Without regions: of the whole image.

    Every pixel counts that Threshold or another node has marked. So it doesn't matter whether plants that touch each
    other were separated.

    - **cover**: the share of the region that is marked. Parts that the image doesn't show aren't included
    - **covered**: the area of the marked pixels

    If a model has told several classes apart, such as crop and weed, each of them also has a cover of its own.

    Args:
        labels: What covers the ground. For example the result of Threshold on a colour index, or of Segment with a
            model
        regions: From Draw regions by hand or Load regions
    """
    info = labels.info
    if regions is None:
        shapes = np.array([shapely.box(0, 0, info.width, info.height)])
        share = np.array([(info.valid_pixels or info.width * info.height) / (info.width * info.height)])
        regions = Regions(_regions.described(info, ["whole image"], shapes, share, {}), labels, shapes)
    else:
        same_image(info, regions.raster, "labels and the regions")
        shapes, share = regions.shapes, _regions.seen_share(regions)
    names = labels.classes if len(labels.classes) > 1 else ()
    if names:
        of = labels.class_of(np.arange(info.objects + 1)).astype(smallest_type(len(names)))
        look, kinds = lambda part, window: of[part.read(window)], len(names)
    else:
        look, kinds = lambda part, window: part.read(window) > 0, 1
    inside, *found = _regions.pixels_inside(ctx, labels, shapes, look, "Measuring", kinds)
    if len(names) > MANY:
        ctx.log(
            f"The labels have {len(names)} classes, and each has columns of its own. If you need only some of them, "
            "choose them in Segment with a model."
        )
    # `share` refers to the whole region, but only the pixels on the image were counted.
    seen = inside * share * shapely.area(shapes) / np.maximum(_regions.on_image(shapes, info), 1e-9)
    size = info.pixel_size or regions.raster.pixel_size
    unit = size.unit if size else "px"
    pixel = size.x * size.y / METRES[unit] ** 2 if size else 1
    marked = {"": sum(found), **{f"_{name}": own for name, own in zip(names, found, strict=False)}}
    results = {
        f"cover{name}_pct": np.divide(100 * own, seen, out=np.full(len(seen), np.nan), where=seen > 0)
        for name, own in marked.items()
    }
    results |= {f"covered{name}_{unit}{'2' if size else ''}": own * pixel for name, own in marked.items()}
    return _regions.with_results(regions, results)
