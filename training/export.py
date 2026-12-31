"""Turn the original weights of a model into an ONNX file with a card, and check that it still finds the same.

    uv run --project training training/export.py dfine-n             # or deepforest-tree

Takes about a minute. The first time, it also downloads the weights and the original program. The result is the folder
.cache/exports/<model> with an ONNX file and its card. The same weights and libraries always give the same file, byte
by byte.

Fails if the original program in PyTorch and Nodoscope with the new file don't find the same objects in some photos, or
if a box differs by more than 1 pixel or a score by more than 0.01.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

import numpy as np
from hub import card_of
from originals import CACHE, ORIGINALS, Original
from PIL import Image

from nodoscope.contracts import ModelCard
from nodoscope.core_nodes._networks import Network, shared
from nodoscope.core_nodes.detect_objects import detect_objects
from nodoscope.core_nodes.load_images import load_images
from nodoscope_sdk import Context, File, Model
from nodoscope_sdk.context import set_current

MOST_PIXELS, MOST_SCORE = 1.0, 0.01  # that a box and its score may differ
OPSET = 17  # new enough for these networks, and old enough for every program that reads ONNX files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("model", choices=ORIGINALS)
    parser.add_argument("--measure", action="store_true", help="Only measure the exported file, in a new process")
    options = parser.parse_args()
    folder = CACHE / "exports" / options.model
    if options.measure:
        print(json.dumps(measure(opened(folder))))
        return 0

    original = ORIGINALS[options.model]()
    known = json.loads(card_of(options.model).read_text(encoding="utf-8"))
    file = folder / f"{options.model}.onnx"
    export(original, known["input"], file)
    content = file.read_bytes()
    about = {"name": file.name, "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
    if same_file := about.items() <= known["file"].items():
        about = known["file"]  # it may also say where everybody can download it
    card = ModelCard.model_validate(known | {"file": about})
    (folder / "card.json").write_text(
        json.dumps(known | {"file": about}, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"{file}: {len(content) / 1e6:.1f} MB, sha256 {about['sha256']}")
    print("The same file as before." if same_file else "ANOTHER file than the one on the card.")

    result = compare(original, opened(folder))
    print(
        f"{result.photos} photos with {result.objects} objects: {result.missing} missing, {result.extra} extra. Boxes "
        f"differ by up to {result.pixels:.4f} px, scores by up to {result.score:.5f}."
    )
    speed = json.loads(
        subprocess.run(
            [sys.executable, __file__, options.model, "--measure"], check=True, capture_output=True, text=True
        ).stdout
    )
    print(
        f"{speed['seconds']:.2f} s for one picture, {speed['memory_mb']} MB of memory. The card says {card.seconds} s "
        f"and {card.memory_mb} MB."
    )
    good = not result.missing and not result.extra and result.pixels <= MOST_PIXELS and result.score <= MOST_SCORE
    print(
        f"\n{'Passed' if good else 'FAILED'}. To use it:\n  uv run nodoscope model {file} --card {folder / 'card.json'}"
    )
    return 0 if good else 1


def export(original: Original, wants: dict, file: Path) -> None:
    import onnx
    import torch

    file.parent.mkdir(parents=True, exist_ok=True)
    names = "images", "boxes", "scores"
    example = torch.zeros(2, len(wants.get("channels", "rgb")), wants["height"], wants["width"])
    with torch.no_grad():
        torch.onnx.export(
            original.network,
            (example,),
            str(file),
            input_names=names[:1],
            output_names=names[1:],
            opset_version=OPSET,
            dynamo=False,  # the new exporter gives larger files, which a few programs can't read yet
            dynamic_axes={name: {0: "n"} for name in names},
        )
    onnx.checker.check_model(str(file))


def opened(folder: Path) -> Model:
    card = ModelCard.model_validate_json((folder / "card.json").read_bytes())
    return Model(folder / card.file.name, card.model_dump(mode="json"))


class Compared(NamedTuple):
    photos: int
    objects: int
    missing: int
    extra: int
    pixels: float  # the largest difference between two boxes of the same object
    score: float


def compare(original: Original, model: Model) -> Compared:
    """The original program against the node, with the same photos and the values that the original program uses."""
    objects = missing = extra = 0
    pixels = score = 0.0
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as name:
        folder = Path(name)
        ctx = Context(folder, threads=8, send=lambda *_, **__: None)
        set_current(ctx)
        photos = original.photos(folder)
        for path in photos:
            with Image.open(path) as photo:
                truth = original.find(photo.convert("RGB"))
            truth = truth.where(np.flatnonzero(truth.scores >= original.score))
            same = 1.0 if original.overlap is None else original.overlap
            table = detect_objects(ctx, load_images(ctx, File(path)), model, score=original.score, same=same).objects
            boxes = np.stack([table[side] for side in ("left", "top", "right", "bottom")], axis=1).reshape(-1, 4)
            kinds = np.array([model.classes.index(kind) for kind in table["class"]], int)
            free = np.ones(len(boxes), bool)
            for box, kind, value in zip(truth.boxes, truth.kinds, truth.scores, strict=True):
                close = shared(box, boxes) * free * (kinds == kind) if len(boxes) else np.zeros(1)
                if close.max() < 0.5:
                    missing += 1
                    continue
                partner = close.argmax()
                free[partner] = False
                pixels = max(pixels, float(np.abs(boxes[partner] - box).max()))
                score = max(score, float(abs(table["score"][partner] - value)))
            objects += len(truth.boxes)
            extra += int(free.sum())
        set_current(None)
    return Compared(len(photos), objects, missing, extra, pixels, score)


def measure(model: Model) -> dict[str, float]:
    """Time and memory, as Nodoscope runs the network with 8 threads. Needs a process of its own."""
    import onnxruntime  # noqa: F401 - what the library itself needs doesn't count
    import psutil

    process = psutil.Process()
    wants = model.card["input"]
    pictures = np.random.default_rng(0).random((4, len(wants["channels"]), wants["height"], wants["width"]), "float32")
    before = process.memory_info().rss
    network = Network(Context(threads=8, send=lambda *_, **__: None), model)
    names, seconds, end = [model.card["output"][part] for part in ("boxes", "scores")], [], time.perf_counter() + 5
    while len(seconds) < 6 or time.perf_counter() < end:
        begin = time.perf_counter()
        network(pictures[len(seconds) % 4], names)
        seconds.append(time.perf_counter() - begin)
    memory = process.memory_info()
    most = getattr(memory, "peak_wset", memory.rss)  # only Windows knows the most that it ever was
    return {"seconds": statistics.median(seconds[1:]), "memory_mb": round((most - before) / 1e6)}


if __name__ == "__main__":
    sys.exit(main())
