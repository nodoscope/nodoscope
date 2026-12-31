"""Maps: where a pixel is on the ground, and how large it is there."""

from __future__ import annotations

import math

import numpy as np

from nodoscope.core_nodes._gdal import CRS, transform
from nodoscope_sdk import PixelSize, RasterInfo

Transform = tuple[float, float, float, float, float, float]
LONGITUDE_LATITUDE = CRS.from_epsg(4326)
RADIUS, FLATTENING = 6378137.0, 1 / 298.257223563  # of the Earth, WGS 84
CLOSE = 0.005  # the projections that surveyors use change lengths by less than this


def name_of(crs: CRS) -> str:
    """How an artifact keeps it: an EPSG code if there is one that is surely the same, otherwise WKT."""
    code = crs.to_epsg(confidence_threshold=90)
    return f"EPSG:{code}" if code else crs.to_wkt()


def is_on_earth(crs: CRS) -> bool:
    """No, if a program for stitching photos made up its own coordinates because the photos had none."""
    return crs.is_projected or crs.is_geographic


def pixel_size(crs: CRS, place: Transform, width: int, height: int) -> PixelSize | None:
    """Measured on the ground, in the middle of the map. None if nobody can know it."""
    a, b, _, d, e, _ = place
    x = y = math.nan
    if is_on_earth(crs):
        x, y = _on_the_ground(crs, place, width, height)
    if not crs.is_geographic:
        unit = crs.units_factor[1]
        across, down = math.hypot(a, d) * unit, math.hypot(b, e) * unit
        if not is_on_earth(crs) or max(abs(x / across - 1), abs(y / down - 1)) < CLOSE:
            x, y = across, down
    return PixelSize(x, y, "m") if math.isfinite(x) and math.isfinite(y) and x > 0 and y > 0 else None


def _on_the_ground(crs: CRS, place: Transform, width: int, height: int) -> tuple[float, float]:
    """Along a row and along a column. A step of many pixels, because a single one is close to the rounding error."""
    x, y, step = width / 2, height / 2, max(1.0, min(width, height) / 4)
    around = np.array([x - step, x + step, x, x]), np.array([y, y, y - step, y + step])
    longitude, latitude = on_earth(crs, place, *around)
    middle = math.radians(float(latitude.mean()))
    square = FLATTENING * (2 - FLATTENING)
    bend = 1 - square * math.sin(middle) ** 2
    east, north = RADIUS / math.sqrt(bend) * math.cos(middle), RADIUS * (1 - square) / bend**1.5
    sides = []
    for one, other in ((0, 1), (2, 3)):
        turn = (longitude[other] - longitude[one] + 180) % 360 - 180  # also across the date line
        sides.append(
            math.hypot(math.radians(turn) * east, math.radians(latitude[other] - latitude[one]) * north) / (2 * step)
        )
    return sides[0], sides[1]


def on_earth(crs: CRS, place: Transform, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Longitude and latitude (WGS 84) of places in pixels."""
    a, b, c, d, e, f = place
    if not len(x):
        return np.zeros(0), np.zeros(0)
    found = transform(crs, LONGITUDE_LATITUDE, a * x + b * y + c, d * x + e * y + f)
    return np.array(found[0]), np.array(found[1])


def some_places(info: RasterInfo, count: int = 17) -> list[float] | None:
    """Longitude and latitude in a grid from corner to corner, for the viewer. It finds all other places in between.

    Between two of them, the way over the ground is as good as straight: on a map of 100 km it is off by less than 1 m.
    """
    x, y = np.meshgrid(np.linspace(0, info.width, count), np.linspace(0, info.height, count))
    found = longitude_latitude(info, x.ravel(), y.ravel())
    if found is None or not np.isfinite(found).all():
        return None
    longitude = np.unwrap(np.unwrap(found[0].reshape(x.shape), period=360, axis=0), period=360, axis=1)
    return np.column_stack([longitude.ravel(), found[1]]).ravel().tolist()


def longitude_latitude(info: RasterInfo, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """The same for an image. None if nobody knows where it is."""
    if not info.crs or not info.transform:
        return None
    crs = CRS.from_user_input(info.crs)
    return on_earth(crs, info.transform, x, y) if is_on_earth(crs) else None
