from __future__ import annotations

from typing import Annotated

from nodoscope.core_nodes import _regions
from nodoscope_sdk import Advanced, Context, File, Image, Label, Picker, Regions, Slider, node


@node(
    id="core.load_regions",
    version="1.1.0",
    name="Load regions",
    category="Input",
    method=(
        "Regions were loaded from a file.",
        "[least!=0] Those of which the image shows less than {least} were left out.",
    ),
)
def load_regions(
    ctx: Context,
    image: Image,
    file: Annotated[File, Label("Regions"), Picker(*_regions.ENDINGS)],
    names: Annotated[str, Label("Names from")] = "",
    least: Annotated[int, Label("Least data"), Slider(0, 100, 5, unit="pct"), Advanced] = 0,
    layer: Annotated[str, Advanced] = "",
) -> Regions:
    """Plots, blocks or other areas on a map, from a file of QGIS, ArcGIS or Google Earth.

    Their places are converted to those of the map. What the file says about each area, such as its treatment, stays in
    the table. Areas for photos have their coordinates in pixels.

    - **area**: of the whole region, on the ground
    - **data**: how much of it the image shows. A plot at the edge of a map can be cut off

    Args:
        image: The map, or the photo, that the regions are on
        file: GeoPackage, shapefile (also as .zip), GeoJSON, KML or FlatGeobuf
        names: A column of the file. If it is empty, a column like name, plot or id is used, or else numbers.
        least: Leaves out regions of which the image shows less than this share
        layer: Only needed if the file has several
    """
    drawn = _regions.read_shapes(file.path, layer)
    shapes, said = _regions.in_pixels(drawn, image.info, file.path, image.name)
    if said:
        ctx.warn(said)
    called, column = _regions.names_for(drawn.columns, len(shapes), names, file.name)
    own = {name: values for name, values in drawn.columns.items() if name != column}
    return _regions.on_this_image(ctx, image, called, shapes, own, source=file.name, least=least)
