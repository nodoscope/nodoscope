"""Make the small sample that is part of the package: five of the 50 test images of BBBC039.

    uv run python benchmarks/nuclei.py --out <results>
    uv run python scripts/small_sample.py <results>

Nobody chose them because they look good. The test images are sorted by their number of nuclei, and every tenth is
taken, beginning with the fifth. The files are unchanged, only their long names are shortened to the well and the site.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import sys
from pathlib import Path

from nodoscope.engine.home import home
from nodoscope.engine.samples import BUNDLED, DONE, SAMPLES

NAME = "nuclei-5"


def main() -> None:
    with (Path(sys.argv[1]) / "accuracy per image.csv").open(encoding="utf-8-sig", newline="") as stream:
        counts = {row["item"]: int(row["truth"]) for row in csv.DictReader(stream)}
    chosen = sorted(counts, key=lambda item: (counts[item], item))[4::10]
    source, target = home() / "samples" / "nuclei", BUNDLED / NAME
    for folder in ("images", "truth"):
        (target / folder).mkdir(parents=True, exist_ok=True)
    names = {}
    for item in chosen:
        short = re.fullmatch(r"IXMtest_([A-Z]\d\d_s\d)_w.*", item)[1]
        names[short] = item
        shutil.copyfile(source / "images" / f"{item}.tif", target / "images" / f"{short}.tif")
        shutil.copyfile(source / "truth" / "test" / f"{item}.png", target / "truth" / f"{short}.png")
        print(f"{short}: {counts[item]} nuclei, from {item}")
    full = SAMPLES["nuclei"]
    about = {
        "title": "Five images of cell nuclei, with every nucleus outlined by hand",
        "page": full.page,
        "licence": full.licence,
        "cite": full.cite,
        "original_names": names,
    }
    (target / DONE).write_text(json.dumps(about, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
