from __future__ import annotations

from typing import Annotated, Literal

from nodoscope.core_nodes import _formats
from nodoscope_sdk import Choices, Context, File, Label, Objects, Slider, node


@node(id="core.export_objects", version="1.1.0", name="Export objects", category="Output", saves=True)
def export_objects(
    ctx: Context,
    objects: Objects,
    kind: Annotated[
        Literal["geojson", "geopackage", "labels"],
        Label("Format"),
        Choices(geojson="Outlines (GeoJSON)", geopackage="Outlines for GIS (GeoPackage)", labels="Label image (TIFF)"),
    ] = "geojson",
    simplify: Annotated[float, Label("Simpler outlines"), Slider(0, 20, 0.5, unit="px")] = 0.0,
) -> File:
    """Objects or regions for other programs, one file per image. Those on a map are in the right place there.

    Args:
        kind: GeoJSON and GeoPackage hold every outline with its measurements. Choose GeoPackage for QGIS and ArcGIS.
            GeoJSON of a map is in longitude and latitude, for Google Earth and websites. That of a photo is in pixels,
            for QuPath. In a label image, the pixels of each object have its number. Fiji, napari, CellProfiler and QGIS
            can open it.
        simplify: How far a line may move, so that it needs fewer points. At 0, outlines follow the edges of the pixels,
            and files of large maps get very large. At 1 they are a third as large, and at 3 a tenth. The areas stay the
            same. Not for label images.
    """
    if kind == "geojson":
        file = File.new(f"{ctx.key}.geojson")
        file.path.write_text(_formats.geojson(objects, simplify), encoding="utf-8")
    elif kind == "geopackage":
        file = File.new(f"{ctx.key}.gpkg")
        _formats.geopackage(objects, file.path, file.stem, simplify)
    else:
        file = File.new(f"{ctx.key}.tif")
        _formats.label_image(ctx, objects, file.path)
    return file
