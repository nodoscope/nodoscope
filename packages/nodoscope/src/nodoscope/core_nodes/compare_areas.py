from __future__ import annotations

from contextlib import closing
from typing import Annotated, Any, NamedTuple

import numpy as np

from nodoscope.core_nodes._areas import windows
from nodoscope.core_nodes._checks import as_large_as_truth, with_truth
from nodoscope_sdk import Collection, Context, Label, Labels, Table, node


class Compared(NamedTuple):
    images: Annotated[Table, Label("Per image")]
    summary: Table


@node(
    id="core.compare_areas",
    version="1.0.0",
    name="Compare areas",
    category="Check",
    method=("The areas were compared pixel by pixel with those that a person had marked.",),
)
def compare_areas(ctx: Context, found: Collection[Labels], truth: Collection[Labels]) -> Compared:
    """Compare an area that was found, such as plants or a disease, with the area that a person marked.

    Use it if the cover is what you want to know. How the area is divided into objects makes no difference here. To
    check a count, use Compare with ground truth.

    - **found_pct** and **truth_pct**: the cover as the computer found it, and as the person marked it. The summary has
      the means of all images
    - **cover_error**: by how many percentage points the cover of an image is off on average. Half of the images are
      closer than **median_error**
    - **cover_bias**: the same with a sign. Below zero means too little. It can be 0 although every image is wrong
    - **overlap**: what both have marked, as a share of what at least one has marked (IoU). 1 means that every pixel
      agrees. Too much in one place and too little in another make it low, but not the error of the cover
    - **precision**: which share of the found area is right. **recall**: which share of the real area was found

    Images are matched by name. Choose the settings with some images, and report the result for others. Otherwise it
    looks better than it is.

    Args:
        found: For example the result of Threshold on a colour index
        truth: Areas marked by hand, from Load labels
    """
    truth = with_truth(ctx, found, truth)
    rows, counts = [], []
    for item, labels in ctx.each(found.items(), total=len(found)):
        if item not in truth:
            continue
        as_large_as_truth(item, labels.info, truth[item].info)
        marked, real, both = counted = _count(labels, truth[item])
        seen = labels.info.valid_pixels or labels.width * labels.height
        cover = {"found_pct": 100 * marked / seen, "truth_pct": 100 * real / seen}
        rows.append(
            {"item": item, **cover, "difference_pct": cover["found_pct"] - cover["truth_pct"]}
            | _agreement(marked, real, both, "overlap")
        )
        counts.append(counted)
    errors = np.array([row["difference_pct"] for row in rows])
    summary: dict[str, Any] = {"images": len(rows)}
    summary |= {name: float(np.mean([row[name] for row in rows])) for name in ("found_pct", "truth_pct")}
    summary |= {
        "cover_error_pct": float(np.abs(errors).mean()),
        "median_error_pct": float(np.median(np.abs(errors))),
        "cover_bias_pct": float(errors.mean()),
        "mean_overlap": float(np.mean([row["overlap"] for row in rows])),
    }
    summary |= _agreement(*np.sum(counts, axis=0).tolist(), "total_overlap")
    images = Table({name: [row[name] for row in rows] for name in rows[0]})
    return Compared(images, Table({name: [value] for name, value in summary.items()}))


def _count(found: Labels, truth: Labels) -> tuple[int, int, int]:
    """Pixels that are marked in the result, in the ground truth, and in both."""
    total = np.zeros(3, "int64")
    with closing(found.again()) as found, closing(truth.again()) as truth:
        for window in windows(found):
            one, other = (labels.read(window) > 0 for labels in (found, truth))
            total += [np.count_nonzero(each) for each in (one, other, one & other)]
    return tuple(total.tolist())


def _agreement(found: int, truth: int, both: int, overlap: str) -> dict[str, float | None]:
    """Nothing found where nothing is means that all pixels agree."""
    either = found + truth - both
    return {
        overlap: both / either if either else 1.0,
        "precision": both / found if found else None,
        "recall": both / truth if truth else None,
    }
