from __future__ import annotations

from typing import Annotated

from nodoscope.core_nodes._parts import Parts
from nodoscope_sdk import Context, Label, Labels, Slider, node


@node(
    id="core.split_objects",
    version="1.1.0",
    name="Split touching objects",
    category="Segment",
    method=(
        "Objects that touch each other were split with a watershed on the distance map, where a connection was at "
        "least {narrower} narrower than the smaller part.",
    ),
)
def split_objects(
    ctx: Context,
    labels: Labels,
    narrower: Annotated[float, Label("Narrower by"), Slider(0, 60, 1, unit="pct")] = 10,
) -> Labels:
    """Separate round objects that touch, such as nuclei, cells, seeds or the crowns of trees. Not for long or branched
    ones.

    It looks for the middle of each part, which is the point farthest from the outline. Where the outline narrows
    between two middles, it cuts. This method is known as a watershed on the distance map.

    Args:
        narrower: How much narrower a connection has to be than the smaller part, so that it is cut. Higher means fewer
            cuts. Less than two pixels never count, because no outline is that smooth.
    """
    parts = Parts(ctx, labels, narrower / 100)
    before = labels.info.objects
    ctx.log(f"{parts.count:,} objects" + (f", {before:,} before the cuts" if before is not None else ""))
    return parts.labels()
