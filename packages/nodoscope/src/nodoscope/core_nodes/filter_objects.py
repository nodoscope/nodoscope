from __future__ import annotations

from typing import Annotated, NamedTuple

import numpy as np

from nodoscope.core_nodes._checks import several
from nodoscope_sdk import Column, Context, NodeError, Objects, node


class Filtered(NamedTuple):
    kept: Objects
    removed: Objects


@node(
    id="core.filter_objects",
    version="1.0.0",
    name="Filter objects",
    category="Measure",
    method=(
        "Objects with a value of at least {smallest} for {column} were kept.",
        "Objects with a value of at most {largest} for {column} were kept.",
    ),
)
def filter_objects(
    ctx: Context,
    objects: Objects,
    column: Annotated[str, Column("objects", numbers=True)],
    smallest: float | None = None,
    largest: float | None = None,
) -> Filtered:
    """Keep objects whose value is inside a range, for example those with an area from 50 to 500 µm².

    The limits themselves are inside the range. Objects without a value are removed.

    Args:
        column: What to look at. The unit is part of the name, so a limit in µm² can't be mistaken for pixels.
        smallest: Leave it empty for no lower limit.
        largest: Leave it empty for no upper limit.
    """
    values = objects[column]
    if values.dtype.kind not in "uif":
        raise NodeError(f"{column} holds no numbers.", hint="Choose a measured column.")
    if smallest is None and largest is None:
        ctx.warn("No limit is set, so nothing is removed.")
    inside = np.isfinite(values.astype("float64"))
    if unknown := int((~inside).sum()):
        ctx.warn(f"{several(unknown, 'object is', 'objects are')} removed, because {column} is missing there.")
    if smallest is not None:
        inside &= values >= smallest
    if largest is not None:
        inside &= values <= largest
    return Filtered(objects.where(inside), objects.where(~inside))
