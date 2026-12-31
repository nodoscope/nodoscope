# /// script
# requires-python = "==3.12.*"
# dependencies = [
#   "nodoscope",
#   "torch>=2.16",
#   "torchvision",
#   # Needed to import the program of D-FINE
#   "calflops",
#   "faster-coco-eval",
#   "loguru",
#   "PyYAML",
#   "scipy",
#   "tensorboard",
#   "transformers",
# ]
#
# [tool.uv.sources]
# nodoscope = { path = "../packages/nodoscope", editable = true }
# torch = { index = "pytorch-gpu" }
# torchvision = { index = "pytorch-gpu" }
#
# [[tool.uv.index]]
# name = "pytorch-gpu"
# url = "https://download.pytorch.org/whl/cu132"
# explicit = true
# ///
"""Train a network that finds young crop plants in photos from above.

    uv run training/train.py <folder> [--choose] [--one-kind] [--steps 4000]

It begins with D-FINE S as it was trained for everyday things, and learns from the photos of benchmarks/crops.py, which
are downloaded into the folder, 2 GB. Those for the test aren't used. With `--choose`, seven more fields aren't used
either, and the network is tried with them, to choose settings.

Needs a graphics card with 4 GB of memory, and about an hour for 4,000 steps. If it is stopped, the same command goes on
where it was. The result is .cache/models/<name>.pth. If that exists already, it is only tried.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import torch

sys.path.append(str(Path(__file__).resolve().parents[1] / "benchmarks"))
from crops import CROPS, TEST, fields
from originals import CACHE, load_dfine, load_trained
from pairs import Pairs
from parts import SCREEN, Photo, opened, part
from tried import Seen, choose

KINDS = [*CROPS.values()]
#: Not used for the training with --choose: other places than in the rest, or at least another year
CHOOSE = (
    "maize/line 1",
    "maize/1_selommes_2019_1",
    "maize/2_castetis_2019_1",
    "maize/3_nerac_2016_1",
    "sugar beet/2_etienne_2017_1",
    "sunflower/2_auzeville_2018_1",
    "sunflower/3_auzeville_2018_2",
)
BATCH = 8  # all that fits into 4 GB
RATE = 0.5  # times the learning rates of D-FINE, which are for four times as many pictures
WARM, FLAT, LAST = 300, 0.5, 0.05  # steps until the full rate, share of all steps with it, and what is left at the end
MOST = 0.1  # the longest step, as in D-FINE
MEAN, MEAN_WARM = 0.9995, 500  # the result is a moving average of the weights
SAVE, SAY = 500, 50  # steps
AHEAD, THREADS = 12, 4  # pictures that are prepared while the card works


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path, help="Where the photos are, or where they should go")
    parser.add_argument("--choose", action="store_true", help="Keep seven fields back, to choose settings with them")
    parser.add_argument("--one-kind", action="store_true", help='Learn only "plant", not which crop it is')
    parser.add_argument("--steps", type=int, default=4000)
    parser.add_argument("--name", default="young-crops", help="Of the file with the result")
    options = parser.parse_args()
    if not torch.cuda.is_available():
        parser.error("this needs a graphics card from NVIDIA")
    kinds = ["plant"] if options.one_kind else KINDS
    left_out = {*TEST, *(CHOOSE if options.choose else ())}
    every = [field for field in fields(options.folder) if field.name not in left_out]
    print(f"{len(every)} fields: {', '.join(field.name for field in every)}")
    result = CACHE / "models" / f"{options.name}.pth"
    if not result.exists():
        photos = [
            photo
            for field in every
            for photo in opened(field, 0 if options.one_kind else KINDS.index(field.crop), options.folder / "pixels")
        ]
        print(f"{len(photos)} photos with {sum(len(photo.boxes) for photo in photos):,} plants", flush=True)
        about = {"kinds": kinds, "steps": options.steps, "fields": [field.name for field in every]}
        weights = Training(photos, len(kinds), options.steps, result.with_suffix(".part"), about).run()
        torch.save({"model": weights, **about}, result)
        result.with_suffix(".part").unlink(missing_ok=True)
    print(f"{result}: {result.stat().st_size / 1e6:.0f} MB")
    if options.choose:
        torch.cuda.empty_cache()
        model, kinds = load_trained(options.name)
        choose(Seen(model.cuda(), kinds), fields(options.folder, CHOOSE))
    return 0


class Training:
    def __init__(self, photos: list[Photo], kinds: int, steps: int, place: Path, about: dict[str, Any]) -> None:
        torch.manual_seed(1)
        self._photos, self._steps, self._place, self._about = photos, steps, place, about
        self._often = np.array([photo.weight for photo in photos])
        self._often /= self._often.sum()
        config = load_dfine("s", num_classes=kinds, remap_mscoco_category=False)
        self._model, self._loss = config.model.cuda().train(), config.criterion.cuda().train()
        self._loss.matcher = Pairs(self._loss.matcher)
        settings = config.yaml_cfg["optimizer"]
        groups = config.get_optim_params(settings, self._model)
        self._optimizer = torch.optim.AdamW(
            [{"lr": settings["lr"], **group, "params": [*group["params"]]} for group in groups],
            betas=settings["betas"],
            weight_decay=settings["weight_decay"],
            fused=True,
        )
        self._rates = [group["lr"] * RATE for group in self._optimizer.param_groups]
        self._scaler = torch.amp.GradScaler("cuda")
        self._mean = {name: each.detach().clone() for name, each in self._model.state_dict().items()}
        #: Not the places where D-FINE begins to look. They never change, and some are infinite, which has no average
        self._learned = [
            name for name, each in self._mean.items() if each.is_floating_point() and each.isfinite().all()
        ]
        self._done = 0
        if place.exists():
            self._load()

    def run(self) -> dict[str, torch.Tensor]:
        """The weights that it has learned."""
        begin, first, losses = time.monotonic(), self._done, deque(maxlen=SAY)
        with ThreadPoolExecutor(THREADS) as threads:
            coming: deque[Future] = deque()
            asked = self._done
            while self._done < self._steps:
                while len(coming) < AHEAD and asked < self._steps:
                    coming.append(threads.submit(self._pictures, asked))
                    asked += 1
                losses.append(self._step(*coming.popleft().result()))
                self._done += 1
                if self._done % SAY == 0:
                    left = (time.monotonic() - begin) / (self._done - first) * (self._steps - self._done)
                    mean = torch.stack([*losses]).mean().item()
                    print(f"step {self._done:5d}  loss {mean:6.2f}  {left / 60:4.0f} minutes left", flush=True)
                    if not math.isfinite(mean):
                        raise SystemExit("The training has gone wrong: its loss isn't a number any more.")
                if self._done % SAVE == 0:
                    self._save()
        if broken := [name for name, each in self._mean.items() if each.isnan().any()]:
            raise SystemExit(f"The training has gone wrong: {', '.join(broken)} aren't numbers any more.")
        return {name: each.cpu() for name, each in self._mean.items()}

    def _pictures(self, step: int) -> tuple[torch.Tensor, list[np.ndarray], list[int]]:
        """Always the same ones for a step, whoever makes them."""
        rng = np.random.default_rng([1, step])
        chosen = [self._photos[number] for number in rng.choice(len(self._photos), BATCH, p=self._often)]
        pixels, boxes = zip(*(part(photo, rng) for photo in chosen), strict=True)
        return torch.from_numpy(np.stack(pixels)).pin_memory(), [*boxes], [photo.kind for photo in chosen]

    def _step(self, pixels: torch.Tensor, boxes: list[np.ndarray], kinds: list[int]) -> torch.Tensor:
        for group, rate in zip(self._optimizer.param_groups, self._rates, strict=True):
            group["lr"] = rate * self._share()
        images = other_light(pixels.cuda(non_blocking=True).permute(0, 3, 1, 2).float() / 255, self._done)
        targets = []
        for some, kind in zip(boxes, kinds, strict=True):
            middle, size = (some[:, :2] + some[:, 2:]) / 2, some[:, 2:] - some[:, :2]
            place = torch.tensor(np.concatenate([middle, size], axis=1) / SCREEN, dtype=torch.float32)
            targets.append({"boxes": place.cuda(), "labels": torch.full((len(some),), kind).cuda()})
        with torch.autocast("cuda", dtype=torch.float16):
            found = self._model(images, targets=targets)
        loss = sum(self._loss(found, targets).values())
        self._scaler.scale(loss).backward()
        self._scaler.unscale_(self._optimizer)
        torch.nn.utils.clip_grad_norm_(self._model.parameters(), MOST)
        self._scaler.step(self._optimizer)
        self._scaler.update()
        self._optimizer.zero_grad(set_to_none=True)
        self._remember()
        return loss.detach()

    def _share(self) -> float:
        """Of the full learning rate: rises, stays, and falls like a cosine."""
        if self._done < WARM:
            return (self._done + 1) / WARM
        far = max(0.0, (self._done / self._steps - FLAT) / (1 - FLAT))
        return LAST + (1 - LAST) * (1 + math.cos(math.pi * far)) / 2

    def _remember(self) -> None:
        now, keep = self._model.state_dict(), MEAN * (1 - math.exp(-(self._done + 1) / MEAN_WARM))
        for name in now.keys() - set(self._learned):
            self._mean[name].copy_(now[name])
        torch._foreach_lerp_([self._mean[name] for name in self._learned], [now[n] for n in self._learned], 1 - keep)

    # --- if it is stopped ---

    def _save(self) -> None:
        parts = {name: getattr(self, f"_{name}").state_dict() for name in ("model", "optimizer", "scaler")}
        part = self._place.with_name(f"{self._place.name}.new")
        torch.save({**parts, "mean": self._mean, "done": self._done, "about": self._about}, part)
        part.replace(self._place)

    def _load(self) -> None:
        saved = torch.load(self._place, map_location="cuda", weights_only=True)
        if saved["about"] != self._about:
            raise SystemExit(f"{self._place} is from a training with other settings. Move it away, or choose a --name.")
        for name in ("model", "optimizer", "scaler"):
            getattr(self, f"_{name}").load_state_dict(saved[name])
        self._mean, self._done = saved["mean"], saved["done"]
        print(f"Going on after step {self._done}.")


def other_light(images: torch.Tensor, seed: int) -> torch.Tensor:
    """Another time of the day, other weather, and another camera, for each picture."""
    rng, count = np.random.default_rng([2, seed]), len(images)
    grey = np.array([0.299, 0.587, 0.114])
    mixes, moves = np.empty((count, 3, 3)), np.empty((count, 3))
    for number in range(count):
        colour, contrast = rng.uniform(0.6, 1.4), rng.uniform(0.7, 1.3)
        angle = np.deg2rad(rng.uniform(-8, 8))  # of the colours around grey
        one, other = np.array([1, 0, -1]) / math.sqrt(2), np.array([1, -2, 1]) / math.sqrt(6)
        turn = np.eye(3) + (math.cos(angle) - 1) * (np.outer(one, one) + np.outer(other, other))
        turn += math.sin(angle) * (np.outer(other, one) - np.outer(one, other))
        mix = colour * np.eye(3) + (1 - colour) * np.tile(grey, (3, 1))
        light = np.exp(rng.uniform(-0.35, 0.35) + rng.normal(0, 0.06, 3))
        mixes[number] = np.diag(light * contrast) @ turn @ mix
        moves[number] = (1 - contrast) * 0.45
    mixes, moves = (torch.tensor(each, dtype=torch.float32).cuda() for each in (mixes, moves))
    images = torch.einsum("nij,njhw->nihw", mixes, images) + moves[:, :, None, None]
    power = torch.tensor(np.exp(rng.uniform(-0.3, 0.3, count)), dtype=torch.float32).cuda()
    images = images.clamp(1e-4, 1) ** power[:, None, None, None]
    noise = torch.tensor(rng.uniform(0, 0.02, count) * (rng.random(count) < 0.3), dtype=torch.float32).cuda()
    return (images + torch.randn_like(images) * noise[:, None, None, None]).clamp(0, 1)


if __name__ == "__main__":
    sys.exit(main())
