"""Is the map right that Stitch photos makes, and does the template find the trees on it?

    uv run python benchmarks/orchard.py [--points] [--small] [--out <folder>] [--results <folder>]

Runs the template "Count trees from drone photos" with its 86 photos of a pistachio orchard in Spain. That needs
OpenDroneMap, 12 minutes, and a download of 630 MB the first time. With `--small`, it runs "Count trees on a map" with
the map of the same orchard that is part of the package, which takes some seconds and looks only at the trees. A test
does that too. Two things are known about this orchard:

- Its owners have laid five plates on the ground and measured their places to 1 cm (Vélez et al. 2022,
  https://doi.org/10.3390/data7110157). This program finds the plates on the map. With `--points`, the node gets four
  of them as ground control points, and only the fifth one shows how right the map is.
- The trees were planted in a pattern. Nobody has counted them by hand yet. So this program fits the pattern to the
  trees that were found, and looks which of its places have exactly one of them. A place without a tree can also be one
  where a tree has died.

`--results` doesn't run the template, but looks at a folder with its results.

Fails if a distance on the map is more than 1 % off, or if fewer than 9 of 10 places have a tree of their own.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import shapely
from scipy import ndimage
from scipy.spatial import cKDTree

from nodoscope.core_nodes._gdal import rasterio, windows
from nodoscope.engine.samples import BUNDLED
from nodoscope.templates import templates

POINTS = Path(__file__).with_name("orchard-points.txt")
LEFT_OUT = 5  # the number of the plate in the middle, of which the map doesn't know anything with --points
#: The corners of the orchard in EPSG:32630, a little away from its outer trees
ORCHARD = [
    (341317.5, 4589712.0), (341333.7, 4589725.1), (341480.4, 4589795.3), (341496.9, 4589796.9), (341513.4, 4589698.2),
    (341498.1, 4589690.7), (341392.2, 4589637.3), (341388.2, 4589640.9), (341377.8, 4589661.3), (341342.4, 4589646.9),
    (341334.3, 4589654.1), (341325.8, 4589682.9), (341318.1, 4589698.7),
]  # fmt: skip
#: From one tree to the next one in its row, and to the next row: about so many metres to the east and to the north
STEPS = (5.6, 2.9), (1.1, -7.4)
NEAR = 1.5  # metres. A tree that is closer to a place of the pattern belongs to it
MOST_OFF, FEWEST = 0.01, 0.9


def run(out: Path, folder: Path, points: bool, small: bool) -> None:
    """The template, with one more node for a table of all trees."""
    flow = json.loads(templates()["count-trees-map" if small else "count-trees"].read_text(encoding="utf-8"))
    params = {"name": "trees", "kind": "csv"}
    trees = {"type": "core.export_table", "version": "1.1.0", "params": params, "ui": {"x": 0, "y": 0}}
    flow["nodes"]["save_places"] = trees
    flow["wires"].append({"from": ["count", "objects"], "to": ["save_places", "table"]})
    if points:
        fifth = [f"{number:.3f}" for number in plates()[LEFT_OUT - 1]]
        known = [line for line in POINTS.read_text(encoding="utf-8").splitlines() if line.split()[:2] != fifth]
        (folder / "points.txt").write_text("\n".join(known), encoding="utf-8")
        flow["nodes"]["map"]["params"]["points"] = str(folder / "points.txt")
    (folder / "trees.json").write_text(json.dumps(flow), encoding="utf-8")
    commands = [("run", str(folder / "trees.json"), "--out", str(out), "--overwrite")]
    for words in commands if small else [("sample", "orchard"), *commands]:
        subprocess.run([sys.executable, "-m", "nodoscope", *words], check=True)


# --- the map ---


def plates() -> np.ndarray:
    """East and north, as they were measured on the ground."""
    lines = [line.split() for line in POINTS.read_text(encoding="utf-8").splitlines()[1:] if line[0] != "#"]
    return np.array(list(dict.fromkeys((float(line[0]), float(line[1])) for line in lines)))


def on_map(file: rasterio.DatasetReader, place: np.ndarray, reach: float = 2.5) -> np.ndarray:
    """The middle of the black dot on the white plate that is nearest to this place."""
    size = file.transform.a
    half, grow = round(reach / size), max(1, round(0.03 / size))
    column, line = ~file.transform * tuple(place)
    left, top = round(column) - half, round(line) - half
    window = windows.Window(left, top, 2 * half, 2 * half)
    pixels = file.read([1, 2, 3], window=window).astype(float)
    plate = largest(ndimage.binary_opening(pixels.min(axis=0) > 185, iterations=grow))
    dot = largest(ndimage.binary_opening(ndimage.binary_fill_holes(plate) & ~plate, iterations=grow))
    dark = np.where(ndimage.binary_dilation(dot, iterations=2), 255 - pixels.mean(axis=0), 0)
    row, column = ndimage.center_of_mass(dark)
    return np.array(file.transform * (left + column + 0.5, top + row + 0.5))


def largest(mask: np.ndarray) -> np.ndarray:
    parts, count = ndimage.label(mask)
    if not count:
        sys.exit("A plate can't be seen on the map.")
    return parts == 1 + int(np.argmax(ndimage.sum(mask, parts, range(1, count + 1))))


def check_map(path: Path, points: bool) -> float:
    """Prints how far the plates are off. Returns the largest error of a distance between two of them."""
    true = plates()
    with rasterio.open(path) as file:
        found = np.array([on_map(file, place) for place in true])
    away = found - true
    print("\n| Plate | East | North |\n|---|---|---|")
    for number, (east, north) in enumerate(away, 1):
        print(f"| {number} | {100 * east:+.0f} cm | {100 * north:+.0f} cm |")
    if points:
        fifth = 100 * np.hypot(*away[LEFT_OUT - 1])
        print(f"\nOpenDroneMap knew where they are, but not plate {LEFT_OUT}, which is off by {fifth:.0f} cm.")
    whole = away.mean(axis=0)
    rest = np.hypot(*(away - whole).T)
    pairs = list(itertools.combinations(range(len(true)), 2))
    length, seen = ([np.hypot(*(each[a] - each[b])) for a, b in pairs] for each in (true, found))
    off = np.array(seen) / np.array(length) - 1
    print(
        f"\nThe whole map is off by {np.hypot(*whole):.2f} m. Then a plate is still off by "
        f"{100 * np.sqrt((rest**2).mean()):.0f} cm (root mean square), and by at most {100 * rest.max():.0f} cm."
    )
    print(
        f"{len(off)} distances of {min(length):.0f} to {max(length):.0f} m are off by "
        f"{100 * off.min():+.2f} to {100 * off.max():+.2f} %."
    )
    return float(np.abs(off).max())


# --- the trees ---


def pattern(trees: np.ndarray) -> np.ndarray:
    """All places where a tree should be, with the pattern that fits best. Its rows may be a little bent."""
    steps = np.array(list(itertools.product(range(-60, 61), repeat=2)))
    first = trees[np.argmin(np.hypot(*(trees - trees.mean(axis=0)).T))]  # in the middle
    fit = np.array([first, *STEPS, (0, 0), (0, 0), (0, 0)])
    for reach in (4, 8, 12, 20, 60, 60, 60):  # from the middle to the edges
        near = bent(steps[np.abs(steps).max(axis=1) <= reach])
        away, nearest = cKDTree(near @ fit).query(trees)
        use = away < 2
        fit = np.linalg.lstsq(near[nearest[use]], trees[use])[0]
    return bent(steps) @ fit


def bent(steps: np.ndarray) -> np.ndarray:
    across, along = steps.T.astype(float)
    return np.column_stack([np.ones(len(steps)), across, along, across**2, along**2, across * along])


def check_trees(path: Path, place: rasterio.Affine) -> float:
    """Prints how many places have a tree of their own, and returns their share."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        trees = np.array([place * (float(row["x_px"]), float(row["y_px"])) for row in csv.DictReader(stream)])
    orchard = shapely.Polygon(ORCHARD)
    trees = trees[shapely.contains_xy(orchard.buffer(0.5), *trees.T)]
    places = pattern(trees)
    places = places[shapely.contains_xy(orchard, *places.T)]
    away, nearest = cKDTree(places).query(trees)
    elsewhere = (away >= NEAR).sum()
    own = np.bincount(nearest[away < NEAR], minlength=len(places))
    one, none, more = (own == 1).sum(), (own == 0).sum(), (own > 1).sum()
    print(f"\nThe template has found {len(trees)} trees. {elsewhere} of them aren't at a place of the pattern.")
    print(f"The pattern has {len(places)} places: {one} with one tree, {none} without, and {more} with more than one.")
    return float((own == 1).mean())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--points", action="store_true", help="With four ground control points")
    parser.add_argument("--small", action="store_true", help="Only the trees, on the small map of the package")
    parser.add_argument("--out", type=Path, help="Keep the results in this folder")
    parser.add_argument("--results", type=Path, help="Look at the results in this folder, and run nothing")
    given = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as folder:
        results = given.results or given.out or Path(folder) / "results"
        if not given.results:
            run(results, Path(folder), given.points, given.small)
        (path,) = [BUNDLED / "orchard-map" / "map.tif"] if given.small else results.glob("*.tif")
        off = 0 if given.small else check_map(path, given.points)
        with rasterio.open(path) as file:
            place = file.transform
        share = check_trees(results / "trees.csv", place)
    good = off <= MOST_OFF and share >= FEWEST
    needed = f"distances off by at most {100 * MOST_OFF:.0f} %, and one tree at {100 * FEWEST:.0f} % of the places"
    needed = needed.partition("and ")[2] if given.small else needed
    print(f"\n{'Passed' if good else 'FAILED'}. Needed: {needed}.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
