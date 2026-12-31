"""Make the small pictures of the templates for the start dialog. Each shows a part of a real result.

uv run python scripts/template_pictures.py [count-animals]
uv run python scripts/template_pictures.py count-plants count-crowns --photos <folder>

The models of the templates have to be on this computer: nodoscope model dfine-s
And for count-trees, the photos (nodoscope sample orchard) and OpenDroneMap, which the editor can start.

count-plants and count-crowns have no samples. Their photos are among those that benchmarks/stand_count.py and
benchmarks/trees.py download, so say in which folder these are.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from nodoscope.templates import FOLDER, picture_of

SIZE = (480, 320)
#: For each template: a picture in its results folder, and the left, top and width of the part to show, in pixels.
PARTS = {
    "check-model": ("Pictures/elephants-564133.png", 260, 270, 840),
    "count-animals": ("Pictures/zebras-215245.png", 0, 262, 960),
    "count-crowns": ("Pictures.png", 60, 120, 1140),
    "count-nuclei": ("Pictures/D10_s2.png", 370, 220, 640),
    "count-plants": ("Pictures/13_45_DSC00535.png", 380, 440, 840),
    "count-trees": ("Picture.png", 850, 250, 420),
    "count-trees-map": ("Picture/map.png", 600, 250, 800),
    "green-cover": ("Map of the results/map.png", 0, 60, 1600),
}
BORROWED = {"check-model": "count-animals"}  # it has no samples, so another template makes its picture
#: Those that need a photo from elsewhere: which one, and with which settings. NOTICE says who has made it.
PHOTOS = {
    "count-crowns": ("HARV_037_2018.tif", "photos.source", ()),
    "count-plants": ("13_45_DSC00535.png", "images.source", ("scale.height=2.88", "scale.lens=24")),  # pixels of 2.5 mm
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", metavar="template")
    parser.add_argument("--photos", type=Path, metavar="folder")
    given = parser.parse_args()
    for name in given.names or PARTS:
        if name not in PARTS:
            sys.exit(f"Say in PARTS which picture shows what {name} does.")
        file, left, top, width = PARTS[name]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "results"
            what = from_photo(name, given.photos) if name in PHOTOS else [BORROWED.get(name, name)]
            subprocess.run([sys.executable, "-m", "nodoscope", "run", *what, "--out", str(out)], check=True)
            with Image.open(out / file) as result:
                part = result.convert("RGB").crop((left, top, left + width, top + width * SIZE[1] // SIZE[0]))
        target = picture_of(name)
        part.resize(SIZE, Image.Resampling.LANCZOS).save(target, quality=82, method=6)
        print(f"{target.relative_to(FOLDER)}: {target.stat().st_size / 1000:.0f} kB")


def from_photo(name: str, folder: Path | None) -> list[str]:
    photo, place, settings = PHOTOS[name]
    found = next(folder.rglob(photo), None) if folder else None
    if not found:
        sys.exit(f"{name} needs the photo {photo}. Say with --photos in which folder it is.")
    options = [part for setting in (f"{place}={found}", *settings) for part in ("--set", setting)]
    return [f"own/{name}", *options]


if __name__ == "__main__":
    main()
