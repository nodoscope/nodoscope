"""Areas on an image, such as plots or wells: from the files of other programs, and which pixels are inside."""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import shapely
from affine import Affine

from nodoscope.core_nodes._areas import in_threads, windows
from nodoscope.core_nodes._checks import several
from nodoscope.core_nodes._gdal import CRS, transform
from nodoscope.core_nodes._maps import is_on_earth
from nodoscope.core_nodes._outlines import inside
from nodoscope.core_nodes._vector import DataLayerError, DataSourceError, pyogrio
from nodoscope_sdk import Context, Image, NodeError, RasterInfo, Regions
from nodoscope_sdk.raster import Raster, Window
from nodoscope_sdk.rows import POSITION, SHAPE
from nodoscope_sdk.units import METRES

ENDINGS = (".gpkg", ".shp", ".zip", ".geojson", ".json", ".kml", ".kmz", ".fgb")
JSON = (".geojson", ".json")
#: What GDAL calls the formats that hold areas. A file that turns out to be something else isn't used.
FORMATS = ("GPKG", "ESRI Shapefile", "GeoJSON", "TopoJSON", "ESRIJSON", "KML", "LIBKML", "FlatGeobuf")
POLYGONS, POINTS = (3, 6), (0, 4)  # one, or several that belong together
#: Columns that Google Earth writes for itself
OF_KML = ("id", "description", "timestamp", "begin", "end", "altitudemode", "tessellate", "extrude", "visibility",
          "draworder", "icon", "snippet")  # fmt: skip
MOST_NAMES = 5  # in a message
LITTLE = 0.5  # of a region. If the image shows less of it, its count and cover say little about the whole
#: Where a name is looked for, the best first
NAMED = ("region", "name", "plot", "plot_id", "plotid", "label", "id")


class Drawn(NamedTuple):
    """What a file holds, in its own coordinates."""

    shapes: np.ndarray
    columns: dict[str, np.ndarray]
    crs: CRS | None


def read_shapes(path: Path, layer: str = "", *, points: bool = False) -> Drawn:
    """The areas in a file, with what it says about each of them. With `points`, also points."""
    what = "neither areas nor points" if points else "no areas"
    try:
        chosen = _layer(path, layer, points)
        kind = pyogrio.read_info(path, layer=chosen)["driver"]
        if kind not in FORMATS:
            raise DataSourceError(f"{path.name} is a file of the kind {kind}")
        meta, _, geometry, fields = pyogrio.raw.read(path, layer=chosen, force_2d=True, datetime_as_string=True)
    except (DataSourceError, DataLayerError) as error:  # all errors of pyogrio are one of these
        raise NodeError(
            f"{path.name} can't be read as a file with areas.",
            hint="A shapefile needs its .shx and .dbf files in the same folder. "
            "If that isn't it, open the file in QGIS and save it as GeoPackage.",
        ) from error
    shapes = mended(shapely.from_wkb(geometry) if geometry is not None else np.zeros(0, object))
    kinds = shapely.get_type_id(shapes)
    good = np.isin(kinds, POLYGONS) & (shapely.area(shapes) > 0)
    if points:
        good |= np.isin(kinds, POINTS) & ~shapely.is_empty(shapes)
    if not good.any():
        others = f", only {'lines' if points else 'points or lines'}" if len(shapes) else ""
        raise NodeError(f"{path.name} holds {what}{others}.", hint="Draw polygons, for example in QGIS.")
    rows = np.flatnonzero(good)
    if (kinds[rows] == POINTS[1]).any():  # a group of points becomes a row for each of them
        parts = [
            shapely.get_parts(shape) if kind == POINTS[1] else [shape]
            for shape, kind in zip(shapes, kinds, strict=True)
        ]
        rows = np.repeat(rows, [len(parts[row]) for row in rows])
        shapes = np.concatenate([parts[row] for row in np.flatnonzero(good)])
    else:
        shapes = shapes[rows]
    unwanted = OF_KML if path.suffix.lower() in (".kml", ".kmz") else ()
    columns = {
        str(name): values[rows]
        for name, values in zip(meta["fields"], fields, strict=True)
        if name.casefold() not in unwanted
    }
    return Drawn(shapes, columns, CRS.from_user_input(meta["crs"]) if meta["crs"] else None)


def _layer(path: Path, wanted: str, points: bool) -> str:
    """A file can hold several lists of shapes, each with a name."""
    layers = {str(name): str(kind or "") for name, kind in pyogrio.list_layers(path)}
    wanted = wanted.strip()
    if wanted:
        found = next((name for name in layers if name.casefold() == wanted.casefold()), None)
        if found is None:
            raise NodeError(f'{path.name} has no layer "{wanted}".', hint=f"It has {', '.join(layers)}.")
        return found
    good = ("Polygon", "Unknown", "Collection", *(["Point"] if points else []))
    possible = [name for name, kind in layers.items() if any(each in kind for each in good)]
    if len(possible) > 1:
        raise NodeError(
            f"{path.name} has {len(possible)} layers with areas{' or points' if points else ''}: {listed(possible)}.",
            hint="Write the name of one of them under Layer, in More settings.",
        )
    return (possible or [*layers, ""])[0]


def mended(shapes: np.ndarray) -> np.ndarray:
    """An outline that crosses itself becomes several areas."""
    broken = np.isin(shapely.get_type_id(shapes), POLYGONS) & ~shapely.is_valid(shapes)
    shapes[broken] = [_only_areas(shapely.make_valid(shape)) for shape in shapes[broken]]
    return shapes


def _only_areas(shape: shapely.Geometry) -> shapely.Geometry:
    parts = [part for part in shapely.get_parts(shape) if shapely.get_type_id(part) in POLYGONS]
    return parts[0] if len(parts) == 1 else shapely.union_all(parts)


def in_pixels(drawn: Drawn, info: RasterInfo, path: Path, image: str) -> tuple[np.ndarray, str]:
    """The shapes in pixels of an image, and something that the user should know."""
    place, shapes, said = info.transform, drawn.shapes, ""
    map_crs = CRS.from_user_input(info.crs) if info.crs else None
    crs = drawn.crs if drawn.crs and is_on_earth(drawn.crs) else None
    if crs and path.suffix.lower() in JSON and not (map_crs and is_on_earth(map_crs)):
        crs = None  # GeoJSON always claims to hold longitude and latitude
    if not place:
        if crs and (not crs.is_geographic or _may_be_degrees(shapes)):
            raise NodeError(
                f"{image} isn't a map, so nobody knows where the areas of {path.name} are on it.",
                hint="Use the map (GeoTIFF) that the areas were drawn on.",
            )
        if (shapely.bounds(shapes)[:, 3] <= 0).all():  # QGIS counts upwards, so a photo is below 0
            shapes = shapely.transform(shapes, lambda xy: xy * (1, -1))
        return shapes, ""
    if crs and map_crs and crs != map_crs:
        if not is_on_earth(map_crs):
            raise NodeError(
                f"The coordinates of {image} are made up, because its photos had no GPS position. So nobody knows "
                f"where the areas of {path.name} are on it.",
                hint="Draw the areas on this map, for example in QGIS.",
            )
        shapes = shapely.transform(shapes, lambda xy: moved(xy, crs, map_crs))
        if not np.isfinite(shapely.bounds(shapes)).all():
            raise NodeError(
                f"The areas of {path.name} can't be placed on {image}.", hint="Is its projection the right one?"
            )
    elif crs and not map_crs:
        said = f"{image} doesn't say in which projection it is, so that of {path.name} is used."
    elif not crs and map_crs and is_on_earth(map_crs):
        said = f"{path.name} doesn't say in which projection its areas are, so that of {image} is used."
    back = ~Affine(*place)
    return shapely.transform(shapes, lambda xy: np.column_stack(back @ (xy[:, 0], xy[:, 1]))), said


def _may_be_degrees(shapes: np.ndarray) -> bool:
    return bool((np.abs(shapely.bounds(shapes)) <= (360, 90, 360, 90)).all())


def moved(xy: np.ndarray, start: CRS, end: CRS) -> np.ndarray:
    """Places in another projection."""
    return np.column_stack(transform(start, end, xy[:, 0], xy[:, 1])) if len(xy) else xy


def names_for(columns: dict[str, np.ndarray], count: int, wanted: str = "", file: str = "") -> tuple[list[str], str]:
    """A different name for each area, and which column they come from. Without a good one: numbers."""
    known = {name.casefold(): name for name in columns}
    wanted = wanted.strip()
    if wanted:
        if wanted.casefold() not in known:
            raise NodeError(f'{file} has no column "{wanted}".', hint=f"It has {', '.join(columns) or 'none'}.")
        column = known[wanted.casefold()]
        return [_text(value) or f"unnamed {number}" for number, value in enumerate(columns[column], 1)], column
    for name in NAMED:
        if name in known:
            found = [_text(value) for value in columns[known[name]]]
            if all(found) and len(set(found)) == count:
                return found, known[name]
    return [str(number) for number in range(1, count + 1)], ""


def _text(value: Any) -> str:
    if value is None or value != value:
        return ""
    return str(int(value)) if isinstance(value, (float, np.floating)) and value == int(value) else str(value).strip()


def all_different(names: list[str]) -> tuple[list[str], list[str]]:
    """The second "plot 3" becomes "plot 3 (2)". Also those names that were there more than once."""
    repeated = [name for name, times in Counter(names).items() if times > 1]
    taken, found = set(names), []
    seen: Counter[str] = Counter()
    for name in names:
        seen[name] += 1
        new, number = name, seen[name]
        while seen[name] > 1 and new in taken:
            new, number = f"{name} ({number})", number + 1
        taken.add(new)
        found.append(new)
    return found, repeated


def on_this_image(
    ctx: Context,
    image: Image,
    names: list[str],
    shapes: np.ndarray,
    own: Mapping[str, np.ndarray],
    *,
    source: str = "",
    least: int = 0,
) -> Regions:
    """The regions that the image shows, with their columns. `source` is the file they come from.

    `least`: leaves out those of which it shows less than so many percent.
    """
    called, repeated = all_different(names)
    if repeated:
        ctx.warn(f"Several regions have the same name: {listed(repeated)}. The later ones got a number.")
    whole = shapely.area(shapes)
    share = on_image(shapes, image.info) / whole
    if image.masked:
        total, there = pixels_inside(
            ctx, image, shapes, lambda part, window: part.valid(window), "Looking for empty parts"
        )
        share *= there / np.maximum(total, 1)
    kept = share * whole >= 1  # at least one pixel
    if not kept.any():
        raise NodeError(
            f"{source or 'The drawing'} has {several(len(shapes), 'region', 'regions')}, but none on {image.name}.",
            hint="Were they drawn on this map? If so, its projection or that of the regions may be wrong.",
        )
    if not kept.all():
        gone = [name for name, there in zip(called, kept, strict=True) if not there]
        ctx.warn(f"Left out, because {image.name} shows nothing there: {listed(gone)}.")
    shown = np.round(share, 3)
    cut = kept & (shown < least / 100)
    if cut.sum() == kept.sum():
        raise NodeError(
            f"{image.name} shows less than {least} % of every region.",
            hint="Least data, in More settings, is too high for them.",
        )
    kept &= ~cut
    if cut.any():
        gone = [name for name, there in zip(called, cut, strict=True) if there]
        ctx.log(f"Left out, because less than {least} % of them can be seen: {listed(gone)}.")
    elif few := [name for name, there in zip(called, kept & (shown < LITTLE), strict=True) if there]:
        advice = " Least data, in More settings, can leave them out." if source else ""
        ctx.warn(f"{image.name} shows less than half of some regions: {listed(few)}.{advice}")
    kept_own = {name: values[kept] for name, values in own.items()}
    columns = described(image.info, np.array(called, object)[kept], shapes[kept], share[kept], kept_own)
    return Regions(columns, image, shapes[kept], name=source or image.name)


def listed(names: list[str]) -> str:
    more = len(names) - MOST_NAMES
    return ", ".join(names[:MOST_NAMES]) + (f" and {more} more" if more > 0 else "")


def described(
    info: RasterInfo, names: Sequence[str], shapes: np.ndarray, share: np.ndarray, own: Mapping[str, np.ndarray]
) -> dict[str, np.ndarray]:
    """The columns of regions: name, what a file says about them, size, the share that the image shows, and place."""
    size = info.pixel_size
    unit = size.unit if size else "px"
    pixel = size.x * size.y / METRES[unit] ** 2 if size else 1.0
    seen = np.round(100 * share, 9)  # 100 is exactly 100
    measured = {f"area_{unit}{'2' if size else ''}": shapely.area(shapes) * pixel, "data_pct": seen}
    x, y = shapely.get_coordinates(shapely.centroid(shapes)).T
    place = dict(zip(POSITION, (x, y, *shapely.bounds(shapes).T), strict=True))
    kept = {}
    for name, values in own.items():
        if name.casefold() in (*place, SHAPE, "fid"):  # a grid from QGIS holds the edges in map coordinates
            continue
        ours = name.casefold() in ("region", "object", "item", *measured)
        kept[f"{name} (file)" if ours else name] = plain_column(values)
    return {"region": np.array(names, object), **kept, **measured, **place}


def with_results(regions: Regions, results: Mapping[str, Any]) -> Regions:
    """The results come right after the names. A column that has the same name, such as a count by hand, stays too."""
    regions.need("region")
    names = list(regions.names)
    for name in set(results) & set(names):
        new = (f"{name} (before{f' {number}' if number > 1 else ''})" for number in itertools.count(1))
        names[names.index(name)] = next(each for each in new if each not in names)
    renamed = Regions(regions.table.rename_columns(names), regions.raster, name=regions.name).with_columns(results)
    order = ["region", *results, *(name for name in names if name != "region")]
    return Regions(renamed.table.select(order), regions.raster, name=regions.name)


def holding(x: np.ndarray, y: np.ndarray, shapes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Which point is in which region, as rows of both, ordered by point and region.

    A point on the border between two regions belongs to the first one. Where regions overlap, it can be in several.
    """
    tree = shapely.STRtree(shapes)
    points = shapely.points(x.astype("float64"), y.astype("float64"))
    rows, inside = tree.query(points, predicate="within")
    rest = np.setdiff1d(np.arange(len(points)), rows)
    edge, touched = tree.query(points[rest], predicate="intersects")
    order = np.lexsort((touched, edge))
    edge, at = np.unique(edge[order], return_index=True)
    rows, inside = np.concatenate([rows, rest[edge]]), np.concatenate([inside, touched[order][at]])
    order = np.lexsort((inside, rows))
    return rows[order], inside[order]


def about(regions: Regions) -> list[str]:
    """The columns that say what a region is, such as its treatment, and not how large it is or what was found in it."""
    known = {*POSITION, SHAPE, "region", "count"}
    results = ("mean_", "median_", "sd_")
    return [
        name
        for name in regions.names
        if name not in known and not regions.unit(name) and not name.startswith(results) and " (before" not in name
    ]


def seen_share(regions: Regions) -> np.ndarray:
    """How much of each region the image shows, from 0 to 1."""
    return regions["data_pct"] / 100 if "data_pct" in regions else np.ones(len(regions))


def on_image(shapes: np.ndarray, info: RasterInfo) -> np.ndarray:
    """The area in pixels that isn't beyond the edge of the image."""
    return shapely.area(shapely.intersection(shapes, shapely.box(0, 0, info.width, info.height)))


def plain_column(values: np.ndarray) -> np.ndarray:
    """What a table can hold: numbers, yes and no, or texts."""
    if values.dtype.kind in "biuf":
        return values
    return np.array([None if value is None or value != value else str(value) for value in values], object)


def pixels_inside[R: Raster](
    ctx: Context, raster: R, shapes: np.ndarray, kinds: Callable[[R, Window], np.ndarray], text: str, count: int = 1
) -> np.ndarray:
    """For each area: how many pixels of the image are inside. In the next lines: how many of these are of each kind.

    `kinds` reads a window. It gives true or false, or whole numbers up to `count`, of which 0 is no kind. A pixel is
    inside if its centre is. An area may reach beyond the image, and areas may overlap.
    """
    tree, parts = shapely.STRtree(shapes), windows(raster)

    def look(part: R, window: Window) -> tuple[np.ndarray, np.ndarray]:
        left, top, width, height = window
        touching = tree.query(shapely.box(left, top, left + width, top + height))
        here = np.zeros((1 + count, len(touching)), "int64")
        if not len(touching):
            return touching, here
        found = kinds(part, window)
        own, row, start, end = inside(shapes[touching], window)
        np.add.at(here[0], own, end - start)
        sums = np.zeros((height, width + 1), "int32")  # how many are of a kind from the left up to a pixel
        for kind in [1] if found.dtype == bool else np.flatnonzero(np.bincount(found.ravel())[1:]) + 1:
            np.cumsum(found == kind, axis=1, out=sums[:, 1:])
            np.add.at(here[kind], own, sums[row, end] - sums[row, start])
        return touching, here

    counts = np.zeros((1 + count, len(shapes)), "int64")
    for touching, here in in_threads(ctx, raster, look, text, parts):
        counts[:, touching] += here
    return counts
