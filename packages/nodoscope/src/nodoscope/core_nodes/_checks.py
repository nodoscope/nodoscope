"""What several nodes ask of their inputs. The messages say what to do."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from nodoscope_sdk import Collection, Context, Image, NodeError, PixelSize, RasterInfo
from nodoscope_sdk.raster import Raster
from nodoscope_sdk.units import METRES


def several(count: int, one: str, many: str) -> str:
    """For a message: 1 object has, or 3,811 objects have."""
    return f"{count:,} {one if count == 1 else many}"


def one_channel(image: Image) -> Image:
    if image.bands > 1:
        names = ", ".join(image.info.band_names)
        raise NodeError(
            f"{image.name} has {image.bands} channels{f' ({names})' if names else ''}, but this node needs one.",
            hint="Add Select channel before it.",
        )
    return image


def same_image(one: RasterInfo, other: RasterInfo, names: str) -> None:
    """Places are in pixels, so those of another photo or map mean nothing here."""
    size = (one.width, one.height) == (other.width, other.height)
    place = not one.transform or not other.transform or np.allclose(one.transform, other.transform, rtol=1e-9, atol=0)
    if not (size and place):
        raise NodeError(
            f"The {names} belong to different images"
            + ("." if size else f", of {one.width} x {one.height} and {other.width} x {other.height} pixels."),
            hint="Connect the same image before both.",
        )


def same_size(image: Image, other: Raster | RasterInfo) -> None:
    if (image.width, image.height) != (other.width, other.height):
        raise NodeError(
            f"{image.name} is {image.width} x {image.height} pixels, but the objects were found in an image of "
            f"{other.width} x {other.height} pixels.",
            hint="Connect the image in which they were found.",
        )


def sizes_in(unit: str, size: PixelSize | None) -> tuple[str, float, float]:
    """The unit in which objects are measured, and the width and height of a pixel in it. "auto": as the pixel size."""
    if unit != "auto" and not size:
        raise NodeError(
            "This image has no pixel size, so nobody knows how large its objects are.",
            hint="Add Set scale after loading it, or Scale from flight height for drone photos. Or choose As the pixel "
            "size.",
        )
    if not size:
        return "px", 1.0, 1.0
    unit = size.unit if unit == "auto" else unit
    return unit, size.x / METRES[unit], size.y / METRES[unit]


def with_truth[T](ctx: Context, found: Collection[T], truth: Collection[T] | None) -> Collection[T]:
    """The ground truth, matched by the names of the images. Empty if there is none, so that a workflow goes on."""
    if not truth:
        ctx.warn("There is no ground truth, so nothing was checked.")
        return Collection({})
    checked = sum(item in truth for item in found)
    if not checked:
        raise NodeError(
            "No image has a ground truth with the same name.",
            hint=f"The images are called {_some(found)}, and the ground truth {_some(truth)}.",
        )
    if lacking := [item for item in truth if item not in found]:
        images = several(len(lacking), "image has", "images have")
        ctx.warn(f"{images} a ground truth, but no result: {_some(lacking)}.")
    if checked < len(found):
        ctx.log(f"Not checked, for lack of a ground truth: {len(found) - checked:,} of {len(found):,} images.")
    return truth


def as_large_as_truth(item: str, found: RasterInfo, truth: RasterInfo) -> None:
    if (found.width, found.height) != (truth.width, truth.height):
        raise NodeError(
            f"{item} is {found.width} x {found.height} pixels, but its ground truth is {truth.width} x {truth.height}."
        )


def _some(names: Iterable[str]) -> str:
    names = list(names)
    return ", ".join(names[:3]) + (" ..." if len(names) > 3 else "")
