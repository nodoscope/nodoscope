"""What the file of a photo says about the camera: how high it was, where, and which way it was turned."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

import PIL.Image

SETTINGS, GPS = 0x8769, 0x8825  # the parts of EXIF about the settings of the camera, and about where it was
MAKER, TURNED = 0x010F, 0x0112  # who has made the camera, and which side of the photo is up
FILM, TAKEN = 0xA405, 0x9003  # the focal length for 35 mm film, and when the photo was taken
DIAGONAL = math.hypot(36, 24)  # mm, of 35 mm film. By it, a focal length is converted
#: A camera that saves another shape than that of its sensor leaves something out, and its focal length still belongs to
#: the whole sensor. These are whole photos, in pixels
WHOLE = ((5472, 3648), (5280, 3956), (4000, 3000), (4032, 3024), (8000, 6000), (8064, 6048), (8192, 5460), (6016, 4008))
WIDE = 1.7  # width by height. No sensor of a photo camera is so wide, so something is missing above and below


class Camera(NamedTuple):
    maker: str = ""  # empty if this isn't the file of a camera
    size: tuple[int, int] = (0, 0)  # of the photo, in pixels
    height: float | None = None  # metres above the place where the drone has started
    tilt: float | None = None  # degrees. 0 looks straight down
    lens: float | None = None  # focal length in pixels
    place: tuple[float, float] | None = None  # latitude and longitude, in degrees
    heading: float | None = None  # degrees clockwise from north, to where the upper side of the photo points
    day: str = ""  # on which it was taken


def read(path: Path, film: float | None = None) -> Camera:
    """`film`: the focal length for 35 mm film in mm, if the user knows better."""
    PIL.Image.MAX_IMAGE_PIXELS = None  # nobody looks at the pixels here
    try:
        with PIL.Image.open(path) as photo:
            size, about, exif = photo.size, photo.info.get("xmp"), photo.getexif()
            settings, place = exif.get_ifd(SETTINGS), exif.get_ifd(GPS)
    except PIL.UnidentifiedImageError:  # such as an image with seven channels, which no camera writes like this
        return Camera()
    said = about if isinstance(about, bytes) else b""
    pitch = _said(said, "GimbalPitchDegree")
    in_exif = _number(settings.get(FILM))
    return Camera(
        maker=str(exif.get(MAKER, "")),
        size=size,
        height=_said(said, "RelativeAltitude"),
        tilt=None if pitch is None else abs(90 + pitch),
        lens=_from_film(film, size) if film else _calibrated(said, size) or _from_film(in_exif, size),
        place=_place(place),
        heading=_said(said, "GimbalYawDegree") if exif.get(TURNED, 1) == 1 else None,
        day=str(settings.get(TAKEN, ""))[:10],
    )


def _place(said: Mapping[int, Any]) -> tuple[float, float] | None:
    """From degrees, minutes and seconds."""
    try:
        north, east = (sum(float(part) / 60**at for at, part in enumerate(said[tag])) for tag in (2, 4))
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    if not (0 <= north < 90 and 0 <= east <= 180) or north == east == 0:  # it was still looking for satellites
        return None
    return (-north if said.get(1) == "S" else north), (-east if said.get(3) == "W" else east)


def _said(about: bytes, name: str) -> float | None:
    """From the XMP part of the file, where each maker of drones uses its own prefix for the same names."""
    found = re.search(rb"[\w-]{1,40}:" + name.encode() + rb'(?:\s?=\s?["\']|>)\s{0,9}([+-]?[0-9.]{1,20})', about)
    return _number(found[1]) if found else None


def _number(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return number if math.isfinite(number) else None


def _calibrated(about: bytes, size: tuple[int, int]) -> float | None:
    """Drones for surveying write it in pixels. It only fits if nobody has made the photo smaller since then."""
    lens, middle = _said(about, "CalibratedFocalLength"), _said(about, "CalibratedOpticalCenterX")
    fits = lens and middle and abs(2 * middle / size[0] - 1) < 0.05
    return lens if fits and lens > 0 else None


def _from_film(film: float | None, size: tuple[int, int]) -> float | None:
    if not film or film <= 0:
        return None
    return film / DIAGONAL * math.hypot(*_whole(max(size), min(size)))


def _whole(long: int, short: int) -> tuple[int, int]:
    for width, height in WHOLE:
        if (long == width and short <= height) or (short == height and long <= width):
            return width, height
    return (long, round(long * 3 / 4)) if long > WIDE * short else (long, short)
