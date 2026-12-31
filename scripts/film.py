"""Joins the film of the README. `npm run film` in frontend/ takes the pictures and calls this.

    uv run --no-sync python scripts/film.py .cache/film film.webp

The folder has what frontend/e2e/film.ts has written: film.json with the scenes, and their pictures. The film is an
animated WebP file, because GitHub shows such a file in a README, and a video only if somebody uploads it by hand.
"""

from __future__ import annotations

import json
import sys
from bisect import bisect_right
from itertools import accumulate, pairwise
from pathlib import Path

from PIL import Image

RATE = 15  # pictures in a second. More only make the file larger
QUALITY = 68  # of 100. A film is large, and nobody sees a difference to 80
HOLD = 2.0  # seconds that the last picture stays


def shown(moments: list[dict], at: float) -> str:
    """The file that is there at this time."""
    return moments[max(0, bisect_right([each["at"] for each in moments], at) - 1)]["file"]


def joined(picture: Path, text: Path) -> Image.Image:
    with Image.open(picture) as above, Image.open(text) as below:
        whole = Image.new("RGB", (above.width, above.height + below.height))
        whole.paste(above, (0, 0))
        whole.paste(below, (0, above.height))
    return whole


def main() -> None:
    folder, out = map(Path, sys.argv[1:])
    scenes = json.loads((folder / "film.json").read_text(encoding="utf-8"))["scenes"]
    parts: list[tuple[str, str]] = []  # the editor, and the sentence below it
    ticks: list[int] = []  # how long each of them stays
    for scene in scenes:
        for tick in range(round(scene["seconds"] * RATE)):
            now = shown(scene["frames"], tick / RATE), shown(scene["texts"], tick / RATE)
            if parts and parts[-1] == now:
                ticks[-1] += 1
            else:
                parts.append(now)
                ticks.append(1)
    ticks[-1] += round(HOLD * RATE)
    times = [round(1000 * tick / RATE) for tick in accumulate(ticks, initial=0)]
    first, *others = [joined(folder / picture, folder / text) for picture, text in parts]
    lengths = [end - begin for begin, end in pairwise(times)]
    more = {"append_images": others, "duration": lengths, "loop": 0}
    first.save(out, "WEBP", save_all=True, quality=QUALITY, method=4, allow_mixed=True, **more)
    length, size = times[-1] / 1000, out.stat().st_size / 1e6
    print(f"{out.name}: {first.width} x {first.height}, {len(parts)} pictures, {length:.1f} s, {size:.1f} MB")


if __name__ == "__main__":
    main()
