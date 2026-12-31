"""Networks that say of every pixel what it is, compared with simple ways to get the same."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from skimage.measure import label
from tests import networks

from nodoscope.core_nodes import segment_with_model as node
from nodoscope.core_nodes.measure_cover import measure_cover
from nodoscope.core_nodes.measure_objects import measure_objects
from nodoscope_sdk import Image, Labels, Model, NodeError, PixelSize

segment = node.segment_with_model
RGB = ("red", "green", "blue")
KINDS = ["", "crop", "weed", "soil", "stone"]


def smooth(rng: np.random.Generator, shape: tuple[int, ...], width: float = 2) -> np.ndarray:
    """Numbers around 0 that change slowly from one pixel to the next. The first of them are the lines."""
    return np.stack(
        [cv2.GaussianBlur(rng.normal(0, 4, shape[1:]).astype("float32"), (0, 0), width) for _ in range(shape[0])]
    )


def scene(rng: np.random.Generator, width: int, height: int, **about) -> Image:
    """Spots of red, green and blue on black, with soft edges."""
    pixels = np.clip(90 + 150 * smooth(rng, (3, height, width), 9), 0, 255)
    return Image(np.moveaxis(pixels, 0, 2).astype("uint8"), band_names=RGB, name="scene.tif", **about)


def answering(path: Path, values: np.ndarray, classes: list[str], size=(64, 48), **more) -> Model:
    """A model that says the same about every image."""
    file = networks.saying(path / "pixels.onnx", {"said": values}, size)
    output = {"layout": "pixels", "scores": "said", "finish": more.pop("finish", "none")}
    about = {"task": "segment", "input": {"width": size[0], "height": size[1]}, "score": 0, **more}
    return networks.model(file, classes=classes, output=output, **about)


def kinds_of(labels: Labels) -> np.ndarray:
    return labels.class_of(labels.read())


def enlarged(values: np.ndarray, image: Image) -> np.ndarray:
    return np.stack([cv2.resize(each, (image.width, image.height), interpolation=cv2.INTER_LINEAR) for each in values])


def finished(values: np.ndarray, how: str) -> np.ndarray:
    if how == "softmax":
        return np.exp(values) / np.exp(values).sum(axis=0)
    return 1 / (1 + np.exp(-values)) if how == "sigmoid" else values


@pytest.mark.parametrize("size", [(333, 217), (40, 30), (1500, 1100)], ids=["larger", "smaller", "in blocks"])
@pytest.mark.parametrize("how", ["none", "sigmoid", "softmax"])
def test_like_the_programs_that_train_networks(call, tmp_path, size, how) -> None:
    """They enlarge the numbers of all classes to the size of the image. Then the best one of each pixel counts."""
    rng = np.random.default_rng(1)
    image, values = Image(np.zeros((size[1], size[0], 3), "uint8"), band_names=RGB), smooth(rng, (5, 12, 16))
    shares = finished(enlarged(values, image), how)
    best, sure = shares.argmax(axis=0), shares.max(axis=0)
    close = np.sort(shares, axis=0)[-2] > sure - 1e-4  # there, a rounding error decides
    model = answering(tmp_path, values[None], KINDS, finish=how)
    assert np.array_equal(kinds_of(call(segment, image, model))[~close], best[~close]) and close.mean() < 1e-3
    for least in (0.4, 0.9):
        found = kinds_of(call(segment, image, model, score=least))
        assert np.array_equal(found[~close], np.where(sure >= least, best, 0)[~close])


def test_every_layout(call, tmp_path) -> None:
    rng, image = np.random.default_rng(2), Image(np.zeros((48, 64, 3), "uint8"), band_names=RGB)
    values = smooth(rng, (5, 48, 64))
    numbers = values.argmax(axis=0)
    several = [values[None], np.moveaxis(values, 0, 2)[None], values.astype("float16")[None]]
    several += [numbers[None], numbers[None, None].astype("uint8"), numbers[None, ..., None].astype("float32"), numbers]
    for each in several:
        labels = call(segment, image, answering(tmp_path, each, KINDS))
        assert (kinds_of(labels) == numbers).mean() > (0.99 if each.dtype == "float16" else 0.9999), each.shape
        assert labels.classes == ("crop", "weed", "soil", "stone")
    share = finished(values[0], "sigmoid")
    for each in (share[None, None], share[None], share[None, ..., None], share):
        labels = call(segment, image, answering(tmp_path, each, ["plant"], score=0.6))
        np.testing.assert_array_equal(labels.read(), label(share >= 0.6, connectivity=2))
        assert labels.info.classes == (("plant", labels.info.objects),)


def test_numbers_of_classes_become_larger_pixels(call, tmp_path) -> None:
    numbers, image = np.array([[0, 1], [2, 1]]), Image(np.zeros((90, 60), "uint8"))
    labels = call(segment, image, answering(tmp_path, numbers[None], ["", "crop", "weed"], score=0.5))
    np.testing.assert_array_equal(kinds_of(labels), np.kron(numbers, np.ones((45, 30))))


def test_numbers_without_an_end(call, tmp_path) -> None:
    """Minus infinity is what many networks say of a class that they rule out."""
    values = np.full((1, 3, 48, 64), 1, "float32")
    values[0, 0, :10], values[0, 2, 20:], values[0, 1, 30:] = -np.inf, 2, np.inf
    found = kinds_of(call(segment, Image(np.zeros((48, 64), "uint8")), answering(tmp_path, values, KINDS[:3])))
    assert [found[5, 5], found[25, 5], found[40, 5]] == [1, 2, 1]


@pytest.mark.parametrize("shape", [(1, 3, 48, 64), (1, 48, 64)])
def test_an_answer_that_isnt_made_of_numbers(call, tmp_path, shape) -> None:
    """Otherwise the first class would win there, although nobody knows what it is."""
    values = np.full(shape, 1, "float32")
    values[..., 7, 9] = np.nan
    with pytest.raises(NodeError, match="its answer isn't made of numbers"):
        call(segment, Image(np.zeros((48, 64), "uint8")), answering(tmp_path, values, KINDS[:3]))


# --- which pixels ---


@pytest.mark.parametrize("fit", ["stretch", "pad"])
@pytest.mark.parametrize("step", [1, 4])
def test_the_whole_image_at_once(call, tmp_path, fit, step) -> None:
    """The network sees colours, so the image itself says what is right. Close to an edge, both can be."""
    image = scene(np.random.default_rng(3), 700, 420)
    about = {"width": 320, "height": 320, "fit": fit}
    model = networks.colour_model(tmp_path / "colours.onnx", step=step, looks_at="image")
    model = Model(model.path, {**model.card, "input": {**model.card["input"], **about}})
    right = np.dstack([np.full((420, 700), 0.25 * 255), image.read().astype("float32")])
    order = np.sort(right, axis=2)
    clear = order[..., -1] - order[..., -2] > 12
    found = kinds_of(call(segment, image, model))
    assert np.array_equal(found[clear], right.argmax(axis=2)[clear]) and clear.mean() > 0.5
    assert set(np.unique(found)) == {0, 1, 2, 3}


def test_every_pixel_belongs_to_one_part(call, tmp_path) -> None:
    image = scene(np.random.default_rng(4), 1100, 700)
    model = networks.colour_model(tmp_path / "colours.onnx")
    values = np.dstack([np.full((700, 1100), 0.25, "float32"), image.read() / np.float32(255)])
    for overlap in (5, 25, 50):
        np.testing.assert_array_equal(kinds_of(call(segment, image, model, overlap=overlap)), values.argmax(axis=2))


@pytest.mark.parametrize("by", [0.5, 1.7, 3, 6.3])
def test_nobody_sees_where_the_parts_are(call, tmp_path, by) -> None:
    """The same as with a network that sees all of the image, in pixels of the same size."""
    image = scene(np.random.default_rng(5), 1031, 877)
    small = networks.colour_model(tmp_path / "small.onnx", (96, 64))
    large = networks.colour_model(tmp_path / "large.onnx", (2100, 1800))
    once = call(segment, image, large, look="parts", smaller=by).read()
    np.testing.assert_array_equal(call(segment, image, small, smaller=by).read(), once)
    assert once.max() > 5


def test_pixels_as_large_as_in_the_training(call, tmp_path) -> None:
    fine = scene(np.random.default_rng(6), 900, 600, pixel_size=PixelSize.of(2, "cm"))
    model = networks.colour_model(tmp_path / "colours.onnx", pixel_size=0.06, unit="cm")
    np.testing.assert_array_equal(call(segment, fine, model).read(), call(segment, fine, model, smaller=3).read())
    unknown = fine.with_info(pixel_size=None)
    np.testing.assert_array_equal(call(segment, unknown, model).read(), call(segment, unknown, model, smaller=1).read())
    call(segment, unknown, model)
    assert "nobody knows how large those of scene.tif are" in call.warnings[0]


def test_empty_parts_of_a_map_belong_to_nothing(call, tmp_path) -> None:
    there = np.hypot(*np.mgrid[-350:350, -500:500]) < 330
    pixels = np.where(there[..., None], scene(np.random.default_rng(7), 1000, 700).read(), 255).astype("uint8")
    image = Image(pixels, valid=there, band_names=RGB)
    for settings in ({}, {"look": "whole"}):
        labels = call(segment, image, networks.colour_model(tmp_path / "colours.onnx"), **settings)
        assert labels.read()[there].any() and not labels.read()[~there].any()
        assert labels.info.valid_pixels == there.sum()
        cover = call(measure_cover, labels)
        assert cover["cover_pct"][0] == pytest.approx(100 * (labels.read() > 0).sum() / there.sum())


# --- what the user gets ---


def test_objects_and_their_classes(call, tmp_path) -> None:
    pixels = np.zeros((300, 400, 3), "uint8")
    for left, top, colour in ((10, 10, 2), (100, 10, 0), (200, 10, 2), (300, 200, 0), (340, 200, 2)):
        pixels[top : top + 30, left : left + 40, colour] = 200
    image = Image(pixels, band_names=RGB, name="field.jpg", pixel_size=PixelSize.of(1, "mm"))
    model = networks.colour_model(tmp_path / "colours.onnx")
    labels = call(segment, image, model)
    assert labels.info.classes == (("red", 2), ("green", 0), ("blue", 3)) and labels.info.objects == 5
    assert (labels.name, labels.pixel_size) == ("field.jpg", image.pixel_size) and not call.said
    assert [each.name for each in labels.path.parent.iterdir()] == [labels.path.name]  # nothing else is kept
    found = call(measure_objects, labels)
    assert found["class"].tolist() == ["red", "red", "blue", "blue", "blue"]
    assert found["left"].tolist() == [100, 300, 10, 200, 340] and set(found["area_mm2"]) == {1200}


def test_only_some_classes(call, tmp_path) -> None:
    """A pixel that is mostly blue doesn't become red because nobody has asked for blue."""
    image = scene(np.random.default_rng(8), 500, 400)
    model = networks.colour_model(tmp_path / "colours.onnx")
    every = kinds_of(call(segment, image, model))
    some = call(segment, image, model, ["blue", "red"])
    assert some.classes == ("red", "blue")
    np.testing.assert_array_equal(kinds_of(some), np.select([every == 1, every == 3], [1, 2]))
    with pytest.raises(NodeError, match="doesn't know pink"):
        call(segment, image, model, ["pink"])


def test_the_lowest_score(call, tmp_path) -> None:
    image = scene(np.random.default_rng(9), 500, 400)
    path = tmp_path / "colours.onnx"
    counts = [
        np.count_nonzero(call(segment, image, networks.colour_model(path, score=score), score=mine).read())
        for score, mine in ((0, None), (0.8, None), (0, 0.8), (0.8, 0), (0, 0.9))
    ]
    assert counts[0] == counts[3] > counts[1] == counts[2] > counts[4] > 0


def test_it_says_if_there_is_nothing(call, tmp_path) -> None:
    model = networks.colour_model(tmp_path / "colours.onnx")
    image = Image(np.zeros((900, 2300, 3), "uint8"), band_names=RGB, name="night.jpg")
    labels = call(segment, image, model)
    assert labels.info.objects == 0 and not labels.read().any()
    assert call.said == [("info", "colours has found nothing in night.jpg.")]
    call(segment, image, model, look="whole")
    assert call.said[0][1].startswith("night.jpg was made 7 times smaller for the model.")


def test_cards_that_dont_fit_to_the_file(call, tmp_path) -> None:
    image, values = Image(np.zeros((48, 64), "uint8")), np.zeros((1, 5, 48, 64), "float32")
    with pytest.raises(NodeError, match="gives 1 x 5 x 48 x 64 numbers for the pixels, not 4 for each") as error:
        call(segment, image, answering(tmp_path, values, KINDS[:4]))
    assert "add an empty name" in error.value.hint
    with pytest.raises(NodeError, match="with the number 7, but its card has only 5 classes"):
        call(segment, image, answering(tmp_path, np.full((1, 48, 64), 7), KINDS))
