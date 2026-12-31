"""Pictures of what Threshold or a model has marked."""

from __future__ import annotations

import numpy as np
import pytest
import shapely
from PIL import Image as Pillow

from nodoscope.core_nodes._drawing import COLOURS
from nodoscope.core_nodes.draw_labels import draw_labels
from nodoscope_sdk import Image, Labels, NodeError, PixelSize, Regions

GREY = Image(np.full((100, 200, 3), 100, "uint8"))
STRIP = 26  # pixels. One line of text


def drawn(call, *args, **settings) -> np.ndarray:
    return np.asarray(Pillow.open(call(draw_labels, *args, **settings).path)).astype(int)


def marked(*places: tuple[int, int], like: Image = GREY, **settings) -> Labels:
    """From column to column, over the whole height. Each has a number of its own."""
    pixels = np.zeros((like.height, like.width), "uint8")
    for number, (left, right) in enumerate(places, 1):
        pixels[:, left:right] = number
    return Labels(pixels, like=like, **settings)


def written_in(strip: np.ndarray, name: str) -> bool:
    """Letters are thin, so their colour is mixed with black."""
    pixels = strip.reshape(-1, 3)[strip.max(axis=2).ravel() > 100]
    paint = np.array(COLOURS[name])
    alike = pixels @ paint / (np.linalg.norm(pixels, axis=1) * np.linalg.norm(paint))
    return bool((alike > 0.999).any())


def test_what_is_marked_has_a_colour(call) -> None:
    file = call(draw_labels, GREY, marked((20, 60), (120, 180)), longest=200, key="plot 1")
    assert file.name == "plot 1.png"
    picture = np.asarray(Pillow.open(file.path)).astype(int)
    assert picture.shape == (100, 200, 3)  # nothing is written below, because there is nothing to say
    mixed = 0.6 * np.array(COLOURS["blue"]) + 0.4 * 100
    for column, there in [(19, False), (20, True), (59, True), (60, False), (150, True), (190, False)]:
        np.testing.assert_allclose(picture[50, column], mixed if there else [100] * 3, atol=1)
    full = drawn(call, GREY, marked((20, 60)), colour="pink", strength=100, longest=200)
    assert tuple(full[50, 40]) == COLOURS["pink"]


def test_each_class_has_the_colour_of_the_viewer(call) -> None:
    """The first of a model is yellow there, and the second blue. A class that isn't in the image isn't named."""
    labels = marked((0, 50), (50, 90), (150, 200), classes={"crop": 2, "soil": 0, "weed": 1})
    picture = drawn(call, GREY, labels, strength=100, longest=200)
    assert [tuple(picture[50, column]) for column in (10, 70, 100, 170)] == [
        COLOURS["yellow"], COLOURS["yellow"], (100, 100, 100), COLOURS["orange"],
    ]  # fmt: skip
    strip = picture[100:]
    assert strip.shape[0] == STRIP
    assert [name for name in COLOURS if written_in(strip, name)] == ["yellow", "orange"]


def test_a_single_class_is_named_in_its_colour(call) -> None:
    picture = drawn(call, GREY, marked((0, 50), classes={"tree": 1}), colour="white", strength=100, longest=200)
    assert tuple(picture[50, 10]) == COLOURS["white"] and (picture[100:] == 255).any()


def test_a_picture_that_is_smaller_mixes_colours(call) -> None:
    """Every second column is marked, so each pixel of the picture gets half of the colour."""
    image = Image(np.full((400, 600, 3), 100, "uint8"))
    pixels = np.zeros((400, 600), "uint8")
    pixels[:, ::2] = 1
    picture = drawn(call, image, Labels(pixels, like=image), strength=100, longest=300)
    assert picture.shape == (200, 300, 3)
    fine = drawn(call, image, Labels(pixels, like=image), strength=100, longest=400)
    np.testing.assert_allclose(fine.mean(axis=(0, 1)), (np.array(COLOURS["blue"]) + 100) / 2, atol=2)


def test_a_small_image_is_enlarged_without_blurring_what_was_marked(call) -> None:
    picture = drawn(call, GREY, marked((20, 60)), strength=100, longest=800)
    assert picture.shape == (400, 800, 3)
    assert len(np.unique(picture[200], axis=0)) == 2 and tuple(picture[200, 80]) == COLOURS["blue"]


def test_plots_are_on_top_with_their_names(call) -> None:
    image = Image(GREY.read(), pixel_size=PixelSize.of(1, "cm"))
    plots = Regions({"region": ["A1", "A2"]}, image, [shapely.box(5, 5, 95, 95), shapely.box(105, 5, 195, 95)])
    picture = drawn(call, image, marked((20, 60), like=image), plots, longest=800)
    assert picture.shape == (400 + round(2.2 * 12), 800, 3)  # with a scale bar
    assert (picture[200, 18:23] > 200).all(axis=1).any()  # the outline at the left
    assert (picture[190:210, 180:220] > 240).all(axis=2).any() and (picture[190:210, 580:620] > 240).all(axis=2).any()


def test_things_that_do_not_belong_together(call) -> None:
    with pytest.raises(NodeError, match="200 x 100 pixels, but the objects"):
        call(draw_labels, GREY, Labels(np.zeros((50, 200), "uint8")))
    other = Regions({"region": ["A1"]}, Image(np.zeros((100, 300), "uint8")), [shapely.box(5, 5, 95, 95)])
    with pytest.raises(NodeError, match="labels and the regions belong to different images"):
        call(draw_labels, GREY, marked((20, 60)), other)


def test_nothing_was_marked(call) -> None:
    assert (drawn(call, GREY, Labels(np.zeros((100, 200), "uint8")), longest=200) == 100).all()


@pytest.mark.parametrize("shape", [(30, 50), (30, 50, 2), (30, 50, 4)])
@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32"])
def test_every_kind_of_image(shape, dtype: str, call) -> None:
    image = Image(np.random.default_rng(0).integers(0, 200, shape).astype(dtype))
    assert drawn(call, image, marked((10, 20), like=image)).shape == (120, 200, 3)
