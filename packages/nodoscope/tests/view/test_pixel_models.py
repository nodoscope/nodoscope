"""Networks that say of every pixel what it is, brought by somebody: what the program understands, and a first try."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np
import pytest
from onnx import TensorProto
from PIL import Image as Pillow
from tests import networks

from nodoscope.core_nodes._drawing import CLASSES
from nodoscope.core_nodes._gdal import rasterio
from nodoscope.view import models
from nodoscope.view.models import NOTHING, Said, alikeness

WIDE, HIGH = 160, 120  # what the networks here get
RNG = np.random.default_rng(8)


def looked(tmp_path: Path, answers: dict[str, np.ndarray], name: str = "fields.onnx", **more) -> dict:
    values = {name: np.asarray(each)[None] for name, each in answers.items()}
    path = networks.saying(tmp_path / name, values, (WIDE, HIGH), seen=False, **more)
    return models.look(path, tmp_path / "copy")


def raw(classes: int, best: float = 4.0, rest: float = -4.0, high: int = HIGH // 4, wide: int = WIDE // 4):
    """Classes x rows x columns. In each pixel, one class is far better than the others."""
    values = RNG.normal(rest, 0.5, (classes, high, wide)).astype("float32")
    kinds = RNG.integers(0, classes, (high, wide))
    np.put_along_axis(values, kinds[None], best, axis=0)
    return values


def shares(classes: int) -> np.ndarray:
    values = np.exp(raw(classes))
    return values / values.sum(axis=0)


def about(card: dict) -> tuple:
    output = card["output"]
    return card["task"], output["layout"], output["scores"], output["finish"], card["score"]


# --- what the answers mean ---


def test_each_pixel_can_only_be_one_thing(tmp_path) -> None:
    found = looked(tmp_path, {"out": raw(4)})
    assert about(found["card"]) == ("segment", "pixels", "out", "softmax", 0)  # the most likely class always counts
    # Nobody has said what they are. The first one is the background in nearly all such networks.
    assert found["card"]["classes"] == ["", "class 1", "class 2", "class 3"]
    assert found["open"] == ["classes", "input", "looks_at"] and not found["more"]


def test_finished_shares_need_nothing_more(tmp_path) -> None:
    card = looked(tmp_path, {"out": shares(3)}, says={"names": "soil, crop, weed"})["card"]
    assert about(card) == ("segment", "pixels", "out", "none", 0)
    assert card["classes"] == ["soil", "crop", "weed"]


def test_each_class_stands_for_itself(tmp_path) -> None:
    """Where there is nothing, all of its numbers are far below 0. Then nothing should be there."""
    found = looked(tmp_path, {"out": RNG.normal(-6, 1, (4, 30, 40)).astype("float32")})
    assert about(found["card"]) == ("segment", "pixels", "out", "sigmoid", 0.5)
    assert found["card"]["classes"] == ["class 0", "class 1", "class 2", "class 3"]
    finished = looked(tmp_path, {"out": RNG.uniform(0, 0.1, (4, 30, 40)).astype("float32")}, "finished.onnx")
    assert about(finished["card"]) == ("segment", "pixels", "out", "none", 0.5)


@pytest.mark.parametrize("says", [{}, {"names": "nothing at all, crop, weed"}, {"names": "background, crop, weed"}])
def test_a_place_for_nothing_or_many_classes_mean_only_one_of_them(tmp_path, says) -> None:
    """Even if all numbers are below 0. A network with 150 classes says nothing else about noise."""
    values = raw(3 if says else 12, best=-2.0, rest=-8.0)
    card = looked(tmp_path, {"out": values}, says=says)["card"]
    if says == {"names": "nothing at all, crop, weed"}:  # these words are no usual ones
        assert about(card)[3:] == ("sigmoid", 0.5)
    else:
        assert about(card)[3:] == ("softmax", 0)
        assert card["classes"][0] == ""


def test_a_single_class(tmp_path) -> None:
    values = RNG.normal(-3, 1, (HIGH, WIDE)).astype("float32")
    for name, each in {"a.onnx": values[None], "b.onnx": values, "c.onnx": values[..., None]}.items():
        found = looked(tmp_path, {"out": each}, name)
        assert about(found["card"]) == ("segment", "pixels", "out", "sigmoid", 0.5)
        assert found["card"]["classes"] == ["object"] and "classes" in found["open"]
    for text in ("leaf", "background, leaf", '["leaf"]'):  # the background has no place of its own there
        card = looked(tmp_path, {"out": values}, "leaf.onnx", says={"classes": text})["card"]
        assert card["classes"] == ["leaf"]


def test_the_classes_can_come_last(tmp_path) -> None:
    card = looked(tmp_path, {"out": np.moveaxis(raw(5), 0, 2)})["card"]
    assert about(card)[1:] == ("pixels", "out", "softmax", 0) and len(card["classes"]) == 5


@pytest.mark.parametrize("kind", ["int64", "uint8", "float32"])
@pytest.mark.parametrize("shape", [(HIGH, WIDE), (1, HIGH, WIDE), (HIGH, WIDE, 1)])
def test_some_networks_only_give_the_number_of_a_class(tmp_path, kind, shape) -> None:
    kinds = RNG.integers(0, 6, shape).astype(kind)
    found = looked(tmp_path, {"out": kinds})
    assert about(found["card"]) == ("segment", "pixels", "out", "none", 0)
    assert found["card"]["classes"] == ["", "class 1", "class 2", "class 3", "class 4", "class 5"]
    assert found["more"]  # those that this picture doesn't have
    named = looked(tmp_path, {"out": kinds}, "named.onnx", says={"names": json.dumps([*"abcdefgh"])})
    assert named["card"]["classes"] == [*"abcdefgh"] and "classes" not in named["open"]


def test_one_answer_of_several(tmp_path) -> None:
    """Networks also give what they have thought on the way. The names say which one is meant, or else its size."""
    answers = {"features": raw(24), "small": raw(3, high=15, wide=20), "last": raw(3), "again": raw(3)}
    card = looked(tmp_path, answers, says={"names": "soil, crop, weed"})["card"]
    assert card["output"]["scores"] == "last"
    answers = {
        "small": raw(3, high=15, wide=20),
        "last": raw(3),
        "again": raw(3),
        "kinds": np.zeros((HIGH, WIDE), "int64"),
    }
    assert looked(tmp_path, answers, "again.onnx")["card"]["output"]["scores"] == "last"


def test_names_without_the_background(tmp_path) -> None:
    card = looked(tmp_path, {"out": raw(3)}, says={"names": "crop, weed"})["card"]
    assert card["classes"] == ["", "crop", "weed"]


def test_lists_that_many_networks_have_learned(tmp_path) -> None:
    card = looked(tmp_path, {"out": raw(21)})["card"]
    assert (card["classes"][0], card["classes"][15], card["classes"][20]) == ("", "person", "tv")
    # 19 can be streets, faces, or something else.
    found = looked(tmp_path, {"out": raw(19)}, "streets.onnx")
    assert found["card"]["classes"][1] == "class 1" and "classes" in found["open"]


@pytest.mark.parametrize(
    ("written", "names"),
    [
        ("_background_, crop", ["", "crop"]),
        ("not_road, road", ["", "road"]),
        ("no-tree, tree", ["", "tree"]),
        ("Unlabeled, other", ["", "other"]),  # some paint this for what isn't anything else, and want to measure it
        ("not ripe, damaged", ["not ripe", "damaged"]),
    ],
)
def test_words_for_nothing(tmp_path, written, names) -> None:
    assert looked(tmp_path, {"out": raw(2)}, says={"names": written})["card"]["classes"] == names


def test_notes_for_the_plugin_deepness(tmp_path) -> None:
    says = {
        "model_type": '"Segmentor"',
        "class_names": '{"0": "not_road", "1": "road"}',
        "resolution": "21.0",
        "tiles_overlap": "10",
        "seg_thresh": "0.7",
        "standardization_mean": "[0.1, 0.2, 0.3]",
        "standardization_std": "[0.4, 0.5, 0.6]",
    }
    found = looked(tmp_path, {"out": shares(2)}, says=says)
    card = found["card"]
    assert (card["looks_at"], card["pixel_size"], card["score"]) == ("tiles", pytest.approx(0.21), 0.7)
    assert (card["input"]["mean"], card["input"]["sd"]) == ([0.1, 0.2, 0.3], [0.4, 0.5, 0.6])
    assert (found["maker"], found["open"], card["classes"]) == ("Deepness", [], ["", "road"])
    # A limit for finished scores says nothing about raw numbers, and a mean of 0 with a spread of 1 changes nothing.
    says |= {"standardization_mean": "[0, 0, 0]", "standardization_std": "[1, 1, 1]"}
    card = looked(tmp_path, {"out": raw(2)}, "raw.onnx", says=says)["card"]
    assert (card["score"], card["input"]["mean"]) == (0, [])
    for wrong in ({"resolution": "0"}, {"resolution": "[1, 2]"}, {"resolution": "wide"}, {"resolution": "NaN"}):
        found = looked(tmp_path, {"out": shares(2)}, "wrong.onnx", says={**says, **wrong})
        assert (found["maker"], found["card"]["looks_at"]) == ("", "image")


def test_blue_can_come_first(tmp_path) -> None:
    config = {"do_rescale": True, "do_flip_channel_order": True}
    folder = tmp_path / "phone"
    folder.mkdir()
    (folder / "preprocessor_config.json").write_text(json.dumps(config), "utf-8")
    path = networks.saying(folder / "model.onnx", {"out": raw(3)[None]}, (WIDE, HIGH), seen=False)
    wants = models.look(path, tmp_path / "copy")["card"]["input"]
    assert (wants["channels"], wants["mean"]) == (["blue", "green", "red"], [])


# --- a first try ---

DIM = [(105, 0, 0), (0, 105, 0), (0, 0, 105)]  # with brighter ones, a network finds them in whatever way


def picture(path: Path, colours=DIM, size: tuple[int, int] = (WIDE, HIGH)) -> Path:
    """Upright stripes, and black ones between them."""
    wide, high = size
    values = np.zeros((high, wide, 3), "uint8")
    for number, colour in enumerate(colours):
        values[:, (2 * number + 1) * wide // 8 : (2 * number + 2) * wide // 8] = colour
    Pillow.fromarray(values).save(path)
    return path


def card_for(path: Path, **more) -> dict:
    return networks.model(
        path,
        classes=more.pop("classes", ["", "red", "green", "blue"]),
        input={"width": WIDE, "height": HIGH, **more.pop("input", {})},
        output={"layout": "pixels", "scores": "pixels", "finish": "softmax", **more.pop("output", {})},
        **{"task": "segment", "score": 0, **more},
    ).card


def unpacked(pixels: dict) -> tuple[np.ndarray, np.ndarray]:
    shape = pixels["height"], pixels["width"]
    kinds, scores = (base64.b64decode(pixels[name]) for name in ("kinds", "scores"))
    return np.frombuffer(kinds, "<u2").reshape(shape), np.frombuffer(scores, "uint8").reshape(shape)


def test_what_it_says_of_every_pixel(tmp_path) -> None:
    network = networks.colours(tmp_path / "net.onnx", (WIDE, HIGH), step=4)
    found = models.attempt(network, card_for(network), str(picture(tmp_path / "stripes.png")))
    kinds, scores = unpacked(found["pixels"])
    assert found["objects"] == [] and kinds.shape == (HIGH, WIDE)
    middles = [WIDE * (2 * number + 1) // 16 for number in range(8)]
    assert kinds[HIGH // 2, middles].tolist() == [0, 1, 0, 2, 0, 3, 0, 0]
    others = np.exp(10 * (np.array([0.25, 0, 0]) - 105 / 255))
    assert scores[HIGH // 2, middles[1]] == pytest.approx(255 / (1 + others.sum()), abs=1)
    # The first class with a name gets the colour that it will have in the viewer, and so on.
    assert found["colours"][:3] == [[int(value) for value in colour] for colour in CLASSES[:3]]


@pytest.mark.parametrize("size", [(3000, 800), (500, 1300), (40, 30)])
def test_a_large_image_gets_a_small_answer(tmp_path, size) -> None:
    network = networks.colours(tmp_path / "net.onnx", (1024, 640), step=4)
    card = card_for(network, input={"width": 1024, "height": 640, "fit": "pad"})
    found = models.attempt(network, card, str(picture(tmp_path / "stripes.png", size=size)))
    kinds, _ = unpacked(found["pixels"])
    high, wide = kinds.shape
    assert max(kinds.shape) <= 512 and wide / high == pytest.approx(size[0] / size[1], rel=0.05)
    # Only the image counts, not the margin around it.
    shares = np.bincount(kinds.ravel(), minlength=4) / kinds.size
    assert shares[1:] == pytest.approx([1 / 8] * 3, abs=0.03)


def test_places_without_data_are_nothing(tmp_path) -> None:
    network = networks.colours(tmp_path / "net.onnx", (WIDE, HIGH))
    values = np.full((4, HIGH, WIDE), 255, "uint8")
    values[1:3] = 0  # red
    values[3, :, 40:80] = 0  # and clear here
    path = tmp_path / "map.tif"
    with rasterio.open(path, "w", driver="GTiff", width=WIDE, height=HIGH, count=4, dtype="uint8") as file:
        file.write(values)
        file.colorinterp = [rasterio.enums.ColorInterp[name] for name in ("red", "green", "blue", "alpha")]
    kinds, _ = unpacked(models.attempt(network, card_for(network), str(path))["pixels"])
    assert (kinds[:, 41:79] == NOTHING).all() and (kinds[:, :39] == 1).all() and (kinds[:, 81:] == 1).all()


def test_a_number_that_the_card_doesn_t_know(tmp_path) -> None:
    kinds = np.repeat(np.arange(WIDE) // 40 * 3, HIGH).reshape(WIDE, HIGH).T[None].astype("int64")  # 0, 3, 6 and 9
    network = networks.saying(tmp_path / "net.onnx", {"pixels": kinds}, (WIDE, HIGH))
    card = card_for(network, classes=["", "road", "tree", "car"], output={"finish": "none"})
    found = models.attempt(network, card, str(picture(tmp_path / "stripes.png")))
    assert found["card"]["classes"] == ["", "road", "tree", "car", *(f"class {number}" for number in range(4, 10))]
    seen, scores = unpacked(found["pixels"])
    assert set(seen.ravel()) == {0, 3, 6, 9} and (scores == 255).all()


def test_a_single_class_has_only_scores(tmp_path) -> None:
    values = np.where(np.arange(WIDE) < 80, 0.9, 0.2).astype("float32") * np.ones((1, 1, HIGH, 1), "float32")
    network = networks.saying(tmp_path / "net.onnx", {"pixels": values}, (WIDE, HIGH))
    card = card_for(network, classes=["leaf"], output={"finish": "none"}, score=0.5)
    kinds, scores = unpacked(models.attempt(network, card, str(picture(tmp_path / "stripes.png")))["pixels"])
    assert (kinds == 0).all()  # the user chooses the lowest score, without asking the network again
    assert (scores[:, 10], scores[:, 150]) == (pytest.approx(230, abs=1), pytest.approx(51, abs=1))


# --- how a network wants its images ---


def said(kinds, scores=1.0) -> Said:
    kinds = np.asarray(kinds)
    return Said(kinds, np.broadcast_to(np.asarray(scores, "float32"), kinds.shape))


def test_how_well_two_answers_agree() -> None:
    kinds = RNG.integers(0, 3, (60, 80))
    assert alikeness(said(kinds), said(kinds), 0) == pytest.approx(1)
    assert alikeness(said(kinds), said(RNG.integers(0, 3, (60, 80))), 0) == pytest.approx(0, abs=0.05)
    assert alikeness(said(kinds), said((kinds + 1) % 3), 0) < 0  # never the same
    # A network that always says the same thing hasn't seen anything.
    assert alikeness(said(np.ones((9, 9), int)), said(np.ones((9, 9), int)), 0) == 0
    # By chance, 82 % would be the same here. So 90 % is little.
    one, other = np.zeros((10, 10), int), np.zeros((10, 10), int)
    one[0], other[:, 0] = 1, 1
    assert alikeness(said(one), said(other), 0) == pytest.approx(0, abs=0.01)


def test_only_pixels_with_data_and_a_good_score_agree() -> None:
    kinds = np.tile([0, 1, NOTHING, 1], (8, 1))
    assert alikeness(said(kinds), said(np.tile([0, 1, 1, NOTHING], (8, 1))), 0) == pytest.approx(1)
    assert alikeness(said(np.full((8, 4), NOTHING)), said(kinds), 0) == 0
    # A single class: only its scores say where it is.
    scores = np.tile([0.9, 0.2, 0.8, 0.1], (8, 1))
    leaf = np.zeros((8, 4), int)
    assert alikeness(said(leaf, scores), said(leaf, scores), 0.5) == pytest.approx(1)
    assert alikeness(said(leaf, scores), said(leaf, scores), 0) == 0


@pytest.mark.parametrize(
    ("light", "colours", "white", "first"),
    [
        ((1, 1, 1), DIM, 1, "red"),
        ((1 / 255, 1 / 255, 1 / 255), DIM, 255, "red"),
        # It doesn't see what comes first. With red first, it would find only one of the stripes.
        ((0, 1, 1), [*DIM[:1] * 3, DIM[1]], 1, "blue"),
        ((0, 1 / 255, 1 / 255), [*DIM[:1] * 3, DIM[1]], 255, "blue"),
    ],
)
def test_the_program_finds_out_how_a_network_wants_its_images(tmp_path, light, colours, white, first) -> None:
    network = networks.colours(tmp_path / "net.onnx", (WIDE, HIGH), light=light, nothing=0.2, unsteady=0.15)
    image = picture(tmp_path / "stripes.png", colours)
    found = models.attempt(network, card_for(network), str(image), search=True)
    wants, tried = found["card"]["input"], found["tried"]
    assert (wants["white"], wants["channels"][0], wants.get("mean") or []) == (white, first, [])
    assert (tried["images"], tried["found"], tried["changed"]) == (1, True, (white, first) != (1, "red"))
    kinds, _ = unpacked(found["pixels"])
    middles = [WIDE * (4 * number + 3) // 16 for number in range(len(colours))]
    order = {"red": [1, 2, 3], "blue": [3, 2, 1]}[first]
    assert np.median(kinds[:, middles], axis=0).tolist() == [order[colour.index(105)] for colour in colours]


def test_a_small_picture_of_each_way(tmp_path) -> None:
    """Often several ways look good, and only a person can say which one is right."""
    network = networks.colours(tmp_path / "net.onnx", (WIDE, HIGH))
    found = models.attempt(network, card_for(network), str(picture(tmp_path / "stripes.png")), search=True)
    ways = found["tried"]["ways"]
    assert [way["input"]["channels"][0] for way in ways] == ["red"] * 4 + ["blue"] * 4
    whites = [(way["input"]["white"], way["input"]["mean"][:1]) for way in ways[:4]]
    assert whites == [(1, []), (255, []), (1, [0.5]), (1, [0.485])]
    assert ways[7]["input"]["mean"] == [0.406, 0.456, 0.485]  # each channel keeps its number
    (now, _), (small, _), (turned, _) = (unpacked(each["pixels"]) for each in (found, ways[0], ways[4]))
    assert small.shape == (96, 128)
    middles = [(2 * number + 1) * 128 // 16 for number in range(8)]
    assert small[48, middles].tolist() == now[60, [at * 160 // 128 for at in middles]].tolist()
    assert turned[48, middles].tolist() == [0, 3, 0, 2, 0, 1, 0, 0]
    assert found["card"]["input"] in [{**found["card"]["input"], **way["input"]} for way in ways]


def test_there_is_no_picture_of_a_way_in_which_a_network_fails(tmp_path) -> None:
    network = networks.colours(tmp_path / "net.onnx", (WIDE, HIGH), limit=1.5)
    found = models.attempt(network, card_for(network), str(picture(tmp_path / "stripes.png")), search=True)
    whites = [way["input"]["white"] for way in found["tried"]["ways"]]
    assert found["tried"]["found"] and whites == [1] * 6


def test_other_channels_have_no_order(tmp_path) -> None:
    grey = networks.saying(tmp_path / "net.onnx", {"pixels": raw(3)[None]}, (WIDE, HIGH), channels=1)
    card = card_for(grey, classes=["", "a", "b"], input={"channels": ["grey"]})
    ways = models.attempt(grey, card, str(picture(tmp_path / "stripes.png")), search=True)["tried"]
    assert ways["found"] is False and "ways" not in ways  # it says the same of every image


def test_whole_numbers_leave_only_the_order_open(tmp_path) -> None:
    node = networks.helper.make_node
    path = networks.save(
        tmp_path / "net.onnx",
        [
            node("Cast", ["images"], ["decimals"], to=networks.FLOAT),
            node("Pad", ["decimals", "in_front", "nothing"], ["pixels"]),
        ],
        {"images": (TensorProto.UINT8, [1, 3, HIGH, WIDE])},
        ["pixels"],
        {"in_front": np.array([0, 1, 0, 0, 0, 0, 0, 0]), "nothing": np.float32(50)},
    )
    card = card_for(path, input={"white": 255})
    tried = models.attempt(path, card, str(picture(tmp_path / "stripes.png")), search=True)["tried"]
    assert [(way["input"]["white"], way["input"]["channels"][0]) for way in tried["ways"]] == [
        (255, "red"),
        (255, "blue"),
    ]
    assert tried["found"] and not tried["changed"]


#: 0 and 1, 0 and 255, -1 and 1, as for ImageNet: how alike the answers for mirrored images were, and what is best
@pytest.mark.parametrize(
    ("wants", "points", "then"),
    [
        ({}, [0.80, 0.70, 0.82, 0.80], "ImageNet"),  # nearly the same: then the most usual way
        ({}, [0.90, 0.10, 0.80, 0.80], "0 to 1"),
        ({}, [0.60, 0.90, 0.60, 0.40], "0 to 1"),
        ({}, [0.40, 0.90, 0.30, 0.40], "0 to 255"),
        ({}, [0.50, 0.10, 0.90, 0.60], "-1 to 1"),
        ({"mean": [0.5] * 3, "sd": [0.5] * 3}, [0.80, 0.10, 0.80, 0.90], "-1 to 1"),  # a file next to it has said that
        ({"mean": [0.5] * 3, "sd": [0.5] * 3}, [0.80, 0.10, 0.40, 0.90], "ImageNet"),
    ],
)
def test_usual_ways_count_more(tmp_path, monkeypatch, wants, points, then) -> None:
    ways = {}

    def compared(count, images, judge):
        assert count == 4
        ways.update(models._brightness(models._plainly({**card["input"], **wants}), "float32"))
        return {at: points[at] * models.OFTEN[name] for at, name in enumerate(ways)}, 1

    network = networks.colours(tmp_path / "net.onnx", (WIDE, HIGH))
    card = card_for(network, input=wants)
    monkeypatch.setattr(models, "_compared", compared)
    found = models.attempt(network, card, str(picture(tmp_path / "stripes.png")), search=True)["card"]["input"]
    keep = "white", "mean", "sd"
    assert [found[name] for name in keep] == [ways[then][name] for name in keep]
