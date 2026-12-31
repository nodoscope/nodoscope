from __future__ import annotations

from typing import Annotated, Any, NamedTuple

import numpy as np
import pyarrow as pa
import shapely
from scipy.sparse import csr_array
from scipy.sparse.csgraph import maximum_bipartite_matching

from nodoscope.core_nodes._checks import as_large_as_truth, with_truth
from nodoscope.core_nodes._match import key_of, written
from nodoscope_sdk import Collection, Context, Expand, Label, NodeError, Objects, Slider, Table, node
from nodoscope_sdk.rows import BOX, SHAPE

LEVELS = [level / 100 for level in range(50, 100, 5)]  # for the average F1: 0.50, 0.55, ... 0.95
POINT = 0  # the number that shapely gives it


class Compared(NamedTuple):
    objects: Expand[Objects]
    images: Annotated[Table, Label("Per image")]
    summary: Table
    classes: Annotated[Table, Label("Per class")]


@node(
    id="core.compare_objects",
    version="1.1.0",
    name="Compare with ground truth",
    category="Check",
    cite=("10.1002/cyto.a.23863",),
    method=(
        "The result was compared with objects that a person had marked. An object counted as right if both covered "
        "more than the share {overlap} of their joint area (intersection over union).",
    ),
)
def compare_objects(
    ctx: Context,
    found: Collection[Objects],
    truth: Collection[Objects] | None = None,
    overlap: Annotated[float, Slider(0.05, 0.95, 0.05)] = 0.5,
    same_class: bool = True,
) -> Compared:
    """Compare the found objects with those that a person marked, and see how good the result is.

    - **truth**: how many objects a person marked, and **found**: how many the computer found. **matched** are in both,
      **missed** only in the first, and **extra** only in the second
    - **precision**: which share of the found objects is real
    - **recall**: which share of the real objects was found
    - **f1**: both in one number. **average_f1** also asks for exact outlines: it is the mean of ten F1 scores, with an
      overlap of more than 0.50, 0.55, up to 0.95
    - **count_error**: by how many objects the count of an image is off on average, also as a share of the mean count
    - **count_bias**: the same with a sign. Below zero means too few. It can be 0 although every image is wrong
    - **overlap**: how much two objects had to overlap to be the same, as set below. **mean_overlap** is how much those
      that are in both overlap on average

    **Points are enough.** Click on every object in Count by hand, and connect the points as ground truth. An object is
    right if a point is on it. If only parts of a map are marked, add Crop to regions, so that each part is an image of
    its own. Otherwise everything that was found outside of them counts as wrong.

    Images are matched by name. Those without ground truth are left out, and their objects are marked as not checked.
    Without any ground truth the workflow goes on, and says that nothing was checked. Choose the settings with some
    images, and report the result for others. Otherwise it looks better than it is.

    Args:
        truth: Objects marked by hand, such as those of Load objects, or points
        overlap: Two objects are the same if more than this share of their joint area is covered by both (IoU). Not for
            points
        same_class: Two objects are only the same if their classes have the same name, if both sides name them
    """
    truth = with_truth(ctx, found, truth)
    points = _points(found, truth)
    classes = _shared(ctx, found, truth) if same_class else {}
    counts = np.zeros((3, len(classes) + 1), int)  # for each class: marked, found, matched. The last one has no name
    marked: dict[str, Objects] = {}
    rows, scores = [], []
    for item, objects in ctx.each(found.items(), total=len(found)):
        if item not in truth:
            marked[item] = objects.with_columns({"result": pa.array(["not checked"] * len(objects), pa.string())})
            continue
        real = truth[item]
        as_large_as_truth(item, objects.raster, real.raster)
        kinds = _numbers(objects, classes), _numbers(real, classes)
        pairs, shares = (_hit if points else _overlapping)(objects, real, *kinds)
        same = np.isnan(shares) | (shares > overlap)
        marked[item] = _marked(objects, real, pairs[:, same], shares[same])
        for count, own in zip(counts, (kinds[1], kinds[0], kinds[0][pairs[0, same]]), strict=True):
            np.add.at(count, own, 1)
        total = len(objects) + len(real)
        scores.append([2 * int((shares > level).sum()) / total if total else np.nan for level in LEVELS])
        rows.append(
            {"item": item}
            | _scores(len(real), len(objects), int(same.sum()))
            | {
                "average_f1": float(np.mean(scores[-1])) if total and not points else None,
                "mean_overlap": float(shares[same].mean()) if same.any() and not points else None,
                "count_difference": len(objects) - len(real),
            }
        )
    errors = np.array([row["count_difference"] for row in rows])
    scored = [score for score in scores if np.isfinite(score[0])]
    summary = {"images": len(rows)} | _scores(
        *(sum(row[name] for row in rows) for name in ("truth", "found", "matched"))
    )
    summary |= {
        "average_f1": float(np.mean(scored)) if scored and not points else None,
        "count_error": float(np.abs(errors).mean()) if rows else None,
        "count_error_pct": 100 * float(np.abs(errors).sum()) / summary["truth"] if summary["truth"] else None,
        "count_bias": float(errors.mean()) if rows else None,
        "overlap": None if points else overlap,
    }
    images = Table({name: [row[name] for row in rows] for name in (rows[0] if rows else ["item"])})
    order = np.lexsort((-counts[1], -counts[0]))  # those with the most objects first
    names = [*classes.values(), None if classes else "all"]
    per_class = [{"class": names[at]} | _scores(*counts[:, at].tolist()) for at in order if counts[:, at].any()]
    per_class = Table({name: [row[name] for row in per_class] for name in ("class", *_scores(0, 0, 0))})
    return Compared(marked, images, Table({name: [value] for name, value in summary.items()}), per_class)


def _scores(truth: int, found: int, matched: int) -> dict[str, Any]:
    return {
        "truth": truth,
        "found": found,
        "matched": matched,
        "missed": truth - matched,
        "extra": found - matched,
        "precision": matched / found if found else None,
        "recall": matched / truth if truth else None,
        "f1": 2 * matched / (found + truth) if found + truth else None,
    }


# --- classes ---


def _names(tables: Collection[Objects]) -> dict[Any, str]:
    """The classes by their keys, because "Maize plant" and "maize_plant" are the same."""
    names: dict[Any, str] = {}
    for table in tables.values():
        for name in dict.fromkeys(table["class"].tolist()) if "class" in table else ():
            if key := key_of(name):
                names.setdefault(key, name)
    return names


def _numbers(objects: Objects, classes: dict[Any, str]) -> np.ndarray:
    """The number of the class of each object. Those without a class have the last one, and so has everything if classes
    don't count."""
    numbers = {key: number for number, key in enumerate(classes)}
    names = objects["class"].tolist() if classes and "class" in objects else [None] * len(objects)
    return np.array([numbers.get(key_of(name), len(classes)) for name in names], int)


def _shared(ctx: Context, found: Collection[Objects], truth: Collection[Objects]) -> dict[Any, str]:
    """All classes, if both sides name them and in the same way."""
    one, other = _names(found), _names(truth)
    if not one or not other:
        return {}
    if one.keys().isdisjoint(other):
        said = ctx.log if len(one) == len(other) == 1 else ctx.warn
        said(
            f"The classes have different names, so they weren't compared: {written(one.values())} in the result, and "
            f"{written(other.values())} in the ground truth."
        )
        return {}
    if never := [name for key, name in other.items() if key not in one]:
        ctx.log(
            f"Never found: {written(never)}. They count as missed. If nobody looked for them, leave them out with Only "
            "these in Load objects."
        )
    return other | one


# --- which objects belong together ---


def _points(found: Collection[Objects], truth: Collection[Objects]) -> bool:
    """Does one side say no more than where the middle of each object is?"""

    def only_points(tables: Collection[Objects]) -> bool:
        shapes = [table.shapes for table in tables.values() if len(table) and SHAPE in table]
        return bool(shapes) and all((shapely.get_type_id(each) == POINT).all() for each in shapes)

    sides = [only_points(each) for each in (found, truth)]
    if all(sides):
        raise NodeError(
            "Both sides are only points, so nobody knows how large the objects are.",
            hint="Use Compare with manual counts.",
        )
    return any(sides)


def _hit(found: Objects, truth: Objects, kinds: np.ndarray, others: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Row numbers of points and the objects on which they are, so that as many as possible have a partner."""
    if not len(found) or not len(truth):
        return np.zeros((2, 0), "int64"), np.zeros(0)
    rows, partners = shapely.STRtree(truth.shapes).query(found.shapes, predicate="intersects")
    rows, partners = (each[kinds[rows] == others[partners]] for each in (rows, partners))
    graph = csr_array((np.ones(len(rows), bool), (rows, partners)), shape=(len(found), len(truth)))
    partner = maximum_bipartite_matching(graph, perm_type="column")
    rows = np.flatnonzero(partner >= 0)
    return np.stack([rows, partner[rows]]), np.full(len(rows), np.nan)


def _overlapping(
    found: Objects, truth: Objects, kinds: np.ndarray, others: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Row numbers of the objects that belong together, and how much they overlap. The best pairs first."""
    outlined = SHAPE in found and SHAPE in truth
    one, other = (objects.shapes if outlined else _boxes(objects) for objects in (found, truth))
    if not len(one) or not len(other):
        return np.zeros((2, 0), "int64"), np.zeros(0)
    rows, partners = shapely.STRtree(other).query(one, predicate="intersects")
    rows, partners = (each[kinds[rows] == others[partners]] for each in (rows, partners))
    shared = shapely.area(shapely.intersection(one[rows], other[partners]))
    shares = shared / (shapely.area(one)[rows] + shapely.area(other)[partners] - shared)
    pairs, used = [], (set(), set())
    for at in np.lexsort((partners, rows, -shares)):
        if shares[at] > 0 and rows[at] not in used[0] and partners[at] not in used[1]:
            pairs.append(at)
            used[0].add(rows[at])
            used[1].add(partners[at])
    return np.stack([rows[pairs], partners[pairs]]), shares[pairs]


def _boxes(objects: Objects) -> np.ndarray:
    """If one side has only boxes, boxes are compared with boxes."""
    if all(side in objects for side in BOX):
        return shapely.box(*(objects[side] for side in BOX))
    return shapely.box(*shapely.bounds(objects.shapes).T) if len(objects) else np.zeros(0, object)


def _marked(found: Objects, truth: Objects, pairs: np.ndarray, shares: np.ndarray) -> Objects:
    """The found objects and those that were missed, each with its result."""
    result = np.full(len(found), "extra", object)
    partner, share = np.full(len(found), None, object), np.full(len(found), np.nan)
    result[pairs[0]], share[pairs[0]] = "matched", shares
    if "object" in truth:
        partner[pairs[0]] = truth["object"][pairs[1]]
    missed = np.ones(len(truth), bool)
    missed[pairs[1]] = False
    rest = truth.where(missed)
    known = [name for name in rest.names if name in found and name not in ("object", "score")]
    more = {name: rest.table.column(name) for name in known}
    more |= {"result": pa.array(["missed"] * len(rest), pa.string())}
    if "object" in truth:
        more["truth"] = rest.table.column("object")
    first = found.with_columns(
        {
            "result": pa.array(result.tolist(), pa.string()),
            "truth": pa.array(partner.tolist(), pa.int64()),
            "overlap": share,
        }
    )
    table = pa.concat_tables([first.table, pa.table(more)], promote_options="permissive")
    return Objects(table, found.raster, name=found.name)
