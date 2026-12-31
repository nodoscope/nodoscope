"""Makes networks, photos for them, and workflows whose models aren't on this computer.

dim.onnx and bright.onnx find rectangles, and painting.onnx and sorting.onnx say of every pixel what it is. The first
ones want their images from 0 to 255, and no file says so. The others are described in shapes.nodoscope.json and
pixels.nodoscope.json.

python network.py <folder>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT))

from tests import networks  # noqa: E402

folder = Path(sys.argv[1])
photos = folder / "photos"
photos.mkdir(parents=True, exist_ok=True)

SIDE = 320
DIM = [(105, 20, 20), (20, 105, 20), (20, 20, 105)]
for number in range(4):
    networks.photo(photos / f"photo_{number}.png", number, (SIDE, SIDE), DIM)

networks.rectangles(folder / "dim.onnx", SIDE, light=(1 / 255,) * 3)
networks.colours(folder / "painting.onnx", (SIDE, SIDE), light=(1 / 255,) * 3)
bright = networks.model(
    networks.rectangles(folder / "bright.onnx", SIDE),
    classes=["red", "green", "blue"],
    input={"width": SIDE, "height": SIDE},
    output={"layout": "boxes", "boxes": "boxes", "scores": "scores"},
    name="Bright shapes",
    score=0.3,
)
sorting = networks.colour_model(folder / "sorting.onnx", (SIDE, SIDE), name="Colours of pixels")
catalog = json.loads((ROOT / "packages/nodoscope/src/nodoscope/core_nodes/nodes.json").read_text("utf-8"))["nodes"]
version = {each["id"]: each["version"] for each in catalog}


def step(kind: str, left: int, **params: str) -> dict:
    return {"type": kind, "version": version[kind], "params": params, "ui": {"x": left, "y": 0}}


for name, kind, model in (("shapes", "detect_objects", bright), ("pixels", "segment_with_model", sorting)):
    workflow = {
        "nodoscope": 1,
        "name": name,
        "requires": {"models": {model.card["id"]: model.card}},
        "nodes": {
            "photos": step("core.load_images", 0, source="photos"),
            "find": step(f"core.{kind}", 330, model=model.card["id"]),
        },
        "wires": [{"from": ["photos", "image"], "to": ["find", "image"]}],
    }
    (folder / f"{name}.nodoscope.json").write_text(json.dumps(workflow), "utf-8")
