"""Results in the files of other programs, each with its place on the ground and with units in the names."""

from __future__ import annotations

import itertools
import json
import math
import re
import warnings
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import shapely
import tifffile
from affine import Affine

from nodoscope.core_nodes import _maps
from nodoscope.core_nodes._areas import in_threads, smallest_type, windows
from nodoscope.core_nodes._gdal import CRS, rasterio
from nodoscope.core_nodes._outlines import inside
from nodoscope.core_nodes._vector import pyogrio
from nodoscope_sdk import Context, Image, NodeError, Objects, RasterInfo, Table
from nodoscope_sdk.raster import LARGE, Window
from nodoscope_sdk.tiff import TiffWriter
from nodoscope_sdk.units import WRITTEN

DIGITS = 9  # of a longitude after the point, which is 0.1 mm on the ground
STEP = 2048  # pixels of a large file, across and down, that are written at once
FIJI = ("uint8", "uint16", "float32")  # all that its own kind of TIFF can hold
POINT, POLYGON, MULTIPOLYGON = 0, 3, 6  # the numbers that shapely gives them
KEPT = ("fid", "geom")  # names that a GeoPackage needs for itself
RESERVED = ("gpkg", "rtree_", "sqlite_")  # how the name of a layer can't begin


def columns(table: Table, *, places: bool = False) -> pa.Table:
    """All but the outlines. No other program knows that a position is in pixels, so its name has to say it.

    With `places`, objects on a map also get their longitude and latitude, in degrees (WGS 84).
    """
    rows = table.table.replace_schema_metadata(None)
    rows = rows.drop_columns([field.name for field in rows.schema if _is_bytes(field.type)])
    rows = rows.rename_columns(
        [f"{name}_px" if table.unit(name) == "px" and not name.endswith("_px") else name for name in rows.column_names]
    )
    known = {name.casefold() for name in rows.column_names}
    if places and table.raster and "x" in table and "y" in table and not known & {"longitude", "latitude"}:
        found = _maps.longitude_latitude(table.raster, table["x"], table["y"])
        for name, values in zip(("longitude", "latitude"), found or (), strict=False):
            values = np.where(np.isfinite(values), np.round(values, DIGITS), np.nan)
            rows = rows.append_column(name, pa.array(values, from_pandas=True))
    return rows


def _is_bytes(kind: pa.DataType) -> bool:
    return pa.types.is_binary(kind) or pa.types.is_large_binary(kind)


def simpler(shapes: np.ndarray, most: float) -> np.ndarray:
    """Outlines with fewer points. A line moves by not much more than `most`, and the area inside stays the same."""
    if not most:
        return shapes
    area = shapely.area(shapes)
    limits = np.minimum(most, np.sqrt(area) / 20)  # so that small objects keep their shape
    new = shapely.simplify(shapes, limits, preserve_topology=False)
    broken = shapely.is_empty(new) | ~shapely.is_valid(new)
    new[broken] = shapely.simplify(shapes[broken], limits[broken])  # far slower
    # Straight lines cut off a little of everything that is round, so all of them move outwards.
    missing = area - shapely.area(new)
    way = np.divide(missing, shapely.length(new), out=np.zeros(len(new)), where=area > 0)
    moved = shapely.buffer(new, way, join_style="mitre")
    better = shapely.is_valid(moved) & (np.abs(area - shapely.area(moved)) < np.abs(missing))
    return np.where(better, moved, new)


def geojson(objects: Objects, most: float = 0) -> str:
    """In longitude and latitude if the image is a map, as the standard (RFC 7946) wants it. Otherwise in pixels."""
    shapes, info = simpler(objects.shapes, most), objects.raster
    if info.crs and info.transform and _maps.is_on_earth(CRS.from_user_input(info.crs)):
        shapes = shapely.transform(shapes, lambda xy: np.column_stack(_maps.longitude_latitude(info, *xy.T)))
        if not np.isfinite(shapely.bounds(shapes[~shapely.is_empty(shapes)])).all():
            raise NodeError(
                f"Nobody knows the longitude and latitude of {objects.name}.",
                hint="Is its projection the right one? The format GeoPackage doesn't need it.",
            )
        shapes = shapely.orient_polygons(shapely.transform(shapes, lambda xy: np.round(xy, DIGITS)))
    entries = (
        f'{{"type": "Feature", "geometry": {shape or "null"}, "properties": {_json(row)}}}'
        for shape, row in zip(shapely.to_geojson(shapes), columns(objects).to_pylist(), strict=True)
    )
    return f'{{"type": "FeatureCollection", "features": [{", ".join(entries)}]}}'


def _json(row: dict[str, Any]) -> str:
    """JSON knows neither NaN nor infinity."""
    plain = {
        name: None if isinstance(value, float) and not math.isfinite(value) else value for name, value in row.items()
    }
    return json.dumps(plain, ensure_ascii=False, default=str)


def geopackage(objects: Objects, path: Path, layer: str, most: float = 0) -> None:
    """In the projection of the map. A photo has none, and QGIS puts its first row at 0 and all others below."""
    info = objects.raster
    place = Affine(*info.transform) if info.transform else Affine.scale(1, -1)
    shapes = simpler(objects.shapes, most)
    shapes, kind = _one_kind(shapely.transform(shapes, lambda xy: np.column_stack(place @ (xy[:, 0], xy[:, 1]))))
    rows = columns(objects)
    rows = rows.rename_columns(_different(rows.column_names, KEPT))
    rows = rows.append_column("geom", pa.array(shapely.to_wkb(shapes).tolist(), pa.binary()))
    layer = f"_{layer}" if layer.casefold().startswith(RESERVED) else layer
    with warnings.catch_warnings(action="ignore"):  # a photo has no projection
        pyogrio.raw.write_arrow(
            rows, path, driver="GPKG", layer=layer, geometry_name="geom", geometry_type=kind,
            crs=info.crs if info.transform else None, dataset_options={"VERSION": "1.2"},  # QGIS from 2018 knows it
        )  # fmt: skip


def _one_kind(shapes: np.ndarray) -> tuple[np.ndarray, str]:
    """QGIS makes two layers of a file with polygons and multipolygons, so all of them become the same."""
    kinds = set(shapely.get_type_id(shapes).tolist())
    if kinds <= {POLYGON}:
        return shapes, "Polygon"
    if kinds <= {POLYGON, MULTIPOLYGON} and not shapely.is_empty(shapes).any():
        parts, whole = shapely.get_parts(shapes, return_index=True)
        return shapely.multipolygons(parts, indices=whole), "MultiPolygon"
    return shapes, "Point" if kinds == {POINT} else "Unknown"


def _different(names: Iterable[str], kept: Iterable[str]) -> list[str]:
    """In a GeoPackage, "Count" is the same name as "count"."""
    known, found = {name.casefold() for name in kept}, []
    for name in names:
        more = (f"{name} ({number})" for number in itertools.count(2))
        new = next(each for each in itertools.chain([name], more) if each.casefold() not in known)
        known.add(new.casefold())
        found.append(new)
    return found


def label_image(ctx: Context, objects: Objects, path: Path) -> None:
    """The pixels of each object have its number. A pixel belongs to an object if its centre does."""
    info, shapes = objects.raster, objects.shapes
    numbers = objects["object"].astype("int64") if "object" in objects else np.arange(1, len(objects) + 1)
    dots = shapely.get_type_id(shapes) == POINT
    x, y = np.floor(shapely.get_coordinates(shapes[dots])).T
    shapes[dots] = shapely.box(x, y, x + 1, y + 1)
    kind, tree = smallest_type(max(numbers, default=0)), shapely.STRtree(shapes)

    def draw(left: int, top: int, width: int, height: int) -> np.ndarray:
        here = np.sort(tree.query(shapely.box(left, top, left + width, top + height)))
        own, row, start, end = inside(shapes[here], (left, top, width, height))
        number, order = numbers[here][own], np.lexsort((start, row))
        after, before = order[1:], order[:-1]
        if ((row[after] == row[before]) & (start[after] < end[before])).any():  # later objects cover earlier ones
            pixels = np.zeros((height, width), kind)
            for y, one, other, value in zip(*(each.tolist() for each in (row, start, end, number)), strict=True):
                pixels[y, one:other] = value
            return pixels
        steps = np.zeros((height, width + 1), "int64")
        np.add.at(steps, (row, start), number)
        np.subtract.at(steps, (row, end), number)
        return np.cumsum(steps, axis=1, out=steps)[:, :-1].astype(kind)

    size, on_a_map, large = info.pixel_size, info.transform is not None, info.width * info.height > LARGE
    if size and not on_a_map and not large and kind != "uint32":  # Fiji's own kind of TIFF, which knows the pixel size
        x, y = size.value()
        pixels = draw(0, 0, info.width, info.height)
        about = {"unit": size.unit, "axes": "YX"}
        tifffile.imwrite(path, pixels, imagej=True, resolution=(1 / x, 1 / y), metadata=about)
        return
    about = _ome(info, kind) if size and not on_a_map else ""
    out = TiffWriter(path, info.width, info.height, 1, kind, about, copies=on_a_map and large, numbers=True)
    _fill(out, ((*window[:2], draw(*window)) for window in ctx.each(windows(info, STEP), text="Drawing")))
    if on_a_map:
        with rasterio.open(path, "r+") as file:
            file.crs, file.transform, file.nodata = CRS.from_user_input(info.crs), Affine(*info.transform), 0


def tiff(ctx: Context, image: Image, path: Path) -> None:
    """All of an image: every channel with its name and exact values, the pixel size, and the place on the ground."""
    info, on_a_map = image.info, image.info.transform is not None
    large, decimals = info.width * info.height > LARGE, image.dtype.kind == "f"
    masked = image.masked and not decimals
    if not (on_a_map or large or masked) and image.dtype.name in FIJI:
        _for_fiji(image, path)
        return
    about = _ome(info, image.dtype.name, masked) if info.pixel_size and not on_a_map else ""
    out = TiffWriter(path, info.width, info.height, info.bands, image.dtype, about, alpha=masked, copies=large)

    def read(part: Image, window: Window) -> tuple[int, int, np.ndarray, np.ndarray | None]:
        return *window[:2], *part.look(window)

    _fill(out, in_threads(ctx, image, read, "Writing", over=windows(image, STEP)))
    if on_a_map:
        with rasterio.open(path, "r+") as file:
            file.crs, file.transform = CRS.from_user_input(info.crs), Affine(*info.transform)
            for number, name in enumerate(info.band_names, 1):
                file.set_band_description(number, name)
            if decimals:
                file.nodata = math.nan


def _for_fiji(image: Image, path: Path) -> None:
    """The kind of TIFF that ImageJ made up, because nearly all programs can read it. Its channels lie one by one."""
    size, names = image.pixel_size, image.info.band_names
    x, y = size.value() if size else (1, 1)
    about: dict[str, Any] = {"unit": size.unit if size else "pixel", "axes": "YX"}
    pixels = image.read()
    if image.bands == 3 and image.dtype == "uint8":
        about["axes"] = "YXS"
    elif image.bands > 1:
        pixels, about = np.moveaxis(pixels, 2, 0), about | {"axes": "CYX", "Labels": list(names)}
    tifffile.imwrite(path, np.ascontiguousarray(pixels), imagej=True, resolution=(1 / x, 1 / y), metadata=about)


def _fill(out: TiffWriter, parts: Iterable[tuple[Any, ...]]) -> None:
    try:
        for part in parts:
            out.write(*part)
        out.close()
    except BaseException:
        out.abort()
        raise


def _ome(info: RasterInfo, kind: str, masked: bool = False) -> str:
    """What microscopy programs read about an image: here its pixel size."""
    x, y = info.pixel_size.value()
    unit, samples = WRITTEN[info.pixel_size.unit], info.bands + masked
    shape = (info.height, info.width, samples) if samples > 1 else (info.height, info.width)
    about = tifffile.OmeXml()
    about.addimage(
        kind, shape, (1, 1, 1, info.height, info.width, samples), axes="YXS"[: len(shape)], PhysicalSizeX=x,
        PhysicalSizeXUnit=unit, PhysicalSizeY=y, PhysicalSizeYUnit=unit,
    )  # fmt: skip
    text = re.sub(r' UUID="[^"]*"', "", about.tostring(), count=1)  # made of this computer's address and the time
    return text.encode("ascii", "xmlcharrefreplace").decode()
