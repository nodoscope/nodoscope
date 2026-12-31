"""Does Nodoscope count young crop plants well, also in fields that its model has never seen?

    uv run python benchmarks/stand_count.py <folder> [--model young-crops] [--coarser 5] [--out <folder>]

Uses the 51 test photos of benchmarks/crops.py: eight fields with maize, sugar beet and sunflower, in which people have
marked 7,455 plants. Our model wasn't trained with them, and seven of the fields are at places that it doesn't know.
What isn't in the folder yet is downloaded, 0.7 GB. The model has to be on this computer:
`uv run nodoscope model young-crops`.

Runs the nodes like a user would, in about 7 minutes. A box is right if it shares at least half of the joint area with a
plant. What other scores would give comes from the less sure objects, as in *Fit to counts by hand*. `--coarser` first
makes the pixels of all photos larger, like those of photos from higher up, in millimetres. `--out` keeps the results in
a folder, and `--results` looks at those of an earlier time and runs nothing.

`--table` scores what another program has found in the photos of MatchPlant. `training/find.py` makes such a table with
the Faster R-CNN that comes with these photos.

Fails if the count of a photo of MatchPlant is off by more than with that network, if the model gets worse than it was
when it was made, or if another score than the one on its card is much better.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from crops import TEST, Field, fields, plants
from judge import Judged, average_precision, head, judged, line, values

from nodoscope.contracts import ModelCard
from nodoscope.core_nodes.detect_objects import LESS
from nodoscope.engine.home import home
from nodoscope.engine.models import Models

MATCHPLANT = TEST[0]
#: The Faster R-CNN of MatchPlant in these nine photos, from its usual score of 0.5 on, as `--table` says: F1, and by
#: how much the count of a photo is off. It was trained with two thirds of the 27 photos, and nobody knows with which.
ITS_F1, ITS_OFF = 0.918, 0.055
LEAST = 0.85  # the mean F1 of the fields. It was 0.865
SCORES = (0.3, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.8)
WORSE = 0.02  # than the best F1
COLUMNS = "left_px", "top_px", "right_px", "bottom_px", "score"

Boxes = dict[str, np.ndarray]  # for each photo: left, top, right and bottom, and the score


def run(
    places: list[Field], card: ModelCard, out: Path, *, coarser: float | None = None, score: float | None = None
) -> None:
    """For each field, a table with what *Detect objects* finds, one with its less sure objects, and one with what
    people have marked. A score of None is the one on the card."""
    nodes, wires = {}, []
    for number, field in enumerate(places):
        photos, scale, last = f"photos{number}", f"scale{number}", f"scale{number}"
        nodes[photos] = "core.load_images", "1.1.0", {"source": [str(path) for path in field.photos]}
        nodes[scale] = "core.set_scale", "1.0.0", {"width": field.pixel, "unit": "mm"}
        wires.append((f"{photos}.image", f"{scale}.image"))
        nodes[f"load{number}"] = "core.load_objects", "1.0.0", {"files": [str(path) for path in field.marks]}
        wires.append((f"{scale}.image", f"load{number}.images"))
        if coarser:
            last = f"coarser{number}"
            nodes[last] = "core.resize", "1.0.0", {"size": coarser, "unit": "mm"}
            wires.append((f"{scale}.image", f"{last}.image"))
        nodes[f"find{number}"] = "core.detect_objects", "1.0.0", {"model": card.id, "score": score}
        wires.append((f"{last}.image", f"find{number}.image"))
        for name, start in (("load", "load.objects"), ("find", "find.objects"), ("less", "find.unsure")):
            nodes[f"{name}_table{number}"] = "core.export_table", "1.1.0", {"name": f"{name}{number}", "kind": "csv"}
            wires.append((start.replace(".", f"{number}."), f"{name}_table{number}.table"))
    workflow = {
        "nodoscope": 1,
        "name": "Stand count",
        "requires": {"packs": {}, "models": {card.id: card.model_dump(mode="json")}},
        "nodes": {name: {"type": kind, "version": v, "params": params} for name, (kind, v, params) in nodes.items()},
        "wires": [{"from": one.split("."), "to": other.split(".")} for one, other in wires],
    }
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as place:
        file = Path(place, "stand-count.nodoscope.json")
        file.write_text(json.dumps(workflow), encoding="utf-8")
        subprocess.run([sys.executable, "-m", "nodoscope", "run", str(file), "--out", str(out)], check=True)


def look(places: list[Field], coarser: float | None, out: Path) -> dict[str, list[Judged]]:
    results = {}
    for number, field in enumerate(places):
        there, sure, less = (read(out / f"{node}{number}.csv", field.photos) for node in ("load", "find", "less"))
        found = {photo: np.concatenate([sure[photo], less[photo]]) for photo in there}
        results[field.name] = compared(found, there, coarser / field.pixel if coarser else 1)
    return results


def read(table: Path, photos: list[Path]) -> Boxes:
    lines = defaultdict(list)
    with table.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            lines[row["item"]].append([float(row.get(column) or 1) for column in COLUMNS])
    return {photo.stem: np.array(lines[photo.stem], float).reshape(-1, len(COLUMNS)) for photo in photos}


def compared(found: Boxes, there: Boxes, larger: float = 1) -> list[Judged]:
    return [judged(found[name][:, :4] * larger, found[name][:, 4], there[name][:, :4]) for name in there]


def mean(results: dict[str, list[Judged]], score: float) -> np.ndarray:
    """Each field counts the same."""
    return np.mean([values(photos, score) for photos in results.values()], axis=0)


def passed(good: bool, text: str) -> bool:
    print(f"\n{'Passed' if good else 'FAILED'}: {text}")
    return good


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path, help="Where the photos are, or a new folder where they should go")
    parser.add_argument("--model", default="young-crops", help="The name of any model on this computer")
    parser.add_argument("--coarser", type=float, help="Millimetres for each pixel, as in photos from higher up")
    parser.add_argument("--out", type=Path, help="Keep the results in this folder")
    parser.add_argument("--results", type=Path, help="Look at the results in this folder, and run nothing")
    parser.add_argument("--table", type=Path, help="Only score what another program has found")
    options = parser.parse_args()
    folder = options.folder.resolve()
    if options.table:
        [field] = fields(folder, (MATCHPLANT,))
        found, there = read(options.table, field.photos), plants(field)
        photos = compared(found, {path.stem: there[path.name] for path in field.photos})
        print(f"AP50 {average_precision(photos):.3f}")
        head("Lowest score")
        for score in SCORES:
            line(f"{score:.2f}", of=values(photos, score))
        return 0
    card = Models(home() / "models").all().get(options.model)
    if not card:
        parser.error(f"there is no model {options.model} on this computer")

    places = sorted(fields(folder, TEST), key=lambda field: TEST.index(field.name))
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as place:
        out = options.results or options.out or Path(place, "results")
        if not options.results:
            run(places, card, out, coarser=options.coarser)
        results = look(places, options.coarser, out)
    print(f"\n{card.name}, from a score of {card.score} on:")
    head("Field", "Photos", "Plants")
    for name, photos in results.items():
        line(name, len(photos), f"{sum(each[2] for each in photos):,}", of=values(photos, card.score))
    head("Mean of the fields, from a score of")
    rows = {score: mean(results, score) for score in sorted({*SCORES, card.score}) if score >= LESS * card.score}
    for score, row in rows.items():
        line(f"{score:.2f}", of=row, strong=score == card.score)
    f1, *_, off = values(results[MATCHPLANT], card.score)
    own, best = rows[card.score][0], max(row[0] for row in rows.values())
    good = [
        passed(
            off <= ITS_OFF,
            f"the count of a photo of MatchPlant is off by {off:.1%}. With the network that comes with these photos it "
            f"is {ITS_OFF:.1%}. (F1: {f1:.3f}, and {ITS_F1} with that one.)",
        ),
        passed(own >= LEAST, f"the mean F1 of the fields is {own:.3f}. It has to be {LEAST}."),
        passed(own >= best - WORSE, f"the best score gives {best:.3f}. At most {WORSE} more is allowed."),
    ]
    return 0 if all(good) else 1


if __name__ == "__main__":
    sys.exit(main())
