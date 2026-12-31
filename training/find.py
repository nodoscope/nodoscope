"""What the original program of a model finds in photos, as a table like those of Nodoscope.

    uv run --project training training/find.py deepforest-tree <folder with photos> <table.csv> [--cut]

With --cut, the original program cuts large photos into parts by itself.

A benchmark with --table scores it in the same way as what the nodes find. DeepForest needs about 6 minutes for the 194
photos of benchmarks/trees.py. "maize" is the Faster R-CNN of MatchPlant, for benchmarks/stand_count.py. It is large, so
use it with a graphics card, in the environment of train.py. Then it needs 6 seconds for each photo:

    uv sync --script training/train.py
    "$(uv python find --script training/train.py)" training/find.py maize "<folder>/UAV images" maize.csv --cut
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from originals import FOR_COMPARISON, ORIGINALS
from PIL import Image

COLUMNS = "item", "left_px", "top_px", "right_px", "bottom_px", "score"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    every = ORIGINALS | FOR_COMPARISON
    parser.add_argument("model", choices=every)
    parser.add_argument("folder", type=Path, help="Where the photos are")
    parser.add_argument("table", type=Path, help="The CSV file that is written")
    parser.add_argument("--cut", action="store_true", help="For photos that are larger than what the network looks at")
    options = parser.parse_args()
    photos = sorted(path for path in options.folder.iterdir() if path.suffix.lower() in Image.registered_extensions())
    original = every[options.model]()
    find = original.cut if options.cut else original.find
    if not find:
        parser.error(f"the original program of {options.model} can't cut photos")
    with options.table.open("w", encoding="utf-8", newline="") as stream:
        table = csv.writer(stream)
        table.writerow(COLUMNS)
        for number, path in enumerate(photos, 1):
            with Image.open(path) as photo:
                found = find(photo.convert("RGB"))
            rows = zip(found.boxes.tolist(), found.scores.tolist(), strict=True)
            table.writerows([path.stem, *box, score] for box, score in rows if score >= original.score)
            print(f"\r{number} of {len(photos)}", end="", flush=True)
    print(f"\n{options.table}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
