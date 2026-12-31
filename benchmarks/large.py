"""Does a map of 64 hectares with pixels of 2 cm fit into 2 GB of memory, and is the count still right?

    uv run python benchmarks/large.py [--side 40000] [--model <name>]

Makes a map of 40,000 x 40,000 pixels: an orchard of which we know every tree, on soil that isn't the same everywhere,
with a border without data and a layer that says so, like the maps of OpenDroneMap. Then it finds, measures and counts
the trees, draws them and saves tables and shapes, as a user would. `--model` looks at the whole map with a trained
model as well, for its memory and time. There isn't anything on the map that such a model knows.

No download. Needs 15 GB on the disk for a while, and about 6 minutes, or 11 with DeepForest.

Two nodes may work at the same time. That is how many Nodoscope allows itself on a computer with 2 to 3 GB of free
memory: one for each gigabyte. With more, there are more of them.

Fails if all processes together ever need more than 2 GB of memory, if one of them needs more than its gigabyte, or if
a count is more than 0.5 % off.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import psutil
import shapely

from nodoscope.core_nodes._gdal import rasterio, windows
from nodoscope.engine.home import home
from nodoscope.engine.models import Models

PIXEL = 0.02  # metres
CORNER = 500_000.0, 5_000_000.0  # of the map, in EPSG:32630
STEPS = 7.0, 6.0  # metres from tree to tree
PLOTS = 4  # in each direction
BLOCK = 2048  # pixels of the map that are made at once
WORKERS = 2
MOST_TOGETHER, MOST_ALONE, MOST_OFF = 2e9, 1e9, 0.005


class Orchard:
    """Every pixel comes from its place alone, so the parts can be made in any order."""

    def __init__(self, side: int) -> None:
        rng = np.random.default_rng(7)
        self.side, metres = side, side * PIXEL
        #: The part with data, in metres from the corner at the top left
        around = np.array([(0.02, 0.10), (0.55, 0.01), (0.99, 0.12), (0.97, 0.80), (0.60, 0.99), (0.05, 0.93)])
        self.seen = shapely.Polygon(around * metres)
        self.plots = np.linspace(0.12, 0.84, PLOTS + 1) * metres
        places = np.stack(np.meshgrid(*(np.arange(step, metres, step) for step in STEPS)), axis=-1).reshape(-1, 2)
        places += rng.uniform(-0.3, 0.3, places.shape)
        self.sizes = rng.uniform(0.9, 2.2, len(places))  # radius in metres
        whole = shapely.contains(self.seen.buffer(-2.5), shapely.points(places)) & (rng.random(len(places)) < 0.95)
        self.trees, self.sizes = places[whole], self.sizes[whole]
        fine = rng.normal(0, 2, (2 * BLOCK, 2 * BLOCK, 3))
        coarse = cv2.resize(rng.normal(0, 9, (32, 32)), (2 * BLOCK, 2 * BLOCK), interpolation=cv2.INTER_CUBIC)
        self._soil = (np.array([150, 120, 95]) + fine + coarse[..., None]).clip(1, 255).astype(np.uint8)
        self._leaves = (np.array([70, 105, 50]) + 5 * fine).clip(1, 255).astype(np.uint8)

    def part(self, column: int, line: int, width: int, height: int) -> np.ndarray:
        """Four channels. The last one says where there is data."""
        across, down = column // BLOCK * 331 % BLOCK, line // BLOCK * 677 % BLOCK  # not the same in each block
        view = slice(down, down + height), slice(across, across + width)
        pixels = self._soil[view].copy()
        crowns = np.zeros((height, width), np.uint8)
        middles, sizes = self.trees / PIXEL - (column, line), self.sizes / PIXEL
        near = ((middles > -sizes.max()) & (middles < (width + sizes.max(), height + sizes.max()))).all(axis=1)
        for middle, size in zip(middles[near], sizes[near], strict=True):
            cv2.circle(crowns, np.round(middle).astype(int).tolist(), round(size), 1, cv2.FILLED)
        pixels[crowns > 0] = self._leaves[view][crowns > 0]
        data = np.zeros((height, width), np.uint8)
        outline = np.round(np.array(self.seen.exterior.coords) / PIXEL - (column, line)).astype(np.int32)
        cv2.fillPoly(data, [outline], 255)
        return np.dstack([pixels, data]) * (data > 0)[..., None]

    def write(self, path: Path) -> None:
        about = {
            "driver": "GTiff", "width": self.side, "height": self.side, "count": 4, "dtype": "uint8",
            "crs": "EPSG:32630", "transform": rasterio.transform.from_origin(*CORNER, PIXEL, PIXEL),
            "tiled": True, "blockxsize": 512, "blockysize": 512, "compress": "DEFLATE", "zlevel": 1,
            "photometric": "RGB", "alpha": "yes", "bigtiff": "YES", "num_threads": "ALL_CPUS",
        }  # fmt: skip
        places = [(x, y) for y in range(0, self.side, BLOCK) for x in range(0, self.side, BLOCK)]
        with rasterio.open(path, "w", **about) as file, ThreadPoolExecutor(4) as threads:
            for first in range(0, len(places), 16):  # not all of it in memory at once
                some = [
                    windows.Window(x, y, min(BLOCK, self.side - x), min(BLOCK, self.side - y))
                    for x, y in places[first : first + 16]
                ]
                made = threads.map(lambda each: self.part(each.col_off, each.row_off, each.width, each.height), some)
                for window, pixels in zip(some, made, strict=True):
                    file.write(np.moveaxis(pixels, 2, 0), window=window)

    def plot(self, column: int, line: int) -> tuple[str, list[list[float]], int]:
        """Its name, its corners on the ground, and how many trees have their middle in it."""
        (left, right), (top, bottom) = self.plots[column : column + 2], self.plots[line : line + 2]
        corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
        inside = ((self.trees >= (left, top)) & (self.trees < (right, bottom))).all(axis=1).sum()
        return f"{line + 1}-{column + 1}", [[CORNER[0] + x, CORNER[1] - y] for x, y in corners], int(inside)


def workflow(path: Path, plots: list[tuple[str, list[list[float]], int]], model: str | None) -> dict:
    areas = [{"name": name, "corners": corners} for name, corners, _ in plots]
    nodes = {
        "map": ("load_images", "1.1.0", {"source": [str(path)]}),
        "green": ("colour_index", "1.0.0", {}),
        "smooth": ("smooth", "1.1.0", {"size": 4}),
        "plants": ("threshold", "1.1.0", {"method": "fixed", "value": 2}),
        "clean": ("clean_up", "1.0.0", {"smallest": 1000}),
        "split": ("split_objects", "1.1.0", {"narrower": 20}),
        "measure": ("measure_objects", "1.1.0", {"unit": "m"}),
        "plots": ("draw_regions", "1.0.0", {"areas": [{"crs": "EPSG:32630", "areas": areas}]}),
        "count": ("count_per_region", "1.1.0", {}),
        "cover": ("measure_cover", "1.0.0", {}),
        "picture": ("draw_objects", "1.3.0", {}),
        "objects": ("export_objects", "1.1.0", {"kind": "geopackage"}),
        "trees": ("export_table", "1.1.0", {"name": "trees", "kind": "csv"}),
        "table": ("export_table", "1.1.0", {"name": "plots", "kind": "csv"}),
    }
    wires = [
        "map.image > green.image", "green.image > smooth.image", "smooth.image > plants.image",
        "plants.labels > clean.labels", "clean.labels > split.labels", "split.labels > measure.labels",
        "map.image > plots.image", "measure.objects > count.objects", "plots.regions > count.regions",
        "split.labels > cover.labels", "count.regions > cover.regions", "map.image > picture.image",
        "measure.objects > picture.objects", "measure.objects > objects.objects", "measure.objects > trees.table",
        "cover.regions > table.table",
    ]  # fmt: skip
    models = {}
    if model:
        card = Models(home() / "models").all()[model]
        models[model] = card.model_dump(mode="json")
        nodes |= {"find": ("detect_objects", "1.0.0", {"model": model}), "found": ("summarise", "1.2.0", {})}
        wires += ["map.image > find.image", "find.objects > found.objects"]
    return {
        "nodoscope": 1,
        "name": "A large map",
        "requires": {"packs": {}, "models": models},
        "nodes": {
            name: {"type": f"core.{kind}", "version": version, "params": params}
            for name, (kind, version, params) in nodes.items()
        },
        "wires": [
            {"from": one.split("."), "to": other.split(".")} for one, other in (wire.split(" > ") for wire in wires)
        ],
    }


def watched(command: list[str], **more: Any) -> tuple[float, int, int]:
    """Runs it. Seconds, and the most memory of all of its processes together and of the largest one, in bytes."""
    began, together, largest = time.monotonic(), 0, 0
    program = subprocess.Popen(command, **more)
    main = psutil.Process(program.pid)
    while program.poll() is None:
        try:
            sizes = [own_memory(each) for each in (main, *main.children(recursive=True))]
        except psutil.NoSuchProcess:
            break
        together, largest = max(together, sum(sizes)), max(largest, *sizes)
        time.sleep(0.1)
    if program.wait():
        sys.exit("The workflow failed.")
    return time.monotonic() - began, together, largest


def own_memory(process: psutil.Process) -> int:
    """Without what it shares with other processes. 0 if it has ended meanwhile."""
    try:
        return process.memory_full_info().uss
    except psutil.Error:
        return 0


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--side", type=int, default=40_000, help="Pixels of the map in each direction")
    parser.add_argument("--model", help="Also look for things with this model, which has to be on this computer")
    parser.add_argument("--folder", type=Path, help="Where there is room for the map, instead of the temporary folder")
    given = parser.parse_args()
    orchard = Orchard(given.side)
    plots = [orchard.plot(column, line) for line in range(PLOTS) for column in range(PLOTS)]
    with tempfile.TemporaryDirectory(prefix="nodoscope-", dir=given.folder, ignore_cleanup_errors=True) as folder:
        path, out, flow = Path(folder, "orchard.tif"), Path(folder, "results"), Path(folder, "large.json")
        began = time.monotonic()
        orchard.write(path)
        size, needed = path.stat().st_size / 1e9, time.monotonic() - began
        print(f"{given.side:,} x {given.side:,} pixels, {size:.2f} GB, made in {needed:.0f} s", flush=True)
        flow.write_text(json.dumps(workflow(path, plots, given.model)), encoding="utf-8")
        place = Path(folder, "home")  # so the cache is deleted afterwards
        for each in (given.model, f"own/{given.model}"):
            if given.model and (there := home() / "models" / each).is_dir():
                shutil.copytree(there, place / "models" / each)
        command = [sys.executable, "-m", "nodoscope", "run", str(flow), "--out", str(out), "--workers", str(WORKERS)]
        seconds, together, largest = watched(command, env={**os.environ, "NODOSCOPE_HOME": str(place)})
        found, counted = rows(out / "trees.csv"), {row["region"]: row for row in rows(out / "plots.csv")}
    print(f"\n{seconds:.0f} s, {together / 1e9:.2f} GB of memory, {largest / 1e9:.2f} GB in the largest process")
    print(f"\n| | Trees | Found |\n|---|---|---|\n| Map | {len(orchard.trees):,} | {len(found):,} |")
    pairs = [(len(orchard.trees), len(found))]
    for name, _, there in plots:
        pairs.append((there, int(counted[name]["count"])))
        print(f"| Plot {name} | {there:,} | {pairs[-1][1]:,} |")
    area = sum(float(row["area_m2"]) for row in found) / (np.pi * orchard.sizes**2).sum()
    print(f"\nThe trees have {area:.1%} of their true area.")
    off = max(abs(got / there - 1) for there, got in pairs)
    good = together <= MOST_TOGETHER and largest <= MOST_ALONE and off <= MOST_OFF
    most = f"{MOST_OFF:.1%}, {MOST_TOGETHER / 1e9:.0f} GB together and {MOST_ALONE / 1e9:.0f} GB in each process"
    print(f"\n{'Passed' if good else 'FAILED'}: the worst count is {off:.1%} off. The most that is allowed: {most}.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
