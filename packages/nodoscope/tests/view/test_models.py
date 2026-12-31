"""Networks that somebody brings: what the program understands by itself, and a first try with an image."""

from __future__ import annotations

import base64
import io
import json
import shutil
import time
from pathlib import Path

import numpy as np
import pytest
from onnx import TensorProto
from PIL import Image as Pillow
from tests import networks

from nodoscope.contracts import ModelCard
from nodoscope.core_nodes._gdal import rasterio
from nodoscope.core_nodes._one_file import in_one_file
from nodoscope.view import models
from nodoscope.view.process import Viewer
from nodoscope_sdk import NodeError
from nodoscope_sdk.context import let_go

RNG = np.random.default_rng(3)
CENTRES = np.concatenate([RNG.uniform(0.3, 0.7, (300, 2)), RNG.uniform(0.05, 0.3, (300, 2))], axis=1)
CORNERS = np.concatenate([CENTRES[:, :2] - CENTRES[:, 2:] / 2, CENTRES[:, :2] + CENTRES[:, 2:] / 2], axis=1)
SIZE = np.array([640, 480, 640, 480])


def numbers(values: np.ndarray) -> np.ndarray:
    return np.asarray(values, "float32")[None]


def looked(tmp_path: Path, answers: dict[str, np.ndarray], name: str = "bees.onnx", **more) -> dict:
    path = networks.saying(tmp_path / name, answers, (640, 480), seen=False, **more)
    return models.look(path, tmp_path / "copy")


# --- what the answers mean ---


def logits(classes: int, count: int = 300, background: int | None = None) -> np.ndarray:
    values = RNG.uniform(-9, -3, (count, classes))
    if background is not None:
        values[:, background] = RNG.uniform(3, 6, count)
    return numbers(values)


def test_boxes_and_scores_in_two_outputs(tmp_path) -> None:
    card = looked(tmp_path, {"pred_boxes": numbers(CENTRES), "logits": logits(3)})["card"]
    about = card["output"]
    assert (about["layout"], about["boxes"], about["scores"]) == ("boxes", "pred_boxes", "logits")
    assert (about["corners"], about["unit"], about["finish"]) == ("centre", "share", "sigmoid")
    assert card["classes"] == ["class 0", "class 1", "class 2"]
    assert card["overlap"] == 0.7 and card["task"] == "detect"


@pytest.mark.parametrize("place", [0, 3])
def test_a_place_for_the_background(tmp_path, place) -> None:
    found = looked(tmp_path, {"boxes": numbers(CORNERS * SIZE), "scores": logits(4, background=place)})
    names = ["class 0", "class 1", "class 2", "class 3"]
    names[place] = ""
    assert found["card"]["classes"] == names
    about = found["card"]["output"]
    assert (about["corners"], about["unit"], about["finish"]) == ("ltrb", "px", "softmax")


def test_names_without_the_background_leave_a_place_for_it(tmp_path) -> None:
    answers = {"boxes": numbers(CENTRES), "scores": logits(3, background=2)}
    assert looked(tmp_path, answers, says={"names": "bee, wasp"})["card"]["classes"] == ["bee", "wasp", ""]


def candidates(classes: int, certainty: bool = False, more: int = 0) -> np.ndarray:
    places = np.tile(CENTRES * SIZE, (7, 1))
    scores = RNG.uniform(0, 0.02, (len(places), classes + certainty))
    return np.concatenate([places, scores, RNG.uniform(-1, 1, (len(places), more))], axis=1)


def test_a_table_as_new_yolo_networks_write_it(tmp_path) -> None:
    found = looked(tmp_path, {"output0": numbers(candidates(3).T)}, says={"names": "{0: 'a', 1: 'b', 2: 'c'}"})
    about = found["card"]["output"]
    assert (about["layout"], about["boxes"], about["finish"]) == ("table", "output0", "none")
    assert (about["corners"], about["unit"], about["certainty"]) == ("centre", "px", False)
    assert found["card"]["classes"] == ["a", "b", "c"] and found["open"] == ["input", "looks_at"]
    assert found["card"]["overlap"] == 0.5  # it finds everything many times


def test_a_table_as_old_yolo_networks_write_it(tmp_path) -> None:
    about = looked(tmp_path, {"output": numbers(candidates(3, certainty=True))})["card"]
    assert about["output"]["certainty"] is True
    assert len(about["classes"]) == 3


def test_a_table_with_outlines(tmp_path) -> None:
    basic = numbers(RNG.uniform(-1, 1, (32, 120, 160)))
    about = looked(tmp_path, {"output0": numbers(candidates(2, more=32).T), "output1": basic})["card"]
    assert about["output"]["masks"] == "output1" and len(about["classes"]) == 2


def test_finished_objects_in_one_table(tmp_path) -> None:
    table = np.concatenate([CORNERS * SIZE, RNG.uniform(0, 1, (300, 1)), RNG.integers(0, 5, (300, 1))], axis=1)
    found = looked(tmp_path, {"output0": numbers(table)})
    about = found["card"]["output"]
    assert (about["layout"], about["scores"], about["labels"]) == ("list", "", "")
    assert (about["corners"], about["unit"]) == ("ltrb", "px")
    assert found["card"]["overlap"] == 0.7  # nothing should be there twice, and then this changes nothing
    assert found["card"]["classes"][:2] == ["class 0", "class 1"] and "classes" in found["open"]


def test_finished_objects_in_three_outputs(tmp_path) -> None:
    answers = {
        "labels": RNG.integers(0, 2, (1, 300)),
        "boxes": numbers(CORNERS * SIZE),
        "scores": numbers(RNG.uniform(0, 1, 300)),
    }
    about = looked(tmp_path, answers, says={"labels": '["cow", "sheep"]'})["card"]
    assert about["output"]["layout"] == "list"
    assert (about["output"]["labels"], about["output"]["scores"]) == ("labels", "scores")
    assert about["classes"] == ["cow", "sheep"]


@pytest.mark.parametrize("finished", [False, True])
def test_a_class_for_each_pixel(tmp_path, finished) -> None:
    if finished:
        answers = {"classes": RNG.integers(0, 3, (1, 480, 640))}
    else:
        answers = {"logits": numbers(RNG.uniform(-3, 3, (4, 120, 160)))}
    card = looked(tmp_path, answers)["card"]
    assert card["output"]["layout"] == "pixels" and card["task"] == "segment"


@pytest.mark.parametrize(
    ("answers", "said"),
    [
        ([np.zeros((1000, 1))], "whole image"),
        ([RNG.integers(0, 5, (300, 1)), RNG.uniform(0, 1, (300, 1)), CORNERS], "class first"),
        ([RNG.normal(0, 2, (2100, 4)), RNG.uniform(0, 1, (2100, 3))], "aren't finished"),
    ],
)
def test_answers_that_nobody_can_use_yet(tmp_path, answers, said) -> None:
    with pytest.raises(NodeError, match=said):
        looked(tmp_path, {"out": numbers(np.concatenate(answers, axis=1))})


# --- names, sizes and licence ---


@pytest.mark.parametrize(
    "written",
    [
        "{0: 'bee', 1: 'wasp'}",
        '{"0": "bee", "1": "wasp"}',
        '["bee", "wasp"]',
        "('bee', 'wasp')",
        "bee, wasp",
        "bee;wasp",
        "bee\nwasp\n",
        '[{"id": 0, "name": "bee"}, {"id": 1, "name": "wasp"}]',
    ],
)
def test_names_in_every_form(written) -> None:
    assert models._listed(written) == ["bee", "wasp"]


@pytest.mark.parametrize(
    "nonsense", ["", "{", "{0: open('x')}", "[" * 100_000, "{-1: 'a'}", "{99999999: 'a'}", "[1, {}"]
)
def test_nonsense_instead_of_names(nonsense) -> None:
    assert models._listed(nonsense) == []


def test_gaps_and_words_for_nothing_are_no_classes() -> None:
    assert models._listed("{1: 'bee', 3: 'N/A', 4: 'wasp'}") == ["", "bee", "", "", "wasp"]


def test_two_classes_with_one_name_stay_two(tmp_path) -> None:
    answers = {"boxes": numbers(CENTRES), "scores": logits(3)}
    assert looked(tmp_path, answers, says={"names": "ant, ant, bee"})["card"]["classes"] == ["ant", "ant 2", "bee"]


@pytest.mark.parametrize(("slots", "place"), [(80, 14), (91, 16)])
def test_a_network_with_80_classes_probably_knows_those_of_coco(tmp_path, slots, place) -> None:
    found = looked(tmp_path, {"boxes": numbers(CENTRES), "logits": logits(slots)})
    assert found["card"]["classes"][place] == "bird" and "classes" not in found["open"]


def test_what_lies_next_to_the_file(tmp_path) -> None:
    folder = tmp_path / "wheat-heads" / "onnx"
    folder.mkdir(parents=True)
    (folder.parent / "config.json").write_text(json.dumps({"id2label": {"0": "head", "1": "leaf"}}))
    about = {"do_normalize": True, "image_mean": [0.5, 0.4, 0.3], "image_std": [0.2, 0.2, 0.1], "size": [480, 640]}
    (folder.parent / "preprocessor_config.json").write_text(json.dumps(about))
    path = networks.saying(folder / "model.onnx", {"boxes": numbers(CENTRES), "logits": logits(2)}, (640, 480))
    card = models.look(path, tmp_path / "copy")["card"]
    assert card["classes"] == ["head", "leaf"] and card["name"] == "wheat-heads"
    assert (card["input"]["mean"], card["input"]["sd"]) == ([0.5, 0.4, 0.3], [0.2, 0.2, 0.1])


def test_files_from_ultralytics_say_everything(tmp_path) -> None:
    says = {
        "author": "Ultralytics",
        "names": "{0: 'plant'}",
        "task": "detect",
        "license": "AGPL-3.0 License (https://…)",
    }
    found = looked(tmp_path, {"output0": numbers(candidates(1).T)}, says=says)
    card = found["card"]
    assert found["open"] == ["looks_at"] and found["maker"] == "Ultralytics"
    assert (card["input"]["fit"], card["input"]["fill"], card["input"]["resample"]) == ("pad", 0.447, "linear")
    assert card["licence"] == "AGPL-3.0" and card["commercial"] == "unclear" and "Ultralytics" in card["licence_note"]
    with pytest.raises(NodeError, match="'pose'"):
        looked(tmp_path, {"output0": numbers(candidates(1).T)}, says={**says, "task": "pose"})


def test_a_network_for_images_of_any_size(tmp_path) -> None:
    path = networks.rectangles(tmp_path / "any.onnx", 512)
    import onnx

    made = onnx.load(path)
    for side in made.graph.input[0].type.tensor_type.shape.dim[2:]:
        side.ClearField("dim_value")
    onnx.save(made, path)
    card = models.look(path, tmp_path / "copy")["card"]
    assert (card["input"]["width"], card["input"]["height"]) == (512, 512)  # the first size that works


def test_a_file_that_somebody_has_described_needs_no_guesses(tmp_path) -> None:
    path = networks.saying(tmp_path / "odd.onnx", {"seven": numbers(np.zeros((7, 7, 7)))}, (640, 480), seen=False)
    other = card_for(networks.rectangles(tmp_path / "net.onnx", SIDE))
    with pytest.raises(NodeError):
        models.look(path, tmp_path / "copy", [other])
    card = card_for(path)
    assert models.look(path, tmp_path / "copy", [other, card]) == {"path": str(path), "card": card, "known": True}


def test_whole_numbers_go_up_to_255(tmp_path) -> None:
    answers = {"boxes": numbers(CENTRES), "logits": logits(2)}
    card = looked(tmp_path, answers, kind=TensorProto.UINT8, shape=[1, 480, 640, 3])["card"]
    assert card["input"]["white"] == 255 and card["input"]["channels"] == ["red", "green", "blue"]


def test_the_name_of_the_folder_if_the_file_has_none(tmp_path) -> None:
    folder = tmp_path / "Weeds in maize" / "weights"
    folder.mkdir(parents=True)
    shutil.copy(networks.rectangles(tmp_path / "x.onnx"), folder / "best.onnx")
    card = models.look(folder / "best.onnx", tmp_path / "copy")["card"]
    assert (card["name"], card["id"]) == ("Weeds in maize", "weeds-in-maize")


# --- other files ---


@pytest.mark.parametrize(
    ("name", "content", "said"),
    [
        ("best.pt", b"PK\x03\x04rest", "yolo export model=best.pt format=onnx"),
        ("old.weights", b"\x80\x02rest", "yolo export"),
        ("net.keras", b"\x89HDF\r\n\x1a\n", "tf2onnx.convert --keras net.keras"),
        ("net.tflite", b"\x1c\x00\x00\x00TFL3", "tf2onnx.convert --tflite net.tflite"),
        ("net.safetensors", b'\x10\x00\x00\x00\x00\x00\x00\x00{"a":1}', "with which it was trained"),
        ("net.onnx", b"", "still be being copied"),
    ],
)
def test_files_of_other_programs_and_what_to_do(tmp_path, name, content, said) -> None:
    (tmp_path / name).write_bytes(content)
    with pytest.raises(NodeError) as error:
        models.look(tmp_path / name, tmp_path / "copy")
    assert said in error.value.hint


def test_something_else_is_no_network(tmp_path) -> None:
    (tmp_path / "net.onnx").write_bytes(b"This is a letter." * 20)
    with pytest.raises(NodeError, match="isn't an ONNX file") as error:
        models.look(tmp_path / "net.onnx", tmp_path / "copy")
    assert str(tmp_path) not in error.value.message


# --- networks in two files ---


def test_two_files_become_one_that_is_always_the_same(tmp_path) -> None:
    answers = {"boxes": numbers(CENTRES), "logits": logits(2)}
    (tmp_path / "two").mkdir()
    whole = networks.saying(tmp_path / "net.onnx", answers, says={"names": "a, b"})
    two = networks.saying(tmp_path / "two" / "net.onnx", answers, says={"names": "a, b"}, second="net.onnx.data")
    assert two.stat().st_size < whole.stat().st_size / 2
    joined = in_one_file(two, tmp_path / "copy")
    assert joined.read_bytes() == whole.read_bytes()
    assert in_one_file(whole, tmp_path / "other") == whole and not (tmp_path / "other").exists()
    found = models.look(two, tmp_path / "third")
    assert found["path"] == str(tmp_path / "third" / "net.onnx")
    assert found["card"]["classes"] == ["a", "b"] and found["card"]["name"] == "net"


def test_the_second_file_is_missing_or_too_short(tmp_path) -> None:
    path = networks.saying(tmp_path / "net.onnx", {"boxes": numbers(CENTRES)}, second="net.onnx.data")
    content = (tmp_path / "net.onnx.data").read_bytes()
    (tmp_path / "net.onnx.data").write_bytes(content[:100])
    with pytest.raises(NodeError, match="shorter"):
        in_one_file(path, tmp_path / "copy")
    (tmp_path / "net.onnx.data").unlink()
    with pytest.raises(NodeError, match=r"second file, net\.onnx\.data, and it isn't here"):
        in_one_file(path, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()


@pytest.mark.parametrize("place", ["../secret", "/etc/passwd", "sub/file", "."])
def test_a_network_can_t_ask_for_files_from_elsewhere(tmp_path, place) -> None:
    (tmp_path / "secret").write_bytes(b"x" * 10_000)
    (tmp_path / "in").mkdir()
    path = networks.saying(tmp_path / "in" / "net.onnx", {"boxes": numbers(CENTRES)}, second="file_with_numbers")
    names = place.encode().ljust(len("file_with_numbers"), b" ")
    path.write_bytes(path.read_bytes().replace(b"file_with_numbers", names))
    with pytest.raises(NodeError, match=r"another folder|isn't here"):
        in_one_file(path, tmp_path / "copy")


def test_a_damaged_file_is_left_to_others(tmp_path) -> None:
    whole = networks.rectangles(tmp_path / "net.onnx").read_bytes()
    for content in (whole[:-7], b"\xff" * 50, b"\x3a\x03\x0a\x01\x08"):
        (tmp_path / "bad.onnx").write_bytes(content)
        assert in_one_file(tmp_path / "bad.onnx", tmp_path / "copy") == tmp_path / "bad.onnx"


# --- the first try ---

SIDE = 320


def scene(
    path: Path, seed: int = 0, size: tuple[int, int] = (SIDE, SIDE), colour: tuple[int, int, int] = (105, 40, 20)
) -> list:
    return networks.photo(path, seed, size, [colour] * 3)


def card_for(path: Path, **more) -> dict:
    return networks.model(
        path,
        classes=["red", "green", "blue"],
        input={"width": SIDE, "height": SIDE, **more.pop("input", {})},
        output={"layout": "boxes", "boxes": "boxes", "scores": "scores"},
        **{"score": 0.3, **more},
    ).card


def decoded(address: str) -> np.ndarray:
    kind, _, content = address.partition(";base64,")
    assert kind.startswith("data:image/")
    return np.asarray(Pillow.open(io.BytesIO(base64.b64decode(content))).convert("RGB"), "int16")


def test_the_network_stays_for_the_next_question_and_then_leaves(tmp_path) -> None:
    let_go()
    path = networks.rectangles(tmp_path / "net.onnx", SIDE)
    viewer = Viewer()
    kind, content = viewer.answer(
        {"do": "look_at_model", "path": str(path), "folder": str(tmp_path / "x"), "cards": []}
    )
    draft = json.loads(content)
    assert kind == "application/json" and draft["path"] == str(path)
    scene(tmp_path / "a.png")
    about = {"path": str(path), "image": str(tmp_path / "a.png"), "part": 0, "search": False}
    found = json.loads(viewer.answer({"do": "try_model", "card": draft["card"], **about})[1])
    assert len(found["objects"]) == 3
    assert let_go(60)  # it was used a moment ago
    time.sleep(0.05)
    assert not let_go(0.02)


def test_a_whole_photo(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    boxes = scene(tmp_path / "a.png")
    found = models.attempt(network, card_for(network), str(tmp_path / "a.png"))
    shown = np.array([each["box"] for each in found["objects"]]) * SIDE
    assert np.allclose(shown[np.argsort(shown[:, 0])], boxes, atol=0.02)
    assert {each["name"] for each in found["objects"]} == {"red"}
    assert found["objects"][0]["score"] == pytest.approx(105 / 255, abs=0.001) and found["objects"][0]["outline"] == []
    assert (found["ratio"], found["part"], found["tried"]) == (1, None, None)
    assert (found["width"], found["height"]) == (SIDE, SIDE)
    photo = np.asarray(Pillow.open(tmp_path / "a.png"), "int16")
    assert np.abs(decoded(found["picture"]) - photo).mean() < 8
    ModelCard.model_validate(found["card"])


def test_a_photo_with_edges_shows_only_the_photo(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    boxes = scene(tmp_path / "a.png", size=(SIDE, 160))
    card = card_for(network, input={"fit": "pad", "fill": 0.1})
    found = models.attempt(network, card, str(tmp_path / "a.png"))
    shown = np.array([each["box"] for each in found["objects"]]) * [SIDE, 160, SIDE, 160]
    assert np.allclose(shown[np.argsort(shown[:, 0])], boxes, atol=0.02)
    assert found["ratio"] == 2 and decoded(found["picture"]).shape == (160, SIDE, 3)


def test_a_part_of_a_large_image(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    values = np.zeros((900, 1300, 3), "uint8")
    values[820:850, 1200:1240] = 200, 0, 0
    Pillow.fromarray(values).save(tmp_path / "map.png")
    card = card_for(network, looks_at="tiles", pixel_size=0.1)
    found = models.attempt(network, card, str(tmp_path / "map.png"), place=(0.95, 0.95))
    assert found["ratio"] == 1 and (found["width"], found["height"]) == (1300, 900)
    assert found["part"] == {"number": None, "box": [round(980 / 1300, 5), round(580 / 900, 5), 1, 1]}
    assert (np.array(found["objects"][0]["box"]) * SIDE).round().tolist() == [220, 240, 260, 270]
    assert "nobody knows how large those of map.png are" in found["said"][0]["text"]
    assert not models.attempt(network, card, str(tmp_path / "map.png"), place=(0.1, 0.1))["objects"]


def test_one_part_after_the_other(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    Pillow.new("RGB", (1300, 900)).save(tmp_path / "map.png")
    card = card_for(network, looks_at="tiles")
    parts = [models.attempt(network, card, str(tmp_path / "map.png"), part=number)["part"] for number in range(17)]
    assert [part["number"] for part in parts] == [*range(15), 0, 1]
    assert len({tuple(part["box"]) for part in parts}) == 15  # 5 x 3, and each of them once
    middles = np.array([part["box"] for part in parts[:15]]).reshape(-1, 2, 2).mean(axis=1)
    assert np.abs(middles[0] - 0.5).max() < 0.12
    assert np.linalg.norm(np.diff(middles, axis=0), axis=1).min() > 0.2  # the next one shows something else


def test_a_map_is_looked_at_in_parts_unless_somebody_has_decided(tmp_path, monkeypatch) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    values = np.zeros((900, 1300, 3), "uint8")
    place = {"crs": "EPSG:32630", "transform": rasterio.transform.from_origin(500_000, 4_000_000, 0.1, 0.1)}
    for name, (high, wide), more in (
        ("photo", (900, 1300), {}),
        ("map", (900, 1300), place),
        ("cut", (300, 300), place),
    ):
        with rasterio.open(
            tmp_path / f"{name}.tif", "w", width=wide, height=high, count=3, dtype="uint8", **more
        ) as out:
            out.write(np.moveaxis(values[:high, :wide], 2, 0))
    card = card_for(network)

    def looks_at(name: str, **more) -> str:
        return models.attempt(network, card, str(tmp_path / f"{name}.tif"), **more)["card"]["looks_at"]

    assert [looks_at(name, map_in_parts=True) for name in ("photo", "map", "cut")] == ["image", "tiles", "image"]
    assert looks_at("map") == "image"
    monkeypatch.setattr(models, "LARGEST_PHOTO", 1e6)  # such an image was put together from photos
    assert looks_at("photo", map_in_parts=True) == "tiles"


def test_parts_without_data_are_left_out(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    values = np.zeros((900, 1300, 4), "uint8")
    values[:400, 400:900] = 90, 90, 90, 255
    Pillow.fromarray(values).save(tmp_path / "map.png")
    card, image = card_for(network, looks_at="tiles"), str(tmp_path / "map.png")
    boxes = [models.attempt(network, card, image, part=number)["part"]["box"] for number in range(15)]
    assert len({tuple(box) for box in boxes}) == 4 and all(box[1] < 0.4 for box in boxes)
    assert models.attempt(network, card, image, place=(0.99, 0.99))["part"]["box"] in boxes
    Pillow.fromarray(0 * values).save(tmp_path / "nothing.png")
    with pytest.raises(NodeError, match=r"nothing\.png is empty"):
        models.attempt(network, card, str(tmp_path / "nothing.png"))


def test_a_class_that_the_card_doesn_t_know(tmp_path) -> None:
    """Networks with finished objects don't say how many classes they have."""
    table = np.array([[10, 10, 60, 60, 0.9, 0], [80, 80, 90, 95, 0.8, 4]])
    network = networks.saying(tmp_path / "net.onnx", {"out": numbers(table)}, (SIDE, SIDE))
    scene(tmp_path / "a.png")
    about = {"layout": "list", "boxes": "out", "unit": "px"}
    card = networks.model(network, classes=["bee"], input={"width": SIDE, "height": SIDE}, output=about).card
    found = models.attempt(network, card, str(tmp_path / "a.png"))
    assert [each["name"] for each in found["objects"]] == ["bee", "class 4"]
    assert found["card"]["classes"] == ["bee", "class 1", "class 2", "class 3", "class 4"]


# --- how it wants its images ---


@pytest.mark.parametrize(
    ("light", "begin", "white", "first"),
    [
        ((1, 1, 1), {}, 1, "red"),
        ((1, 1, 1), {"white": 255}, 1, "red"),
        ((1 / 255, 1 / 255, 1 / 255), {}, 255, "red"),
        ((1 / 255, 1 / 255, 0), {}, 255, "blue"),
        ((1, 1, 0), {"mean": [0.5, 0.5, 0.5], "sd": [0.2, 0.2, 0.2]}, 1, "blue"),
    ],
)
def test_the_program_finds_out_how_a_network_wants_its_images(tmp_path, light, begin, white, first) -> None:
    """The things in the images are blue, and somewhat red. A network that doesn't see its third channel misses blue."""
    network = networks.rectangles(tmp_path / "net.onnx", SIDE, light=light)
    for number in range(4):
        scene(tmp_path / f"{number}.png", number, colour=(80, 20, 108))
    card = card_for(network, input=begin)
    found = models.attempt(network, card, str(tmp_path / "0.png"), search=True)
    wants = found["card"]["input"]
    assert (wants["white"], wants["mean"], wants["channels"][0]) == (white, [], first)
    assert found["tried"] == {"images": 4, "found": True, "changed": bool(begin) or white != 1 or first != "red"}
    assert len(found["objects"]) == 3


def test_a_way_in_which_a_network_fails_isnt_the_right_one(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE, limit=1.5)
    scene(tmp_path / "a.png")
    found = models.attempt(network, card_for(network), str(tmp_path / "a.png"), search=True)
    assert found["card"]["input"]["white"] == 1 and found["tried"]["found"] and len(found["objects"]) == 3
    with pytest.raises(NodeError, match="its answer isn't made of numbers"):
        models.attempt(network, card_for(network, input={"white": 255}), str(tmp_path / "a.png"))


def test_ways_that_fall_behind_are_left_out() -> None:
    asked = []

    def judge(way: int, image: int) -> float:
        asked.append((way, image))
        return [[2, 2, 2, 2, 2], [-9, 9, 5, -9, -9], [1, 0, 1, 9, 9]][way][image]

    assert models._compared(3, 5, judge) == ({0: 10}, 5)
    assert [image for way, image in asked if way == 2] == [0, 1, 2]
    # Later, everything can be below zero. Then the best of those is known all the same.
    assert models._compared(2, 4, lambda way, image: [[3, 3, 3, -20], [1, 1, 1, 0]][way][image]) == ({0: -11}, 4)


def test_a_slow_network_shows_fewer_images(monkeypatch) -> None:
    clock = [0]
    monkeypatch.setattr(models.time, "perf_counter", lambda: clock[0])

    def judge(way: int, image: int) -> float:
        clock[0] += 3
        return 1 + way

    assert models._compared(4, 8, judge) == ({0: 2, 1: 4, 2: 6, 3: 8}, 2)


def test_the_way_of_the_card_fell_behind_and_nothing_else_is_good(tmp_path, monkeypatch) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    scene(tmp_path / "a.png")
    monkeypatch.setattr(models, "_compared", lambda *_: ({1: -3.0}, 1))
    found = models.attempt(network, card_for(network), str(tmp_path / "a.png"), search=True)
    assert found["tried"] == {"images": 1, "found": False, "changed": False}


IMAGENET = {"mean": [0.485, 0.456, 0.406], "sd": [0.229, 0.224, 0.225]}
HALVES = {"mean": [0.5, 0.5, 0.5], "sd": [0.5, 0.5, 0.5]}
OWN = {"mean": [0.4, 0.3, 0.2], "sd": [0.2, 0.2, 0.1]}


@pytest.mark.parametrize(
    ("wants", "points", "then"),
    [
        ({}, {0: 10, 2: 10.5}, {}),
        ({}, {0: 10, 2: 12}, HALVES),
        (IMAGENET, {2: 14, 3: 10}, IMAGENET),
        (IMAGENET, {2: 16, 3: 10}, HALVES),
        (OWN, {3: 14, 4: 10}, OWN),
        (OWN, {0: 16, 4: 10}, {}),
    ],
)
def test_numbers_that_somebody_has_written_down_count_more_than_a_guess(
    tmp_path, monkeypatch, wants, points, then
) -> None:
    """Between ImageNet's numbers and -1 to 1, there is hardly a difference. A file with settings knows better."""
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    scene(tmp_path / "a.png")
    monkeypatch.setattr(models, "_compared", lambda *_: (dict(points), 1))
    found = models.attempt(network, card_for(network, input=wants), str(tmp_path / "a.png"), search=True)
    assert {name: found["card"]["input"][name] for name in ("mean", "sd")} == {"mean": [], "sd": []} | then
    assert found["tried"]["changed"] == (wants != then)


@pytest.mark.parametrize("channels", [["red", "green", "blue"], ["blue", "green", "red"]])
def test_the_order_of_the_card_stays_if_the_other_one_is_as_good(tmp_path, channels) -> None:
    """These things look the same in both orders."""
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    scene(tmp_path / "a.png", colour=(100, 20, 100))
    card = card_for(network, input={"channels": channels})
    found = models.attempt(network, card, str(tmp_path / "a.png"), search=True)
    assert found["card"]["input"]["channels"] == channels
    assert found["tried"] == {"images": 1, "found": True, "changed": False}


def test_each_channel_keeps_its_numbers_in_another_order() -> None:
    card = {"white": 1.0, "channels": ["blue", "red", "green"], "mean": [0.2, 0.4, 0.3], "sd": [0.1, 0.2, 0.3]}
    assert models._in_order(card, ["red", "green", "blue"]) == {
        "white": 1.0,
        "channels": ["red", "green", "blue"],
        "mean": [0.4, 0.3, 0.2],
        "sd": [0.2, 0.3, 0.1],
    }
    assert models._in_order({**card, "mean": [], "sd": []}, ["red", "green", "blue"])["mean"] == []


def test_nothing_changes_if_nothing_is_steady(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE)
    Pillow.new("RGB", (SIDE, SIDE)).save(tmp_path / "black.png")
    card = card_for(network, input={"channels": ["blue", "green", "red"]})
    found = models.attempt(network, card, str(tmp_path / "black.png"), search=True)
    assert found["card"]["input"] == card["input"]
    assert found["tried"] == {"images": 1, "found": False, "changed": False}


def test_parts_of_a_map_help_as_well(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE, light=(1 / 255,) * 3)
    scene(tmp_path / "map.png", size=(1300, 900))
    card = card_for(network, looks_at="tiles")
    found = models.attempt(network, card, str(tmp_path / "map.png"), search=True)
    assert found["card"]["input"]["white"] == 255 and found["tried"]["images"] == 8


def test_few_parts_are_not_enough(tmp_path) -> None:
    network = networks.rectangles(tmp_path / "net.onnx", SIDE, light=(1 / 255,) * 3)
    for number in range(4):
        scene(tmp_path / f"{number}.png", number, size=(500, SIDE))
    found = models.attempt(network, card_for(network, looks_at="tiles"), str(tmp_path / "0.png"), search=True)
    assert found["tried"] == {"images": 2 + 3, "found": True, "changed": True}
