from __future__ import annotations

from typing import Annotated

import numpy as np

from nodoscope.core_nodes._areas import windows
from nodoscope.core_nodes._channels import GREY, listed, meaning, names_of, places
from nodoscope_sdk import Context, Image, Label, NodeError, node


@node(
    id="core.select_channel",
    version="1.1.0",
    name="Select channel",
    category="Prepare",
    method=(
        "[channel=grey] Colour images were converted to grey.",
        "[channel=max] The largest value of all channels was used for each pixel.",
        "[channel!=grey] [channel!=max] The channel {channel} was used.",
    ),
)
def select_channel(ctx: Context, image: Image, channel: Annotated[str, Label("Channel")] = "grey") -> Image:
    """Take one channel of an image, or make one of all of them.

    Args:
        channel: A number from 1, a name such as green or DAPI, grey for the brightness of a colour photo, or max for
            the highest value of all channels
    """
    names = names_of(image)
    wanted = channel.strip().casefold()
    if image.bands == 1 and wanted in ("grey", "gray", "max", "1"):
        return image
    known, kinds = {name.casefold(): at for at, name in enumerate(names)}, places(names)
    if wanted in ("grey", "gray") and wanted not in known:
        if not {"red", "green", "blue"} <= kinds.keys():
            raise NodeError(f"{image.name} isn't a colour photo, so it has no grey.", hint=listed(image))
        colours = [kinds["red"], kinds["green"], kinds["blue"]]

        def pick(pixels: np.ndarray) -> np.ndarray:
            grey = pixels[..., colours].astype("float32") @ np.array(GREY, "float32")
            return np.rint(grey) if image.dtype.kind in "ui" else grey

    elif wanted == "max" and wanted not in known:

        def pick(pixels: np.ndarray) -> np.ndarray:
            return np.fmax.reduce(pixels, axis=-1)  # of those that hold data

    else:
        at = known.get(wanted, int(wanted) - 1 if wanted.isdecimal() else kinds.get(meaning(wanted) or "?", -1))
        if not 0 <= at < image.bands:
            raise NodeError(f'{image.name} has no channel "{channel}".', hint=listed(image))

        def pick(pixels: np.ndarray) -> np.ndarray:
            return pixels if pixels.ndim == 2 else pixels[..., at]

        wanted = names[at]
    with Image.writer(like=image, bands=1, band_names=(wanted,)) as out:
        for window in ctx.each(windows(image)):
            out.write(window, pick(image.read(window)))
    return out.result
