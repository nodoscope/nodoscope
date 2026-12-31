"""Parts of photos for the training: 640 x 640 pixels, and never the same twice.

Each shows the ground from another height, turned or mirrored, sometimes blurred or saved badly, because the photos of
other people will be like that. The light changes later, on the graphics card.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np
from crops import Field, plants

SCREEN = 640  # pixels that the network sees each way
FINE, COARSE = 2.0, 3.6  # millimetres of the ground for each of them. The node makes them like this for any photo
ON_PLANT = 0.8  # so many parts are around a plant. The others are anywhere, also where nothing grows
SEEN = 0.35  # a plant at the edge counts if so much of its box is there
SMALLEST = 3  # pixels


class Photo(NamedTuple):
    pixels: np.ndarray  # rows x columns x red, green and blue. It stays on the disk, and only parts are read
    pixel: float  # millimetres
    boxes: np.ndarray  # left, top, right and bottom
    kind: int
    weight: float  # how often it is used


def opened(field: Field, kind: int, folder: Path) -> list[Photo]:
    """`folder` is for copies of the photos that can be read in parts."""
    boxes, photos = plants(field), []
    total = sum(map(len, boxes.values()))
    for path in field.photos:
        copy = folder / field.name / f"{path.name}.npy"
        if not copy.exists():
            copy.parent.mkdir(parents=True, exist_ok=True)
            # OpenCV can't open files with an accent in their name on Windows, but it can read their content.
            pixels = cv2.imdecode(np.fromfile(path, "uint8"), cv2.IMREAD_COLOR)
            np.save(part := copy.with_name("part.npy"), cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB))
            part.replace(copy)
        mine = boxes[path.name]
        # A field with four times as many plants is used twice as often.
        photos.append(Photo(np.load(copy, mmap_mode="r"), field.pixel, mine, kind, len(mine) / np.sqrt(total)))
    return photos


def part(photo: Photo, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Pixels, and the boxes of the plants in them."""
    length = np.array(photo.pixels.shape[1::-1])
    count = round(SCREEN * np.exp(rng.uniform(np.log(FINE), np.log(COARSE))) / photo.pixel)  # pixels of the photo
    middle = length * rng.random(2)
    if len(photo.boxes) and rng.random() < ON_PLANT:
        box = photo.boxes[rng.integers(len(photo.boxes))]
        middle = (box[:2] + box[2:]) / 2 + rng.uniform(-0.45, 0.45, 2) * count
    free = length - count  # less than 0, if the photo is smaller. Then it is somewhere in the picture
    begin = np.clip(middle - count / 2, np.minimum(free, 0), np.maximum(free, 0)).astype(int)
    first, last, scale = np.maximum(begin, 0), np.minimum(begin + count, length), SCREEN / count
    pixels = np.array(photo.pixels[first[1] : last[1], first[0] : last[0]])
    _fill(pixels, rng)
    at = np.rint((first - begin) * scale).astype(int)
    size = np.clip(np.rint((last - first) * scale).astype(int), 1, SCREEN - at)
    small = cv2.resize(pixels, size.tolist(), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    small = _worse(small, rng)
    picture = np.empty((SCREEN, SCREEN, 3), "uint8")
    picture[:] = cv2.mean(small)[:3]  # as the node does it, if an image is smaller than the network wants it
    picture[at[1] : at[1] + size[1], at[0] : at[0] + size[0]] = small
    return _turned(picture, _visible((photo.boxes - np.tile(begin, 2)) * scale), rng)


def _fill(pixels: np.ndarray, rng: np.random.Generator) -> None:
    """The plots are cut out of larger photos, and black around. The node may know that nothing is there, or not."""
    if rng.random() < 0.5:
        return
    there = pixels.any(axis=2)
    if 0.01 < 1 - there.mean() < 1:
        pixels[~there] = pixels[there].mean(axis=0)


def _worse(pixels: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Like photos from higher up that were enlarged, photos that aren't sharp, and small files."""
    size = pixels.shape[1::-1]
    if rng.random() < 0.3 and min(size) > 8:
        by = rng.uniform(1.2, 2.2)
        less = cv2.resize(pixels, [max(2, round(each / by)) for each in size], interpolation=cv2.INTER_AREA)
        pixels = cv2.resize(less, size, interpolation=cv2.INTER_LINEAR)
    if rng.random() < 0.2:
        pixels = cv2.GaussianBlur(pixels, (0, 0), rng.uniform(0.4, 1.3))
    if rng.random() < 0.3:
        quality = [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(40, 95))]
        pixels = cv2.imdecode(cv2.imencode(".jpg", pixels, quality)[1], cv2.IMREAD_COLOR)
    return pixels


def _visible(boxes: np.ndarray) -> np.ndarray:
    """What is in the picture of those boxes that are mostly in it."""
    inside = boxes.clip(0, SCREEN)
    size, whole = inside[:, 2:] - inside[:, :2], (boxes[:, 2:] - boxes[:, :2]).prod(axis=1)
    return inside[(size.min(axis=1, initial=SCREEN) >= SMALLEST) & (size.prod(axis=1) >= SEEN * whole)]


def _turned(pixels: np.ndarray, boxes: np.ndarray, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """From above, no direction is special."""
    left, top, right, bottom = boxes.T
    turns = rng.integers(4)
    for _ in range(turns):  # counterclockwise
        left, top, right, bottom = top, SCREEN - right, bottom, SCREEN - left
    pixels = np.rot90(pixels, turns)
    if rng.random() < 0.5:
        pixels = pixels[:, ::-1]
        left, right = SCREEN - right, SCREEN - left
    return np.ascontiguousarray(pixels), np.stack([left, top, right, bottom], axis=1)
