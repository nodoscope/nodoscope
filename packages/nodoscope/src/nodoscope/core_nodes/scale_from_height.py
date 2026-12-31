from __future__ import annotations

from typing import Annotated

from nodoscope.core_nodes import _camera
from nodoscope_sdk import Advanced, Context, Image, Label, NodeError, Number, PixelSize, node

TILTED = 10  # degrees, from which on one side of a photo is clearly farther away than the other
OTHER = 0.2  # share. If the user and the drone differ by more, somebody should look


@node(
    id="core.scale_from_height",
    version="1.0.0",
    name="Scale from flight height",
    category="Prepare",
    method=(  # an image can have a scale already, and a sentence is about all of them
        "[!height] For images without a scale, the size of a pixel was calculated from the focal length of the camera "
        "and the height above its starting point that the drone had recorded.",
        "[height] For images without a scale, the size of a pixel was calculated from the focal length of the camera "
        "and its height of {height} above the ground.",
    ),
)
def scale_from_height(
    ctx: Context,
    image: Image,
    height: Annotated[float | None, Label("Flight height"), Number(min=0, unit="m")] = None,
    lens: Annotated[float | None, Label("Focal length (35 mm film)"), Number(min=0, unit="mm"), Advanced] = None,
) -> Image:
    """Find out how large a pixel of a drone photo is on the ground, from the height of the camera.

    Many drones write into each photo how high they were, such as those of DJI. For others, and for a camera on a pole,
    enter the height yourself. Connect Load images directly, because only the camera's own files say all that.

    **Sizes can be off by several percent, and densities by twice as much.** A drone measures its height from the place
    where it has started, by the pressure of the air. If the field lies lower than that place, or if it has hills, enter
    the height that you know. A map from Stitch photos is more exact. So is Set scale, after you have measured something
    on a photo that you know, such as the distance of two rows.

    The photos have to be taken straight down. An image that has a scale already, such as a map, goes through as it is.

    Args:
        height: Of the camera above the ground. Empty means what the photo says
        lens: What the manual of the camera calls the 35 mm equivalent. Empty means what the photo says
    """
    if image.pixel_size:
        ctx.log(f"{image.name} keeps its pixels of {image.pixel_size}, because it has a scale already.")
        return image
    camera = _camera.read(image.path, lens) if image.path else _camera.Camera()
    if camera.tilt is not None and camera.tilt > TILTED:
        raise NodeError(
            f"{image.name} wasn't taken straight down. The camera was tilted by {camera.tilt:.0f}°, so a pixel is "
            "larger at one side than at the other.",
            hint="Leave this photo out, or make a map of all photos with Stitch photos.",
        )
    said = camera.height if camera.height and camera.height > 0 else None
    if not (height or said):
        raise NodeError(
            f"{image.name} doesn't say how high the camera was.",
            hint="Enter the flight height on the node. Or use Set scale instead, if you know the size of a pixel.",
        )
    if camera.lens is None:
        raise NodeError(
            f"{image.name} doesn't say with which lens it was taken.",
            hint="Connect Load images directly to this node. If that doesn't help, enter the focal length in More "
            "settings.",
        )
    if height and said and abs(height / said - 1) > OTHER:
        ctx.warn(f"The drone has recorded a height of {said:g} m. Now {height:g} m is used.")
    size = PixelSize.of((height or said) / camera.lens, "m")
    above = "ground" if height else "start of the flight"
    ctx.log(f"A pixel is {size} wide on the ground. The photo was taken {height or said:g} m above the {above}.")
    return image.with_info(pixel_size=size)
