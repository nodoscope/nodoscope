"""Models from the internet, against the original programs. They are downloaded: uv run pytest -m live"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import skimage
from PIL import Image as Pillow

from nodoscope.core_nodes._networks import opened
from nodoscope.core_nodes.detect_objects import detect_objects
from nodoscope.core_nodes.load_images import load_images
from nodoscope.core_nodes.segment_with_model import segment_with_model
from nodoscope.engine.download import fetch
from nodoscope.engine.models import Models
from nodoscope.view import models as wizard
from nodoscope_sdk import Context, File, Model
from nodoscope_sdk.context import set_current

pytestmark = [pytest.mark.live, pytest.mark.timeout(600)]
#: What the original D-FINE-S finds in PyTorch with a score from 0.4 on, with its own way to prepare photos. They are
#: part of scikit-image, and free. A rocket is none of the things that it knows
DFINE_S = {
    "astronaut.png": [("person", 0.949, (17.4, 15.06, 363.52, 507.86))],
    "chelsea.png": [("cat", 0.9483, (0.29, 0.15, 410.28, 298.64))],
    "coffee.png": [
        ("cup", 0.9124, (170.73, 16.48, 422.7, 313.04)),
        ("dining table", 0.8642, (0.05, 0.56, 599.51, 396.23)),
        ("spoon", 0.8388, (316.07, 66.09, 424.87, 263.25)),
        ("spoon", 0.775, (325.07, 66.61, 425.25, 326.95)),
        ("spoon", 0.5029, (324.95, 186.47, 406.42, 326.94)),
    ],
    "motorcycle_left.png": [
        ("motorcycle", 0.9619, (92.72, 10.49, 685.84, 452.33)),
        ("motorcycle", 0.5681, (0.0, 125.65, 49.62, 230.06)),
    ],
    "rocket.jpg": [("boat", 0.6558, (268.18, 126.11, 377.86, 424.85))],
}
#: MODNet by Zhanghan Ke and others (Apache-2.0) says how much of each pixel belongs to a person
MODNET = "https://huggingface.co/Xenova/modnet/resolve/fa2fa546052fba4c08921230a26cc69a333fca12"
MODNET_FILES = {
    "onnx/model.onnx": ("07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9", 25_888_640),
    "preprocessor_config.json": ("07d83634b1fdd20142ca6e3fe55ab92b558f56d1b0f005ff3a7926f1c9e1165d", 365),
}


@pytest.fixture
def model(tmp_path: Path) -> Model:
    models = Models(tmp_path / "models")
    card = models.known["dfine-s"]
    return Model(models.get(card), card.model_dump(mode="json"))


def test_dfine_finds_the_same_as_the_original(model: Model, tmp_path: Path) -> None:
    ctx = Context(tmp_path, threads=4, send=lambda *_, **__: None)
    set_current(ctx)
    for name, expected in DFINE_S.items():
        photo = load_images(ctx, File(Path(skimage.__file__).parent / "data" / name))
        found = detect_objects(ctx, photo, model, score=0.4, same=0.99).objects
        order = np.argsort(-found["score"])
        assert [found["class"][row] for row in order] == [kind for kind, _, _ in expected]
        assert found["score"][order] == pytest.approx([score for _, score, _ in expected], abs=0.01)
        boxes = np.stack([found[side][order] for side in ("left", "top", "right", "bottom")], axis=1)
        assert np.abs(boxes - [box for _, _, box in expected]).max() < 1  # pixel
    set_current(None)


def test_the_wizard_describes_a_network_for_pixels_and_the_node_paints_the_same_as_a_plain_program(tmp_path) -> None:
    """The photo already has the size that the network wants, so there is only one way to resize it: not at all."""
    for name, (sha256, size) in MODNET_FILES.items():
        fetch(f"{MODNET}/{name}", tmp_path / "modnet" / name, sha256, size)
    photo = Path(skimage.__file__).parent / "data" / "astronaut.png"
    found = wizard.look(tmp_path / "modnet" / "onnx" / "model.onnx", tmp_path / "copy")
    card, file = found["card"], Path(found["path"])
    assert card["task"] == "segment" and card["output"]["finish"] == "none" and card["score"] == 0.5
    assert card["input"]["mean"] == card["input"]["sd"] == [0.5] * 3  # as the file next to the network says

    ctx = Context(tmp_path, threads=4, send=lambda *_, **__: None)
    set_current(ctx)
    shares = np.asarray(Pillow.open(photo)).astype("float32") / 255
    (person,) = opened(ctx, Model(file, card)).run(None, {"input": (shares * 2 - 1).transpose(2, 0, 1)[None]})
    labels = segment_with_model(ctx, load_images(ctx, File(photo)), Model(file, card)).read()
    set_current(None)
    assert np.array_equal(labels > 0, person[0, 0] >= 0.5) and 0.53 < (labels > 0).mean() < 0.54


def test_the_template_counts_animals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """As well as the documents say. Another processor may move one animal over the lowest score."""
    monkeypatch.setenv("NODOSCOPE_HOME", str(tmp_path / "home"))
    out = tmp_path / "results"
    for command in (["model", "dfine-s"], ["run", "count-animals", "--out", str(out)]):
        subprocess.run([sys.executable, "-m", "nodoscope", *command], check=True)
    said = re.search(
        r"In (\d+) images, a person had marked (\d+) objects\. (\d+) of them were found .*? of the (\d+) objects that",
        (out / "report.html").read_text(encoding="utf-8"),
    )
    images, marked, right, found = map(int, said.groups())
    assert (images, marked) == (12, 67) and found == pytest.approx(71, abs=1) and right == pytest.approx(50, abs=1)
