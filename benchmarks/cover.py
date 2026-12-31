"""How well does the greenness of a photo tell how much of the ground plants cover?

    uv run python benchmarks/cover.py <folder>

The folder is the unpacked dataset VegAnn (CC-BY-4.0, https://doi.org/10.5281/zenodo.7636408): 3,775 photos of 26 crops,
each with a mask drawn by hand. Its authors divide it in five ways into training and test images. The threshold of 2 was
chosen with the training images, and came out the same in all five. So this uses
the images that are test images in one of the five.

Runs the nodes like a user would, in about 4 minutes. `--every 4` is quicker, but less exact. Fails if the cover is off
by more than 16 percentage points on average.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

PASS_MARK = 16
IMAGES = 1650
PUBLISHED = {"U-Net": 0.860, "DeepLabV3": 0.854}  # both with ResNet34, https://doi.org/10.1038/s41597-023-02098-y
NODES = {
    "images": ("core.load_images", {}),
    "index": ("core.colour_index", {}),
    "threshold": ("core.threshold", {"method": "fixed", "value": 2}),
    "truth": ("core.load_labels", {}),
    "compare": ("core.compare_areas", {}),
    "save": ("core.export_table", {"name": "cover", "kind": "csv"}),
    "save_images": ("core.export_table", {"name": "cover per image", "kind": "csv"}),
}
WIRES = [
    "images.image > index.image",
    "index.image > threshold.image",
    "threshold.labels > compare.found",
    "truth.labels > compare.truth",
    "compare.summary > save.table",
    "compare.images > save_images.table",
]


def rows(path: Path, delimiter: str = ",") -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path, help="The one that holds VegAnn_dataset.csv")
    parser.add_argument("--every", type=int, default=1, help="Use only every nth image")
    options = parser.parse_args()
    data = options.folder.resolve()
    about = {row["Name"]: row for row in rows(data / "VegAnn_dataset.csv", ";")}
    names = [name for name, row in about.items() if "Test" in [row[f"TVT-split{number}"] for number in range(1, 6)]]
    if len(names) != IMAGES:
        sys.exit(f"This isn't the published test set: {len(names)} images instead of {IMAGES}.")
    names = names[:: options.every]
    nodes = {name: {"type": kind, "version": "1.0.0", "params": params} for name, (kind, params) in NODES.items()}
    nodes["images"]["params"] = {"source": [str(data / "images" / name) for name in names]}
    nodes["truth"]["params"] = {"source": [str(data / "annotations" / name) for name in names]}
    ends = [[end.split(".") for end in wire.split(" > ")] for wire in WIRES]
    workflow = {
        "nodoscope": 1,
        "name": "Cover of plants",
        "nodes": nodes,
        "wires": [{"from": start, "to": end} for start, end in ends],
    }
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as folder:
        file, out = Path(folder, "cover.nodoscope.json"), Path(folder, "results")
        file.write_text(json.dumps(workflow), encoding="utf-8")
        subprocess.run([sys.executable, "-m", "nodoscope", "run", str(file), "--out", str(out)], check=True)
        (total,), images = rows(out / "cover.csv"), rows(out / "cover per image.csv")

    errors = np.abs([float(row["difference_pct"]) for row in images])
    truth = np.array([float(row["truth_pct"]) for row in images])
    draws = np.random.default_rng(0).choice(errors, (10_000, len(errors))).mean(axis=1)
    low, high = np.percentile(draws, (2.5, 97.5))
    error, overlap = float(total["cover_error_pct"]), float(total["mean_overlap"])
    print(f"\n{len(images)} test images, {truth.mean():.1f} % covered on average. Cover in percentage points:")
    print(f"  off by {error:.1f} on average ({low:.1f} to {high:.1f}, 95 %, bootstrap over images)")
    print(f"  off by at most {float(total['median_error_pct']):.1f} in half of the images")
    print(f"  off by at most 10 in {100 * (errors <= 10).mean():.0f} % of them")
    print(f"  bias {float(total['cover_bias_pct']):+.1f}")
    print(f"  off by {np.abs(truth - truth.mean()).mean():.1f} if somebody always guesses the average")
    print("\n| Method | Overlap per image (IoU) |\n|---|---|")
    for name, score in sorted((PUBLISHED | {"**Greenness above 2**": overlap}).items(), key=lambda entry: -entry[1]):
        print(f"| {name} | {score:.2f} |")
    print("\n| Crop | Test images | Off by, points |\n|---|---|---|")
    crops: dict[str, list[float]] = {}
    for row, off in zip(images, errors, strict=True):
        crops.setdefault(about[f"{row['item']}.png"]["Species"], []).append(off)
    for crop, found in sorted(crops.items(), key=lambda entry: np.mean(entry[1])):
        if len(found) >= 20:
            print(f"| {crop} | {len(found)} | {np.mean(found):.1f} |")
    good = error <= PASS_MARK
    print(f"\n{'Passed' if good else 'FAILED'}: {error:.2f}, at most {PASS_MARK} is allowed.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
