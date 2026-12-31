from __future__ import annotations

import math
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Annotated, Literal

import numpy as np

from nodoscope.core_nodes._areas import THREADS, Opened, areas_of_classes, smallest_type
from nodoscope.core_nodes._networks import Network, wanted
from nodoscope.core_nodes._pixels import Answer, Sorter
from nodoscope.core_nodes._scale import new_length
from nodoscope.core_nodes._sight import Eyes, factors, say_how_small
from nodoscope_sdk import (
    Advanced,
    Choices,
    Classes,
    Context,
    Image,
    Label,
    Labels,
    Model,
    Models,
    Number,
    OnCard,
    Slider,
    node,
)
from nodoscope_sdk.raster import Window

BLOCK = 512  # pixels of the image that are sorted at once. The blocks of the files that we write are as large


@node(
    id="core.segment_with_model",
    version="1.0.0",
    name="Segment with a model",
    category="Segment",
    at_once=2,
    method=(
        "Each pixel was classified with the model {model}.",
        "[score!=0] Pixels with a score below {score} were left out.",
        "Only these classes were used: {kinds}.",
    ),
)
def segment_with_model(
    ctx: Context,
    image: Image,
    model: Annotated[Model, Models("segment")],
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
) -> Labels:
    """Mark what each pixel is with a trained model, for example crop, weed or soil.

    Pixels of one class that touch each other become an object. So the result can be used like that of Threshold: Clean
    up removes specks, Split touching objects separates crowns or seeds, and Measure objects gives the size and class of
    each. **Measure cover gives the share of each class**, for the whole image or for each plot.

    **Check some images by hand**, because a model can be sure and wrong, most of all if your images differ from those
    with which it was trained. Compare areas says how good the result is.

    A large image is looked at in parts that overlap, with pixels as large as in the training. Of each part, only the
    middle counts, because at its edge the model doesn't see what is around a pixel.

    Args:
        model: What it knows, and who may use it, is on its card.
        kinds: Empty means everything that the model knows. What the pixels are doesn't depend on this choice.
        score: Pixels with a lower one belong to nothing. 0 means that the most likely class always counts. Empty means
            what is written on the card of the model
        look: Parts show small things. The whole image at once is faster, and shows things that fill most of it
        smaller: For parts. 2 means half as wide and high. Empty means that its pixels become as large as those with
            which the model was trained, if both sizes are known
        overlap: More of it helps if you can see the edges of the parts in the result.
    """
    names = wanted(model, kinds)
    number = np.array([names.index(name) + 1 if name in names else 0 for name in model.classes], "uint16")
    score = model.card["score"] if score is None else score
    sorter, eyes = Sorter(Network(ctx, model), model), Eyes(ctx, image, model)
    in_parts = look == "parts" or (look == "auto" and model.card["looks_at"] == "tiles")
    by = (smaller, smaller) if smaller else factors(ctx, image, model) if in_parts else (1, 1)

    def answers() -> Iterator[tuple[Answer, Window, tuple[float, float], tuple[int, int]]]:
        """What the network says, for which pixels of the image, how large its own pixels are, and where they begin."""
        if in_parts:
            size = new_length(image.width, by[0]), new_length(image.height, by[1])
            for tile, seen in eyes.parts(ctx, image, by, overlap):
                yield sorter(seen), _own_pixels(tile.core, by, size, image), by, (tile.left, tile.top)
        else:
            seen = eyes.whole(ctx, image)
            times = image.width / seen.width, image.height / seen.height
            say_how_small(ctx, image, times)
            ctx.progress(0, 1, "Looking at the image")
            yield sorter(seen), (0, 0, image.width, image.height), times, (0, 0)

    with (
        closing(Opened(image)) as images,
        ThreadPoolExecutor(max(1, min(THREADS, ctx.threads))) as pool,
        Labels.writer(like=image, dtype=smallest_type(len(names)), bands=1) as out,
    ):
        for answer, window, times, begin in answers():

            def sort(block: Window, answer=answer, times=times, begin=begin) -> tuple[Window, np.ndarray]:
                x, y = (
                    (np.arange(first, first + count) + 0.5) / each - start
                    for first, count, each, start in zip(block[:2], block[2:], times, begin, strict=True)
                )
                kind, sure = answer.best(x, y, sure=score > 0)
                found = number[kind]
                if sure is not None:
                    found[sure < score] = 0
                if image.masked and found.any():
                    found[~images().valid(block)] = 0
                return block, found

            for block, found in pool.map(sort, _blocks(window)):
                out.write(block, found)
    sorted_pixels = out.result
    labels = areas_of_classes(ctx, sorted_pixels, names)
    sorted_pixels.path.unlink()  # nobody needs it any more, and the results of a node are kept
    if not labels.info.objects:
        ctx.log(f"{model.name} has found nothing in {image.name}.")
    return labels


def _own_pixels(core: Window, by: tuple[float, float], size: tuple[int, int], image: Image) -> Window:
    """Those pixels of the image that have their middle in the core of a part, which is given in larger pixels."""
    spans = []
    for first, count, each, whole, length in zip(
        core[:2], core[2:], by, size, (image.width, image.height), strict=True
    ):
        begin = math.ceil(first * each - 0.5)
        end = length if first + count == whole else min(length, math.ceil((first + count) * each - 0.5))
        spans.append((max(0, begin), end - max(0, begin)))
    (left, wide), (top, high) = spans
    return left, top, wide, high


def _blocks(window: Window) -> list[Window]:
    left, top, wide, high = window
    across, down = (
        [(max(first, at), min(first + count, at + BLOCK)) for at in range(first // BLOCK * BLOCK, first + count, BLOCK)]
        for first, count in ((left, wide), (top, high))
    )
    return [(x0, y0, x1 - x0, y1 - y0) for y0, y1 in down for x0, x1 in across]
