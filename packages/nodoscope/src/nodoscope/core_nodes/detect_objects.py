from __future__ import annotations

import math
from typing import Annotated, Literal, NamedTuple

import numpy as np
import shapely

from nodoscope.core_nodes._checks import sizes_in
from nodoscope.core_nodes._networks import Detector, Found, Network, shared
from nodoscope.core_nodes._objects import described
from nodoscope.core_nodes._scale import new_length
from nodoscope.core_nodes._sight import Eyes, factors, say_how_small
from nodoscope.core_nodes._tiles import once
from nodoscope_sdk import (
    Advanced,
    Choices,
    Classes,
    Context,
    Image,
    Label,
    Model,
    Models,
    Number,
    Objects,
    OnCard,
    Slider,
    node,
)

LESS = 0.5  # times the lowest score: what has even less isn't worth a look
SAME = 0.5  # of the joint area. A less sure box that shares more with a better one is hardly ever another object


class Detected(NamedTuple):
    objects: Objects
    unsure: Annotated[Objects, Label("Less sure")]


@node(
    id="core.detect_objects",
    version="1.0.0",
    name="Detect objects",
    category="Detect",
    at_once=2,
    method=(
        "Objects were detected with the model {model}. Those with a score of at least {score} were kept.",
        "Only these classes were used: {kinds}.",
    ),
)
def detect_objects(
    ctx: Context,
    image: Image,
    model: Annotated[Model, Models("detect")],
    kinds: Annotated[list[str] | None, Label("Only these"), Classes("model")] = None,
    score: Annotated[
        float | None, Label("Lowest score"), Number(min=0, max=1, step=0.05), OnCard("model", "score")
    ] = None,
    look: Annotated[
        Literal["auto", "whole", "parts"],
        Label("Look at"),
        Choices(auto="What suits the model", whole="The whole image at once", parts="One part after the other"),
        Advanced,
    ] = "auto",
    smaller: Annotated[float | None, Label("Make the image smaller by"), Number(min=0.25, step=0.5), Advanced] = None,
    overlap: Annotated[int, Label("Overlap of the parts"), Slider(5, 50, 5, unit="pct"), Advanced] = 25,
    same: Annotated[
        float | None, Label("Same object from"), Number(min=0, max=1, step=0.05), OnCard("model", "overlap"), Advanced
    ] = None,
    unit: Annotated[
        Literal["auto", "nm", "um", "mm", "cm", "m"],
        Label("Sizes in"),
        Choices(auto="As the pixel size", nm="nm", um="µm", mm="mm", cm="cm", m="m"),
        Advanced,
    ] = "auto",
) -> Detected:
    """Find objects with a trained model, such as trees, animals or cars. Each gets a box, a class and a score.

    The score says how sure the model is, from 0 to 1. **Check some images by hand**, because a model can be sure and
    wrong, most of all if your images differ from those with which it was trained. Compare with ground truth and Compare
    with manual counts say how good the numbers are. Fit to counts by hand finds the score that suits your images.

    A large image is looked at in parts that overlap, with pixels as large as in the training. Every object counts once,
    also if two parts show it.

    - **Less sure**: what has a lower score, down to half of the lowest one. It doesn't count. Fit to counts by hand
      takes some of it if objects are missing, and Draw objects shows it

    Args:
        model: What it finds, and who may use it, is on its card.
        kinds: Empty means everything that the model knows
        score: Objects with a lower one don't count. Empty means what is written on the card of the model
        look: Parts show small objects. The whole image at once is faster, and shows objects that fill most of it
        smaller: For parts. 2 means half as wide and high. Empty means that its pixels become as large as those with
            which the model was trained, if both sizes are known
        overlap: Objects that are larger than this are cut in every part, and have to be put together again.
        same: If two boxes of a class share more than this of their joint area, only the better one counts. Empty means
            what is written on the card of the model
        unit: For the width and height of the boxes
    """
    pixel = sizes_in(unit, image.pixel_size)
    card = model.card
    score = card["score"] if score is None else score
    same = card["overlap"] if same is None else same
    detector = Detector(Network(ctx, model), model, kinds or [], score, same, LESS * score)
    in_parts = look == "parts" or (look == "auto" and card["looks_at"] == "tiles")
    if in_parts:
        by = (smaller, smaller) if smaller else factors(ctx, image, model)
        found = _in_parts(ctx, image, Eyes(ctx, image, model), detector, by, overlap, score)
    else:
        found = _at_once(ctx, image, Eyes(ctx, image, model), detector)
    if detector.full:
        ctx.warn(
            f"{model.name} can't find more than {detector.full} objects at once, and in {image.name} it was close to "
            "that, so some may be missing. "
            + ("Make the image less small." if in_parts else "Look at one part after the other.")
        )
    found = found.where(np.lexsort((found.boxes[:, 0], found.boxes[:, 1])))
    sure = found.scores >= score
    if not sure.any():
        ctx.log(f"{model.name} has found nothing in {image.name}.")

    def objects(some: Found) -> Objects:
        kinds = [model.classes[kind] for kind in some.kinds]
        return Objects(described(some.boxes, some.shapes, kinds, some.scores, pixel), image, some.shapes)

    return Detected(objects(found.where(sure)), objects(found.where(~sure & ~_on_better_ones(found))))


def _on_better_ones(found: Found) -> np.ndarray:
    """Which boxes cover nearly the same place as one with a better score? Networks often draw an object twice."""
    boxes = shapely.box(*found.boxes.T)
    one, other = shapely.STRtree(boxes).query(boxes, predicate="intersects")
    pairs = found.scores[other] > found.scores[one]
    one, other = one[pairs], other[pairs]
    covers = np.zeros(len(boxes), bool)
    covers[one[shared(found.boxes[one], found.boxes[other]) > SAME]] = True
    return covers


def _at_once(ctx: Context, image: Image, eyes: Eyes, detector: Detector) -> Found:
    seen = eyes.whole(ctx, image)
    by = image.width / seen.width, image.height / seen.height
    say_how_small(ctx, image, by)
    ctx.progress(0, 1, "Looking at the image")
    return _larger(seen.only(detector(seen.picture)), by)


def _in_parts(
    ctx: Context, image: Image, eyes: Eyes, detector: Detector, by: tuple[float, float], overlap: int, sure: float
) -> Found:
    every = [(tile, seen.only(detector(seen.picture))) for tile, seen in eyes.parts(ctx, image, by, overlap)]
    width, height = new_length(image.width, by[0]), new_length(image.height, by[1])
    found, joined, largest = once(every, width, height, detector.overlap, sure)
    if joined:
        needed, one = math.ceil(largest / min(eyes.width, eyes.height) * 20) * 5, joined == 1
        advice = f"With an overlap of {needed} %" if needed <= 50 else "If you make the image smaller"
        ctx.warn(
            f"{joined:,} {'object is' if one else 'objects are'} larger than the overlap of the parts, so "
            f"{'it was' if one else 'they were'} put together from pieces. {advice}, a part can show "
            f"{'it' if one else 'each of them'} whole."
        )
    return _larger(found, by)


def _larger(found: Found, by: tuple[float, float]) -> Found:
    """From the pixels that the network got to those of the image."""
    shapes = found.shapes
    if shapes is not None:
        shapes = shapely.transform(shapes, lambda points: points * by)
    return found._replace(boxes=found.boxes * np.tile(by, 2), shapes=shapes)
