from __future__ import annotations

from typing import Annotated

from nodoscope.core_nodes._channels import listed
from nodoscope.core_nodes._checks import several
from nodoscope.core_nodes._open import ENDINGS, open_image
from nodoscope_sdk import Advanced, Context, File, Image, Label, NodeError, Picker, node


@node(
    id="core.load_images",
    version="1.1.0",
    name="Load images",
    category="Input",
    method=(
        "[count=1] One image was analysed.",
        "[count!=1] {count} images were analysed.",
    ),
)
def load_images(
    ctx: Context,
    source: Annotated[File, Label("Images"), Picker(*ENDINGS, many=True)],
    channels: Annotated[str, Advanced] = "",
) -> Image:
    """Open image files. Each file becomes one item, and the nodes after this one run once for each of them.

    Your files stay where they are and are never changed. A map (GeoTIFF) keeps its place on the ground, and sizes are
    measured in real units. The same holds if a microscope wrote the pixel size into a TIFF file. Otherwise add Set
    scale. Channels, focus planes and time points in one file become the channels of one image.

    Args:
        source: Files, a folder, or a pattern such as flight_1/*.tif
        channels: What they are, in their order, if the files don't say it: blue, green, red, nir, red edge
    """
    image = open_image(ctx, source)
    names = [name.strip() for name in channels.split(",")] if channels.strip() else []
    if not names:
        return image
    if len(names) != image.bands or not all(names):
        given = several(len(names), "name was", "names were")
        raise NodeError(
            f"{image.name} has {several(image.bands, 'channel', 'channels')}, but {given} given.",
            hint=f"Change Channels on the node. {listed(image)}",
        )
    if len({name.casefold() for name in names}) < len(names):
        raise NodeError("Two channels have the same name.", hint="Change Channels on the node.")
    return image.with_info(band_names=tuple(names))
