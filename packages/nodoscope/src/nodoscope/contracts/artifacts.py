"""What travels on the wires: a reference to a file, and what the file means. The data itself stays on disk."""

from __future__ import annotations

from pydantic import Field

from nodoscope.contracts.base import Contract, LengthUnit, WireType
from nodoscope.contracts.models import ModelCard


class PixelSize(Contract):
    x: float = Field(gt=0, description="Width of a pixel in metres")
    y: float = Field(gt=0, description="Height of a pixel in metres")
    unit: LengthUnit = Field("m", description="The unit in which people want to read lengths")


class LabelClass(Contract):
    """Objects of one kind, such as weeds."""

    name: str
    objects: int = Field(ge=0, description="How many there are")


class Raster(Contract):
    """Image and Labels."""

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    bands: int = Field(1, gt=0, description="Channels. A mask isn't one")
    dtype: str = Field(description='numpy name, for example "uint16"')
    band_names: list[str] = Field([], description="Of the channels, for example red or DAPI")
    pixel_size: PixelSize | None = Field(None, description="Missing means unknown. It is never guessed")
    crs: str | None = Field(None, description="Map projection as WKT or EPSG code")
    transform: tuple[float, float, float, float, float, float] | None = Field(
        None, description="From pixel to map coordinates, in the order of GDAL and rasterio's Affine: a, b, c, d, e, f"
    )
    mask_band: int | None = Field(
        None, ge=0, description="The band of the file that says which pixels hold data. It isn't counted in `bands`"
    )
    nodata: float | None = Field(None, description="A value in the file that stands for no data")
    valid_pixels: int | None = Field(
        None, ge=0, description="How many pixels hold data. Missing means all of them, as far as anybody knows"
    )
    objects: int | None = Field(None, ge=0, description="Labels: how many objects there are, if the node knows it")
    classes: list[LabelClass] = Field(
        [],
        description="Labels: if objects are of different classes. Those of the first one have the lowest numbers, then "
        "come those of the second one, and so on",
    )


class Column(Contract):
    name: str = Field(description="A measured column ends in its unit, for example area_um2 or area_px")
    kind: str = Field(description='"number", "whole", "text", "switch" or "shape"')
    unit: str | None = None
    label: str = ""


class Rows(Contract):
    """Objects, Regions and Table."""

    count: int = Field(ge=0)
    columns: list[Column]
    raster: Raster | None = Field(None, description="Objects and Regions: the image that x and y refer to")


class Artifact(Contract):
    id: str = Field(
        description='"<task key>/<output>/<number>", or "file:<sha256>/<name>" for a file of the user. If others '
        'belong to it, such as the table of a shapefile, "+" and a second hash follow the first one. '
        '"model:<fingerprint of its card>" for a model'
    )
    type: WireType
    path: str = Field(description="Where the file is on this computer. Never part of anything that is shared")
    name: str = Field("", description="Name for people, usually the original file name without folder")
    raster: Raster | None = None
    rows: Rows | None = None
    model: ModelCard | None = None


class Item(Contract):
    """One entry of the collection on a wire."""

    key: str = Field(description='Name of the item, for example "photo_01" or "photo_01/tile_003"')
    artifact: Artifact
