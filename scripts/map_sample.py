"""Make the small map that is part of the package: an orchard in Spain and the fields around it.

    uv run --with imagecodecs python scripts/map_sample.py <map>

`map` is the result of *Stitch photos* for the 86 photos of the sample "orchard", with its usual settings. Here, a pixel
gets 10 cm, so the file has only two megabytes. That hardly changes how much is green: at most 1.3 points in each of
the seven fields of the template. Usual JPEG files store colours with half the resolution. With them, it would be 8
points too much, and GDAL can't write others. That is why tifffile writes the pixels.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
import tifffile
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT

from nodoscope.engine.samples import BUNDLED, DONE, SAMPLES

NAME, PIXEL, QUALITY = "orchard-map", 0.1, 90
PHOTOS = SAMPLES["orchard"]
ABOUT = {
    "title": "A small map of an orchard and the fields around it",
    "page": PHOTOS.page,
    "licence": PHOTOS.licence,
    "cite": PHOTOS.cite,
    "licence_page": "https://creativecommons.org/licenses/by/4.0/",
    "changes": "Made from 86 photos with Nodoscope and OpenDroneMap. Its pixels were enlarged to 10 cm.",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("map", type=Path)
    with rasterio.open(parser.parse_args().map) as source:
        left, bottom, right, top = source.bounds
        width, height = int((right - left) / PIXEL), int((top - bottom) / PIXEL)
        crs, place = source.crs, rasterio.Affine(PIXEL, 0, left, 0, -PIXEL, top)
        grid = {"crs": crs, "transform": place, "width": width, "height": height}
        with WarpedVRT(source, resampling=Resampling.average, **grid) as smaller:
            pixels, there = smaller.read([1, 2, 3]), smaller.read(4) > 127
    pixels[:, ~there] = 255
    folder = BUNDLED / NAME
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "map.tif"
    colours = {"photometric": "rgb", "subsampling": (1, 1), "compression": "jpeg", "tile": (512, 512)}
    about = {"compressionargs": {"level": QUALITY}, "metadata": None, "software": False}
    tifffile.imwrite(path, np.moveaxis(pixels, 0, -1), **colours, **about)
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), rasterio.open(path, "r+") as target:  # leaves the pixels alone
        target.crs, target.transform = crs, place
        target.write_mask(there)
    text = json.dumps(ABOUT, ensure_ascii=False, indent=2)
    (folder / DONE).write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"{width} x {height} pixels, {path.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
