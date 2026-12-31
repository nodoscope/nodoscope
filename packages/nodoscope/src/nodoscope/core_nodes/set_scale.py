from __future__ import annotations

import math
from typing import Annotated, Literal

from nodoscope_sdk import Choices, Context, Image, Label, Number, PixelSize, node


@node(
    id="core.set_scale",
    version="1.0.0",
    name="Set scale",
    category="Prepare",
    method=(
        "[!height] The width of a pixel was given as {width} {unit}.",
        "[height] The width and height of a pixel were given as {width} and {height} {unit}.",
    ),
)
def set_scale(
    ctx: Context,
    image: Image,
    width: Annotated[float, Label("Pixel width"), Number(min=0)],
    unit: Annotated[Literal["nm", "um", "mm", "cm", "m"], Choices(nm="nm", um="µm", mm="mm", cm="cm", m="m")] = "um",
    height: Annotated[float | None, Label("Pixel height"), Number(min=0)] = None,
) -> Image:
    """Say how large a pixel is in reality, so that sizes come out in real units.

    You find the value in the software of the microscope. Or photograph a ruler, and divide a known length by the number
    of pixels along it. For drone photos it depends on the height above the ground, so a stitched map is better.

    Args:
        width: Width of one pixel, in the unit below
        height: Only if pixels aren't square
    """
    size, before = PixelSize.of(width, unit, height), image.pixel_size
    if before and not (math.isclose(before.x, size.x, rel_tol=0.01) and math.isclose(before.y, size.y, rel_tol=0.01)):
        ctx.warn(f"The file says {before} per pixel. Now {size} is used.")
    return image.with_info(pixel_size=size)
