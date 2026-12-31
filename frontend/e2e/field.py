"""Makes a small map of a field with four plots, and workflows for it as a program would write them, without places.

field.nodoscope.json reads the plots from a file. In drawing.nodoscope.json the user has to draw them.

python field.py <folder>
"""

from __future__ import annotations

import json
import sys
from importlib.resources import files
from pathlib import Path

import numpy as np
import rasterio
from affine import Affine
from rasterio.warp import transform

folder = Path(sys.argv[1])
folder.mkdir(parents=True, exist_ok=True)

CRS, CM = "EPSG:32630", 4
WIDTH, HEIGHT = 1500, 1100
PLACE = Affine(CM / 100, 0, 420000, 0, -CM / 100, 4580000)
TURN = Affine.translation(WIDTH / 2, HEIGHT / 2) @ Affine.rotation(8)  # from the field, its middle at 0, to the map

random = np.random.default_rng(3)
down, across = np.mgrid[:HEIGHT, :WIDTH]
x, y = ~TURN @ (across + 0.5, down + 0.5)  # where in the field each pixel is
seen = (abs(x) < 640) & (abs(y) < 420)
soil = np.array([168, 146, 120]) + random.normal(0, 7, (HEIGHT, WIDTH, 1))
#: Plants every 60 x 70 px. In the plots on the right they are larger.
radius = np.where(x < 0, 13, 20)
plant = np.hypot((x + 600) % 60 - 30, (y + 420) % 70 - 35) < radius
pixels = np.where(plant[..., None], np.array([70, 120, 52]) + random.normal(0, 9, (HEIGHT, WIDTH, 1)), soil)
bands = np.dstack([pixels.clip(0, 255), np.where(seen, 255, 0)]).astype("uint8")
bands[~seen] = 0
with rasterio.open(
    folder / "field.tif", "w", driver="GTiff", width=WIDTH, height=HEIGHT, count=4, dtype="uint8", crs=CRS,
    transform=PLACE, photometric="RGB", alpha="yes", tiled=True, compress="deflate",
) as file:  # fmt: skip
    file.write(np.moveaxis(bands, 2, 0))


def plot(name: str, left: float, top: float) -> dict[str, object]:
    corners = [(left, top), (left + 540, top), (left + 540, top + 350), (left, top + 350), (left, top)]
    points = [PLACE @ (TURN @ corner) for corner in corners]
    degrees = transform(CRS, "EPSG:4326", *zip(*points, strict=True))
    ring = [[round(lon, 9), round(lat, 9)] for lon, lat in zip(*degrees, strict=True)]
    return {"type": "Feature", "properties": {"plot": name}, "geometry": {"type": "Polygon", "coordinates": [ring]}}


plots = [plot("A1", -600, -385), plot("A2", 60, -385), plot("B1", -600, 35), plot("B2", 60, 35)]
(folder / "plots.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": plots}), "utf-8")

nodes = {
    "map": ("core.load_images", {"source": "field.tif"}),
    "plots": ("core.load_regions", {"file": "plots.geojson"}),
    "green": ("core.colour_index", {}),
    "plants": ("core.threshold", {"method": "fixed", "value": 2}),
    "measure": ("core.measure_objects", {}),
    "count": ("core.count_per_region", {}),
    "cover": ("core.measure_cover", {}),
    "draw": ("core.draw_objects", {"colour_by": "cover_pct", "fill": 45, "numbers": True}),
}
wires = """map.image green.image, map.image plots.image, green.image plants.image, plants.labels measure.labels,
measure.objects count.objects, plots.regions count.regions, plants.labels cover.labels, count.regions cover.regions,
map.image draw.image, cover.regions draw.objects"""
catalog = json.loads((files("nodoscope") / "core_nodes" / "nodes.json").read_text("utf-8"))["nodes"]
version = {each["id"]: each["version"] for each in catalog}


def write(name: str, nodes: dict[str, tuple[str, dict]], wires: str) -> None:
    workflow = {
        "nodoscope": 1,
        "name": name.title(),
        "nodes": {id: {"type": kind, "version": version[kind], "params": set} for id, (kind, set) in nodes.items()},
        "wires": [{"from": a.split("."), "to": b.split(".")} for a, b in (each.split() for each in wires.split(","))],
    }
    (folder / f"{name}.nodoscope.json").write_text(json.dumps(workflow), "utf-8")


write("field", nodes, wires)
by_hand = {"plots": ("core.draw_regions", {}), "hand": ("core.count_by_hand", {})}
write("drawing", {**nodes, **by_hand}, f"{wires}, map.image hand.image, plots.regions hand.regions")
