"""Outlines, names and a legend on a picture. The viewer shows results in the same way."""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Sequence

import cv2
import numpy as np
import shapely
from PIL import ImageDraw, ImageFont

Paint = tuple[int, int, int]

# Colours that people with colour blindness can tell apart, by Okabe and Ito.
COLOURS: dict[str, Paint] = {
    "yellow": (240, 228, 66),
    "blue": (86, 180, 233),
    "orange": (230, 159, 0),
    "green": (0, 158, 115),
    "pink": (204, 121, 167),
    "red": (213, 94, 0),
    "white": (255, 255, 255),
}
OTHER: Paint = (150, 150, 150)  # for a group without a colour of its own, and where a value is missing
# For classes, in their order. After 15, each one is as different as possible from all colours before it. The last is
# for all other classes.
CLASSES = np.array(
    [
        *COLOURS.values(), (120, 140, 255), (150, 220, 120), (255, 190, 170), (100, 220, 210), (220, 160, 255),
        (0, 114, 178), (170, 120, 70), (160, 200, 255),
        *(tuple(bytes.fromhex(colour)) for colour in '''
            8b0066 3d5710 7500e4 d000d1 0013e2 822f00 ed0063 4c3d8f 8e598c 9daa8f 00f52c 27c538 fd53de 667900 b90030
            9a5bda 1c58fc 0d5665 969a00 547771 9600b1 d1e8b6 bd168d f87962 eed1ff 683d56 00beae fb93b4 898ebd 52ffca
            7b5600 c6afc5 a9eafc 6900ab bf5b71 5f5fc8 ac502e b3f835 1d8fa6 f92da2 439700 f7c15f 4224bf 1c7dee c452fd
            505b85 6fba6f 00730f 947783 95385b f10000 b9be71 ff68a0 6d65fe d777ed cd9589 b955a4 2251c6 009ce9 ac93ec
            7b3b9d 74885b 006f53 fa9d6b ef5469 594b34 004f8f ff82e5 00d7a4 5ea097 a9c700 900d2e b5d3c2 a300df fab1db
            5215f3 804e44 8d71b1 82c3d4 5e3fc0 816958 d553d4 006b81 7f43dc 00ef9f 008554 a28f78 91a7bd bfa157 b372d8
            fa4f00 6b3078 5782bb c87974 76a062 bd95bb 9d3eb1 706a84 54634d bb881a 85ca98 a33000 10dd33 5af8ff b4adf4
            f01ed1 d92d8e b43c6b 98f998 c5b59b 5e46f9 fa7d00 cfd500 d8bbff 934cff 8e8300 ffd791 82e942 de59ae b744cf
            30ae3a 98b224 d8cb97 956400 a1008b cd0056 698594 e98095 9f5463 734f72 484b63 f4d8c5 b400b5 4bdfff c52f15
        '''.split()),
        OTHER,
    ],
    "uint8",
)  # fmt: skip
#: Low to high: one hue from light to dark
RAMP = np.array([(255, 235, 202), (252, 193, 124), (240, 144, 49), (205, 100, 24), (157, 70, 22)])
STEPS = 64  # colours that are drawn between low and high

FINE = 4  # lines are drawn four times as large and then made smaller, so that each has its true width
BAND = 256  # rows of the picture that are drawn at once
AT_ONCE = 500_000  # points of outlines that are looked at together
EDGE = 130  # of 255. How dark the edge of each line is. With it, a line can be seen on any image
THICK, THIN = 2.0, 0.7  # pixels
PER_LINE = 8  # an object is at least so many lines wide, or its line would hide it
PER_DOT = 4  # a point is a dot, so many lines wide


def class_colours(kinds: np.ndarray) -> np.ndarray:
    """Red, green and blue of these classes. 1 is the first."""
    return CLASSES[np.minimum(kinds, len(CLASSES)) - 1]


def on_ramp(share: np.ndarray) -> np.ndarray:
    """Red, green and blue. 0 is the lowest value and 1 the highest."""
    at = np.clip(share, 0, 1) * (len(RAMP) - 1)
    colours = [np.interp(at, range(len(RAMP)), RAMP[:, channel]) for channel in range(3)]
    return np.rint(np.stack(colours, axis=-1)).astype("uint8")


def are_points(shapes: np.ndarray) -> np.ndarray:
    """For example objects that somebody has counted by hand."""
    return shapely.get_type_id(shapes) == shapely.GeometryType.POINT


def typical_size(shapes: np.ndarray, factor: float) -> float:
    """How wide most of them are in the picture. For points, it is the way to the next one."""
    if are_points(shapes).all():
        tree = shapely.STRtree(shapes)
        _, sizes = tree.query_nearest(shapes, return_distance=True, all_matches=False, exclusive=True)
    else:
        sizes = np.sqrt(shapely.area(shapes))
    sizes = sizes[sizes > 0]
    return float(np.median(sizes)) * factor if len(sizes) else math.inf


def fitting_line(shapes: np.ndarray, factor: float) -> float:
    """How wide the lines are, so that small objects can still be seen inside of them."""
    return min(THICK, max(THIN, typical_size(shapes, factor) / PER_LINE))


def draw_shapes(
    picture: np.ndarray, shapes: np.ndarray, paints: np.ndarray, factor: float, width: float, fill: float = 0
) -> None:
    """Outlines on a picture that is `factor` times as large as the image. `paints`: red, green and blue of each shape.

    A point becomes a dot. `fill` is from 0 to 1.
    """
    _draw_lines(picture, *_lines(shapes, factor), paints, width, fill)
    dots = np.flatnonzero(are_points(shapes))
    places = _fine(shapely.get_coordinates(shapes[dots]), factor)
    _draw_lines(picture, list(places[:, None]), dots, paints, PER_DOT * width)  # a line of one point is a dot


def _draw_lines(
    picture: np.ndarray, lines: list[np.ndarray], owner: np.ndarray, paints: np.ndarray, width: float, fill: float = 0
) -> None:
    height, across = picture.shape[:2]
    if not lines:
        return
    whole = width + min(width, THICK)  # with the edge on both sides
    reach = whole / 2 + 1
    first = np.array([line[:, 1].min() for line in lines]) / FINE - reach
    last = np.array([line[:, 1].max() for line in lines]) / FINE + reach
    kinds = np.unique(paints[owner], axis=0, return_inverse=True)
    for top in range(0, height, BAND):
        bottom = min(height, top + BAND)
        here = np.flatnonzero((last >= top) & (first < bottom))
        if not len(here):
            continue
        above = np.array([0, top * FINE], "int32")
        parts = [lines[at] - above for at in here]
        fine = np.zeros(((bottom - top) * FINE, across * FINE, 4), "uint8")  # colour times cover, and cover
        if fill:
            for group in np.split(np.arange(len(here)), np.flatnonzero(np.diff(owner[here])) + 1):
                paint = paints[owner[here[group[0]]]]
                # All outlines of an object at once, so that its holes stay open.
                cv2.fillPoly(fine, [parts[at] for at in group], _thinned(paint, fill))
        cv2.polylines(fine, parts, True, (0, 0, 0, EDGE), _thickness(whole))
        for kind, paint in enumerate(kinds[0]):
            if mine := [part for part, at in zip(parts, here, strict=True) if kinds[1][at] == kind]:
                cv2.polylines(fine, mine, True, _thinned(paint, 1), _thickness(width))
        drawn = cv2.resize(fine, (across, bottom - top), interpolation=cv2.INTER_AREA).astype("float32")
        below = picture[top:bottom] * (1 - drawn[..., 3:] / 255)
        picture[top:bottom] = np.rint(below + drawn[..., :3])


def _thickness(width: float) -> int:
    """What OpenCV has to be told for a line of this width: its lines are 1, 3, 5 ... wide for 1, 2, 4 ..."""
    return max(1, 2 * round((width * FINE - 1) / 2))


def _thinned(paint: Sequence[int], cover: float) -> tuple[float, ...]:
    return *(float(channel) * cover for channel in paint), 255 * cover


def _fine(points: np.ndarray, factor: float) -> np.ndarray:
    """In fine pixels. The centre of the first one is at 0 for OpenCV, and at 0.5 for us."""
    return np.rint(points * (factor * FINE) - 0.5).astype("int32")


def _lines(shapes: np.ndarray, factor: float) -> tuple[list[np.ndarray], np.ndarray]:
    """The points of each outline in fine pixels, and the shape that it belongs to.

    On a small picture of a large map, most points fall together with the one before. They are left out, and so are
    holes and pieces that are smaller than a pixel.
    """
    lines, owners = [], []
    ends = np.cumsum(shapely.get_num_coordinates(shapes))
    for part in np.split(np.arange(len(shapes)), np.flatnonzero(np.diff(ends // AT_ONCE)) + 1):
        pieces, shape = shapely.get_parts(shapes[part], return_index=True)
        rings, piece = shapely.get_rings(pieces, return_index=True)
        points, line = shapely.get_coordinates(rings, return_index=True)
        points = _fine(points, factor)
        new = np.ones(len(line), bool)
        new[1:] = (line[1:] != line[:-1]) | (points[1:] != points[:-1]).any(axis=1)
        points, line = points[new], line[new]
        if not len(points):
            continue
        starts = np.concatenate([[0], np.flatnonzero(np.diff(line)) + 1])
        owner = shape[piece][line[starts]]
        size = (np.maximum.reduceat(points, starts) - np.minimum.reduceat(points, starts)).max(axis=1)
        largest = np.zeros(len(part), size.dtype)
        np.maximum.at(largest, owner, size)
        seen = (size >= FINE) | (size == largest[owner])
        lines += itertools.compress(np.split(points, starts[1:]), seen)
        owners.append(part[owner[seen]])
    return lines, np.concatenate(owners) if owners else np.zeros(0, int)


class Writer:
    """Writes texts on a picture. One that would cover another is left out."""

    CELL = 4  # pixels

    def __init__(self, pen: ImageDraw.ImageDraw, width: int, height: int) -> None:
        self.pen = pen
        self.taken = np.zeros((height // self.CELL + 1, width // self.CELL + 1), bool)

    def write(
        self,
        texts: Iterable[str],
        places: np.ndarray,
        paints: np.ndarray,
        letters: ImageFont.FreeTypeFont,
        beside: float = 0,
    ) -> int:
        """Each text has its middle at its place, or begins so many pixels to the right of it.

        Returns how many have no room.
        """
        without, anchor = 0, "lm" if beside else "mm"
        for text, (x, y), paint in zip(texts, places + np.array([beside, 0]), paints.tolist(), strict=True):
            if not text:
                continue
            left, top, right, bottom = self.pen.textbbox((x, y), text, letters, anchor)
            rows = slice(max(0, int(top) // self.CELL), max(0, int(bottom) // self.CELL + 1))
            columns = slice(max(0, int(left) // self.CELL), max(0, int(right) // self.CELL + 1))
            if self.taken[rows, columns].any():
                without += 1
                continue
            self.taken[rows, columns] = True
            edge = 2 if letters.size > 16 else 1
            self.pen.text((x, y), text, tuple(paint), letters, anchor, stroke_width=edge, stroke_fill="black")
        return without


def middles(shapes: np.ndarray, factor: float) -> np.ndarray:
    """Where the name of each shape is written: in its middle, or if that is outside, at another place inside."""
    centres = shapely.centroid(shapes)
    outside = ~shapely.contains(shapes, centres)
    centres[outside] = shapely.point_on_surface(shapes[outside])
    return shapely.get_coordinates(centres) * factor


def round_length(longest: float) -> float:
    """1, 2 or 5 times a power of ten, and at most this long."""
    power = 10 ** math.floor(math.log10(longest))
    return max(step * power for step in (1, 2, 5) if step * power <= longest * (1 + 1e-9))
