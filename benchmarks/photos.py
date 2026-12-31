"""How well does a model count everyday things in photos, and from which score on should they count?

    uv run python benchmarks/photos.py <folder> [--model dfine-n]

Uses every tenth of the 5,000 test photos of COCO (https://cocodataset.org), in which people have marked 80 kinds of
things. What isn't in the folder yet is downloaded: 241 MB with all marks, and 80 MB with the photos. The model has to
be on this computer: `nodoscope model dfine-s`. It has to know the 80 classes of COCO by their names.

Runs the nodes like a user would, once and with a very low score, in about 2 minutes. Then it tries higher ones, with
and without removing doubles. Fails if the values on the card of the model find much less than the best ones, or if they
count too many or too few.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from nodoscope.contracts import ModelCard
from nodoscope.core_nodes._networks import shared, without_doubles
from nodoscope.engine.download import fetch
from nodoscope.engine.home import home
from nodoscope.engine.models import Models

COCO = "https://s3.amazonaws.com/images.cocodataset.org"
MARKS = "annotations_trainval2017.zip"
MARKS_HASH, MARKS_SIZE = "113a836d90195ee1f884e704da6304dfaaecff1f023f49b6ca93c4aaae470268", 252907541
LOWEST = 0.05
SCORES, OVERLAPS = (0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6), (1, 0.7, 0.5)
SAME = 0.5  # a box is right if it shares so much of the joint area with a marked one of its class, as usual for COCO
WORSE, COUNT = 0.02, 0.05  # than the best F1, and than the true count


def get(photo: Path) -> None:
    if not photo.exists():
        with urllib.request.urlopen(f"{COCO}/val2017/{photo.name}", timeout=60) as answer:  # noqa: S310
            content = answer.read()
        photo.write_bytes(content)


def marked(folder: Path, every: int, classes: list[str]) -> dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """For each photo: boxes, classes, and which of them stand for a crowd that nobody has counted."""
    fetch(f"{COCO}/annotations/{MARKS}", folder / MARKS, MARKS_HASH, MARKS_SIZE)
    with zipfile.ZipFile(folder / MARKS) as archive:
        marks = json.loads(archive.read("annotations/instances_val2017.json"))
    kinds = {each["id"]: classes.index(each["name"]) for each in marks["categories"]}
    names = {each["id"]: each["file_name"] for each in sorted(marks["images"], key=lambda each: each["id"])[::every]}
    lines: dict[str, list] = {name: [] for name in names.values()}
    for each in marks["annotations"]:
        if each["image_id"] in names:
            left, top, width, height = each["bbox"]
            box = left, top, left + width, top + height
            lines[names[each["image_id"]]].append((*box, kinds[each["category_id"]], each["iscrowd"]))
    (folder / "photos").mkdir(exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda name: get(folder / "photos" / name), lines))
    tables = {name: np.array(rows, float).reshape(-1, 6) for name, rows in lines.items()}
    return {name: (rows[:, :4], rows[:, 4].astype(int), rows[:, 5] > 0) for name, rows in tables.items()}


def candidates(photos: list[Path], card: ModelCard) -> dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """For each photo: boxes, classes and scores of everything that the node finds with a very low score."""
    workflow = {
        "nodoscope": 1,
        "name": "Things in photos",
        "requires": {"packs": {}, "models": {card.id: card.model_dump(mode="json")}},
        "nodes": {
            "photos": {
                "type": "core.load_images",
                "version": "1.1.0",
                "params": {"source": [str(path) for path in photos]},
            },
            "find": {
                "type": "core.detect_objects",
                "version": "1.0.0",
                "params": {"model": card.id, "score": LOWEST, "same": 1},
            },
            "save": {"type": "core.export_table", "version": "1.1.0", "params": {"name": "things", "kind": "csv"}},
        },
        "wires": [
            {"from": ["photos", "image"], "to": ["find", "image"]},
            {"from": ["find", "objects"], "to": ["save", "table"]},
        ],
    }
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as folder:
        file, out = Path(folder, "photos.nodoscope.json"), Path(folder, "results")
        file.write_text(json.dumps(workflow), encoding="utf-8")
        subprocess.run([sys.executable, "-m", "nodoscope", "run", str(file), "--out", str(out)], check=True)
        with (out / "things.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
    lines: dict[str, list] = {path.name: [] for path in photos}
    for row in rows:
        box = [float(row[f"{side}_px"]) for side in ("left", "top", "right", "bottom")]
        lines[f"{row['item']}.jpg"].append((*box, card.classes.index(row["class"]), float(row["score"])))
    tables = {name: np.array(rows, float).reshape(-1, 6) for name, rows in lines.items()}
    return {name: (rows[:, :4], rows[:, 4].astype(int), rows[:, 5]) for name, rows in tables.items()}


def right(found: tuple[np.ndarray, ...], truth: tuple[np.ndarray, ...]) -> tuple[int, int, int]:
    """How many are right, how many were found, and how many there are. What is in a crowd doesn't count."""
    boxes, kinds, scores = found
    crowd = truth[2]
    marks, marked_as = truth[0][~crowd], truth[1][~crowd]
    free, hits, ignored = np.ones(len(marks), bool), 0, 0
    for at in np.argsort(-scores, kind="stable"):
        close = shared(boxes[at], marks) * free * (marked_as == kinds[at])
        if len(close) and close.max() >= SAME:
            free[close.argmax()] = False
            hits += 1
            continue
        for area in truth[0][crowd & (truth[1] == kinds[at])]:
            inside = np.minimum(boxes[at][2:], area[2:]) - np.maximum(boxes[at][:2], area[:2])
            if inside.clip(0).prod() > 0.5 * (boxes[at][2:] - boxes[at][:2]).prod():
                ignored += 1
                break
    return hits, len(boxes) - ignored, len(marks)


def judged(found: dict, truth: dict, score: float, overlap: float) -> tuple[float, float, float, float, float]:
    """F1, precision, recall, by how much the count is off in total, and by how many things in each photo."""
    sums = []
    for name, (boxes, kinds, scores) in found.items():
        some = np.flatnonzero(scores >= score)
        some = some[without_doubles(boxes[some], kinds[some], scores[some], overlap)]
        sums.append(right((boxes[some], kinds[some], scores[some]), truth[name]))
    each = np.array(sums)
    hits, number, there = each.sum(axis=0)
    precision, recall = hits / number, hits / there
    off = np.abs(each[:, 1] - each[:, 2]).mean()
    return 2 * precision * recall / (precision + recall), precision, recall, number / there - 1, off


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path, help="Where the photos are, or where they should go")
    parser.add_argument("--every", type=int, default=10, help="Use every nth of the 5,000 test photos")
    parser.add_argument("--model", default="dfine-s", help="The name of any model on this computer")
    options = parser.parse_args()
    folder = options.folder.resolve()
    card = Models(home() / "models").all().get(options.model)
    if not card:
        parser.error(f"there is no model {options.model} on this computer")
    truth = marked(folder, options.every, card.classes)
    found = candidates([folder / "photos" / name for name in truth], card)

    there = sum(int((~crowd).sum()) for _, _, crowd in truth.values())
    print(
        f"\n{card.name}: {len(truth)} photos with {there:,} things. A box is right if it shares {SAME} with one ",
        end="",
    )
    print("of its class.\n")
    print("| Lowest score | Same object from | F1 | Precision | Recall | Count | Off by, for each photo |")
    print("|---|---|---|---|---|---|---|")
    results = {(score, overlap): judged(found, truth, score, overlap) for score in SCORES for overlap in OVERLAPS}
    chosen = card.score, card.overlap or 1
    results.setdefault(chosen, judged(found, truth, *chosen))
    for (score, overlap), (f1, precision, recall, count, off) in sorted(results.items()):
        star = "**" if (score, overlap) == chosen else ""
        cells = f"{score:.2f}", f"{overlap:.1f}" if overlap < 1 else "never", f"{f1:.3f}"
        cells += f"{precision:.2f}", f"{recall:.2f}", f"{count:+.0%}", f"{off:.2f}"
        print("| " + " | ".join(f"{star}{cell}{star}" for cell in cells) + " |")
    f1, _, _, count, _ = results[chosen]
    best = max(each[0] for each in results.values())
    good = f1 >= best - WORSE and abs(count) <= COUNT
    print(
        f"\n{'Passed' if good else 'FAILED'}: with the values on the card, F1 is {f1:.3f} (best: {best:.3f}, at most "
        f"{WORSE} less is allowed), and the count is off by {count:+.1%} (at most {COUNT:.0%})."
    )
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
