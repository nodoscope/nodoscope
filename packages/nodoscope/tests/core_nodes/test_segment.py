"""Threshold, clean up and split."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import ndimage
from scipy.spatial.distance import cdist
from skimage import draw, filters
from skimage.measure import label

from nodoscope.core_nodes import _areas, _parts
from nodoscope.core_nodes.clean_up import clean_up
from nodoscope.core_nodes.split_objects import split_objects
from nodoscope.core_nodes.threshold import METHODS, threshold
from nodoscope_sdk import Image, Labels, NodeError, PixelSize


def spots(random: np.random.Generator, dtype: str = "uint16", bright: bool = True) -> np.ndarray:
    pixels = random.normal(300, 20, (120, 150))
    for _ in range(8):
        rows, columns = draw.disk(random.integers(0, (120, 150)), random.integers(4, 12), shape=pixels.shape)
        pixels[rows, columns] += random.integers(200, 600) * (1 if bright else -0.4)
    return (pixels.clip(0, 2000) / (8 if dtype == "uint8" else 1)).astype(dtype)


# --- threshold ---


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "int32", "float32"])
@pytest.mark.parametrize("method", ["otsu", "li"])
def test_the_same_threshold_as_scikit_image(method: str, dtype: str, call) -> None:
    for seed in range(5):
        pixels = spots(np.random.default_rng(seed), dtype)
        level = getattr(filters, f"threshold_{method}")(pixels)
        found = call(threshold, Image(pixels), method).read()
        reference = label(pixels > level, connectivity=2)
        if dtype == "float32":  # scikit-image uses 256 bins for these, and we use more
            assert ((found > 0) != (reference > 0)).mean() < 0.01
        else:
            np.testing.assert_array_equal(found, reference)


def test_triangle_is_between_the_peak_and_the_end(call) -> None:
    pixels = spots(np.random.default_rng(1), "uint8")
    values, counts = np.unique(pixels, return_counts=True)
    level = METHODS["triangle"](values.astype(float), counts)
    assert level == filters.threshold_triangle(pixels)
    flipped = METHODS["triangle"]((255 - values[::-1]).astype(float), counts[::-1])
    assert 255 - flipped == level


def halfway(pixels: np.ndarray) -> float:
    """scikit-image returns the highest value of the background."""
    level = filters.threshold_otsu(pixels)
    return (level + pixels[pixels > level].min()) / 2


@pytest.mark.parametrize("adjust", [0.5, 0.8, 1, 1.5])
def test_images_with_only_two_values(adjust: float, call) -> None:
    pixels = np.full((40, 50), 20, "uint8")
    pixels[5:10, 5:10] = pixels[20:30, 20:30] = 200
    found = call(threshold, Image(pixels), adjust=adjust).read()
    assert found.max() == 2 and ((found > 0) == (pixels == 200)).all()


def test_dark_objects(call) -> None:
    pixels = spots(np.random.default_rng(2), bright=False)
    found = call(threshold, Image(pixels), objects="dark").read()
    np.testing.assert_array_equal(found > 0, pixels <= filters.threshold_otsu(pixels))


@pytest.mark.parametrize("size", [37, 2048])
def test_the_background_was_taken_for_an_object(size: int, call, monkeypatch) -> None:
    """The mistake that everybody makes once. Nothing fails, but the image has one huge object with holes."""
    monkeypatch.setattr(_areas, "SIZE", size)
    dark = Image(spots(np.random.default_rng(2), bright=False))
    call(threshold, dark)
    assert call.warnings == [
        "One object covers more than half of the image. If that is the background, set Objects to Darker."
    ]
    call(threshold, dark, objects="dark")
    assert not call.warnings
    bright = Image(spots(np.random.default_rng(3)))
    call(threshold, bright)
    assert not call.warnings
    call(threshold, bright, objects="dark")
    assert "set Objects to Brighter" in call.warnings[0]
    call(threshold, dark, method="fixed", value=250)  # whoever types a value has looked at the image
    assert not call.warnings


@pytest.mark.parametrize("size", [37, 2048])
def test_settings_of_threshold(size: int, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    pixels = spots(np.random.default_rng(3))
    level = halfway(pixels)

    def chosen(**settings) -> np.ndarray:
        return call(threshold, Image(pixels), **settings).read() > 0

    np.testing.assert_array_equal(chosen(adjust=0.8), pixels > 0.8 * level)
    np.testing.assert_array_equal(chosen(limit=600.5), pixels > 600.5)
    np.testing.assert_array_equal(chosen(limit=100), pixels > level)
    np.testing.assert_array_equal(chosen(objects="dark", limit=290), pixels <= 290)
    np.testing.assert_array_equal(chosen(method="fixed", value=350, limit=600), pixels > 350)
    assert call.said == [("info", "Threshold: 350")]
    with pytest.raises(NodeError, match="needs a value"):
        chosen(method="fixed")


def test_an_empty_image(call) -> None:
    """An automatic threshold always finds something in noise. A limit is the way out."""
    noise = Image(np.random.default_rng(0).normal(150, 5, (100, 100)).astype("uint16"), name="empty.tif")
    assert call(threshold, noise).read().max() > 10
    labels = call(threshold, noise, limit=200)
    assert not labels.read().any() and call.warnings == ["Nothing in empty.tif is above 200."]
    for method in ("otsu", "li", "triangle"):
        assert not call(threshold, Image(np.full((9, 9), 7, "uint8")), method).read().any()
        assert not call(threshold, Image(np.full((9, 9), 7.5, "float32")), method).read().any()


def test_pixels_without_a_value(call) -> None:
    pixels = spots(np.random.default_rng(4), "float32")
    level = filters.threshold_otsu(pixels[:100])
    pixels[100:] = np.nan
    found = call(threshold, Image(pixels)).read()
    assert not found[100:].any() and ((found[:100] > 0) != (pixels[:100] > level)).mean() < 0.01
    with pytest.raises(NodeError, match="no valid pixels"):
        call(threshold, Image(np.full((5, 5), np.nan, "float32")))


@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32"])
@pytest.mark.parametrize("size", [37, 2048])
def test_empty_parts_of_a_map_are_neither_object_nor_background(size: int, dtype: str, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    pixels, there = spots(np.random.default_rng(5), dtype), np.hypot(*np.mgrid[-60:60, -75:75]) < 58
    image, only_these = Image(pixels, valid=there), Image(pixels[there][None])
    for settings in ({}, {"method": "li"}, {"method": "triangle"}, {"method": "otsu", "objects": "dark"}):
        found = call(threshold, image, **settings).read() > 0
        np.testing.assert_array_equal(found[there], call(threshold, only_these, **settings).read()[0] > 0)
        assert found.any() and not found[~there].any()
    with pytest.raises(NodeError, match="no valid pixels"):
        call(threshold, Image(pixels, valid=np.zeros_like(there)))


def test_colour_photos_need_a_channel(call) -> None:
    with pytest.raises(NodeError, match="has 3 channels") as error:
        call(threshold, Image(np.zeros((5, 5, 3), "uint8"), name="a.jpg"))
    assert "Select channel" in error.value.hint


# --- clean up ---


def without_holes(pixels: np.ndarray) -> np.ndarray:
    result, holes = pixels.copy(), label(pixels == 0, connectivity=1)
    for number in range(1, holes.max() + 1):
        hole = np.pad(holes == number, 1)
        ring = ndimage.binary_dilation(hole) & ~hole
        around = set(np.pad(pixels, 1, constant_values=-1)[ring]) - {0}
        if len(around) == 1 and around != {-1}:
            result[hole[1:-1, 1:-1]] = around.pop()
    return result


def slow_clean_up(pixels: np.ndarray, smallest: int, fill: bool, drop: bool) -> np.ndarray:
    """One object after the other. What was removed can leave a hole."""
    result = without_holes(pixels) if fill else pixels
    edge = {*result[0], *result[-1], *result[:, 0], *result[:, -1]}
    final, count = np.zeros_like(result), 0
    for number in range(1, pixels.max() + 1):
        shape = result == number
        if shape.sum() >= max(1, smallest) and not (drop and number in edge):
            count += 1
            final[shape] = count
    return without_holes(final) if fill else final


@pytest.mark.parametrize("size", [9, 2048])
def test_clean_up_like_a_simple_version(size: int, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    random = np.random.default_rng(size)
    for round_ in range(60):
        shape = random.integers(1, 40, 2)
        pixels = label(random.random(shape) < random.choice([0.3, 0.6, 0.8]), connectivity=2).astype("int32")
        if round_ % 3 == 1:  # objects that touch each other
            pixels = np.where(pixels > 0, random.integers(1, 4, shape), 0).astype("int32")
        elif round_ % 3 == 2:  # large ones with specks and small holes
            rows, columns = np.ogrid[: shape[0], : shape[1]]
            large = random.integers(0, 3, (5, 5))[rows // 9, columns // 9]
            small = random.integers(0, 40, (20, 20))[rows // 2, columns // 2] * (random.random(shape) < 0.8)
            pixels = np.where(random.random((20, 20))[rows // 2, columns // 2] < 0.2, small, large).astype("int32")
        smallest, fill, drop = int(random.integers(0, 12)), random.random() < 0.7, bool(random.integers(2))
        found = call(clean_up, Labels(pixels), smallest, fill_holes=fill, drop_cut=drop)
        expected = slow_clean_up(pixels, smallest, fill, drop)
        np.testing.assert_array_equal(found.read(), expected, str((smallest, fill, drop)))
        assert found.info.objects == found.read().max()


@pytest.mark.parametrize(("smallest", "unit"), [(100, "px"), (0.1, "m2"), (1000, "cm2"), (1e5, "mm2"), (1e11, "um2")])
def test_the_smallest_object_in_real_units(smallest: float, unit: str, call) -> None:
    pixels = np.zeros((40, 40), "uint8")
    pixels[:5, :20], pixels[10:19, :11] = 1, 2  # 100 and 99 pixels, each of 10 cm²
    found = call(clean_up, Labels(pixels, pixel_size=PixelSize(0.02, 0.05, "m")), smallest, unit)
    np.testing.assert_array_equal(found.read(), pixels == 1)
    if unit != "px":
        with pytest.raises(NodeError, match="how large a pixel of b is"):
            call(clean_up, Labels(pixels, name="b"), smallest, unit)


def test_clean_up_keeps_the_classes(call) -> None:
    pixels = np.array([[1, 0, 2, 2, 2], [0, 0, 2, 2, 0], [3, 0, 0, 0, 4], [0, 5, 5, 5, 0]])
    labels = Labels(pixels, classes={"crop": 3, "soil": 0, "weed": 2})
    found = call(clean_up, labels, 2)
    np.testing.assert_array_equal(found.read(), np.where(pixels == 2, 1, np.where(pixels == 5, 2, 0)))
    assert found.info.classes == (("crop", 1), ("soil", 0), ("weed", 1)) and found.info.objects == 2


def test_clean_up_leaves_no_hole_where_a_speck_was(call) -> None:
    """Networks often take a few pixels in the middle of a road for something else."""
    pixels = np.ones((9, 9), "uint8")
    pixels[3:5, 3:5], pixels[6, 6], pixels[6, 5], pixels[0, 0] = 2, 3, 0, 4
    labels = Labels(pixels, classes={"road": 1, "car": 1, "dirt": 2})
    found = call(clean_up, labels, 5)
    assert found.read()[0, 0] == 0 and found.read().sum() == 80  # at the edge of the image, it isn't a hole
    assert found.info.classes == (("road", 1), ("car", 0), ("dirt", 0))
    assert (call(clean_up, labels, 5, fill_holes=False).read() == 0).sum() == 7


def test_clean_up_of_nothing(call) -> None:
    assert not call(clean_up, Labels(np.zeros((5, 5), "uint8"))).read().any()
    assert call(clean_up, Labels(np.ones((5, 5), "uint8"))).read().all()


# --- split ---


def discs(*places: tuple[int, int, int], shape: tuple[int, int] = (100, 140)) -> np.ndarray:
    pixels = np.zeros(shape, "uint8")
    for row, column, radius in places:
        pixels[draw.disk((row, column), radius, shape=shape)] = 1
    return pixels


@pytest.mark.parametrize(
    ("places", "parts"),
    [
        ([(50, 40, 20)], 1),
        ([(50, 40, 20), (50, 72, 20)], 2),
        ([(50, 40, 20), (50, 46, 20)], 1),  # they overlap too much
        ([(30, 30, 16), (30, 56, 16), (30, 82, 16)], 3),
        ([(0, 40, 20), (0, 72, 20)], 2),  # cut by the edge of the image
        ([(20, 20, 1)], 1),
    ],
)
def test_split(places, parts: int, call) -> None:
    pixels = discs(*places)
    found = call(split_objects, Labels(pixels)).read()
    assert found.max() == parts and set(np.unique(found)) == set(range(parts + 1))
    np.testing.assert_array_equal(found > 0, pixels > 0)


def test_split_keeps_the_classes(call) -> None:
    pixels = np.vstack(
        [discs((50, 40, 20), (50, 72, 20)), 2 * discs((50, 40, 20)), 3 * discs((50, 30, 20), (50, 62, 20))]
    )
    found = call(split_objects, Labels(pixels, classes={"plum": 1, "leaf": 0, "pear": 2}))
    assert found.info.classes == (("plum", 2), ("leaf", 0), ("pear", 3))
    np.testing.assert_array_equal(found.class_of(found.read()), np.where(pixels > 1, 3, pixels))


def test_the_cut_is_at_the_neck(call) -> None:
    found = call(split_objects, Labels(discs((50, 40, 20), (50, 72, 20)))).read()
    left, right = found[50, 40], found[50, 72]
    columns = np.flatnonzero(found[50] == left).max(), np.flatnonzero(found[50] == right).min()
    assert columns[1] - columns[0] == 1 and abs(columns[0] - 56) <= 1


def test_how_narrow_it_has_to_be(call) -> None:
    """Two discs with a radius of 20 meet where they are 31 pixels wide, which is 22 % less than their width."""
    two = discs((50, 40, 20), (50, 65, 20))
    assert [call(split_objects, Labels(two), narrower).read().max() for narrower in (0, 15, 30)] == [2, 2, 1]
    large = two.repeat(6, axis=0).repeat(6, axis=1)  # the same at six times the resolution
    assert [call(split_objects, Labels(large), narrower).read().max() for narrower in (15, 30)] == [2, 1]


def test_objects_that_touch_stay_apart(call) -> None:
    """Numbers from another program: two squares side by side, and a ring."""
    pixels = np.zeros((60, 90), "uint16")
    pixels[10:30, 10:30], pixels[10:30, 30:50] = 5, 9
    ring = discs((40, 70, 15), shape=(60, 90)) - discs((40, 70, 8), shape=(60, 90))
    pixels[ring > 0] = 3
    found = call(split_objects, Labels(pixels), narrower=30).read()
    squares = found[10:30, 10:50]
    assert len(np.unique(squares[:, :20])) == len(np.unique(squares[:, 20:])) == 1
    assert squares[0, 0] != squares[0, 20]
    np.testing.assert_array_equal(found > 0, pixels > 0)


def slow_split(objects: np.ndarray, narrower: float) -> np.ndarray:
    """One pixel after the other, from the deepest one to the outline."""
    high, wide = objects.shape
    number, places = objects.ravel(), np.argwhere(objects >= 0)
    depth = np.zeros(number.size)
    for each in np.unique(number[number > 0]):
        outside = places[number != each]
        depth[number == each] = cdist(places[number == each], outside).min(axis=1) if len(outside) else _parts.DEEPEST
    order = [int(at) for at in np.lexsort((np.arange(number.size), depth.round(6))) if number[at]][::-1]
    basin, peak, parent = {}, {}, {}

    def find(one: int) -> int:
        while parent[one] != one:
            one = parent[one]
        return one

    seen: list[tuple[int, list[int]]] = []
    for at in order:
        row, column = divmod(at, wide)
        around = [
            (row + down) * wide + column + right
            for down in (-1, 0, 1)
            for right in (-1, 0, 1)
            if 0 <= row + down < high and 0 <= column + right < wide
        ]
        higher = sorted(
            (near for near in around if near in basin and number[near] == number[at]),
            key=lambda near: (round(depth[near], 6), near),
        )
        basin[at] = basin[higher[-1]] if higher else at
        if not higher:
            peak[at], parent[at] = depth[at], at
        seen.append((at, higher[::-1]))
    for at, higher in seen:
        for near in higher:
            one, other = sorted((find(basin[at]), find(basin[near])), key=lambda each: (round(peak[each], 6), each))
            if one != other and peak[one] - depth[at] <= max(1, narrower * peak[one]) + 1e-9:
                parent[one] = other
    begin: dict[int, int] = {}
    for at in sorted(basin):
        begin.setdefault(find(basin[at]), at)
    rank = {part: at for at, part in enumerate(sorted(begin, key=lambda part: (number[part], begin[part])), 1)}
    return np.array([rank[find(basin[at])] if at in basin else 0 for at in range(number.size)]).reshape(high, wide)


@pytest.mark.parametrize(("size", "spare", "strip"), [(1000, 128, 64), (17, 1, 5), (9, 4, 64)])
def test_split_like_a_slow_and_simple_way(size: int, spare: int, strip: int, call, monkeypatch) -> None:
    """The size of the windows makes no difference, not even for a single pixel."""
    monkeypatch.setattr(_areas, "SIZE", size)
    monkeypatch.setattr(_parts, "SPARE", spare)
    monkeypatch.setattr(_parts, "STRIP", strip)
    random = np.random.default_rng(size)
    for case in range(24):
        shape = tuple(random.integers(8, 50, 2))
        pixels = np.zeros(shape, "uint16")
        for _ in range(random.integers(1, 14)):
            across, along = random.integers(2, 11, 2)
            turned = random.uniform(0, 3)
            pixels[draw.ellipse(*random.integers(0, shape), across, along, shape=shape, rotation=turned)] = 1
        if case % 3 == 1:  # objects that touch, as after another cut
            pixels *= (1 + np.arange(shape[0])[:, None] // 11 * 7 + np.arange(shape[1]) // 13).astype("uint16")
        elif case % 3 == 2:
            pixels[random.random(shape) < 0.02] = 0
        narrower = int(random.choice([0, 10, 40]))
        found = call(split_objects, Labels(pixels), narrower)
        np.testing.assert_array_equal(found.read(), slow_split(pixels, narrower / 100), f"case {case}")
        assert found.info.objects == found.read().max()


def test_very_thick_objects_stay_whole(call, monkeypatch) -> None:
    """Beyond this depth everything counts as equally deep, so that a map that is all forest fits into memory."""
    monkeypatch.setattr(_areas, "SIZE", 40)
    monkeypatch.setattr(_parts, "SPARE", 3)
    monkeypatch.setattr(_parts, "WIDE", 5)
    monkeypatch.setattr(_parts, "DEEPEST", 12)
    assert call(split_objects, Labels(np.ones((100, 130), "uint8"))).read().max() == 1
    assert call(split_objects, Labels(discs((50, 50, 40)))).read().max() == 1
    two = discs((60, 60, 50), (60, 160, 50), shape=(120, 220))
    assert call(split_objects, Labels(two)).read().max() == 2


def test_a_window_keeps_one_pass_for_each_two_basins(call, monkeypatch) -> None:
    """What a window knows stays in memory until the end, and a long border has a pass at every pixel."""
    kept, look = [], _parts.Parts._look

    def watched(self, *args) -> _parts._Look:
        kept.append(look(self, *args))
        return kept[-1]

    monkeypatch.setattr(_parts.Parts, "_look", watched)
    three = discs((60, 60, 45), (60, 145, 45), (133, 102, 45), shape=(200, 220))
    assert call(split_objects, Labels(three)).read().max() == 3
    ((_, _, _, passes, _, _),) = kept
    assert sorted(map(sorted, passes[:2].T.tolist())) == [[1, 2], [1, 3], [2, 3]]
