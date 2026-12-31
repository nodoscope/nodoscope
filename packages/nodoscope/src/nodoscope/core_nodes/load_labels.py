from __future__ import annotations

from typing import Annotated, Literal

import numpy as np

from nodoscope.core_nodes._areas import Areas, in_threads, smallest_type, windows
from nodoscope.core_nodes._open import ENDINGS, open_image
from nodoscope_sdk import Choices, Context, File, Image, Label, Labels, NodeError, Picker, node
from nodoscope_sdk.raster import Window


@node(
    id="core.load_labels",
    version="1.1.0",
    name="Load labels",
    category="Input",
    method=(
        "[objects=areas] Masks that had been made before were loaded, with each connected area as an object.",
        "[objects=values] Label images that had been made before were loaded.",
    ),
)
def load_labels(
    ctx: Context,
    source: Annotated[File, Label("Label images"), Picker(*ENDINGS, many=True)],
    objects: Annotated[
        Literal["areas", "values"], Choices(areas="Connected areas", values="Pixels of one colour")
    ] = "areas",
) -> Labels:
    """Open images in which objects were marked by hand or by another program. Black, or 0, is background.

    Use them as ground truth, or to measure objects that were found elsewhere, such as with Cellpose, Fiji or QuPath.

    Args:
        source: Files, a folder, or a pattern. Give them the same names as the images, apart from the ending.
        objects: What one object is. Connected areas suits masks, also if they use the same few colours again. Pixels of
            one colour suits files in which every object has a number of its own, even if it is in several pieces.
    """
    if source.path.suffix.lower() in (".jpg", ".jpeg"):
        raise NodeError(f"{source.name} is a JPEG file, which changes colours.", hint="Save the labels as PNG or TIFF.")
    image = open_image(ctx, source, zero_is_data=True)  # map programs call the background "no data"
    if image.dtype.kind == "f":
        raise NodeError(f"{source.name} holds numbers with decimals, so it isn't a label image.")
    if image.bands * image.dtype.itemsize > 8:
        raise NodeError(f"{source.name} has {image.bands} channels, so it isn't a label image.")

    def colour(part: Image, window: Window) -> np.ndarray:
        """One number for each colour."""
        pixels = part.read(window)
        if pixels.ndim == 2:
            return pixels
        number = np.zeros(pixels.shape[:2], "uint64")
        for channel in range(part.bands):
            number = (number << np.uint64(8 * part.dtype.itemsize)) | pixels[..., channel].astype("uint64")
        return number

    image = image.with_info(band_names=())
    if objects == "areas":
        return Areas(ctx, image, colour).labels()
    colours = np.zeros(1, "uint64")
    for found in in_threads(ctx, image, lambda part, window: np.unique(colour(part, window)), "Finding objects"):
        if found.dtype.kind == "i" and found[0] < 0:
            raise NodeError(f"{source.name} holds negative numbers, so it isn't a label image.")
        colours = np.union1d(colours, found.astype("uint64"))
    count, most = len(colours) - 1, int(colours[-1])
    new = most >= 2**32  # colours of more than 32 bits get new numbers
    with Labels.writer(like=image, dtype=smallest_type(count if new else most), bands=1, objects=count) as out:
        for window in ctx.each(windows(image), text="Writing"):
            pixels = colour(image, window)
            out.write(window, np.searchsorted(colours, pixels) if new else pixels)
    return out.result
