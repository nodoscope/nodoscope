"""Objects that people marked in other programs: boxes, outlines or points in the files of LabelImg, CVAT, LabelMe, QGIS
and others."""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any, NamedTuple
from xml.etree import ElementTree

import numpy as np
import shapely

from nodoscope.core_nodes import _regions, _tables
from nodoscope.core_nodes._match import column_with
from nodoscope_sdk import Context, NodeError, Table

ENDINGS = tuple(dict.fromkeys((".json", ".xml", ".names", *_tables.ENDINGS, *_regions.ENDINGS)))
OF_CLASSES = ("classes.txt", "obj.names")  # what programs call the file with the names of the classes
HINT = "Export the objects as COCO, YOLO, Pascal VOC, LabelMe, CSV or GeoJSON."
BAD = (KeyError, TypeError, ValueError, IndexError, AttributeError, ElementTree.ParseError)
#: What the columns of a table are called, without signs between the letters
COLUMNS = {
    "left": ("left", "xmin", "minx", "x1", "bx", "bboxleft", "bboxxmin"),
    "top": ("top", "ymin", "miny", "y1", "by", "bboxtop", "bboxymin"),
    "right": ("right", "xmax", "maxx", "x2", "bboxright", "bboxxmax"),
    "bottom": ("bottom", "ymax", "maxy", "y2", "bboxbottom", "bboxymax"),
    "width": ("width", "w", "boxwidth", "bboxwidth", "bboxw"),
    "height": ("height", "h", "boxheight", "bboxheight", "bboxh"),
    "x": ("x", "bboxx"),
    "y": ("y", "bboxy"),
    "middle x": ("centerx", "centrex", "xcenter", "xcentre", "centroidx", "xcentroid", "cx", "xc", "xm"),
    "middle y": ("centery", "centrey", "ycenter", "ycentre", "centroidy", "ycentroid", "cy", "yc", "ym"),
    "box": ("bbox", "box"),
    "class": ("class", "classname", "label", "category", "species", "classification", "type", "name"),
    "score": ("score", "confidence", "conf", "probability"),
}


class Marked(NamedTuple):
    """The objects of one image, as a file describes them."""

    image: str  # what the file calls it. Empty: it doesn't say
    shapes: np.ndarray  # boxes, outlines or points
    classes: list[str | None]
    #: Of the image on which they were marked. (1, 1): their places are shares of its width and height
    size: tuple[float, float] | None = None
    scores: list[float] | None = None
    left_out: int = 0  # things that are no objects, such as lines


def names_in(path: Path) -> list[str] | None:
    """The names of the classes, if this is the file that holds them."""
    if path.name.lower() not in OF_CLASSES and path.suffix.lower() != ".names":
        return None
    return [line.strip() for line in _tables.decoded(path.read_bytes()).splitlines() if line.strip()]


def read(
    ctx: Context, path: Path, images: Collection[str], classes: Sequence[str] = ()
) -> list[Marked] | _regions.Drawn:
    """What a file says about each of its images, or the shapes of a map file, which can lie on any of them.

    `images`: how they may be called. `classes`: their names, for files that hold only numbers.
    """
    kind, found = path.suffix.lower(), None
    try:
        if kind == ".json":
            found = _json(json.loads(path.read_bytes()), path.name)
        elif kind == ".xml":
            found = [_voc(ElementTree.parse(path).getroot(), path.name)]  # noqa: S314 - expat stops what grows
        elif kind == ".txt":
            found = _yolo(_tables.decoded(path.read_bytes()), classes)
        if found is None and kind in _tables.ENDINGS:
            return _table(_tables.read_table(ctx, path), images)
    except BAD as error:
        raise NodeError(f"{path.name} is damaged, or holds something else than objects.", hint=HINT) from error
    return _regions.read_shapes(path, points=True) if found is None else found


# --- COCO and LabelMe ---


def _json(data: Any, file: str) -> list[Marked] | None:
    """None: it is a map."""
    if isinstance(data, dict):
        if "annotations" in data and "images" in data:
            return _coco(data)
        if "shapes" in data:
            return [_labelme(data)]
        if "type" in data:
            return None
    raise NodeError(f"{file} is a JSON file of a kind that isn't known here.", hint=HINT)


def _coco(data: dict[str, Any]) -> list[Marked]:
    names = {kind["id"]: str(kind["name"]) for kind in data.get("categories") or ()}
    things = defaultdict(list)
    for thing in data["annotations"]:
        things[thing["image_id"]].append(thing)
    found = []
    for image in data["images"]:
        every = things[image["id"]]
        own = [thing for thing in every if not thing.get("iscrowd")]  # a crowd is one area around many
        kinds = [thing.get("category_id") for thing in own]
        found.append(
            Marked(
                str(image["file_name"]),
                _regions.mended(np.array([_of_coco(thing) for thing in own], object)),
                [names.get(kind, None if kind is None else f"class {kind}") for kind in kinds],
                _size(image.get("width"), image.get("height")),
                [float(thing["score"]) for thing in own] if own and all("score" in thing for thing in own) else None,
                len(every) - len(own),
            )
        )
    return found


def _of_coco(thing: dict[str, Any]) -> shapely.Geometry:
    rings = thing.get("segmentation")
    if isinstance(rings, list) and rings and all(len(ring) >= 6 for ring in rings):
        parts = [shapely.Polygon(np.array(ring, float).reshape(-1, 2)) for ring in rings]
        return parts[0] if len(parts) == 1 else shapely.MultiPolygon(parts)
    left, top, width, height = map(float, thing["bbox"])
    return shapely.box(left, top, left + width, top + height)


def _labelme(data: dict[str, Any]) -> Marked:
    shapes, classes = [], []
    for thing in data["shapes"]:
        points = np.array(thing["points"], float).reshape(-1, 2)
        kind = thing.get("shape_type") or "polygon"
        if kind == "rectangle":
            shapes.append(shapely.box(*points.min(0), *points.max(0)))
        elif kind == "polygon" and len(points) > 2:
            shapes.append(shapely.Polygon(points))
        elif kind == "circle":
            shapes.append(shapely.Point(points[0]).buffer(math.dist(*points)))
        elif kind == "point":
            shapes.append(shapely.Point(points[0]))
        else:
            continue
        classes.append(str(thing["label"]))
    return Marked(
        str(data.get("imagePath") or ""),
        _regions.mended(np.array(shapes, object)),
        classes,
        _size(data.get("imageWidth"), data.get("imageHeight")),
        left_out=len(data["shapes"]) - len(shapes),
    )


# --- Pascal VOC and YOLO ---


def _voc(root: ElementTree.Element, file: str) -> Marked:
    if root.tag != "annotation":
        raise NodeError(f"{file} is an XML file, but not one of the kind Pascal VOC.", hint=HINT)
    boxes, classes = [], []
    for thing in root.iter("object"):
        box = thing.find("bndbox")
        if box is not None:
            boxes.append([float(box.findtext(side)) for side in ("xmin", "ymin", "xmax", "ymax")])
            classes.append((thing.findtext("name") or "").strip() or None)
    size = _size(root.findtext("size/width"), root.findtext("size/height"))
    left_out = sum(1 for _ in root.iter("object")) - len(boxes)
    return Marked(root.findtext("filename") or "", _boxes(boxes), classes, size, left_out=left_out)


def _yolo(text: str, names: Sequence[str]) -> list[Marked] | None:
    """Each line is a class and a box, or a class and the points of an outline. None: this is something else."""
    rows = [line.split() for line in text.splitlines() if line.strip()]
    if any(len(row) < 5 or not row[0].isdecimal() for row in rows):
        return None
    try:
        numbers = [np.array(row[1:], float) for row in rows]
    except ValueError:
        return None
    if any(row.min() < -0.1 or row.max() > 1.1 for row in numbers):
        return None
    shapes, scores = [], []
    for row in numbers:
        if len(row) > 5 and len(row) % 2 == 0:
            shapes.append(shapely.Polygon(row.reshape(-1, 2)))
            continue
        x, y, width, height = row[:4]
        shapes.append(shapely.box(x - width / 2, y - height / 2, x + width / 2, y + height / 2))
        scores += row[4:5].tolist()
    kinds = [int(row[0]) for row in rows]
    classes = [names[kind] if kind < len(names) else f"class {kind}" for kind in kinds]
    sure = scores if rows and len(scores) == len(rows) else None
    return [Marked("", _regions.mended(np.array(shapes, object)), classes, (1, 1), sure)]


# --- tables ---


def _table(table: Table, images: Collection[str]) -> list[Marked]:
    """One row for each object, of one image or of several."""
    known: dict[str, str] = {}
    for name in table.names:
        plain = re.sub(r"[\W_]|px$", "", name.casefold())
        for what, possible in COLUMNS.items():
            if plain in possible and (what not in known or possible.index(plain) < known[what][0]):
                known[what] = possible.index(plain), name
    columns = {what: name for what, (_, name) in known.items()}
    of_image = column_with(table, list(images), images=True)
    shapes = _of_table(table, columns)
    if shapes is None:
        raise NodeError(
            f"{table.name} doesn't say where the objects are.",
            hint=f"Call the columns left, top, right and bottom, or x and y. It has {_regions.listed(table.names)}.",
        )
    bounds = shapely.bounds(shapes)
    shares = len(bounds) and np.nanmax(bounds) <= 1  # of the width and the height
    column = columns.get("class")
    if column == of_image:  # Fiji writes the name of the image under Label
        column = None
    classes = [None] * len(table) if column is None else [_name(value) for value in table[column].tolist()]
    scores = table[columns["score"]] if "score" in columns and table[columns["score"]].dtype.kind in "uif" else None
    rows: dict[str, list[int]] = defaultdict(list)
    for row, name in enumerate(table[of_image].tolist() if of_image else [""] * len(table)):
        rows["" if name is None else str(name)].append(row)
    there = np.isfinite(bounds).all(1) & (bounds.any(1) | (shapely.get_type_id(shapes) == 0))
    found = []
    for name, own in rows.items():
        kept = [row for row in own if there[row]]  # a row without a place says that there is nothing
        found.append(
            Marked(
                name,
                shapes[kept],
                [classes[row] for row in kept],
                (1, 1) if shares else None,
                None if scores is None else scores[kept].tolist(),
            )
        )
    return found


def _of_table(table: Table, columns: dict[str, str]) -> np.ndarray | None:
    """The box or the point in each row. NaN where it has none."""

    def numbers(*names: str) -> list[np.ndarray] | None:
        found = [table[columns[name]] for name in names if name in columns]
        if len(found) < len(names) or any(values.dtype.kind not in "uif" for values in found):
            return None
        return [values.astype("float64") for values in found]

    if sides := numbers("left", "top", "right", "bottom"):
        return _boxes(np.stack(sides, 1))
    size = numbers("width", "height")
    if size and (corner := numbers("left", "top") or numbers("x", "y")):
        return _boxes(np.stack([*corner, corner[0] + size[0], corner[1] + size[1]], 1))
    middle = numbers("middle x", "middle y")
    if size and middle:
        half = size[0] / 2, size[1] / 2
        sides = middle[0] - half[0], middle[1] - half[1], middle[0] + half[0], middle[1] + half[1]
        return _boxes(np.stack(sides, 1))
    if "box" in columns:  # "[834.0, 222.0, 56.0, 36.0]", as in COCO
        written = [re.findall(r"-?\d+\.?\d*", str(value)) for value in table[columns["box"]].tolist()]
        if all(len(row) in (0, 4) for row in written):
            left, top, width, height = np.array([row or [np.nan] * 4 for row in written], float).reshape(-1, 4).T
            return _boxes(np.stack([left, top, left + width, top + height], 1))
    points = middle or numbers("x", "y")
    return shapely.points(*points) if points else None


# --- helpers ---


def _boxes(sides: Any) -> np.ndarray:
    """From left, top, right and bottom. Whoever draws from the right to the left means the same box."""
    left, top, right, bottom = np.array(sides, float).reshape(-1, 4).T
    return shapely.box(
        np.minimum(left, right), np.minimum(top, bottom), np.maximum(left, right), np.maximum(top, bottom)
    )


def _size(width: Any, height: Any) -> tuple[float, float] | None:
    width, height = float(width or 0), float(height or 0)
    return (width, height) if width > 0 and height > 0 else None


def _name(value: Any) -> str | None:
    """Of a class. QuPath writes {"name": "Tumor", "color": [200, 0, 0]}."""
    if value is None or value != value:
        return None
    text = str(int(value)) if isinstance(value, float) and value.is_integer() else str(value).strip()
    if text.startswith("{"):
        try:
            text = str(json.loads(text)["name"])
        except BAD:
            pass
    return text or None


def classes_of(columns: dict[str, np.ndarray]) -> list[str | None] | None:
    """From what a map file says about its shapes."""
    plain = {re.sub(r"[\W_]", "", name.casefold()): name for name in columns}
    # In a map, a name belongs to one tree or plot and not to a kind of them.
    chosen = next((plain[name] for name in COLUMNS["class"] if name in plain and name != "name"), None)
    return None if chosen is None else [_name(value) for value in columns[chosen].tolist()]
