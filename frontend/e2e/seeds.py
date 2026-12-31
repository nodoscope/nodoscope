"""Makes photos as somebody takes them of seeds on a table, with 12, 15, 9 and 20 dark seeds on bright ground.

In the folder "slides" there are files of a microscope, which only its own program can read.

python seeds.py <folder>
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

COUNTS = (12, 15, 9, 20)
ROWS, COLUMNS, APART = 4, 6, 150  # places for a seed, and the pixels between them

folder = Path(sys.argv[1])
random = np.random.default_rng(5)
(folder / "seeds").mkdir(parents=True, exist_ok=True)
for number, count in enumerate(COUNTS, 1):
    photo = np.full((ROWS * APART, COLUMNS * APART, 3), (210, 221, 226), "uint8")
    for place in random.permutation(ROWS * COLUMNS)[:count]:
        middle = np.array([place % COLUMNS, place // COLUMNS]) * APART + APART // 2 + random.integers(-20, 21, 2)
        turn = int(random.integers(180))
        cv2.ellipse(photo, [int(at) for at in middle], (34, 22), turn, 0, 360, (58, 84, 120), -1, cv2.LINE_AA)
    noise = random.normal(0, 4, photo.shape)
    _, content = cv2.imencode(".jpg", (photo + noise).clip(0, 255).astype("uint8"))
    (folder / "seeds" / f"IMG_{number}.JPG").write_bytes(content.tobytes())

(folder / "slides").mkdir(exist_ok=True)
for number in (1, 2, 3):
    (folder / "slides" / f"slide {number}.czi").write_bytes(b"ZISRAWFILE")
