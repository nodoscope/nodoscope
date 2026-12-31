"""What a new network finds in photos, before it becomes a file for Nodoscope.

The photos are cut into parts, and the objects put together, by the same functions as in *Detect objects*. Only the
network itself runs in PyTorch on the graphics card, which is much faster.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import torch
from crops import Field, plants
from judge import Judged, average_precision, head, judged, line, values
from torch import nn

from nodoscope.contracts import ModelCard
from nodoscope.core_nodes._networks import Detector, Found
from nodoscope.core_nodes._sight import Eyes
from nodoscope.core_nodes.detect_objects import _in_parts
from nodoscope.core_nodes.load_images import load_images
from nodoscope_sdk import Context, File, Model
from nodoscope_sdk.context import set_current

SIZES = (2.0, 2.5, 3.0, 3.5, 5.0)  # millimetres
SCORES = (0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7)
LOWEST = 0.1
OVERLAP = 25  # percent, as usual in Detect objects


class Seen:
    """A network in PyTorch that answers like one in an ONNX file."""

    def __init__(self, model: nn.Module, kinds: list[str]) -> None:
        self._device = next(model.parameters()).device.type
        self._model = model.eval()
        card = {
            "id": "new", "name": "New", "about": "", "task": "detect", "classes": kinds, "looks_at": "tiles",
            "licence": "", "commercial": "unclear", "file": {"name": "new.onnx", "sha256": "0" * 64, "bytes": 1},
            "input": {"name": "images", "width": 640, "height": 640},
            "output": {"layout": "boxes", "boxes": "boxes", "scores": "scores"},
        }  # fmt: skip
        self._card = Model(Path("new.onnx"), ModelCard.model_validate(card).model_dump(mode="json"))

    def __call__(self, picture: np.ndarray, names: list[str]) -> list[np.ndarray]:
        with torch.no_grad(), torch.autocast(self._device, enabled=self._device == "cuda"):
            found = self._model(torch.from_numpy(picture)[None].to(self._device))
        middle, size = found["pred_boxes"][0].float().cpu().numpy().reshape(-1, 2, 2).transpose(1, 0, 2)
        scores = found["pred_logits"][0].float().sigmoid().cpu().numpy()
        if not np.isfinite(scores).all():
            raise SystemExit("The answer of the network isn't made of numbers.")
        return [np.concatenate([middle - size / 2, middle + size / 2], axis=1), scores]

    def find(self, photos: list[Path], by: float) -> list[Found]:
        """What it finds in photos if their pixels become so many times larger."""
        found = []
        with tempfile.TemporaryDirectory(prefix="nodoscope-") as name:
            ctx = Context(Path(name), threads=4, send=lambda *_, **__: None)
            set_current(ctx)
            for path in photos:
                image = load_images(ctx, File(path))
                detector = Detector(self, self._card, [], LOWEST, None)
                found.append(_in_parts(ctx, image, Eyes(ctx, image, self._card), detector, (by, by), OVERLAP, LOWEST))
            set_current(None)
        return found


def try_all(network: Seen, fields: list[Field], size: float) -> dict[str, list[Judged]]:
    results = {}
    for field in fields:
        there, found = plants(field), network.find(field.photos, size / field.pixel)
        results[field.name] = [
            judged(each.boxes, each.scores, there[path.name]) for path, each in zip(field.photos, found, strict=True)
        ]
    return results


def mean(results: dict[str, list[Judged]], score: float) -> np.ndarray:
    """Each field counts the same."""
    return np.mean([values(photos, score) for photos in results.values()], axis=0)


def choose(network: Seen, fields: list[Field]) -> None:
    """Prints what helps to choose the size of the pixels and the lowest score."""
    head("Pixels", "AP50", "Best score")
    results, best = {}, {}
    for size in SIZES:
        found = results[size] = try_all(network, fields, size)
        score = best[size] = max(SCORES, key=lambda score, found=found: mean(found, score)[0])
        precision = np.mean([average_precision(photos) for photos in found.values()])
        line(f"{size} mm", f"{precision:.3f}", score, of=mean(found, score))
    size = max(SIZES, key=lambda size: mean(results[size], best[size])[0])
    print(f"\nWith pixels of {size} mm:")
    head("Lowest score")
    for score in SCORES:
        line(score, of=mean(results[size], score), strong=score == best[size])
    print(f"\nWith pixels of {size} mm and scores from {best[size]} on:")
    head("Field")
    for name, photos in results[size].items():
        line(name, of=values(photos, best[size]))
