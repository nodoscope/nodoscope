"""What a network gets, and what its answers mean."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
import shapely
from onnx import TensorProto, helper
from PIL import Image as Pillow
from tests import networks

from nodoscope.core_nodes import _networks, _sight
from nodoscope.core_nodes._networks import Detector, Network
from nodoscope.core_nodes._sight import Eyes
from nodoscope.engine.packs import CORE
from nodoscope_sdk import Context, Image, Model, NodeError

RGB = ("red", "green", "blue")
BOXES = {"layout": "boxes", "boxes": "boxes", "scores": "scores"}


@pytest.fixture
def ctx(tmp_path: Path) -> Context:
    return Context(tmp_path, threads=2, send=lambda *_, **__: None)


@pytest.fixture
def photo() -> Image:
    values = np.random.default_rng(1).integers(0, 256, (90, 160, 3)).astype("uint8")
    return Image(cv2.GaussianBlur(values, (0, 0), 3), band_names=RGB, name="photo.jpg")


def wanting(tmp_path: Path, width: int = 64, height: int = 48, **wants) -> Model:
    """A model of which only the input matters."""
    path = networks.saying(tmp_path / "eyes.onnx", {}, (width, height), len(wants.get("channels", RGB)))
    return networks.model(path, classes=["a"], input={"width": width, "height": height, **wants}, output=BOXES)


# --- what it gets ---


def test_a_whole_photo_is_made_smaller_as_in_the_training(ctx, photo, tmp_path) -> None:
    seen = Eyes(ctx, photo, wanting(tmp_path)).whole(ctx, photo)
    expected = np.asarray(Pillow.fromarray(photo.read()).resize((64, 48), Pillow.Resampling.BILINEAR))
    assert np.array_equal(np.rint(seen.picture * 255), expected.transpose(2, 0, 1))
    assert (seen.left, seen.top, seen.width, seen.height) == (0, 0, 64, 48)


def test_brightness_as_the_card_says(ctx, photo, tmp_path) -> None:
    plain = Eyes(ctx, photo, wanting(tmp_path)).whole(ctx, photo).picture
    about = {"white": 255, "mean": [100, 110, 120], "sd": [50, 60, 70]}
    other = Eyes(ctx, photo, wanting(tmp_path, **about)).whole(ctx, photo).picture
    for channel in range(3):
        expected = (plain[channel] * 255 - about["mean"][channel]) / about["sd"][channel]
        assert np.allclose(other[channel], expected, atol=1e-5)


@pytest.mark.parametrize(("width", "height"), [(64, 64), (96, 32), (64, 50)])
def test_a_photo_keeps_its_shape_if_the_rest_is_filled(ctx, photo, tmp_path, width, height) -> None:
    """The same as in the programs that train YOLO models, step by step."""
    model = wanting(tmp_path, width, height, fit="pad", fill=114 / 255, resample="linear")
    seen = Eyes(ctx, photo, model).whole(ctx, photo)
    gain = min(height / 90, width / 160)
    wide, high = round(160 * gain), round(90 * gain)
    left, right = round((width - wide) / 2 - 0.1), round((width - wide) / 2 + 0.1)
    top, bottom = round((height - high) / 2 - 0.1), round((height - high) / 2 + 0.1)
    small = cv2.resize(photo.read(), (wide, high), interpolation=cv2.INTER_LINEAR)
    expected = cv2.copyMakeBorder(small, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))
    assert np.array_equal(np.rint(seen.picture * 255), expected.transpose(2, 0, 1))
    boxes, there = seen.inside(np.array([[left, top, left + wide, top + high], [0, 0, 0.5, 0.5]], "float64"))
    assert boxes[0].tolist() == [0, 0, wide, high] and there[0]


def test_channels_are_found_by_their_names(ctx, photo, tmp_path) -> None:
    plain = Eyes(ctx, photo, wanting(tmp_path)).whole(ctx, photo).picture
    turned = Eyes(ctx, photo, wanting(tmp_path, channels=["blue", "green", "red"])).whole(ctx, photo).picture
    assert np.array_equal(turned, plain[::-1])
    camera = Image(photo.read()[..., [1, 2, 0]], band_names=("Green", "Blue-450", "R"), name="camera.tif")
    assert np.array_equal(Eyes(ctx, camera, wanting(tmp_path)).whole(ctx, camera).picture, plain)


def test_grey_is_the_brightness_of_the_colours(ctx, photo, tmp_path) -> None:
    seen = Eyes(ctx, photo, wanting(tmp_path, channels=["grey"])).whole(ctx, photo).picture
    red, green, blue = Eyes(ctx, photo, wanting(tmp_path)).whole(ctx, photo).picture
    assert seen.shape == (1, 48, 64)
    assert np.allclose(seen[0], 0.299 * red + 0.587 * green + 0.114 * blue, atol=1e-6)


def test_a_single_channel_serves_for_all(ctx, photo, tmp_path) -> None:
    grey = Image(photo.read(band=1), name="grey.png")
    seen = Eyes(ctx, grey, wanting(tmp_path)).whole(ctx, grey).picture
    assert seen.shape == (3, 48, 64) and np.array_equal(seen[0], seen[1]) and np.array_equal(seen[0], seen[2])


def test_channels_are_never_guessed(ctx, photo, tmp_path) -> None:
    unnamed = Image(photo.read(), band_names=("c1", "c2", "c3"), name="scan.tif")
    with pytest.raises(NodeError, match=r"eyes needs red, green and blue, and scan.tif has no channels") as error:
        Eyes(ctx, unnamed, wanting(tmp_path))
    assert "write their names under Channels" in error.value.hint
    with pytest.raises(NodeError, match=r"needs near infrared, and photo.jpg has no channel with this name"):
        Eyes(ctx, photo, wanting(tmp_path, channels=["red", "nir"]))


def test_a_deep_image_goes_from_black_to_white(ctx, tmp_path) -> None:
    """A few hot pixels must not make all others dark."""
    values = np.random.default_rng(2).integers(1000, 3001, (200, 200)).astype("uint16")
    values[50, 50] = 65535
    deep = Image(values, name="deep.tif")
    seen = Eyes(ctx, deep, wanting(tmp_path, 200, 200)).whole(ctx, deep).picture[0]
    assert seen.min() == 0 and seen.max() == 1
    assert np.abs(seen - (values.clip(1000, 3000) - 1000) / 2000).max() < 0.01


@pytest.mark.parametrize("dtype", ["uint8", "float32"])
def test_what_holds_no_data_gets_the_mean_colour_of_the_rest(ctx, tmp_path, dtype) -> None:
    """With much black in the picture, a network for tree cover took a whole field for trees."""
    valid = np.ones((60, 80), bool)
    valid[:, :40] = False
    values = np.zeros((60, 80, 3), dtype)
    values[:, 40:] = np.stack([np.full((60, 40), 200), np.tile([50, 150], (60, 20)), np.full((60, 40), 0)], axis=2)
    if dtype == "float32":
        values[~valid] = np.nan
    image = Image(values, valid=valid if dtype == "uint8" else None, band_names=RGB)
    seen = Eyes(ctx, image, wanting(tmp_path, 40, 30)).whole(ctx, image)
    white = 255 if dtype == "uint8" else 200
    assert np.allclose(seen.picture[:, :, :18], np.array([200, 100, 0]).reshape(3, 1, 1) / white, atol=0.01)
    assert np.allclose(seen.picture[[0, 2]], seen.picture[[0, 2], :1, :1])  # there is no edge where the data begins
    # An object needs data for half of its box, and all others are left out.
    boxes, there = seen.inside(
        np.array([[22, 5, 30, 10], [2, 5, 10, 10], [16, 5, 22, 10], [30, 28, 50, 40]], "float64")
    )
    assert there.tolist() == [True, False, False, True]
    assert boxes[3].tolist() == [30, 28, 40, 30]


def test_small_gaps_get_the_colours_next_to_them(ctx, tmp_path) -> None:
    """Some files say that white stands for no data, and then a white rock is full of gaps. They became dark spots."""
    values, valid = np.full((100, 100, 3), 60, "uint8"), np.ones((100, 100), bool)
    values[40:70, 50:80] = 250
    valid[45:60, 55:70] = valid[10, 90] = valid[:, :30] = False
    image = Image(values, valid=valid, band_names=RGB)
    eyes = Eyes(ctx, image, wanting(tmp_path, 100, 100))
    for seen in (eyes.whole(ctx, image), eyes.part(image, (0, 0, 100, 100), (1, 1))):
        assert np.allclose(seen.picture[:, 40:70, 50:80], 250 / 255) and np.allclose(seen.picture[:, 10, 90], 60 / 255)
        assert np.allclose(seen.picture[:, :, :30], values[valid].mean() / 255, atol=0.005)


def test_a_part_has_pixels_as_large_as_in_the_training(ctx, photo, tmp_path) -> None:
    eyes = Eyes(ctx, photo, wanting(tmp_path, 32, 32))
    seen = eyes.part(photo, (10, 5, 32, 32), (2, 2))
    blocks = photo.read((20, 10, 64, 64)).reshape(32, 2, 32, 2, 3).mean(axis=(1, 3)) / 255
    assert np.allclose(seen.picture, blocks.transpose(2, 0, 1), atol=1e-6) and seen.there is None


@pytest.mark.parametrize("fill", [0.5, None])
def test_a_part_at_the_edge_is_filled(ctx, photo, tmp_path, fill) -> None:
    eyes = Eyes(ctx, photo, wanting(tmp_path, 64, 64, fill=fill))
    seen = eyes.part(photo, (96, 0, 64, 40), (1, 1))
    shown = photo.read((96, 0, 64, 40)).transpose(2, 0, 1) / 255
    assert np.allclose(seen.picture[:, :40], shown) and (seen.width, seen.height) == (64, 40)
    expected = shown.mean(axis=(1, 2)) if fill is None else [fill] * 3
    assert np.allclose(seen.picture[:, 40:], np.reshape(expected, (3, 1, 1)))


def test_a_part_without_data_is_left_out(ctx, tmp_path) -> None:
    valid = np.zeros((64, 128), bool)
    valid[:, 70:] = True
    values = np.where(valid, 100, 250).astype("uint8")
    image = Image(values, valid=valid)
    eyes = Eyes(ctx, image, wanting(tmp_path, 64, 64))
    assert eyes.part(image, (0, 0, 64, 64), (1, 1)) is None
    seen = eyes.part(image, (64, 0, 64, 64), (1, 1))
    assert seen.there.sum() == 58 * 64 and np.allclose(seen.picture, 100 / 255)
    empty = Image(values, valid=np.zeros_like(valid))
    assert not eyes.whole(ctx, empty).picture.any()


@pytest.mark.parametrize("masked", [False, True])
def test_an_image_that_is_too_large_is_read_in_strips(ctx, tmp_path, monkeypatch, masked) -> None:
    y, x = np.mgrid[:600, :800]
    values = np.stack([x / 800, y / 600, (x + y) / 1400], axis=2) * 250
    valid = (x > 200) if masked else None
    image = Image(values.astype("uint8"), valid=valid, band_names=RGB)
    eyes = Eyes(ctx, image, wanting(tmp_path, 40, 30))
    expected = eyes.whole(ctx, image)
    monkeypatch.setattr(_sight, "LARGE", 600 * 800 // 9)
    monkeypatch.setattr(_sight, "STRIP", 100)
    seen = eyes.whole(ctx, image)
    assert np.abs(seen.picture - expected.picture).max() < (0.05 if masked else 0.01)
    assert (seen.there is None) == (not masked)
    if masked:
        assert np.array_equal(seen.there, expected.there)


# --- what its answers mean ---

SIZE = (64, 48)
#: Two objects, in pixels, and a third candidate that isn't good enough. The classes are "cat", "dog" and "cow"
TRUE = np.array([[8, 12, 24, 36], [32, 6, 48, 18], [0, 0, 10, 10]], "float32")
SCORES = np.array([[0.1, 0.9, 0.2], [0.7, 0.1, 0.3], [0.2, 0.1, 0.1]], "float32")
CENTRE = np.concatenate([(TRUE[:, :2] + TRUE[:, 2:]) / 2, TRUE[:, 2:] - TRUE[:, :2]], axis=1)
SHARE = TRUE / np.tile(SIZE, 2).astype("float32")
LOGITS = np.log(SCORES / (1 - SCORES))
MORE = np.random.default_rng(3).random((5, 3), "float32") * 0.05  # so that a table isn't as wide as long
LONG = np.concatenate([np.concatenate([CENTRE, np.full((5, 4), 5, "float32")]), np.concatenate([SCORES, MORE])], axis=1)
KINDS = ["cat", "dog", "cow"]


def detector(
    ctx: Context, model: Model, kinds: list[str] | None = None, score: float = 0.5, overlap=None, least=None
) -> Detector:
    return Detector(Network(ctx, model), model, kinds or [], score, overlap, least)


def look(ctx: Context, model: Model, **settings):
    found = detector(ctx, model, **settings)(np.zeros((3, SIZE[1], SIZE[0]), "float32"))
    order = np.argsort(-found.scores)
    return found.where(order)


LAYOUTS = {
    "share of the size": (BOXES, KINDS, {"boxes": SHARE[None], "scores": SCORES[None]}),
    "without a number for images": (BOXES, KINDS, {"boxes": SHARE, "scores": SCORES}),
    "pixels": ({**BOXES, "unit": "px"}, KINDS, {"boxes": TRUE[None], "scores": SCORES[None]}),
    "centre and size": ({**BOXES, "unit": "px", "corners": "centre"}, KINDS, {"boxes": CENTRE[None], "scores": SCORES}),
    "sigmoid": ({**BOXES, "finish": "sigmoid"}, KINDS, {"boxes": SHARE[None], "scores": LOGITS[None]}),
    "softmax, with the background at the end": (
        {**BOXES, "finish": "softmax"},
        [*KINDS, ""],
        {
            "boxes": SHARE[None],
            "scores": np.log(
                np.array([[0.05, 0.9, 0.02, 0.03], [0.7, 0.1, 0.1, 0.1], [0.1, 0.1, 0.1, 0.7]], "float32")
            )[None]
            + 3,
        },
    ),
    "table": ({"layout": "table", "boxes": "y", "corners": "centre", "unit": "px"}, KINDS, {"y": LONG[None]}),
    "table on its side": (
        {"layout": "table", "boxes": "y", "corners": "centre", "unit": "px"},
        KINDS,
        {"y": LONG.T[None]},
    ),
    "table with a certainty": (
        {"layout": "table", "boxes": "y", "corners": "centre", "unit": "px", "certainty": True},
        KINDS,
        {"y": np.concatenate([LONG[:, :4], np.full((8, 1), 0.9, "float32"), LONG[:, 4:] / 0.9], axis=1)[None]},
    ),
    "list": (
        {"layout": "list", "boxes": "boxes", "scores": "scores", "labels": "labels", "unit": "px"},
        KINDS,
        {"boxes": TRUE, "scores": np.array([0.9, 0.7, 0.2], "float32"), "labels": np.array([1, 0, 0])},
    ),
    "list in one piece": (
        {"layout": "list", "boxes": "y", "unit": "px"},
        KINDS,
        {
            "y": np.array([[*TRUE[0], 0.9, 1], [*TRUE[1], 0.7, 0], [*TRUE[2], 0.2, 0], [0, 0, 0, 0, 0, -1]], "float32")[
                None
            ]
        },
    ),
    "list with the background first": (
        {"layout": "list", "boxes": "boxes", "scores": "scores", "labels": "labels", "unit": "px"},
        ["", *KINDS],
        {"boxes": TRUE, "scores": np.array([0.9, 0.7, 0.2], "float32"), "labels": np.array([2, 1, 1])},
    ),
}


@pytest.mark.parametrize("name", LAYOUTS)
def test_every_layout(ctx, tmp_path, name) -> None:
    output, classes, answers = LAYOUTS[name]
    path = networks.saying(tmp_path / "net.onnx", answers, SIZE)
    model = networks.model(path, classes=classes, input={"width": 64, "height": 48}, output=output)
    found = look(ctx, model)
    assert [classes[kind] for kind in found.kinds] == ["dog", "cat"]
    assert found.scores == pytest.approx([0.9, 0.7], abs=1e-5)
    assert np.allclose(found.boxes, TRUE[:2], atol=1e-4)


def boxes_model(tmp_path: Path, boxes: np.ndarray, scores: np.ndarray, classes=KINDS, **more) -> Model:
    path = networks.saying(
        tmp_path / "net.onnx", {"boxes": boxes.astype("float32"), "scores": scores.astype("float32")}, SIZE
    )
    return networks.model(path, classes=classes, input={"width": 64, "height": 48}, output={**BOXES, **more})


def test_a_candidate_is_one_object_with_its_best_class(ctx, tmp_path) -> None:
    """Otherwise a car that could also be a truck counts twice."""
    model = boxes_model(tmp_path, SHARE[:1], np.array([[0.8, 0.9, 0.7]]))
    assert [KINDS[kind] for kind in look(ctx, model).kinds] == ["dog"]
    # Those that the user doesn't want can't be the best.
    only = look(ctx, model, kinds=["cat", "cow"])
    assert [KINDS[kind] for kind in only.kinds] == ["cat"] and only.scores == pytest.approx([0.8])


def test_doubles_go_only_within_a_class(ctx, tmp_path) -> None:
    near = SHARE[0] + np.array([0.02, 0, 0.02, 0])
    scores = np.array([[0, 0.9, 0], [0, 0.8, 0], [0.7, 0, 0]])
    model = boxes_model(tmp_path, np.stack([SHARE[0], near, near]), scores)
    assert len(look(ctx, model).boxes) == 3
    assert look(ctx, model, overlap=0.5).scores == pytest.approx([0.9, 0.7])
    assert len(look(ctx, model, overlap=0.99).boxes) == 3


def test_an_answer_that_isnt_made_of_numbers(ctx, tmp_path) -> None:
    """Without a word, a part of the image would seem to be empty, although nobody knows what is there."""
    boxes, scores = SHARE.copy(), SCORES.copy()
    boxes[2, 2] = np.nan
    assert len(look(ctx, boxes_model(tmp_path, boxes, scores)).boxes) == 2  # nobody wants to know this one
    assert len(look(ctx, boxes_model(tmp_path, boxes, scores), least=0.15).boxes) == 2  # and not that it nearly counted
    assert len(look(ctx, boxes_model(tmp_path, SHARE, scores), least=0.15).boxes) == 3
    for score in (0.15, 0.95):
        scores[0, 1] = np.nan
        with pytest.raises(NodeError, match="its answer isn't made of numbers") as raised:
            look(ctx, boxes_model(tmp_path, SHARE, scores), score=score)
        assert "trained or exported" in raised.value.hint
    assert look(ctx, boxes_model(tmp_path, SHARE, scores), kinds=["cat"]).scores == pytest.approx([0.7])
    for nowhere in (np.nan, np.inf):
        boxes[2, 2] = nowhere
        with pytest.raises(NodeError, match="its answer isn't made of numbers"):
            look(ctx, boxes_model(tmp_path, boxes, SCORES), score=0.15)


def test_empty_lines_at_the_end_of_a_list(ctx, tmp_path) -> None:
    lines = np.array([[*TRUE[0], 0.9, 1], [*TRUE[1], 0.7, 0], [np.nan] * 6], "float32")
    path = networks.saying(tmp_path / "net.onnx", {"y": lines[None]}, SIZE)
    output = {"layout": "list", "boxes": "y", "unit": "px"}
    model = networks.model(path, classes=KINDS, input={"width": 64, "height": 48}, output=output)
    assert look(ctx, model).scores == pytest.approx([0.9, 0.7])


@pytest.mark.parametrize("masks", ["mixed", "one each"])
def test_outlines(ctx, tmp_path, masks) -> None:
    """A disc in the first box, two bars in the second one, and nothing in the third."""
    y, x = np.mgrid[:48, :64] + 0.5
    disc = (((x - 16) / 8) ** 2 + ((y - 24) / 12) ** 2 < 1).astype("float32")
    bars = ((np.abs(x - 34) < 2) | (np.abs(x - 46) < 2)).astype("float32")
    basic = np.stack([disc, bars, 0 * disc])
    size = {"unit": "px", "masks": "masks"}
    if masks == "mixed":
        table = np.concatenate([LONG[:3], np.eye(3, dtype="float32") * 4, -np.ones((3, 1), "float32")], axis=1)
        answers = {"y": table[None], "masks": np.concatenate([basic, np.full((1, 48, 64), 2, "float32")])[None]}
        output = {"layout": "table", "boxes": "y", "corners": "centre", **size}
    else:
        answers = {"boxes": TRUE, "scores": np.where(SCORES == 0.2, 0.6, SCORES), "masks": basic[:, None]}
        output = {**BOXES, **size}
    path = networks.saying(tmp_path / "net.onnx", answers, SIZE)
    model = networks.model(path, classes=KINDS, input={"width": 64, "height": 48}, output=output)
    found = look(ctx, model, score=0.15 if masks == "mixed" else 0.5)
    areas = shapely.area(found.shapes)
    assert areas[0] == pytest.approx(np.pi * 8 * 12, rel=0.03)
    assert found.shapes[1].geom_type == "MultiPolygon" and areas[1] == 2 * 12 * 2 + 2 * 12 * 2
    assert shapely.is_valid(found.shapes).all()
    assert areas[2] == 100  # a box without a pixel inside is still an object


def test_some_networks_want_to_know_the_size(ctx, tmp_path) -> None:
    nodes = [
        helper.make_node("ReduceSum", ["images"], ["nothing"], keepdims=0),
        helper.make_node("Cast", ["sizes"], ["wide_high"], to=TensorProto.FLOAT),
        helper.make_node("Tile", ["wide_high", "twice"], ["scale"]),
        helper.make_node("Mul", ["shares", "scale"], ["larger"]),
        helper.make_node("Add", ["larger", "nothing"], ["boxes"]),
        helper.make_node("Identity", ["scores_"], ["scores"]),
    ]
    inputs = {"images": (TensorProto.FLOAT, ["n", 3, 48, 64]), "sizes": (TensorProto.INT64, ["n", 2])}
    numbers = {"twice": np.array([1, 2]), "shares": SHARE, "scores_": SCORES}
    path = networks.save(tmp_path / "net.onnx", nodes, inputs, ["boxes", "scores"], numbers)
    output = {**BOXES, "unit": "px"}
    model = networks.model(path, classes=KINDS, input={"width": 64, "height": 48}, output=output)
    assert np.allclose(look(ctx, model).boxes, TRUE[:2], atol=1e-4)


@pytest.mark.parametrize(
    ("kind", "shape", "dtype"),
    [
        (TensorProto.FLOAT16, [1, 3, 48, 64], "float16"),
        (TensorProto.UINT8, [1, 3, 48, 64], "uint8"),
        (TensorProto.FLOAT, [1, 48, 64, 3], "float32"),
        (TensorProto.FLOAT, ["n", "c", "h", "w"], "float32"),
    ],
)
def test_every_kind_of_input(ctx, tmp_path, kind, shape, dtype) -> None:
    path = networks.saying(tmp_path / "net.onnx", {}, SIZE, kind=kind, shape=shape)
    model = networks.model(path, classes=KINDS, input={"width": 64, "height": 48}, output=BOXES)
    picture = np.random.default_rng(4).random((3, 48, 64), "float32") * 200
    seen = Network(ctx, model)(picture, ["seen"])[0]
    assert seen.dtype == dtype
    seen = seen[0].transpose(2, 0, 1) if shape[-1] == 3 else seen[0]
    assert np.abs(seen - picture).max() <= {"uint8": 0.5, "float16": 0.07}.get(dtype, 0)


def test_a_network_stays_in_memory_for_the_next_image(ctx, tmp_path, monkeypatch) -> None:
    model, loaded, load = boxes_model(tmp_path, SHARE, SCORES), [], _networks._load
    monkeypatch.setattr(_networks, "_load", lambda *about: loaded.append(1) or load(*about))
    for _ in range(3):
        Network(ctx, model)
    assert len(loaded) == 1


def test_it_says_when_a_network_has_reached_its_limit(ctx, tmp_path) -> None:
    many = np.tile(SHARE[0], (300, 1))
    scores = np.zeros((300, 3)) + 0.1
    scores[:200] = 0.9
    ready = detector(ctx, boxes_model(tmp_path, many, scores))
    ready(np.zeros((3, 48, 64), "float32"))
    assert ready.full == 0
    scores[:280] = 0.9
    ready = detector(ctx, boxes_model(tmp_path, many, scores))
    assert len(ready(np.zeros((3, 48, 64), "float32")).boxes) == 280
    assert ready.full == 300


# --- files and cards that don't fit ---


def says(ctx: Context, model: Model) -> tuple[str, str]:
    with pytest.raises(NodeError) as error:
        look(ctx, model)
    return error.value.message, error.value.hint


def test_files_that_no_program_can_use(ctx, tmp_path) -> None:
    good = networks.saying(tmp_path / "net.onnx", {"boxes": SHARE, "scores": SCORES}, SIZE)
    about = {"classes": KINDS, "input": {"width": 64, "height": 48}, "output": BOXES}

    def made(content: bytes) -> Model:
        good.write_bytes(content)
        return networks.model(good, **about)

    whole = good.read_bytes()
    for content in (whole[: len(whole) // 2], b"<html>Not found</html>", b"no network at all"):
        assert says(ctx, made(content))[0] == "The file of net isn't an ONNX file, or it is damaged."

    image = {"images": (TensorProto.FLOAT, [1, 3, 48, 64])}
    networks.save(good, [helper.make_node("Magic", ["images"], ["boxes"])], image, ["boxes"])
    assert "uses a calculation that doesn't belong to ONNX: Magic." in says(ctx, networks.model(good, **about))[0]
    networks.save(good, [helper.make_node("Identity", ["images"], ["boxes"])], image, ["boxes"], opset=99)
    message, hint = says(ctx, networks.model(good, **about))
    assert "newer version of ONNX" in message and "opset 17" in hint

    import onnx

    graph = onnx.load(networks.saying(good, {"boxes": SHARE, "scores": np.ones((400, 3), "float32")}, SIZE))
    onnx.save(graph, good, save_as_external_data=True, location="numbers.bin", size_threshold=100)
    (tmp_path / "numbers.bin").unlink()
    message, hint = says(ctx, networks.model(good, **about))
    assert message == "The numbers of net are in a second file, which isn't here." and "as one file" in hint


def test_cards_that_dont_fit_to_the_file(ctx, tmp_path) -> None:
    path = networks.saying(tmp_path / "net.onnx", {"boxes": SHARE[None], "scores": SCORES[None]}, SIZE)
    about = {"classes": KINDS, "input": {"width": 64, "height": 48}, "output": BOXES}

    def wrong(**changes) -> tuple[str, str]:
        return says(ctx, networks.model(path, **{**about, **changes}))

    message, _ = wrong(input={"width": 64, "height": 64})
    assert message == "The network of net has an input of 64 x 48 pixels and 3 channels, not 64 x 64 and 3."
    assert "3 channels, not 64 x 48 and 1" in wrong(input={**about["input"], "channels": ["grey"]})[0]
    message, hint = wrong(input={**about["input"], "name": "pixels"})
    assert 'names an input "pixels"' in message and "It has images." in hint
    message, hint = wrong(output={**BOXES, "scores": "logits"})
    assert 'names an output "logits"' in message and "It has seen, boxes, scores." in hint
    message, hint = wrong(classes=["cat", "dog"])
    assert "gives 1 x 3 x 3 numbers for the scores, not 2 for each" in message and "background" in hint

    path = networks.saying(path, {"boxes": SHARE[None], "scores": SCORES[None]}, SIZE, shape=[8, 3, 48, 64])
    assert "always looks at 8 images together" in wrong()[0]
    path = networks.saying(path, {"boxes": SHARE[None], "scores": SCORES[None]}, SIZE, shape=[48, 64])
    assert "2 dimensions instead of 4" in wrong()[0]
    one = {"y": np.array([[*TRUE[0], 0.9, 17]], "float32")}
    path = networks.saying(path, one, SIZE)
    message, hint = wrong(output={"layout": "list", "boxes": "y", "unit": "px"})
    assert "with the number 17, but its card has only 3 classes" in message and "number 0" in hint

    inputs = {"images": (TensorProto.FLOAT, [1, 3, 48, 64]), "words": (TensorProto.INT64, [1, 77])}
    nodes = [helper.make_node("Identity", [name], [f"{name}_"]) for name in inputs]
    path = networks.save(path, nodes, inputs, ["images_", "words_"])
    assert 'has an input "words", and nobody knows' in wrong()[0]


def test_onnx_runtime_is_silenced_before_it_is_loaded() -> None:
    code = """if True:
        import os, sys

        class Watch:
            def find_spec(self, name, path, target=None):
                if name == "onnxruntime":
                    print("loaded with", os.environ.get("ORT_DISABLE_TELEMETRY"))

        sys.meta_path.insert(0, Watch())
        from nodoscope.core_nodes import detect_objects, _networks

        print("not loaded yet")
        library = _networks._library()
        library.disable_telemetry_events = lambda: print("switched off")
        _networks._library()
    """
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.splitlines() == ["not loaded yet", "loaded with 1", "switched off"]


def test_only_one_file_loads_onnx_runtime() -> None:
    """Because it has to be silenced first: it would tell its makers how it is used."""
    using = set()
    for path in CORE.parent.rglob("*.py"):
        for line in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [each.name for each in line.names] if isinstance(line, ast.Import) else []
            names += [line.module or ""] if isinstance(line, ast.ImportFrom) else []
            if any(name.partition(".")[0] == "onnxruntime" for name in names):
                using.add(path.name)
    assert using == {"_networks.py"}
