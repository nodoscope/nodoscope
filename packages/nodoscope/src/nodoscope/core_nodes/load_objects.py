from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterator
from typing import Annotated, Literal

import numpy as np
import pyarrow as pa
import shapely

from nodoscope.core_nodes import _marked, _regions
from nodoscope.core_nodes._checks import several, sizes_in
from nodoscope.core_nodes._marked import Marked
from nodoscope.core_nodes._match import image_key, key_of, written
from nodoscope.core_nodes._objects import described
from nodoscope_sdk import (
    Advanced,
    Choices,
    Collection,
    Context,
    Expand,
    File,
    Image,
    Label,
    NodeError,
    Objects,
    Picker,
    node,
)

POINT = 0  # the number that shapely gives it


@node(
    id="core.load_objects",
    version="1.0.0",
    name="Load objects",
    category="Input",
    method=(
        "Marks that people had made in another program were loaded.",
        "Only these classes were used: {kinds}.",
    ),
)
def load_objects(
    ctx: Context,
    images: Collection[Image],
    files: Annotated[Collection[File], Label("Files"), Picker(*_marked.ENDINGS, many=True)],
    kinds: Annotated[str, Label("Only these")] = "",
    classes: Annotated[str, Label("Names of the classes"), Advanced] = "",
    unit: Annotated[
        Literal["auto", "nm", "um", "mm", "cm", "m"],
        Label("Sizes in"),
        Choices(auto="As the pixel size", nm="nm", um="µm", mm="mm", cm="cm", m="m"),
        Advanced,
    ] = "auto",
) -> Expand[Objects]:
    """Open objects that people marked in another program, as boxes, outlines or points.

    Connect them to Compare with ground truth, and you see how good a model is.

    Programs for marking write files of these kinds: COCO, YOLO, Pascal VOC, LabelMe, GeoJSON or other map files, and
    tables with one row per object. One file can be about all images, or each image has a file of its own.

    Files and images belong together by name: photo_01.txt is about photo_01.jpg. A file can also name its images. The
    objects in a map file belong to every map that shows them. Images without a file are left out, because nobody knows
    what is on them. A file that is empty says that there is nothing.

    Args:
        images: Those on which the objects were marked
        files: For YOLO, choose classes.txt as well
        kinds: Names of classes with commas between them. Empty means everything that was marked
        classes: Only for YOLO without classes.txt. All names in the order of their numbers, with commas between them
        unit: For the width and height of the boxes
    """
    names = [name.strip() for name in classes.split(",") if name.strip()]
    texts = {}
    for item, file in files.items():
        found = _marked.names_in(file.path)
        if found is None:
            texts[item] = file
        else:
            names = names or found
    if not texts:
        raise NodeError("Only the names of the classes are chosen.", hint="Choose the files with the objects as well.")

    finder = _Finder(images)
    marked: dict[str, Marked] = {}
    sources: dict[str, str] = {}
    strangers: list[str] = []
    for item, file in ctx.each(texts.items(), total=len(texts), text="Reading"):
        content = _marked.read(ctx, file.path, finder.names, names)
        if isinstance(content, _regions.Drawn):
            pairs = [*_on_maps(ctx, content, file, finder.find(item), images)]
            strangers += [] if pairs else [file.name]
        else:
            own = finder.find(item) if len(content) == 1 else None  # the name of the file
            pairs = [(own or finder.find(each.image), each) for each in content]
            strangers += [each.image or file.name for found, each in pairs if not found]
        for found, each in pairs:
            if found is None:
                continue
            if found in marked:
                raise NodeError(
                    f"{found} is in more than one file: {sources[found]} and {file.name}.",
                    hint="Choose one of them, or the same objects would count twice.",
                )
            marked[found], sources[found] = each, file.name
    if not marked:
        raise NodeError(
            f"No file says what is on {written(images)}.",
            hint=f"The files are about {written(strangers)}. Files and images belong together by name.",
        )
    if lacking := [item for item in images if item not in marked]:
        ctx.log(f"No file says what is on {written(lacking)}, so nothing is loaded there.")
    if strangers:
        ctx.log(f"Marked, but not among the images: {written(strangers)}.")

    marked = _only(ctx, _in_pixels(ctx, marked, images), kinds)
    return _tables(marked, images, unit)


class _Finder:
    """Finds an image by what a file calls it, with or without its folder and its ending."""

    def __init__(self, images: Collection[Image]) -> None:
        self.names = [*images, *(image.name for image in images.values())]
        self._items: dict[tuple | None, dict[str, None]] = defaultdict(dict)
        for item, image in images.items():
            for name in (item, image.name):
                self._items[image_key(name)][item] = None

    def find(self, name: str) -> str | None:
        items = list(self._items.get(image_key(name), {})) if name else []
        if len(items) > 1:  # images from several folders
            path = _path(name)
            items = [item for item in items if path[-len(_path(item)) :] == _path(item)]
            if len(items) != 1:
                raise NodeError(
                    f"Several images are called {name}.", hint="Load the images of one folder, or rename some of them."
                )
        return items[0] if items else None


def _path(name: str) -> list[tuple | None]:
    *folders, last = re.split(r"[\\/]", name)
    return [*map(key_of, folders), image_key(last)]


def _on_maps(
    ctx: Context, drawn: _regions.Drawn, file: File, own: str | None, images: Collection[Image]
) -> Iterator[tuple[str, Marked]]:
    """The objects of a map file, for every image that shows some of them. `own`: the file belongs to this one."""
    classes = _marked.classes_of(drawn.columns) or [None] * len(drawn.shapes)
    for item in [own] if own else [item for item, image in images.items() if image.info.transform]:
        image = images[item]
        shapes, said = _regions.in_pixels(drawn, image.info, file.path, image.name)
        if said:
            ctx.warn(said)
        here = _middle_inside(shapes, image)  # each object belongs to one of several images side by side
        if own and not here.any():
            raise NodeError(
                f"{file.name} has {several(len(shapes), 'object', 'objects')}, but none on {image.name}.",
                hint="Were they marked on this image? If so, a projection may be wrong.",
            )
        if here.any():
            yield item, Marked(item, shapes[here], [classes[row] for row in np.flatnonzero(here)])


def _middle_inside(shapes: np.ndarray, image: Image) -> np.ndarray:
    middle = shapely.centroid(shapes)
    x, y = shapely.get_x(middle), shapely.get_y(middle)
    return (x >= 0) & (x <= image.width) & (y >= 0) & (y <= image.height)


def _in_pixels(ctx: Context, marked: dict[str, Marked], images: Collection[Image]) -> dict[str, Marked]:
    """The places on these images, although people often mark on smaller copies. Without what has no size."""
    placed, copies, empty, other = {}, [], 0, 0
    for item, each in marked.items():
        image, shapes = images[item], each.shapes
        if each.size:
            by = image.width / each.size[0], image.height / each.size[1]
            if each.size != (1, 1) and not math.isclose(*by, rel_tol=0.01):
                raise NodeError(
                    f"{image.name} has {image.width} x {image.height} pixels, but its objects were marked on an image "
                    f"of {each.size[0]:.0f} x {each.size[1]:.0f}. So nobody knows where they are on it.",
                    hint="Load the images on which they were marked.",
                )
            if by != (1, 1):
                shapes = shapely.transform(shapes, lambda points, by=by: points * by)
                copies += [item] if each.size != (1, 1) else []
        kept = (shapely.area(shapes) > 0) | (shapely.get_type_id(shapes) == POINT)
        if (kept & ~_middle_inside(shapes, image)).any():
            ctx.warn(f"Some objects are beyond the edge of {image.name}. Were they marked on this image?")
        rows = np.flatnonzero(kept)
        scores = None if each.scores is None else [each.scores[row] for row in rows]
        placed[item] = each._replace(shapes=shapes[rows], classes=[each.classes[row] for row in rows], scores=scores)
        empty += len(shapes) - len(rows)
        other += each.left_out
    if copies:
        ctx.log(
            f"The objects of {written(copies)} were marked on a copy of another size, so their places were converted."
        )
    if empty:
        ctx.warn(f"Left out: {several(empty, 'object', 'objects')} without an area, perhaps from a wrong click.")
    if other:
        marks = several(other, "mark that is a line, or", "marks that are lines, or")
        ctx.log(f"Left out: {marks} an area around many objects at once.")
    return placed


def _only(ctx: Context, marked: dict[str, Marked], kinds: str) -> dict[str, Marked]:
    """Those of the classes that the user wants."""
    wanted = {key_of(name): name.strip() for name in kinds.split(",")}
    wanted.pop(None, None)
    if not wanted:
        return marked
    known = {key_of(name): name for each in marked.values() for name in each.classes if name}
    if unknown := [name for key, name in wanted.items() if key not in known]:
        ctx.warn(f"Nothing is marked as {written(unknown)}. The files hold {written(known.values())}.")
    found = {}
    for item, each in marked.items():
        rows = [row for row, name in enumerate(each.classes) if key_of(name) in wanted]
        scores = None if each.scores is None else [each.scores[row] for row in rows]
        found[item] = each._replace(
            shapes=each.shapes[rows], classes=[each.classes[row] for row in rows], scores=scores
        )
    return found


def _tables(marked: dict[str, Marked], images: Collection[Image], unit: str) -> dict[str, Objects]:
    """The same columns for all images, whatever is on them."""
    every = np.concatenate([each.shapes for each in marked.values()])
    dots = shapely.get_type_id(every) == POINT
    if dots.any() and not dots.all():
        raise NodeError(
            "Some objects are only points, and others have a size, so they can't be used together.",
            hint="Write the names of some classes under Only these.",
        )
    # An outline has less area than the box around it.
    outlined = bool((shapely.area(every) < 0.999 * shapely.area(shapely.box(*shapely.bounds(every).T))).any())
    named = any(name for each in marked.values() for name in each.classes)
    scored = len(every) and all(each.scores is not None for each in marked.values() if len(each.shapes))
    found = {}
    for item, each in marked.items():
        image, shapes = images[item], each.shapes
        scores = np.array(each.scores or [], float) if scored else None
        classes = each.classes if named else None
        if dots.any():
            x, y = shapely.get_x(shapes), shapely.get_y(shapes)
            columns = {"object": np.arange(1, len(x) + 1), "x": x, "y": y}
            columns |= {"class": pa.array(classes, pa.string())} if named else {}
            found[item] = Objects(columns | ({"score": scores} if scored else {}), image, shapes)
            continue
        shapes = shapes if outlined else None
        boxes, pixel = shapely.bounds(each.shapes).reshape(-1, 4), sizes_in(unit, image.pixel_size)
        found[item] = Objects(described(boxes, shapes, classes, scores, pixel), image, shapes)
    return found
