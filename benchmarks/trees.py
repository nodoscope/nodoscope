"""Does Detect objects find trees as well as DeepForest itself, and from which score on should they count?

    uv run python benchmarks/trees.py <folder> [--large] [--table <table.csv>]

Uses the 194 photos of the NEON tree benchmark (https://github.com/weecology/NeonTreeEvaluation, CC0) in which people
have marked every tree, 6,633 of them. Each shows 40 x 40 m. What isn't in the folder yet comes with Git, 117 MB. The
model has to be on this computer: `uv run nodoscope model deepforest-tree`.

Runs the nodes like a user would, in about 3 minutes, and scores the boxes like the makers of the benchmark: in each
photo, every marked tree gets at most one box, so that they share as much area as possible. A box is right if both
share more than 0.4 of their joint area. Precision and recall are means over the photos.

`--large` takes eight larger photos instead, 68 MB, to see what is lost where a photo is cut into parts. DeepForest was
trained with them, so only the comparison with DeepForest itself says something. This needs 5 minutes.

`--table` scores what another program has found. `training/find.py` makes such a table with the original program.

Fails if the nodes are more than 0.02 worse than DeepForest itself, or if other values than those on the card of the
model find much more, or count much better.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import subprocess
import sys
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from remote import Remote
from scipy.optimize import linear_sum_assignment

from nodoscope.contracts import ModelCard
from nodoscope.core_nodes._networks import without_doubles
from nodoscope.engine.home import home
from nodoscope.engine.models import Models

#: As the benchmark was when this was written. Git checks every file with it.
SOURCE = "https://github.com/weecology/NeonTreeEvaluation.git", "96b29d566ca7ea9f604de3e1235c503ab101cb8a"
#: The photos for the training, https://doi.org/10.5281/zenodo.5914554, 4.3 GB. Only these are downloaded.
LARGE = "https://zenodo.org/api/records/5914554/files/training.zip/content"
LARGE_PHOTOS = {
    "2018_BART_4_322000_4882000_image_crop": "e342d05955dd7a2f30e0746cb176a074eed4d907e87936539a24da54054f4835",
    "2018_HARV_5_733000_4698000_image_crop": "8270827952b31b34c7c336d832e0b77589b5c04cdd6827fe13997cb82f26435b",
    "2018_JERC_4_742000_3451000_image_crop": "6fbf44466d970adcfc00bcfa92011bc740a2bc3ab2389157b2c827ff3ac5ef08",
    "2018_MLBS_3_541000_4140000_image_crop": "24fa1e1c7609794a55f216f496c047147ab132034d938324180cfa5d88a332c7",
    "2019_DELA_5_423000_3601000_image_crop": "e378ba9a95bd2703d8d7602ffcc085c5a468a6f50a5fd4fccfce0c5418be78fc",
    "2019_LENO_5_383000_3523000_image_crop": "903316063964d9cc50c8a813456affdb198e2d022ea57efb159651404d3de86f",
    "2019_OSBS_5_405000_3287000_image_crop": "29569da0f11d2c69312380444303e8f128267f6a31ae8b6b06bf627c4c41623c",
    "2019_YELL_2_541000_4977000_image_crop": "76733201cd3fe829dd3894b12e89bb63395f36db9ec88105f33c044162c4a840",
}
#: DeepForest 2.1.0 with the same weights and its usual values, as `--table` says: precision and recall
ITS_SCORE, ITS_OVERLAP = 0.1, 0.05
ORIGINAL, ORIGINAL_LARGE = (0.617, 0.765), (0.572, 0.716)
SCORES, OVERLAPS = (0.1, 0.15, 0.2, 0.25, 0.3, 0.35), (0.05, 0.1, 0.15, 0.3)
CROWNS = 2, 4, 6  # metres
SAME = 0.4  # so much of the joint area
LESS, WORSE, OFF = 0.02, 0.02, 1.05  # than the original, than the best F1, and times the best count
COLUMNS = "left_px", "top_px", "right_px", "bottom_px", "score"

Boxes = dict[str, np.ndarray]  # for each photo: left, top, right and bottom, and the score


# --- the photos ---


def get(folder: Path) -> list[Path]:
    """The photos in which people have marked the trees. Git gets only these out of 4.6 GB."""
    address, commit = SOURCE
    head, config = folder / ".git" / "HEAD", folder / ".git" / "config"

    def git(*command: str, text: str | None = None) -> str:
        line = ["git", "-C", str(folder), *command]
        return subprocess.run(line, input=text, check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout

    if not head.exists() or head.read_text().strip() != commit:  # Git writes it last
        folder.mkdir(parents=True, exist_ok=True)
        if any(folder.iterdir()) and not (config.exists() and address in config.read_text(encoding="utf-8")):
            raise SystemExit(f"{folder} holds something else. Choose a new folder.")
        git("init", "--quiet")
        git("config", "remote.origin.url", address)
        git("fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", commit)
        files = git("ls-tree", "-r", "--name-only", commit, "annotations/", "evaluation/RGB/").splitlines()
        marks, photos = ({Path(name).stem: name for name in files if name.endswith(kind)} for kind in (".xml", ".tif"))
        wanted = [some[name] for name in marks.keys() & photos.keys() for some in (marks, photos)]
        wanted += [marks[name] for name in LARGE_PHOTOS]
        git("sparse-checkout", "set", "--no-cone", "--stdin", text="\n".join(f"/{name}" for name in wanted))
        git("checkout", "--quiet", commit)
    return sorted((folder / "evaluation" / "RGB").glob("*.tif"))


def get_large(folder: Path) -> list[Path]:
    photos = [folder / "large" / f"{name}.tif" for name in LARGE_PHOTOS]
    photos[0].parent.mkdir(exist_ok=True)
    if missing := [photo for photo in photos if not photo.exists()]:
        with zipfile.ZipFile(Remote(LARGE)) as archive:
            for photo in missing:
                content = archive.read(f"RGB/{photo.name}")
                if hashlib.sha256(content).hexdigest() != LARGE_PHOTOS[photo.stem]:
                    raise SystemExit(f"{photo.name} isn't the file that was expected.")
                photo.write_bytes(content)
    return photos


# --- what is in them ---


def run(folder: Path, photos: list[Path], card: ModelCard | None, finds: dict[str, dict[str, Any]]) -> dict[str, Boxes]:
    """What people have marked, and what *Detect objects* finds with these settings, each with a name."""
    marks = [str(folder / "annotations" / f"{photo.stem}.xml") for photo in photos]
    nodes = {
        "photos": ("core.load_images", "1.1.0", {"source": [str(photo) for photo in photos]}),
        "scale": ("core.set_scale", "1.0.0", {"width": 10, "unit": "cm"}),  # one of the files says 1 m
        "load": ("core.load_objects", "1.0.0", {"files": marks}),
        "marked": ("core.export_table", "1.1.0", {"name": "marked", "kind": "csv"}),
    }
    wires = [("photos.image", "scale.image"), ("scale.image", "load.images"), ("load.objects", "marked.table")]
    for name, settings in finds.items():
        nodes[f"find_{name}"] = "core.detect_objects", "1.0.0", {"model": card.id, **settings}
        nodes[name] = "core.export_table", "1.1.0", {"name": name, "kind": "csv"}
        wires += [("scale.image", f"find_{name}.image"), (f"find_{name}.objects", f"{name}.table")]
    workflow = {
        "nodoscope": 1,
        "name": "Trees",
        "requires": {"packs": {}, "models": {card.id: card.model_dump(mode="json")} if card else {}},
        "nodes": {name: {"type": kind, "version": v, "params": params} for name, (kind, v, params) in nodes.items()},
        "wires": [{"from": one.split("."), "to": other.split(".")} for one, other in wires],
    }
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as place:
        file, out = Path(place, "trees.nodoscope.json"), Path(place, "results")
        file.write_text(json.dumps(workflow), encoding="utf-8")
        subprocess.run([sys.executable, "-m", "nodoscope", "run", str(file), "--out", str(out)], check=True)
        return {name: read(out / f"{name}.csv", photos) for name in ("marked", *finds)}


def read(table: Path, photos: list[Path]) -> Boxes:
    lines = defaultdict(list)
    with table.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            lines[row["item"]].append([float(row.get(column) or 1) for column in COLUMNS])
    return {photo.stem: np.array(lines[photo.stem], float).reshape(-1, len(COLUMNS)) for photo in photos}


# --- how good that is ---


def right(found: np.ndarray, there: np.ndarray) -> int:
    """How many boxes of a photo are right."""
    low = np.maximum(found[:, None, :2], there[None, :, :2])
    high = np.minimum(found[:, None, 2:4], there[None, :, 2:4])
    both = (high - low).clip(0).prod(axis=2)
    one, other = linear_sum_assignment(both, maximize=True)
    size, marked = ((boxes[:, 2:4] - boxes[:, :2]).prod(axis=1) for boxes in (found, there))
    return int((both[one, other] > SAME * (size[one] + marked[other] - both[one, other])).sum())


def judged(found: Boxes, truth: Boxes, score: float = 0, overlap: float = 1) -> tuple[float, ...]:
    """F1, precision, recall, by how much the count is off in total, and by how many trees in each photo."""
    sums = []
    for name, there in truth.items():
        some = found[name][found[name][:, 4] >= score]
        some = some[without_doubles(some[:, :4], np.zeros(len(some), int), some[:, 4], overlap)]
        sums.append((right(some, there), len(some), len(there)))
    hits, number, there = np.array(sums).T
    precision, recall = (hits[number > 0] / number[number > 0]).mean(), (hits / there).mean()
    f1 = 2 * precision * recall / (precision + recall)
    return f1, precision, recall, number.sum() / there.sum() - 1, np.abs(number - there).mean()


def line(*first: str, of: tuple[float, ...], strong: bool = False) -> None:
    f1, precision, recall, count, off = of
    cells = *first, f"{f1:.3f}", f"{precision:.3f}", f"{recall:.3f}", f"{count:+.1%}", f"{off:.1f}"
    print("| " + " | ".join(f"**{cell}**" if strong else cell for cell in cells) + " |")


def head(*first: str) -> None:
    cells = *first, "F1", "Precision", "Recall", "Count", "Off by, for each photo"
    print(f"\n| {' | '.join(cells)} |\n{'|---' * len(cells)}|")


def crown(boxes: np.ndarray) -> float:
    """The middle of the sizes of the crowns in a photo, in metres."""
    return float(np.median(np.sqrt((boxes[:, 2:4] - boxes[:, :2]).prod(axis=1)))) / 10


def by_size(found: Boxes, truth: Boxes, *values: float) -> None:
    head("Crowns in the photo", "Photos", "Trees")
    limits = 0, *CROWNS, np.inf
    for low, high in itertools.pairwise(limits):
        some = {name: boxes for name, boxes in truth.items() if low <= crown(boxes) < high}
        text = f"under {high} m" if not low else f"over {low} m" if high == np.inf else f"{low} to {high} m"
        line(text, str(len(some)), f"{sum(map(len, some.values())):,}", of=judged(found, some, *values))


def passed(good: bool, text: str) -> bool:
    print(f"\n{'Passed' if good else 'FAILED'}: {text}")
    return good


def as_good(mine: tuple[float, ...], its: tuple[float, float]) -> bool:
    good = mine[1] >= its[0] - LESS and mine[2] >= its[1] - LESS
    return passed(
        good,
        f"with the usual values of DeepForest, precision is {mine[1]:.3f} and recall {mine[2]:.3f}. DeepForest itself "
        f"has {its[0]} and {its[1]} (at most {LESS} less is allowed).",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path, help="Where the photos are, or a new folder where they should go")
    parser.add_argument("--model", default="deepforest-tree", help="The name of any model on this computer")
    parser.add_argument("--large", action="store_true", help="Use eight large photos, which are cut into parts")
    parser.add_argument("--table", type=Path, help="Only score what another program has found")
    options = parser.parse_args()
    card = Models(home() / "models").all().get(options.model)
    if not card and not options.table:
        parser.error(f"there is no model {options.model} on this computer")
    folder = options.folder.resolve()
    photos = get(folder)
    if options.large:
        photos = get_large(folder)

    if options.table:
        found, truth = read(options.table, photos), run(folder, photos, None, {})["marked"]
        head("Lowest score")
        for score in SCORES:
            line(f"{score:.2f}", of=judged(found, truth, score))
        return 0
    its, chosen = {"score": ITS_SCORE, "same": ITS_OVERLAP}, (card.score, card.overlap or 1)
    if options.large:
        tables = run(folder, photos, card, {"its": its, "ours": {}})
        truth = tables["marked"]
        print(f"\n{card.name}: {len(photos)} large photos with {sum(map(len, truth.values())):,} trees.")
        head("Lowest score", "Same tree from")
        results = [judged(tables[name], truth) for name in ("its", "ours")]
        line(f"{ITS_SCORE:.2f}", f"{ITS_OVERLAP:.2f}", of=results[0])
        line(*(f"{value:.2f}" for value in chosen), of=results[1], strong=True)
        return 0 if as_good(results[0], ORIGINAL_LARGE) else 1

    tables = run(folder, photos, card, {"found": {"score": min(SCORES), "same": 1}})
    truth, found = tables["marked"], tables["found"]
    print(f"\n{card.name}: {len(photos)} photos with {sum(map(len, truth.values())):,} trees.")
    head("Lowest score", "Same tree from")
    wanted = {(score, overlap) for score in SCORES for overlap in OVERLAPS} | {(ITS_SCORE, ITS_OVERLAP), chosen}
    results = {each: judged(found, truth, *each) for each in sorted(wanted)}
    for each, result in results.items():
        line(*(f"{value:.2f}" for value in each), of=result, strong=each == chosen)
    by_size(found, truth, *chosen)
    f1, *_, off = results[chosen]
    best, least = max(each[0] for each in results.values()), min(each[4] for each in results.values())
    good = [
        as_good(results[ITS_SCORE, ITS_OVERLAP], ORIGINAL),
        passed(
            f1 >= best - WORSE and off <= OFF * least,
            f"with the values on the card, F1 is {f1:.3f} (best: {best:.3f}, at most {WORSE} less is allowed), and the "
            f"count of a photo is off by {off:.1f} (best: {least:.1f}, at most {OFF} times as much).",
        ),
    ]
    return 0 if all(good) else 1


if __name__ == "__main__":
    sys.exit(main())
