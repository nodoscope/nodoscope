"""Photos with what the camera of a drone writes into them."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image as Pillow
from PIL.TiffImagePlugin import IFDRational

DJI = '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description rdf:about="DJI Meta Data" {} crs:HasCrop="False"/>'
SETTINGS, PLACE = 0x8769, 0x8825  # the parts of EXIF
FIELD = (41.4434, -4.8984)  # latitude and longitude of a place in Spain
RADIUS = 6_371_009  # metres, of the Earth


def photo(
    folder: Path,
    size: tuple[int, int] = (5472, 3648),
    film: float | None = 24,
    *,
    by: int = 16,
    at: tuple[float, float] | None = None,
    start: tuple[float, float] = FIELD,
    day: str = "2021:05:04",
    turned: int | None = None,
    **said: str | float,
) -> Path:
    """As DJI's drones write it. The photo is `by` times smaller than `size`. `at`: metres to the east and to the north
    of `start`. `said`: such as RelativeAltitude="+10.0"."""
    path = folder / f"DJI_{len([*folder.iterdir()]):04}.JPG"
    exif = Pillow.Exif()
    exif[0x010F], exif[0x0110] = "DJI", "FC6310"
    if turned:
        exif[0x0112] = turned
    settings = exif.get_ifd(SETTINGS)
    settings[0x9003], settings[0x9204] = f"{day} 10:42:13", IFDRational(0, 0)  # a camera writes such things, too
    if film is not None:
        settings[0xA405] = film
    if at:
        north = start[0] + math.degrees(at[1] / RADIUS)
        east = start[1] + math.degrees(at[0] / RADIUS / math.cos(math.radians(north)))
        exif.get_ifd(PLACE).update(
            {1: "S" if north < 0 else "N", 2: _parts(north), 3: "W" if east < 0 else "E", 4: _parts(east)}
        )
    about = " ".join(f'drone-dji:{name}="{value}"' for name, value in said.items())
    small = Pillow.new("RGB", (size[0] // by, size[1] // by), "green")
    small.save(path, exif=exif, xmp=DJI.format(about).encode())
    return path


def _parts(angle: float) -> tuple[float, float, float]:
    """Degrees, minutes and seconds."""
    minutes, seconds = divmod(abs(angle) * 3600, 60)
    degrees, minutes = divmod(minutes, 60)
    return degrees, minutes, seconds
