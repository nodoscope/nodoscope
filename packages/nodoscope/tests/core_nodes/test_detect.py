"""Detect objects: every object once, whatever the size of the image, and what the user is told."""

from __future__ import annotations

import numpy as np
import pytest
import shapely
from tests import networks

from nodoscope.core_nodes._networks import Detector, Found, Network, shared
from nodoscope.core_nodes._tiles import once
from nodoscope.core_nodes.compare_objects import compare_objects
from nodoscope.core_nodes.detect_objects import detect_objects
from nodoscope.core_nodes.draw_objects import draw_objects
from nodoscope_sdk import Collection, Image, NodeError, Objects, PixelSize, RasterInfo
from nodoscope_sdk.raster import tiles

RGB = ("red", "green", "blue")
SIDES = ("left", "top", "right", "bottom")


def detect(call, *inputs, **settings) -> Objects:
    """Without those that are less sure."""
    return call(detect_objects, *inputs, **settings).objects


def boxes_of(objects: Objects) -> np.ndarray:
    return np.stack([objects[side] for side in SIDES], axis=1)


def lost_and_extra(true: np.ndarray, found: np.ndarray, least: float = 0.4) -> tuple[int, int]:
    """Every true object needs one box of its own."""
    one, other = shapely.STRtree(shapely.box(*found.T)).query(shapely.box(*true.T), predicate="intersects")
    share = shared(true[one], found[other])
    used: tuple[set, set] = set(), set()
    for at in np.argsort(-share):
        if share[at] > least and one[at] not in used[0] and other[at] not in used[1]:
            used[0].add(one[at])
            used[1].add(other[at])
    return len(true) - len(used[0]), len(found) - len(used[1])


# --- objects that several tiles have found ---


def scene(rng: np.random.Generator, count: int, sizes: tuple[int, int], begin: int, room: float = 1):
    """Boxes in rows and columns with some disorder, and the size of their image. With `room` below 1, some overlap."""
    across = int(np.ceil(np.sqrt(count)))
    step = sizes[1] * room
    size = rng.uniform(*sizes, (count, 2))
    corner = np.stack(np.divmod(np.arange(count), across)[::-1], axis=1) * (step + 3) + begin
    corner = corner + rng.uniform(0, 1, (count, 2)) * np.maximum(step - size, 0)
    return np.concatenate([corner, corner + size], axis=1), int(across * (step + 3) + 2 * begin + sizes[1])


def looked_at(rng: np.random.Generator, true: np.ndarray, side: int, unsteady: float, tile: int = 400) -> list:
    """What a network would see in each tile. Its boxes are never quite the same, and end where the tile does."""
    parts = []
    for each in tiles(side, side, tile, tile // 4):
        low, high = np.array([each.left, each.top]), np.array([each.left + each.width, each.top + each.height])
        seen = np.concatenate([np.maximum(true[:, :2], low), np.minimum(true[:, 2:], high)], axis=1)
        size = np.clip(seen[:, 2:] - seen[:, :2], 0, None)
        enough = size.prod(axis=1) > 0.3 * np.minimum((true[:, 2:] - true[:, :2]).prod(axis=1), tile**2 / 2)
        seen = seen[enough] + rng.normal(0, 1, (enough.sum(), 4)) * unsteady * np.tile(size[enough], 2)
        seen = np.concatenate([np.maximum(seen[:, :2], low), np.minimum(seen[:, 2:], high)], axis=1) - np.tile(low, 2)
        parts.append((each, Found(seen, np.zeros(len(seen), int), rng.uniform(0.3, 1, len(seen)), None)))
    return parts


@pytest.mark.parametrize("begin", [0, 37, 101, 150, 222])
@pytest.mark.parametrize("unsteady", [0, 0.05])
@pytest.mark.parametrize(("sizes", "room"), [((10, 40), 1), ((30, 45), 0.6)], ids=["apart", "crowded"])
def test_5000_objects_count_once(begin, unsteady, sizes, room) -> None:
    rng = np.random.default_rng(begin)
    true, side = scene(rng, 5000, sizes, begin, room)
    found, joined, _ = once(looked_at(rng, true, side, unsteady), side, side)
    lost, extra = lost_and_extra(true, found.boxes)
    assert lost + extra <= 5  # of 5,000, which is 0.1 %
    assert joined == 0


@pytest.mark.parametrize("sizes", [(100, 260), (300, 900)], ids=["than the overlap", "than a tile"])
def test_objects_that_are_larger(sizes) -> None:
    rng = np.random.default_rng(5)
    true, side = scene(rng, 400, sizes, 30)
    found, joined, largest = once(looked_at(rng, true, side, 0.02), side, side)
    assert lost_and_extra(true, found.boxes, 0.8) == (0, 0)
    assert joined > 50 and 0.9 * sizes[1] < largest < 1.1 * sizes[1]


def two(one: list[float], other: list[float], kinds=(0, 0), scores=(0.9, 0.8), shapes: bool = False):
    """A box in each of two tiles of 100 x 100 that share 20 pixels. Their middle is at x = 90."""
    parts = []
    for tile, box, kind, score in zip(tiles(180, 100, 100, 20), (one, other), kinds, scores, strict=True):
        box = np.array([box], "float64")
        parts.append((tile, Found(box, np.array([kind]), np.array([score]), shapely.box(*box.T) if shapes else None)))
    return once(parts, 180, 100)


def test_two_views_of_one_object() -> None:
    found, joined, _ = two([84, 40, 96, 50], [4.5, 40, 16.5, 50])
    assert found.boxes.tolist() == [[84, 40, 96, 50]] and joined == 0  # the better one
    found, _, _ = two([84, 40, 96, 50], [4.5, 40, 16.5, 50], scores=(0.7, 0.8))
    assert found.boxes.tolist() == [[84.5, 40, 96.5, 50]]


def test_other_kinds_are_other_objects_unless_the_boxes_are_almost_the_same() -> None:
    assert len(two([84, 40, 96, 50], [6.5, 40, 18.5, 50], kinds=(0, 1)).found.boxes) == 2
    assert len(two([84, 40, 96, 50], [6.5, 40, 18.5, 50]).found.boxes) == 1
    assert two([84, 40, 96, 50], [4.5, 40, 16.5, 50], kinds=(0, 1)).found.kinds.tolist() == [0]


def test_a_whole_view_is_better_than_a_piece() -> None:
    """The middle of the first box is in the first tile, although most of the object is in the second one."""
    found, joined, _ = two([79, 40, 100, 60], [4, 40, 24, 60], scores=(0.95, 0.5))
    assert found.boxes.tolist() == [[84, 40, 104, 60]] and joined == 0
    found, joined, _ = two([70, 40, 100, 60], [0, 40, 60, 60], scores=(0.95, 0.5))
    assert found.boxes.tolist() == [[70, 40, 140, 60]] and joined == 0  # both are cut, but the second only a little
    found, joined, _ = two([50, 40, 100, 60], [0, 40, 60, 60], scores=(0.95, 0.5))
    assert found.boxes.tolist() == [[50, 40, 140, 60]] and joined == 1


def test_the_outlines_of_pieces_become_one() -> None:
    found, joined, largest = two([20, 40, 100, 60], [0, 40, 70, 60], shapes=True)
    assert joined == 1 and largest == 130
    assert found.shapes[0].equals(shapely.box(20, 40, 150, 60))


@pytest.mark.parametrize("sizes", [(10, 40), (30, 260)], ids=["small", "larger than the overlap"])
def test_less_sure_ones_change_nothing_about_the_others(sizes) -> None:
    rng = np.random.default_rng(8)
    true, side = scene(rng, 600, sizes, 30, 0.8)
    parts = looked_at(rng, true, side, 0.05)
    sure = [(tile, found.where(found.scores >= 0.6)) for tile, found in parts]
    alone, both = once(sure, side, side), once(parts, side, side, sure=0.6)
    better = both.found.scores >= 0.6
    assert np.array_equal(both.found.boxes[better], alone.found.boxes)
    assert (both.joined, both.largest) == (alone.joined, alone.largest)
    lost = [lost_and_extra(true, each.found.boxes)[0] for each in (alone, both)]
    assert lost[1] <= lost[0] > 0 and len(both.found.boxes) <= len(true)


def test_nothing_was_found() -> None:
    assert len(once([], 100, 100).found.boxes) == 0
    empty = Found(np.zeros((0, 4)), np.zeros(0, int), np.zeros(0), None)
    assert len(once([(tile, empty) for tile in tiles(180, 100, 100, 20)], 180, 100).found.boxes) == 0


# --- the node, with a network that finds rectangles ---


def painted(boxes: np.ndarray, side: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    pixels, kinds = np.zeros((side, side, 3), "uint8"), rng.integers(0, 3, len(boxes))
    for (left, top, right, bottom), kind in zip(boxes, kinds, strict=True):
        pixels[top:bottom, left:right, kind] = rng.integers(130, 256)
    return pixels, kinds


@pytest.mark.parametrize("begin", [0, 37, 101, 150, 222])
def test_5000_objects_in_a_large_image(call, tmp_path, begin) -> None:
    rng = np.random.default_rng(begin)
    true, side = scene(rng, 5000, (8, 36), begin)
    true = np.rint(true).astype(int)
    pixels, kinds = painted(true, side, rng)
    model = networks.rectangle_model(tmp_path / "net.onnx", unsteady=1.5)
    found = detect(call, Image(pixels, band_names=RGB, name="field"), model)
    assert lost_and_extra(true, boxes_of(found)) == (0, 0)
    for number, name in enumerate(RGB):
        assert (found["class"] == name).sum() == (kinds == number).sum()
    assert found["object"].tolist() == list(range(1, 5001)) and (np.diff(found["top"]) >= 0).all()
    assert call.said == []


@pytest.mark.parametrize("size", [0.02, 0.05, 0.1])
def test_the_same_scene_with_other_pixels_gives_the_same_count(call, tmp_path, size) -> None:
    """The network knows pixels of 10 cm. So a map with finer ones is made smaller, by itself."""
    rng = np.random.default_rng(7)
    metres, side = scene(rng, 300, (0.8, 3.5), 2)
    side = int(np.ceil(side))
    pixels, _ = painted(np.rint(metres / size).astype(int), round(side / size), rng)
    image = Image(pixels, band_names=RGB, pixel_size=PixelSize(size, size, "cm"), name="map.tif")
    model = networks.rectangle_model(tmp_path / "net.onnx", pixel_size=0.1, overlap=0.5)
    found = detect(call, image, model)
    assert lost_and_extra(metres, boxes_of(found) * size, 0.6) == (0, 0)
    assert call.said == []
    widths = np.sort(metres[:, 2] - metres[:, 0]) * 100
    assert np.abs(np.sort(found["box_width_cm"]) - widths).max() < 25  # the edges are between two pixels


def one_box(side: int = 100, box: tuple = (30, 40, 60, 50), **about) -> Image:
    left, top, right, bottom = box
    pixels = np.zeros((side, side, 3), "uint8")
    pixels[top:bottom, left:right, 1] = 204
    return Image(pixels, **{"band_names": RGB, "name": "one.png", **about})


@pytest.fixture
def model(tmp_path):
    return networks.rectangle_model(tmp_path / "net.onnx", 100, name="Rectangles", pixel_size=0.1)


def test_the_table(call, model) -> None:
    found = detect(call, one_box(pixel_size=PixelSize(0.1, 0.1, "m")), model)
    assert found.names == ["object", "x", "y", *SIDES, "class", "score", "box_width_m", "box_height_m"]
    row = found.table.to_pylist()[0]
    assert row.pop("class") == "green"
    assert list(row.values()) == pytest.approx([1, 45, 45, 30, 40, 60, 50, 0.8, 3, 1])
    found = detect(call, one_box(pixel_size=PixelSize(0.1, 0.1, "m")), model, unit="cm")
    assert found["box_width_cm"].tolist() == pytest.approx([300])


def test_only_some_classes(call, model) -> None:
    assert len(detect(call, one_box(), model, kinds=["red", "blue"])) == 0
    assert "Rectangles has found nothing in one.png." in [text for _, text in call.said]
    assert len(detect(call, one_box(), model, kinds=["green"])) == 1
    with pytest.raises(NodeError, match="Rectangles doesn't know trees"):
        detect(call, one_box(), model, kinds=["green", "trees"])


def test_the_lowest_score(call, model) -> None:
    assert len(detect(call, one_box(), model, score=0.79)) == 1
    assert len(detect(call, one_box(), model, score=0.81)) == 0


def test_less_sure_objects(call, model) -> None:
    """They come from another output, so nothing counts that the user didn't want."""
    pixels = np.zeros((200, 200, 3), "uint8")
    for left, light in ((20, 204), (60, 102), (100, 51)):
        pixels[90:110, left : left + 20, 1] = light
    found, unsure = call(detect_objects, Image(pixels, band_names=RGB, name="three.png"), model, score=0.5)
    assert (found["left"], unsure["left"]) == (pytest.approx([20]), pytest.approx([60]))  # not the one with 0.2
    assert found["score"][0] == pytest.approx(0.8) and unsure["score"][0] == pytest.approx(0.4)
    assert found["object"].tolist() == unsure["object"].tolist() == [1] and found.names == unsure.names
    found, unsure = call(detect_objects, Image(pixels[:, 50:], band_names=RGB, name="two.png"), model, score=0.5)
    assert len(found) == 0 and "Rectangles has found nothing in two.png." in [text for _, text in call.said]
    assert len(unsure) == 1


def test_a_less_sure_box_on_a_better_one_is_the_same_object(call, tmp_path) -> None:
    """Networks often draw an object twice. As objects that nearly counted, such boxes would be plants too many."""
    boxes = np.array(
        [[0.1, 0.1, 0.3, 0.3], [0.1, 0.1, 0.3, 0.29], [0.18, 0.1, 0.38, 0.3], [0.6, 0.6, 0.8, 0.8]], "float32"
    )
    scores = np.array([[0.9, 0], [0, 0.5], [0.4, 0], [0.4, 0]], "float32")
    path = networks.saying(tmp_path / "net.onnx", {"boxes": boxes[None], "scores": scores[None]}, (100, 100))
    about = {"classes": ["cat", "dog"], "input": {"width": 100, "height": 100}, "score": 0.6}
    model = networks.model(path, **about, output={"layout": "boxes", "boxes": "boxes", "scores": "scores"})
    found, unsure = call(detect_objects, one_box(), model)
    assert boxes_of(found) == pytest.approx(np.array([[10, 10, 30, 30]]))
    assert boxes_of(unsure) == pytest.approx(np.array([[18, 10, 38, 30], [60, 60, 80, 80]]))


def test_a_box_around_everything_is_no_object(call, tmp_path) -> None:
    """Some networks draw one where there is nothing, such as on bare soil."""
    boxes = np.array([[0, 0, 1, 1], [0.1, 0.1, 0.5, 0.2], [0.2, 0.3, 0.4, 0.71], [0, 0, 0.9, 0.2]], "float32")
    scores = np.array([[0.9], [0.8], [0.7], [0.4]], "float32")
    path = networks.saying(tmp_path / "net.onnx", {"boxes": boxes[None], "scores": scores[None]}, (100, 100))
    about = {"classes": ["plant"], "input": {"width": 100, "height": 100}, "score": 0.5}
    output = {"layout": "boxes", "boxes": "boxes", "scores": "scores"}
    found, unsure = call(detect_objects, one_box(), networks.model(path, **about, output=output, largest=40))
    assert boxes_of(found) == pytest.approx(np.array([[10, 10, 50, 20]])) and len(unsure) == 0
    found, unsure = call(detect_objects, one_box(), networks.model(path, **about, output=output))
    assert (len(found), len(unsure)) == (3, 1)


def test_nobody_knows_the_pixel_size(call, model) -> None:
    found = detect(call, one_box(), model)
    assert call.warnings == [
        "Rectangles was trained with pixels of 10 cm, and nobody knows how large those of one.png are, so they stay as "
        "they are. Add Set scale after loading the image, or Scale from flight height for drone photos."
    ]
    assert found["box_width_px"].tolist() == pytest.approx([30])
    assert len(detect(call, one_box(), model, smaller=2)) == 1 and call.warnings == []


def test_a_coarse_image(call, model) -> None:
    coarse = one_box(pixel_size=PixelSize(0.2, 0.2, "cm"))
    found = detect(call, coarse, model)
    assert boxes_of(found)[0] == pytest.approx([30, 40, 60, 50], abs=0.6)
    assert "The pixels of one.png are 20 cm, and Rectangles was trained with 10 cm" in call.warnings[0]
    with pytest.raises(NodeError, match=r"The pixels of one.png are 50 cm"):
        detect(call, one_box(pixel_size=PixelSize(0.5, 0.5, "cm")), model)
    detect(call, one_box(pixel_size=PixelSize(0.095, 0.104, "cm")), model)
    assert call.warnings == []


def test_a_model_that_has_learned_more_than_one_pixel_size(call, tmp_path) -> None:
    """Every image gets the size with which it works best, but only coarser ones than it knows need a warning."""
    model = networks.rectangle_model(tmp_path / "net.onnx", 320, name="Rectangles", pixel_size=0.1, coarsest=0.2)
    found = detect(call, one_box(pixel_size=PixelSize(0.2, 0.2, "cm")), model)
    assert boxes_of(found)[0] == pytest.approx([30, 40, 60, 50], abs=0.6)
    assert call.warnings == []
    detect(call, one_box(pixel_size=PixelSize(0.3, 0.3, "cm")), model)
    assert call.warnings[0] == (
        "The pixels of one.png are 30 cm, and Rectangles was trained with pixels up to 20 cm, so it will miss small "
        "objects."
    )
    assert len(detect(call, one_box(pixel_size=PixelSize(0.7, 0.7, "cm")), model)) == 1 and len(call.warnings) == 1
    with pytest.raises(NodeError, match=r"one\.png are 90 cm, and Rectangles was trained with pixels up to 20 cm\."):
        detect(call, one_box(pixel_size=PixelSize(0.9, 0.9, "cm")), model)


def test_pixels_that_arent_square(call, model) -> None:
    image = one_box(200, (40, 60, 100, 90), pixel_size=PixelSize(0.05, 0.1 / 3, "cm"))
    found = detect(call, image, model)
    assert boxes_of(found)[0] == pytest.approx([40, 60, 100, 90], abs=0.1)
    assert (found["box_width_cm"][0], found["box_height_cm"][0]) == pytest.approx((300, 100))


def test_the_whole_image_or_its_parts(call, tmp_path) -> None:
    """At once, a rectangle of 8 pixels is smaller than one, and disappears."""
    model = networks.rectangle_model(tmp_path / "net.onnx", 100, looks_at="image")
    image = one_box(1000, (300, 400, 600, 500))
    found = detect(call, image, model)
    assert boxes_of(found)[0] == pytest.approx([300, 400, 600, 500], abs=15)
    assert "one.png was made 10 times smaller" in call.said[0][1] and call.warnings == []
    small = one_box(1000, (300, 400, 302, 402))
    assert len(detect(call, small, model)) == 0
    found = detect(call, small, model, look="parts")
    assert boxes_of(found)[0] == pytest.approx([300, 400, 302, 402])


def test_objects_larger_than_the_overlap(call, tmp_path) -> None:
    model = networks.rectangle_model(tmp_path / "net.onnx", 100)
    found = detect(call, one_box(400, (30, 40, 190, 70)), model)
    assert len(found) == 1 and boxes_of(found)[0] == pytest.approx([30, 40, 190, 70])
    assert call.warnings == [
        "1 object is larger than the overlap of the parts, so it was put together from pieces. If you make the image "
        "smaller, a part can show it whole."
    ]
    found = detect(call, one_box(400, (55, 40, 95, 70)), model)
    assert len(found) == 1 and boxes_of(found)[0] == pytest.approx([55, 40, 95, 70])
    assert call.warnings == []
    found = detect(call, one_box(400, (75, 40, 120, 70)), model, overlap=5)
    assert len(found) == 1 and boxes_of(found)[0] == pytest.approx([75, 40, 120, 70])
    assert "With an overlap of 45 %, a part can show it whole." in call.warnings[0]


def test_too_many_objects(call, tmp_path) -> None:
    pixels = np.zeros((100, 100, 3), "uint8")
    pixels[::5, ::5, 0] = pixels[1::5, ::5, 0] = pixels[::5, 1::5, 0] = pixels[1::5, 1::5, 0] = 255
    image = Image(pixels, band_names=RGB, name="many.png")
    path = networks.rectangles(tmp_path / "net.onnx", 100, 10, most=100)
    about = {"classes": list(RGB), "input": {"width": 100, "height": 100}}
    output = {"layout": "boxes", "boxes": "boxes", "scores": "scores"}
    detect(call, image, networks.model(path, **about, output=output))
    assert "net can't find more than 100 objects at once" in call.warnings[0]
    assert "Look at one part after the other." in call.warnings[0]
    dark = Image(pixels // 2, band_names=RGB, name="dark.png")
    found, unsure = call(detect_objects, dark, networks.model(path, **about, output=output), score=0.6)
    assert (len(found), len(unsure)) == (0, 100) and call.warnings == []


def test_a_network_that_says_the_same_a_hundred_times_is_not_full(tmp_path) -> None:
    """DeepForest gives up to 4,441 boxes for a picture, and dozens of them for each tree."""
    path = networks.rectangles(tmp_path / "net.onnx", 100, 10, most=100)
    output = {"layout": "boxes", "boxes": "boxes", "scores": "scores"}
    model = networks.model(path, classes=["tree"], input={"width": 100, "height": 100}, output=output)
    boxes = np.concatenate([np.tile([0.1, 0.1, 0.3, 0.3], (50, 1)), np.tile([0.5, 0.5, 0.8, 0.9], (50, 1))])
    detector = Detector(lambda *_: [boxes, np.full((100, 1), 0.9)], model, [], 0.5, 0.3)
    assert len(detector(np.zeros((3, 100, 100), "float32")).boxes) == 2 and detector.full == 0
    detector.overlap = None
    detector(np.zeros((3, 100, 100), "float32"))
    assert detector.full == 100


def test_empty_parts_of_a_map_arent_looked_at(call, model, monkeypatch) -> None:
    looks, look = [], Network.__call__
    monkeypatch.setattr(Network, "__call__", lambda *about: looks.append(1) or look(*about))
    image = one_box(300)
    assert len(detect(call, image, model, smaller=1)) == 1 and len(looks) == 4 * 4
    valid = np.zeros((300, 300), bool)
    valid[:70, :90] = True
    looks.clear()
    assert len(detect(call, Image(image.read(), like=image, valid=valid), model, smaller=1)) == 1
    assert len(looks) == 2  # those that begin at 0 and 75 pixels


def test_boxes_go_on_to_the_other_nodes(call, model) -> None:
    """Without outlines, the boxes are compared and drawn."""
    image = one_box(pixel_size=PixelSize(0.1, 0.1, "m"))
    found = detect(call, image, model)
    truth = Objects({"object": [1]}, RasterInfo(100, 100), [shapely.box(31, 40, 60, 50)])
    marked = call(compare_objects, Collection({"a": found}), Collection({"a": truth})).objects["a"]
    assert marked["result"].tolist() == ["matched"]
    assert call(draw_objects, image, found, colour_by="class").path.stat().st_size > 0
