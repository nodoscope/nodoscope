"""The original models in PyTorch: where their files come from, and how they are wrapped for the export.

Each wrapped network takes `images` (N x 3 x height x width, RGB, from 0 to 1). It gives `boxes` (N x K x 4: left, top,
right, bottom, from 0 to 1) and `scores` (N x K x classes, from 0 to 1). Everything that the original program does with
an image before and after is inside of the network.
"""

from __future__ import annotations

import itertools
import math
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import torch
from PIL import Image
from torch import nn

from nodoscope.core_nodes._networks import Found
from nodoscope.core_nodes._tiles import once
from nodoscope.engine.download import fetch
from nodoscope_sdk import Tile

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache"
SCREEN = 640  # D-FINE sees every photo with so many pixels each way

DFINE = "https://github.com/Peterande/D-FINE.git", "c09540b2475cc6eff45b1e1322bbb28eea19bb26"
DFINE_FILES = "https://github.com/Peterande/storage/releases/download/dfinev1.0"
#: The ones that were trained only with COCO. Those with "obj365" may not be free for commercial use.
DFINE_WEIGHTS = {
    "n": ("dfine_n_coco.pth", "41973938d2784d38a9836990d805b8392855ebf611aba55f0f7add90e110744c", 15_489_558),
    "s": ("dfine_s_coco.pth", "48a6c8cc43eb57186843f752e2e8461ddd3326e0d3c575e71e6e960844683e89", 41_841_422),
}
#: The network that comes with the photos of MatchPlant
MAIZE_FILES = "https://zenodo.org/api/records/14856123/files"
MAIZE = "Pre-trained model_Faster R-CNN.pt"
MAIZE_HASH, MAIZE_SIZE = "1091c5ee6eda21958ba6629a88fbbb6911f6a95e401169781828ff4523709e35", 345_579_577
TREES = "https://huggingface.co/weecology/deepforest-tree/resolve/cc21436bc5d572dde8ff5f93c1e71a32f563cace"
TREE_FILES = [
    ("config.json", "521e0149f0b060237c6994a69bffdff53ce5deb3beb854dad2752a3f8dd49bc4", 235),
    ("model.safetensors", "d37a7af0b5ba2754282a80d41b4c7b66e8c7149234df5bf3f41bdaf57d329fc8", 129_049_980),
]


class Original(NamedTuple):
    network: nn.Module  # wrapped, ready for the export
    find: Callable[[Image.Image], Found]  # what the original program finds in a photo, with its own way to prepare it
    photos: Callable[[Path], list[Path]]  # puts some photos into a folder, on which both can be compared
    score: float  # from which on the original program itself counts an object
    overlap: float | None  # so much of the joint area, two of its boxes share at most. None: it doesn't look at that
    cut: Callable[[Image.Image], Found] | None = None  # `find` for a large photo, if the program can cut it into parts


# --- D-FINE ---


def dfine(model: nn.Module, photos: Callable[[Path], list[Path]], score: float) -> Original:
    from torchvision.transforms.v2 import functional as F

    model = model.deploy().eval()

    def find(photo: Image.Image) -> Found:
        """The steps with which D-FINE tests itself. A candidate is one object, so only its best class counts."""
        small = F.resize(photo, [SCREEN, SCREEN])
        with torch.no_grad():
            found = model(F.to_dtype(F.pil_to_tensor(small), torch.float32, scale=True)[None])
        scores, boxes = found["pred_logits"][0].sigmoid().numpy(), _corners(found["pred_boxes"])[0].numpy()
        boxes = np.clip(boxes, 0, 1) * np.tile([photo.width, photo.height], 2)
        return Found(boxes.astype("float64"), scores.argmax(axis=1), scores.max(axis=1), None)

    return Original(_DFine(model).eval(), find, photos, score, overlap=None)


def load_trained(name: str) -> tuple[nn.Module, list[str]]:
    """What train.py has made, and the kinds of objects that it knows."""
    saved = torch.load(CACHE / "models" / f"{name}.pth", map_location="cpu", weights_only=True)
    model = load_dfine("s", num_classes=len(saved["kinds"]), remap_mscoco_category=False).model
    model.load_state_dict(saved["model"])
    return model, saved["kinds"]


def load_dfine(size: str, **other: Any) -> Any:
    """What the settings of D-FINE describe, above all its `.model` with the weights for everyday things.

    With `other` settings, such as another number of classes, those parts begin anew that don't fit any more.
    """
    folder, (name, sha256, length) = _program_of_dfine(), DFINE_WEIGHTS[size]
    weights = fetch(f"{DFINE_FILES}/{name}", CACHE / "models" / name, sha256, length)
    sys.path.insert(0, str(folder))
    from src.core import YAMLConfig  # the folder of D-FINE is really called that

    config = YAMLConfig(str(folder / f"configs/dfine/dfine_hgnetv2_{size}_coco.yml"), **other)
    config.yaml_cfg["HGNetv2"]["pretrained"] = False  # otherwise it downloads weights that are overwritten anyway
    saved = torch.load(weights, map_location="cpu", weights_only=True)
    state, shapes = saved["ema"]["module"] if "ema" in saved else saved["model"], config.model.state_dict()
    if other:
        state = shapes | {name: each for name, each in state.items() if each.shape == shapes[name].shape}
    config.model.load_state_dict(state)
    return config


def _program_of_dfine() -> Path:
    """As it was when this script was written. Git makes sure that it is that one."""
    (address, commit), folder = DFINE, CACHE / "src" / "D-FINE"

    def git(*command: str) -> str:
        done = subprocess.run(["git", "-C", str(folder), *command], check=True, capture_output=True, text=True)
        return done.stdout.strip()

    if not folder.exists():
        folder.mkdir(parents=True)
        git("init", "--quiet")
        git("fetch", "--quiet", "--depth", "1", address, commit)
        git("checkout", "--quiet", "FETCH_HEAD")
    if git("rev-parse", "HEAD") != commit or git("status", "--porcelain"):
        raise SystemExit(f"{folder} holds another version of D-FINE. Move it away, and this script gets the right one.")
    return folder


class _DFine(nn.Module):
    def __init__(self, model: nn.Module) -> None:
        super().__init__()
        self.model = model

    def forward(self, images: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        found = self.model(images)
        return _corners(found["pred_boxes"]), found["pred_logits"].sigmoid()


def _corners(boxes: torch.Tensor) -> torch.Tensor:
    middle, size = boxes.split(2, dim=-1)
    return torch.cat([middle - size / 2, middle + size / 2], dim=-1)


def _plots(folder: Path) -> list[Path]:
    """Parts of photos of young maize, as large as the network wants them. It was trained with them, not tested."""
    sys.path.append(str(ROOT / "benchmarks"))
    from crops import fields

    parts = []
    [field] = fields(CACHE / "data" / "crops", ("maize/2_castetis_2019_1",))
    for path in field.photos:
        photo = Image.open(path).convert("RGB")
        for left in range(0, photo.width - SCREEN + 1, SCREEN):
            parts.append(folder / f"{path.stem}-{left}.png")
            photo.crop((left, 0, left + SCREEN, SCREEN)).save(parts[-1])
    return parts


def _photos(folder: Path) -> list[Path]:
    """Some that come with Nodoscope and with scikit-image. Nobody has trained the network with them."""
    import skimage

    import nodoscope

    names = "astronaut.png", "chelsea.png", "coffee.png", "motorcycle_left.png", "rocket.jpg"
    animals = Path(nodoscope.__file__).parent / "samples" / "animals-12" / "images"
    return [*sorted(animals.glob("*.jpg")), *(Path(skimage.__file__).parent / "data" / name for name in names)]


# --- DeepForest ---


def trees() -> Original:
    from deepforest.models.retinanet import RetinaNetHub

    folder = CACHE / "models" / "deepforest-tree"
    for name, sha256, length in TREE_FILES:
        fetch(f"{TREES}/{name}", folder / name, sha256, length)
    score, overlap = 0.1, 0.05  # as DeepForest itself has them
    settings = {"nms_thresh": overlap, "score_thresh": score}
    model = RetinaNetHub.from_pretrained(str(folder), num_classes=1, label_dict={"Tree": 0}, **settings).eval()

    def find(photo: Image.Image) -> Found:
        images = torch.tensor(np.asarray(photo, "float32")).permute(2, 0, 1)[None] / 255
        with torch.no_grad():
            found = model(images)[0]
        return Found(found["boxes"].double().numpy(), found["labels"].numpy(), found["scores"].numpy(), None)

    def cut(photo: Image.Image) -> Found:
        """In parts of 400 x 400 pixels that overlap by 5 %, as DeepForest does it if nobody says anything else."""
        from deepforest import main

        program = main.deepforest(model=model, config_args={"num_classes": 1})
        program.set_labels({"Tree": 0})
        program.create_trainer(logger=False, enable_progress_bar=False)  # otherwise it leaves a folder with logs
        found = program.predict_tile(image=np.asarray(photo, "float32"))
        if found is None:
            return Found(np.zeros((0, 4)), np.zeros(0, int), np.zeros(0), None)
        boxes = found[["xmin", "ymin", "xmax", "ymax"]].to_numpy("float64")
        return Found(boxes, np.zeros(len(boxes), int), found["score"].to_numpy(), None)

    return Original(_Trees(model).eval(), find, _forests, score, overlap, cut)


class _Trees(nn.Module):
    """Looks at 400 x 400 pixels. Inside, they become 800, because torchvision enlarges every image to that."""

    INSIDE = 800

    def __init__(self, model: nn.Module) -> None:
        super().__init__()
        from torchvision.models.detection.image_list import ImageList

        self.backbone, self.head = model.backbone, model.head
        self.register_buffer("mean", torch.tensor(model.transform.image_mean).view(1, 3, 1, 1))
        self.register_buffer("sd", torch.tensor(model.transform.image_std).view(1, 3, 1, 1))
        blank = torch.zeros(1, 3, self.INSIDE, self.INSIDE)
        with torch.no_grad():
            features = list(self.backbone(blank).values())
            anchors = model.anchor_generator(ImageList(blank, [(self.INSIDE, self.INSIDE)]), features)[0]
        # torchvision takes only the 1,000 best candidates of each level, before it removes doubles. In a dense forest
        # there are many more, and without this rule we would find dozens of trees that the original doesn't.
        per_place = model.anchor_generator.num_anchors_per_location()
        counts = [each.shape[2] * each.shape[3] * number for each, number in zip(features, per_place, strict=True)]
        self.levels = [(sum(counts[:at]), count) for at, count in enumerate(counts)]
        self.candidates = model.topk_candidates
        size = anchors[:, 2:] - anchors[:, :2]
        self.register_buffer("size", size)
        self.register_buffer("middle", anchors[:, :2] + size / 2)
        self.register_buffer("weights", torch.tensor(model.box_coder.weights, dtype=torch.float32))
        self.most = float(model.box_coder.bbox_xform_clip)

    def forward(self, images: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        images = (images - self.mean) / self.sd
        large = nn.functional.interpolate(images, (self.INSIDE, self.INSIDE), mode="bilinear", align_corners=False)
        found = self.head(list(self.backbone(large).values()))
        move = found["bbox_regression"] / self.weights
        middle = move[..., :2] * self.size + self.middle
        half = move[..., 2:].clamp(max=self.most).exp() * self.size / 2
        boxes = (torch.cat([middle - half, middle + half], dim=-1) / self.INSIDE).clamp(0, 1)
        scores = found["cls_logits"].sigmoid()
        best = scores.amax(dim=-1)
        chosen = [
            best[:, begin : begin + count].topk(min(self.candidates, count), dim=1).indices + begin
            for begin, count in self.levels
        ]
        rows = torch.cat(chosen, dim=1).unsqueeze(-1)
        return boxes.gather(1, rows.expand(-1, -1, 4)), scores.gather(1, rows.expand(-1, -1, scores.shape[-1]))


def _forests(folder: Path) -> list[Path]:
    """Parts of the images that come with DeepForest, as large as the network wants them."""
    import deepforest

    parts, size = [], 400
    for path in sorted((Path(deepforest.__file__).parent / "data").glob("*.png")):
        photo = Image.open(path).convert("RGB")
        for top in range(0, photo.height - size + 1, size):
            for left in range(0, photo.width - size + 1, size):
                parts.append(folder / f"{path.stem}-{left}-{top}.png")
                photo.crop((left, top, left + size, top + size)).save(parts[-1])
    return parts[::3]


# --- the Faster R-CNN of MatchPlant ---


def maize() -> Original:
    """It comes with the photos of MatchPlant, https://doi.org/10.5281/zenodo.14856123 (CC-BY-4.0).

    Only for the comparison in benchmarks/stand_count.py, so there is no way to export it.
    """
    from torchvision.models.detection import fasterrcnn_resnet50_fpn_v2

    address = f"{MAIZE_FILES}/{MAIZE.replace(' ', '%20')}/content"
    path = fetch(address, CACHE / "models" / MAIZE, MAIZE_HASH, MAIZE_SIZE)
    # Beside the weights, the file holds a few numbers in the format of NumPy.
    numbers = [(np._core.multiarray.scalar, "numpy.core.multiarray.scalar"), np.dtype, type(np.dtype("float64"))]
    with torch.serialization.safe_globals(numbers):
        weights = torch.load(path, map_location="cpu", weights_only=True)["model_state_dict"]
    settings = {"min_size": 980, "max_size": 1240, "box_detections_per_img": 200, "rpn_post_nms_top_n_test": 500}
    score, overlap, side, more = 0.05, 0.5, 1024, 100  # as MatchPlant itself has them
    model = fasterrcnn_resnet50_fpn_v2(
        weights=None, weights_backbone=None, num_classes=2, box_score_thresh=score, box_nms_thresh=overlap, **settings
    )
    model.load_state_dict(weights)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device).eval()

    def find(photo: Image.Image) -> Found:
        with torch.no_grad():
            found = model([torch.from_numpy(np.array(photo)).permute(2, 0, 1).to(device).float() / 255])[0]
        boxes = found["boxes"].cpu().double().numpy()
        return Found(boxes, np.zeros(len(boxes), int), found["scores"].cpu().double().numpy(), None)

    def cut(photo: Image.Image) -> Found:
        """In parts as MatchPlant cuts them. It keeps doubles where they overlap, so the node puts them together."""
        parts = []
        across, down = math.ceil(photo.width / side), math.ceil(photo.height / side)
        width, height = photo.width // across, photo.height // down
        for row, column in itertools.product(range(down), range(across)):
            left, top = max(0, column * width - more), max(0, row * height - more)
            right = min(photo.width, (column + 1) * width + more)
            bottom = min(photo.height, (row + 1) * height + more)
            tile = Tile(left, top, right - left, bottom - top, (column * width, row * height, width, height))
            parts.append((tile, find(photo.crop((left, top, right, bottom)))))
        return once(parts, photo.width, photo.height, overlap).found

    return Original(model, find, lambda folder: [], score, overlap, cut)


ORIGINALS = {
    "dfine-n": lambda: dfine(load_dfine("n").model, _photos, score=0.4),
    "deepforest-tree": trees,
    "young-crops": lambda: dfine(load_trained("young-crops")[0], _plots, score=0.6),
}
FOR_COMPARISON = {"maize": maize}
