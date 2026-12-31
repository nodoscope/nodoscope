from __future__ import annotations

import math
from typing import Annotated

import numpy as np
import shapely

from nodoscope.core_nodes import _camera
from nodoscope.core_nodes._match import written
from nodoscope_sdk import Collection, Context, Expand, Image, Label, NodeError, Slider, node

RADIUS = 6_371_009  # metres, of the Earth
TOUCHING = 0.001  # share. Photos that are side by side seem to overlap a little, because their numbers are rounded


@node(
    id="core.leave_out_overlap",
    version="1.0.0",
    name="Leave out overlapping photos",
    category="Prepare",
    method=(  # a photo can lack its position, and then it stays
        "[photos!=1] [share=0] Of {photos} photos, those that showed the same ground as others were left out, as far "
        "as the camera had recorded their positions.",
        "[photos!=1] [share!=0] Of {photos} photos, those that shared more than {share} of their ground with others "
        "were left out, as far as the camera had recorded their positions.",
    ),
)
def leave_out_overlap(
    ctx: Context,
    photos: Collection[Image],
    share: Annotated[int, Label("May overlap by"), Slider(0, 50, 5, unit="pct")] = 0,
) -> Expand[Image]:
    """Keep only photos that show different ground, so that no plant counts twice.

    During a flight for a map, each place is on five photos or more. For a number per hectare, a few photos that don't
    overlap are enough, and they are counted in minutes. To count a whole field, or each of its plots, make a map with
    Stitch photos instead.

    The photos have to say where they were taken, and they need a scale. So connect Load images, then Scale from flight
    height, then this node. The position of a drone is off by about 2 m, so a strip of that width can still be on two
    photos.

    The first photo always stays. So do photos from different days, because plants grow, and so does a map.

    Args:
        photos: Taken straight down, and only of your field. A road on a photo makes the number per hectare too small
        share: By how much of its ground a photo may overlap with another one. Then more photos are left, but what grows
            there counts twice
    """
    if len(photos) == 1:
        return photos
    grounds, sizes, days, lost = {}, [], [], []
    for name, photo in ctx.each(photos.items(), total=len(photos), text="Reading the photos"):
        if photo.info.transform:
            continue
        camera = _camera.read(photo.path) if photo.path else _camera.Camera()
        if not camera.place:
            lost.append(photo.name)
            continue
        if not photo.pixel_size:
            raise NodeError(
                f"{photo.name} has no scale, so nobody knows how much ground it shows.",
                hint="Put Scale from flight height before this node. Or Set scale, if you know the size of a pixel.",
            )
        size = photo.width * photo.pixel_size.x, photo.height * photo.pixel_size.y
        grounds[name] = _ground(camera.place, size, camera.heading)
        sizes.append(math.prod(size))
        days.append(camera.day)
    if lost:
        ctx.warn(_without_place(lost, len(photos)))
    if not grounds:
        return photos

    shapes, names, days = np.array(list(grounds.values())), [*grounds], np.array(days)
    kept = _apart(_shared(shapes, days), share / 100 + TOUCHING)
    gone = {name for at, name in enumerate(names) if at not in kept}
    left = {name: photos[name] for name in photos if name not in gone}
    if gone:
        text = f"{len(left):,} of {len(photos):,} photos {'is' if len(left) == 1 else 'are'} left."
    else:
        text = f"None of the {len(photos):,} photos show the same ground, so all of them stay."
    if len(grounds) == len(photos):
        text += f" They show {_area(shapes[kept], days[kept], sum(sizes[at] for at in kept))}."
    ctx.log(text)
    return left


def _without_place(names: list[str], total: int) -> str:
    if len(names) == total:
        return (
            "No photo says where it was taken, so some of them may show the same ground. Only the files of the camera "
            "say it, so connect Load images and Scale from flight height directly to this node."
        )
    if len(names) == 1:
        text = "1 photo doesn't say where it was taken, so it may show the same ground as others"
    else:
        text = f"{len(names):,} photos don't say where they were taken, so they may show the same ground as others"
    return f"{text}: {written(names)}."


def _ground(place: tuple[float, float], size: tuple[float, float], heading: float | None) -> shapely.Geometry:
    """What a photo shows, on a map of the world by Mercator. Such a map keeps every shape, but makes it larger the
    farther it is from the equator, and a photo with it. So photos from any place can be compared."""
    north, east = np.radians(place)
    middle = np.array([east, math.asinh(math.tan(north))]) * RADIUS
    width, height = np.array(size) / math.cos(north)
    if heading is None:  # whatever it was, the photo is inside
        return shapely.Point(middle).buffer(math.hypot(width, height) / 2)
    angle = math.radians(heading)
    right = np.array([math.cos(angle), -math.sin(angle)]) * width / 2
    up = np.array([math.sin(angle), math.cos(angle)]) * height / 2
    return shapely.Polygon([middle - right - up, middle + right - up, middle + right + up, middle - right + up])


def _shared(shapes: np.ndarray, days: np.ndarray) -> list[dict[int, float]]:
    """For each photo: the others of the same day that overlap with it, and by which share of the smaller one."""
    one, other = shapely.STRtree(shapes).query(shapes, predicate="intersects")
    pairs = (one < other) & (days[one] == days[other])
    one, other = one[pairs], other[pairs]
    areas = shapely.area(shapes)
    shares = shapely.area(shapely.intersection(shapes[one], shapes[other])) / np.minimum(areas[one], areas[other])
    shared: list[dict[int, float]] = [{} for _ in shapes]
    for first, second, share in zip(one.tolist(), other.tolist(), shares.tolist(), strict=True):
        shared[first][second] = shared[second][first] = share
    return shared


def _apart(shared: list[dict[int, float]], most: float) -> list[int]:
    """Photos of which no two share more than this. The first one always stays, because the user looks at it. To keep
    many, those follow that rule out the fewest others, and among them those that share the least with what is kept."""
    rivals = [{other for other, share in others.items() if share > most} for others in shared]
    waiting, kept = {at: [len(others), 0.0] for at, others in enumerate(rivals)}, []
    while waiting:
        chosen = min(waiting, key=waiting.__getitem__) if kept else 0
        kept.append(chosen)
        for gone in [chosen, *(rivals[chosen] & waiting.keys())]:
            del waiting[gone]
            for other in rivals[gone] & waiting.keys():
                waiting[other][0] -= 1
        for other in shared[chosen].keys() & waiting.keys():
            waiting[other][1] += shared[chosen][other]
    return sorted(kept)


def _area(shapes: np.ndarray, days: np.ndarray, size: float) -> str:
    """`size`: square metres of all photos together. What two photos of a day show counts once."""
    once = sum(shapely.union_all(shapes[days == day]).area for day in np.unique(days)) / shapely.area(shapes).sum()
    return f"{size * once:,.0f} m²" if size * once < 1000 else f"{size * once / 10_000:,.2f} ha"
