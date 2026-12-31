from __future__ import annotations

from typing import Annotated, Literal

import cv2
import numpy as np

from nodoscope.core_nodes._checks import same_image, same_size
from nodoscope.core_nodes._drawing import COLOURS, class_colours
from nodoscope.core_nodes._look import fitting, halvings, picture_of, reduced
from nodoscope.core_nodes._sheet import Groups, Sheet, outline
from nodoscope_sdk import Advanced, Context, File, Image, Label, Labels, Number, Regions, Slider, node


@node(id="core.draw_labels", version="1.0.0", name="Draw labels", category="Output", saves=True)
def draw_labels(
    ctx: Context,
    image: Image,
    labels: Labels,
    regions: Regions | None = None,
    colour: Literal["blue", "yellow", "orange", "green", "pink", "red", "white"] = "blue",
    strength: Annotated[int, Slider(5, 100, 5, unit="pct")] = 60,
    longest: Annotated[int, Label("Longest side"), Number(min=200, max=20000, unit="px"), Advanced] = 1600,
) -> File:
    """A picture in which everything that was marked has a colour, one PNG file per image. For checking, slides and
    papers.

    It shows whether the right pixels were found, for example all green plants and no soil. Draw objects shows the
    outline of each object instead.

    If a model has told several classes apart, such as crop and weed, each has a colour of its own, the same as in the
    viewer. Below the image is what the colours mean and, if the pixel size is known, a scale bar.

    Args:
        labels: From Threshold, Clean up or Segment with a model
        regions: Plots or other areas, drawn on top in white and with their names
        colour: Several classes have colours of their own
        strength: At 100 %, the image can't be seen below the colour
        longest: The picture is made smaller to fit this, or two to four times larger if it is small
    """
    same_size(image, labels)
    if regions is not None:
        same_image(labels.info, regions.raster, "labels and the regions")
    factor = fitting(image, longest)
    picture = picture_of(image, factor)
    paints, groups = _paints(labels, colour)
    _colour(picture, labels, paints, factor, strength / 100)
    if regions is not None:
        outline(picture, regions, factor)
    sheet = Sheet(picture, factor, image.pixel_size or labels.pixel_size, groups)
    if regions is not None:
        sheet.name(regions)
    return sheet.save(ctx)


def _paints(labels: Labels, colour: str) -> tuple[np.ndarray, Groups]:
    """Red, green and blue of each class, beginning with the background. And what they mean."""
    names = labels.classes
    of = class_colours(np.arange(len(names)) + 1) if len(names) > 1 else np.array([COLOURS[colour]], "uint8")
    here = [name for name, count in labels.info.classes if count]
    groups = [(name, tuple(paint)) for name, paint in zip(names, of.tolist(), strict=False) if name in here]
    return np.concatenate([np.zeros((1, 3), "uint8"), of]), groups


def _colour(picture: np.ndarray, labels: Labels, paints: np.ndarray, factor: float, strength: float) -> None:
    """A pixel of the picture that is marked by half gets half of the colour."""
    numbers = reduced(labels, halvings(factor))[0][..., 0]
    kinds = labels.class_of(numbers) if len(paints) > 2 else (numbers > 0).view("uint8")
    painted = np.dstack([paints[kinds], np.where(kinds, 255, 0).astype("uint8")])
    if painted.shape[:2] != picture.shape[:2]:
        way = cv2.INTER_AREA if factor < 1 else cv2.INTER_NEAREST
        painted = cv2.resize(painted, picture.shape[1::-1], interpolation=way)
    painted = painted.astype("float32") * strength
    picture[:] = np.rint(picture * (1 - painted[..., 3:] / 255) + painted[..., :3])
