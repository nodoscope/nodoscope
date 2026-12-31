"""The columns of objects that a network has found, or that a person has marked."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import pyarrow as pa
import shapely


def described(
    boxes: np.ndarray,
    shapes: np.ndarray | None,
    classes: Sequence[str | None] | None,
    scores: Any,
    pixel: tuple[str, float, float],
) -> dict[str, Any]:
    """Boxes and outlines are in pixels. `pixel` is a unit, and the width and height of a pixel in it."""
    unit, across, down = pixel
    left, top, right, bottom = boxes.T
    x, y = (left + right) / 2, (top + bottom) / 2
    if shapes is not None:
        middle = shapely.centroid(shapes)
        x, y = shapely.get_x(middle), shapely.get_y(middle)
    columns: dict[str, Any] = {
        "object": np.arange(1, len(x) + 1),
        "x": x,
        "y": y,
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
    }
    if classes is not None:
        columns["class"] = pa.array(classes, pa.string())
    if scores is not None:
        columns["score"] = scores
    columns |= {f"box_width_{unit}": (right - left) * across, f"box_height_{unit}": (bottom - top) * down}
    if shapes is not None:
        columns[f"area_{unit}{'' if unit == 'px' else '2'}"] = shapely.area(shapes) * across * down
    return columns
