"""What the user drew in the viewer: where it is on an image, and the plots of an area that is divided.

documentation/spec/nodes.md says what a sheet holds. The editor computes the same plots in
frontend/src/drawing/plots.ts, and tests/shared/plots.json makes sure of it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NamedTuple

import numpy as np
from affine import Affine

from nodoscope.core_nodes._gdal import CRS
from nodoscope.core_nodes._maps import is_on_earth
from nodoscope.core_nodes._regions import moved
from nodoscope_sdk import Image, NodeError

Sheet = dict[str, Any]  # as in the contract


class Plot(NamedTuple):
    """An area, or a part of one that is divided."""

    name: str
    corners: np.ndarray
    area: str  # the name of the whole
    row: int | None = None
    column: int | None = None


def on_image(places: Sequence[Sequence[float]], sheet: Sheet, image: Image) -> np.ndarray:
    """Places on a sheet, in pixels of this image."""
    found, info = np.array(places, "float64").reshape(-1, 2), image.info
    if "crs" not in sheet:
        width, height = sheet["size"]
        if (width, height) != (info.width, info.height):
            raise NodeError(
                f"{image.name} has {info.width} x {info.height} pixels, but the drawing was made on an image of "
                f"{width} x {height}. So nobody knows where it belongs.",
                hint="Connect the image that you drew on, or draw again.",
            )
        return found
    if not info.crs or not info.transform:
        raise NodeError(f"{image.name} isn't a map, but the drawing was made on one.", hint="Connect the map.")
    crs = CRS.from_user_input(info.crs)
    if not is_on_earth(crs):
        raise NodeError(
            f"The coordinates of {image.name} are made up, because its photos had no GPS position. So nobody knows "
            "where the drawing belongs on it.",
            hint="Draw on this map again.",
        )
    drawn = CRS.from_user_input(sheet["crs"])
    if drawn != crs:
        found = moved(found, drawn, crs)
    back = ~Affine(*info.transform)
    return np.column_stack(back @ (found[:, 0], found[:, 1]))


def plots(areas: Sequence[dict[str, Any]], pixel: tuple[float, float], first: int = 1) -> list[Plot]:
    """All areas of an image, and the plots in place of those that are divided. Their corners are in pixels.

    `pixel` is the size of a pixel in the unit of the gaps, and `first` the number of the first area.
    """
    found = []
    for number, area in enumerate(areas, first):
        name, corners = area.get("name", "").strip(), np.array(area["corners"], "float64")
        if "plots" in area:
            found += _divided(name, corners, area["plots"], pixel)
        else:
            found.append(Plot(name or str(number), corners, name or str(number)))
    return found


def _divided(name: str, corners: np.ndarray, how: dict[str, Any], pixel: tuple[float, float]) -> list[Plot]:
    rows, columns, back = how.get("rows", 1), how.get("columns", 1), how.get("back", False)
    one, two, three, four = corners
    across = _shares(columns, how.get("between_columns", 0), (two - one, three - four), pixel)
    down = _shares(rows, how.get("between_rows", 0), (four - one, three - two), pixel)

    def place(right: float, low: float) -> np.ndarray:
        return (1 - low) * ((1 - right) * one + right * two) + low * ((1 - right) * four + right * three)

    found = []
    for row, (top, bottom) in enumerate(down):
        for column, (left, right) in enumerate(across):
            at = columns - 1 - column if back and row % 2 else column
            match how.get("names", "A1"):
                case "1":
                    own = str(row * columns + at + 1)
                case "101":
                    own = str((row + 1) * (100 if columns < 100 else 1000) + at + 1)
                case _:
                    own = f"{_letters(row)}{at + 1}"
            outline = np.array([place(left, top), place(right, top), place(right, bottom), place(left, bottom)])
            found.append(Plot(f"{name} {own}".strip(), outline, name, row + 1, at + 1))
    return found


def _shares(count: int, gap: float, sides: Sequence[np.ndarray], pixel: tuple[float, float]) -> list[tuple]:
    """Where each row or column begins and ends, as shares of the two sides that it divides."""
    length = np.mean([np.hypot(*(side * pixel)) for side in sides])
    between = gap / length if length else 0.0
    each = (1 - (count - 1) * between) / count
    if each <= 0:
        raise NodeError("The gaps are so wide that there is no room for the plots.", hint="Make them narrower.")
    return [(at * (each + between), at * (each + between) + each) for at in range(count)]


def _letters(row: int) -> str:
    """A to Z, then AA, AB and so on."""
    text = ""
    row += 1
    while row:
        row, last = divmod(row - 1, 26)
        text = chr(ord("A") + last) + text
    return text
