"""How good is the template "Count and measure nuclei", compared with published results on the same images?

    uv run python benchmarks/nuclei.py

Runs the template like a user would, with two more nodes that save the numbers of its check as tables. Compares them
with Caicedo et al. (2019), https://doi.org/10.1002/cyto.a.23863. Their test set are the 50 test images of BBBC039, with
5,720 nuclei. The settings of the template were chosen with the other 150.
Don't change a setting because of what you see here, or the comparison loses its meaning.

Fails if the average F1 is below 0.72, the result of the basic CellProfiler pipeline. Needs the sample data (81 MB).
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

from nodoscope.templates import templates

PASS_MARK = 0.72
PUBLISHED = {"U-Net": 0.85, "DeepCell": 0.78, "CellProfiler, advanced": 0.74, "CellProfiler, basic": 0.72}
NUCLEI = 5720  # so that nobody compares two different test sets by mistake
# The template itself uses five of them, which are part of the package.
ALL_IMAGES = ("--set", "images.source=sample:nuclei/images", "--set", "truth.source=sample:nuclei/truth/test")


def nodoscope(*arguments: str) -> None:
    subprocess.run([sys.executable, "-m", "nodoscope", *arguments], check=True)


def with_tables(path: Path) -> None:
    """The template, which also saves the numbers of its check. The pictures and the report aren't needed here."""
    flow = json.loads(templates()["count-nuclei"].read_text(encoding="utf-8"))
    for output, name in (("summary", "accuracy"), ("images", "accuracy per image")):
        params = {"name": name, "kind": "csv"}
        node = {"type": "core.export_table", "version": "1.1.0", "params": params, "ui": {"x": 0, "y": 0}}
        flow["nodes"][f"save_{output}"] = node
        flow["wires"].append({"from": ["compare", output], "to": [f"save_{output}", "table"]})
    path.write_text(json.dumps(flow), encoding="utf-8")


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, help="Keep the results in this folder")
    out = parser.parse_args().out
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as folder:
        out, flow = out or Path(folder) / "results", Path(folder) / "count-nuclei.json"
        with_tables(flow)
        nodoscope("sample", "nuclei")
        mute = ("--mute", "draw", "--mute", "report")
        nodoscope("run", str(flow), *ALL_IMAGES, *mute, "--out", str(out), "--overwrite")
        (total,), images = rows(out / "accuracy.csv"), rows(out / "accuracy per image.csv")
    if int(total["truth"]) != NUCLEI:
        sys.exit(f"This isn't the published test set: {total['truth']} nuclei instead of {NUCLEI}.")
    scores = np.array([float(row["average_f1"]) for row in images])
    average = float(total["average_f1"])
    draws = np.random.default_rng(0).choice(scores, (10_000, len(scores))).mean(axis=1)
    low, high = np.percentile(draws, (2.5, 97.5))

    print(f"\n| Method | Average F1, {len(images)} test images |\n|---|---|")
    table = PUBLISHED | {"**Nodoscope, count-nuclei**": average}
    for name, score in sorted(table.items(), key=lambda entry: -entry[1]):
        print(f"| {name} | {score:.2f} |")
    print(
        f"\nAnother {len(images)} images of this kind would give {low:.2f} to {high:.2f} (95 %, bootstrap over images)."
    )
    print(f"Count per image: off by {float(total['count_error_pct']):.1f} % on average.")
    good = average >= PASS_MARK
    print(f"{'Passed' if good else 'FAILED'}: {average:.4f}, at least {PASS_MARK} is needed.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
