from __future__ import annotations

from typing import Annotated, Literal, NamedTuple

import numpy as np

from nodoscope.core_nodes._checks import same_image, same_size
from nodoscope.core_nodes._drawing import (
    COLOURS,
    OTHER,
    PER_DOT,
    STEPS,
    are_points,
    draw_shapes,
    fitting_line,
    middles,
    on_ramp,
    typical_size,
)
from nodoscope.core_nodes._font import font
from nodoscope.core_nodes._look import fitting, picture_of
from nodoscope.core_nodes._rows import short, titled
from nodoscope.core_nodes._sheet import SMALLEST, Groups, Ramp, Sheet, outline
from nodoscope_sdk import Advanced, Column, Context, File, Image, Label, Number, Objects, Regions, Slider, node

RESULTS = {"matched": "blue", "missed": "yellow", "extra": "red", "not checked": "white"}
IN_OBJECT = 0.4  # height of a number, so that one with three digits is as wide as an object


@node(id="core.draw_objects", version="1.3.0", name="Draw objects", category="Output", saves=True)
def draw_objects(
    ctx: Context,
    image: Image,
    objects: Objects,
    regions: Regions | None = None,
    colour: Literal["yellow", "blue", "orange", "green", "pink", "red", "white"] = "yellow",
    colour_by: Annotated[str | None, Label("Colours by"), Column("objects")] = None,
    fill: Annotated[int, Slider(0, 100, 5, unit="pct")] = 0,
    numbers: Annotated[bool, Label("Show numbers")] = False,
    line_width: Annotated[float | None, Number(min=0.5, max=20, step=0.5, unit="px"), Advanced] = None,
    longest: Annotated[int, Label("Longest side"), Number(min=200, max=20000, unit="px"), Advanced] = 1600,
) -> File:
    """A picture with the outline of every object, one PNG file per image. For checking, slides and papers.

    Objects from Count by hand are dots.

    It works for plots and other regions too. Colours by cover or count, filled by half, make a map of the results.

    Below the image are the number of objects and, if the pixel size is known, a scale bar. Dim images are made brighter
    in the picture. That doesn't change any measurement.

    Args:
        objects: From Measure objects, or regions from Count per region or Measure cover
        regions: Plots or other areas, drawn on top in white and with their names
        colour_by: A colour for each class or other text, or light to dark for numbers. Empty means one colour, or for
            objects from Compare with ground truth, one for matched, missed and extra
        fill: How strong the colour is inside of the outlines
        numbers: Write the number of each object, as in the table, or the name of each region
        line_width: In the picture, not in the image. Empty means 2, or less if the objects are small
        longest: The picture is made smaller to fit this, or two to four times larger if it is small
    """
    same_size(image, objects.raster)
    if regions is not None:
        same_image(objects.raster, regions.raster, "objects and the regions")
    factor = fitting(image, longest)
    picture = picture_of(image, factor)
    outlines, looks = objects.shapes, _looks(objects, colour, colour_by)
    line = line_width or fitting_line(outlines, factor)
    draw_shapes(picture, outlines, looks.paints, factor, line, fill / 100)
    if regions is not None:
        outline(picture, regions, factor, line_width)
    sheet = Sheet(picture, factor, objects.raster.pixel_size, looks.groups, looks.ramp)
    if regions is not None:
        sheet.name(regions)
    if numbers and isinstance(objects, Regions):
        sheet.name(objects)
    elif numbers:
        # Dark colours can't be read on every image.
        paints = np.full_like(looks.paints, 255) if looks.ramp else looks.paints
        size = min(sheet.letters.size, max(SMALLEST, typical_size(outlines, factor) * IN_OBJECT))
        beside = (PER_DOT / 2 + 1) * line + 1 if are_points(outlines).all() else 0
        texts = [f"{number:.0f}" if number == number else "" for number in objects["object"]]  # a missed one has none
        sheet.write(texts, middles(outlines, factor), paints, font(round(size)), beside)
    return sheet.save(ctx)


# --- colours, and what they mean ---


class _Looks(NamedTuple):
    paints: np.ndarray  # red, green and blue of each object
    groups: Groups
    ramp: Ramp | None = None  # for numbers


def _looks(objects: Objects, colour: str, column: str | None) -> _Looks:
    count, what = len(objects), "Regions" if isinstance(objects, Regions) else "Objects"
    if column is None and "result" not in objects:
        paint = COLOURS[colour]
        return _Looks(np.full((count, 3), paint, "uint8"), [(f"{what}: {count}", paint)])
    values = objects[column or "result"]
    if values.dtype.kind in "uif":
        return _by_number(titled(column or "", objects.unit(column or "")), values.astype("float64"))
    values = np.array(["none" if value is None else str(value) for value in values], object)
    names = sorted(set(values))
    if column in (None, "result") and set(names) <= RESULTS.keys():
        checked = names != ["not checked"]
        of = {name: COLOURS[paint] for name, paint in RESULTS.items() if checked != (name == "not checked")}
    else:
        of = dict(zip(names, COLOURS.values(), strict=False))
    paints, groups = np.full((count, 3), OTHER, "uint8"), []
    for name, paint in of.items():
        paints[values == name] = paint
        groups.append((f"{name}: {np.count_nonzero(values == name)}", paint))
    if others := np.count_nonzero(~np.isin(values, list(of))):
        groups.append((f"{len(names) - len(of)} other: {others}", OTHER))
    return _Looks(paints, groups)


def _by_number(title: str, values: np.ndarray) -> _Looks:
    """From light to dark. One object that is much larger than all others mustn't take all the colours for itself."""
    known = np.isfinite(values)
    paints, groups = np.full((len(values), 3), OTHER, "uint8"), []
    if missing := int((~known).sum()):
        groups.append((f"no value: {missing}", OTHER))
    if not known.any():
        return _Looks(paints, groups)
    low, high = (float(value) for value in np.quantile(values[known], (0.01, 0.99), method="nearest"))
    if low == high:  # for example a single plot. There is nothing to compare
        paints[known] = middle = on_ramp(np.array(0.5))
        return _Looks(paints, [(f"{title}: {short(low)}", tuple(middle.tolist())), *groups])
    share = (values[known] - low) / (high - low)
    paints[known] = on_ramp(np.rint(np.clip(share, 0, 1) * STEPS) / STEPS)
    return _Looks(paints, groups, Ramp(title, short(low), short(high)))
