from __future__ import annotations

import math
from typing import Annotated, Literal

import cv2
import numpy as np
from PIL import Image as Pillow

from nodoscope.core_nodes import _formats
from nodoscope.core_nodes._look import colour_bands, reduced, shown, shown_range, some
from nodoscope_sdk import Advanced, Choices, Context, File, Image, Label, NodeError, Number, node

LARGEST, LONGEST = 100_000_000, 65_000  # pixels of a picture, and of its sides. JPEG can't have longer ones
QUALITY = 95  # of JPEG files. At 100 they are twice as large, and nobody sees a difference


@node(id="core.export_image", version="1.0.0", name="Export image", category="Output", saves=True)
def export_image(
    ctx: Context,
    image: Image,
    kind: Annotated[
        Literal["tiff", "png", "jpeg"],
        Label("Format"),
        Choices(tiff="TIFF, with everything", png="PNG, a picture", jpeg="JPEG, a smaller picture"),
    ] = "tiff",
    longest: Annotated[int | None, Label("Longest side"), Number(min=100, max=LONGEST, unit="px"), Advanced] = None,
) -> File:
    """Images or maps for other programs, one file for each.

    A TIFF file has all channels with their exact values, and the pixel size. QGIS and ArcGIS show a map in the right
    place on the ground, because this is a GeoTIFF. Fiji, QuPath and napari know how large things are.

    PNG and JPEG are pictures for slides, papers and websites. They look like in the viewer, where a dim image is made
    brighter, so don't measure anything in them. Photos in colour stay as they are.

    Args:
        kind: TIFF to go on working with the image, PNG or JPEG to show it
        longest: Makes a picture smaller to fit this. Empty means as large as the image. Not for TIFF files
    """
    if kind == "tiff":
        file = File.new(f"{ctx.key}.tif")
        _formats.tiff(ctx, image, file.path)
        return file
    pixels, valid = _picture(image, min(1.0, longest / max(image.width, image.height)) if longest else 1.0)
    if kind == "jpeg":
        file = File.new(f"{ctx.key}.jpg")
        if valid is not None:
            pixels[~valid] = 255  # like paper
        Pillow.fromarray(pixels).save(file.path, quality=QUALITY, subsampling=0)
        return file
    file = File.new(f"{ctx.key}.png")
    if valid is not None:  # one can see through the empty parts
        colours = pixels if pixels.ndim == 3 else np.repeat(pixels[..., None], 3, axis=2)
        pixels = np.dstack([colours, np.where(valid, 255, 0).astype("uint8")])
    Pillow.fromarray(pixels).save(file.path, compress_level=3)
    return file


def _picture(image: Image, factor: float) -> tuple[np.ndarray, np.ndarray | None]:
    """In colour or in grey, from 0 to 255, and where there is something to see. Later in the size that is wanted."""
    size = max(1, round(image.width * factor)), max(1, round(image.height * factor))
    if math.prod(size) > LARGEST or max(size) > LONGEST:
        raise NodeError(
            f"{image.name} is too large for a picture ({size[0]:,} x {size[1]:,} pixels).",
            hint="Set Longest side on this node, for example to 8000. Or choose TIFF, which has no limit.",
        )
    bands = colour_bands(image.bands, image.info.band_names)
    pixels, valid = reduced(image, math.floor(-math.log2(factor)), bands)
    if pixels.dtype != "uint8" or len(bands) < 3:
        pixels = shown(pixels, *shown_range(some(pixels, valid)))
    if len(bands) == 1:
        pixels = pixels[..., 0]
    if (pixels.shape[1], pixels.shape[0]) != size:
        pixels = cv2.resize(pixels, size, interpolation=cv2.INTER_AREA)
        if valid is not None:
            valid = cv2.resize(valid.astype("uint8"), size, interpolation=cv2.INTER_NEAREST) > 0
    return np.ascontiguousarray(pixels), valid
