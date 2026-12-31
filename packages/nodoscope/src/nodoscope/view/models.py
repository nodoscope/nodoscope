"""Networks that the user brings: what is in the file, what its answers probably mean, and a first try with an image.

This may guess, because a person looks at the result before the model is added. See documentation/spec/models.md. It
runs in the view process, because a file from somebody else can end the program that opens it.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import re
import tempfile
import time
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, suppress
from itertools import islice
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import psutil
import shapely

from nodoscope.contracts import ModelCard
from nodoscope.core_nodes import _networks
from nodoscope.core_nodes._networks import Detector, Found, Network, NotNumbers, shared
from nodoscope.core_nodes._one_file import in_one_file
from nodoscope.core_nodes._open import open_image
from nodoscope.core_nodes._pixels import Sorter
from nodoscope.core_nodes._scale import new_length
from nodoscope.core_nodes._sight import Eyes, Seen, factors
from nodoscope.view.pictures import colours_of_classes, photo
from nodoscope_sdk import Context, File, Image, Model, NodeError
from nodoscope_sdk.raster import tiles
from nodoscope_sdk.worker import load

THREADS = psutil.cpu_count(logical=False) or 1
SIZES = (640, 512, 1024, 800, 416, 384, 320, 256, 224)  # of an input that can have any size. Not every one works
COLOURS = ["red", "green", "blue"]
MEAN, SPREAD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]  # of ImageNet, which most networks have seen first
CARDS = Path(__file__).parents[1] / "models"
#: The numbers that COCO has left out. Networks with 91 classes have a place for them, and one for the background
LEFT_OUT = (0, 12, 26, 29, 30, 45, 66, 68, 69, 71, 83)
#: The things in Pascal VOC, which many networks for pixels have learned, such as those of torchvision
VOC = (
    "aeroplane, bicycle, bird, boat, bottle, bus, car, cat, chair, cow, dining table, dog, horse, motorbike, person, "
    "potted plant, sheep, sofa, train, tv"
)
NO_CLASS = ("", "n/a", "none", "background", "bg", "no object", "unlabeled", "unlabelled", "void", "ignore")
FREE = {"Apache-2.0", "MIT", "BSD-2-Clause", "BSD-3-Clause", "CC0-1.0", "CC-BY-4.0", "CC-BY-3.0"}
SAYS_NOTHING = {"best", "last", "model", "weights", "onnx", "inference", "network", "export", "exports", "models"}
LARGEST_NOTE = 2**20  # bytes of a file with names that lies next to a network
FINISHED = 1000  # more lines than this are candidates, not finished objects
SURE = 0.9  # so much of a table has to look like something before we say that it is that
LOW = 0.05  # the first try shows everything from this score on, so that the user can choose another one
MOST = 500  # objects in a first try
SHOWN, SMALL = 512, 128  # pixels of what a network says of every pixel, wide or high, in a first try and in a search
NOTHING = 65535  # the class of a pixel without data there
MANY = 10  # classes. A network with more of them has learned that a pixel is only one of these
VIEWS, ENOUGH = 8, 3  # images that show how a network wants them, and how many show that a way is far from the best
LONGEST = 20  # seconds after which the images that it has seen until then have to be enough
NOTICED, NOTED = 0.2, 200  # only objects from this score on count there, and so many at most
#: So many times better has something else to be than what is on the card. More if a file has said it than if we guess
USUAL, WRITTEN = 1.1, 1.5
#: Networks for pixels say nearly the same in similar ways. There, a way that is seldom used has to be much better
OFTEN = {"0 to 1": 1.0, "0 to 255": 0.6, "-1 to 1": 0.8, "ImageNet": 1.05}
BLUE_FIRST = 0.7
BY_CHANCE = 0.2  # two answers for pixels that agree less than this (as Cohen's kappa) have hardly anything in common
LARGER = 4  # times wider or higher than its input, an image shows much more in parts
LARGEST_PHOTO = 150e6  # pixels. Anything with more was put together from several

YOLO = "yolo export model={name} format=onnx"
KERAS = "python -m tf2onnx.convert --{kind} {name} --output {stem}.onnx"


class Port(NamedTuple):
    """An input or output, as the file describes it."""

    name: str
    kind: str  # of its numbers, such as float32
    shape: list[int | None]  # None: any size

    @classmethod
    def of(cls, about: Any) -> Port:
        kind = about.type.removeprefix("tensor(").removesuffix(")")
        shape = [side if isinstance(side, int) and side > 0 else None for side in about.shape]
        return cls(about.name, {"float": "float32", "double": "float64"}.get(kind, kind), shape)


class Meaning(NamedTuple):
    """What the answers of a network are."""

    task: str
    output: dict[str, Any]  # of its card
    slots: int  # places for classes, also those that aren't results. Less than 0: at least so many
    empty: int | None = None  # the place that stands for the background
    many: bool = False  # does it find the same object again and again?
    one: bool = False  # is a pixel only one of the classes?


# --- what is in a file ---


def look(path: Path, folder: Path, cards: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    """A card for this network, as far as the file tells, and what the user has to check.

    `folder` is for a copy, if the network is in two files. `cards` are those of other models. If one of them is about
    this file, nothing is guessed.
    """
    _refuse_other_kinds(path)
    name, beside, path = _name_of(path), _beside(path), in_one_file(path, folder)
    with path.open("rb") as stream:
        sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    for known in cards:
        if known["file"]["sha256"] == sha256:
            return {"path": str(path), "card": known, "known": True}
    file = {"name": f"{_plain(path.stem) or 'model'}.onnx", "sha256": sha256, "bytes": path.stat().st_size}
    card: dict[str, Any] = {"id": _plain(name).lower() or "model", "name": name, "file": file}

    ctx, process = Context(folder, threads=THREADS, send=_ignore), psutil.Process()
    before = process.memory_info().rss
    session = _networks.opened(ctx, Model(path, card))
    about = {str(key): str(text) for key, text in session.get_modelmeta().custom_metadata_map.items()}
    inputs, outputs = ([Port.of(each) for each in some] for some in (session.get_inputs(), session.get_outputs()))
    ultralytics = "ultralytics" in (about.get("author", "") + about.get("docs", "")).lower()
    if ultralytics and about.get("task", "detect") not in ("detect", "segment"):
        raise NodeError(
            f"This network was made for the task {about['task']!r}, and Nodoscope has no node for that yet.",
            hint="It can use networks that find objects, with boxes or with outlines, or that say of every pixel what "
            "it is.",
        )
    notes = _notes(about)
    maker = "Ultralytics" if ultralytics else "Deepness" if notes else ""
    wants = _wanted(inputs, about, beside, ultralytics)
    if len(notes.get("mean", [])) == len(wants["channels"]):
        wants |= {"mean": notes["mean"], "sd": notes["sd"]}
    wants, answers, seconds = _first_answers(ctx, path, card, wants, inputs)
    names = _names(about, beside)
    found = _meaning(answers, (wants["width"], wants["height"]), names)
    classes, known = _classes(names, found) if found.task == "detect" else _classes_of_pixels(names, found)

    card |= {"task": found.task, "classes": classes, "input": wants, "output": found.output, "looks_at": "image"}
    if found.task == "detect":
        # Also for finished objects, because some networks only seem to be finished. For the others it changes nothing.
        card |= {"score": 0.4, "overlap": 0.5 if found.many else 0.7}
    else:  # if a pixel can be only one thing, the most likely one is always right
        card |= {"score": 0 if found.one else 0.5}
    known_too = {"looks_at", "pixel_size"}
    if found.output.get("finish") == "none":
        known_too |= {"score", "overlap"} if found.task == "detect" else {"score"}
    card |= {name: value for name, value in notes.items() if name in known_too}
    card |= _licence(about, ultralytics)
    card |= {
        "seconds": max(0.001, round(seconds, 3)),
        "memory_mb": max(1, round((process.memory_info().rss - before) / 1e6)),
    }
    return {
        "path": str(path),
        "card": ModelCard.model_validate(card).model_dump(mode="json"),
        "open": [
            *(["classes"] if not known else []),
            *(["input"] if not maker else []),
            *(["looks_at"] if "looks_at" not in notes else []),
        ],
        "more": found.slots < 0,
        "maker": maker,
        "inputs": [port._asdict() for port in inputs],
        "outputs": [port._asdict() for port in outputs],
    }


def _refuse_other_kinds(path: Path) -> None:
    """Most people have a file from the program with which the model was trained. Say how to get the right one."""
    with path.open("rb") as stream:
        begin = stream.read(64)
    kind, about = path.suffix.lower(), {"name": path.name, "stem": path.stem}
    if kind in (".pt", ".pth", ".ckpt", ".pkl", ".bin") or begin.startswith((b"PK\x03\x04", b"\x80\x02")):
        raise NodeError(
            f"{path.name} was saved by PyTorch. Such a file can hold any program, so Nodoscope never opens one.",
            hint=f"Save the network as ONNX. For a YOLO model, this command does it: {YOLO.format(**about)}",
        )
    if begin.startswith(b"\x89HDF") or begin[4:8] == b"TFL3":
        keras = KERAS.format(kind="tflite" if begin[4:8] == b"TFL3" else "keras", **about)
        raise NodeError(
            f"{path.name} belongs to TensorFlow, and Nodoscope reads only ONNX.",
            hint=f"This command changes it: {keras}",
        )
    if kind == ".safetensors" or begin[8:10] == b'{"':
        raise NodeError(
            f"{path.name} holds only the numbers of a network, and not how it is built.",
            hint="Save the network as ONNX, with the program with which it was trained.",
        )
    if not begin:
        raise NodeError(f"{path.name} is empty.", hint="It may still be being copied.")


def _name_of(path: Path) -> str:
    """Every program calls its best model best.onnx. Then the folder says more."""
    name = path.stem
    for folder in path.parents[:3]:
        if name.lower() not in SAYS_NOTHING:
            break
        name = folder.name or name
    return re.sub(r"[_\s]+", " ", name).strip()[:80] or "Model"


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", text)[:60].strip("-")


def _ignore(*_: object, **__: object) -> None:
    """Nobody waits for the progress of something so short."""


# --- what it wants ---


def _wanted(inputs: list[Port], about: Mapping[str, str], beside: Mapping[str, Any], ultralytics: bool) -> dict:
    """The input of the card. What isn't known is as in most networks."""
    main = next((port for port in inputs if len(port.shape) == 4), None)
    if main is None:
        raise NodeError("This network doesn't look at images.", hint=f"It wants {_listed_ports(inputs)}.")
    _, *shape = main.shape
    few = (1, 3, 4)
    channels, high, wide = (shape[2], *shape[:2]) if shape[2] in few and shape[0] not in few else shape
    config = beside.get("preprocessor_config.json", {})
    first = _numbers(about.get("imgsz")) or _numbers(config.get("size")) or [SIZES[0]]
    count = channels or 3
    names = {1: ["grey"], 3: COLOURS}.get(count, [f"c{number}" for number in range(1, count + 1)])
    wants = {"name": main.name, "width": wide or first[-1], "height": high or first[0], "channels": names}
    if ultralytics:
        return wants | {"fit": "pad", "fill": 0.447, "resample": "linear"}
    if main.kind == "uint8" or config.get("do_rescale") is False:
        wants["white"] = 255
    if (
        config.get("do_normalize")
        and len(config.get("image_mean") or []) == len(config.get("image_std") or []) == count
    ):
        wants |= {"mean": config["image_mean"], "sd": config["image_std"]}
    if config.get("do_pad"):
        wants["fit"] = "pad"
    blue_first = config.get("do_flip_channel_order") and names == COLOURS
    return _in_order(wants, COLOURS[::-1]) if blue_first else wants


def _notes(about: Mapping[str, str]) -> dict[str, Any]:
    """What the QGIS plugin Deepness has to know about a network. It reads that from the file as well.

    Its networks look at maps, with pixels of a certain size, and get their colours from 0 to 1.
    """
    said: dict[str, Any] = {}
    colours = "standardization_mean", "standardization_std"
    for key in ("resolution", "seg_thresh", "det_conf", "det_iou_thresh", *colours):
        try:
            said[key] = np.array(json.loads(about.get(key, "")), "float64")
        except (ValueError, TypeError, RecursionError):
            continue
    if "model_type" not in about or said.get("resolution", np.zeros(1)).ndim or not said["resolution"] > 0:
        return {}
    notes: dict[str, Any] = {"looks_at": "tiles", "pixel_size": float(said["resolution"]) / 100}  # it is in centimetres
    for name, key in (("score", "seg_thresh"), ("score", "det_conf"), ("overlap", "det_iou_thresh")):
        if key in said and not said[key].ndim and 0 < said[key] < 1:
            notes[name] = float(said[key])
    mean, spread = (said.get(key, np.zeros(0)) for key in colours)
    if mean.ndim == 1 and mean.shape == spread.shape and (spread > 0).all() and (mean.any() or (spread != 1).any()):
        notes |= {"mean": mean.tolist(), "sd": spread.tolist()}
    return notes


def _numbers(size: Any) -> list[int]:
    """Height and width, whether somebody has written [640, 640], 640, or {"height": 640, "width": 640}."""
    if isinstance(size, Mapping):
        size = [size.get(side) or size.get("shortest_edge") for side in ("height", "width")]
    found = [int(number) for number in re.findall(r"\d+", str(size))][:2]
    return found if all(16 <= number <= 8192 for number in found) else []


def _first_answers(
    ctx: Context, path: Path, card: dict[str, Any], wants: dict[str, Any], inputs: list[Port]
) -> tuple[dict[str, Any], dict[str, np.ndarray], float]:
    """Of a picture without anything on it. They show the real shapes. If the size is open, one that works is found."""
    sizes, problem = [(wants["width"], wants["height"])], None
    if None in next(port for port in inputs if port.name == wants["name"]).shape[1:]:
        sizes += [(size, size) for size in SIZES]
    for width, height in sizes:
        wants = {"white": 1, **wants, "width": width, "height": height}
        network = Network(ctx, Model(path, {**card, "input": wants}))
        noise = np.random.default_rng(0).uniform(0.3, 0.6, (len(wants["channels"]), height, width))
        try:
            network(noise * wants["white"], network.outputs)
            begin = time.perf_counter()  # the first time takes longer
            answers = network(noise * wants["white"], network.outputs)
        except NodeError as error:
            problem = problem or error
            continue
        wants = {key: value for key, value in wants.items() if key != "white" or value != 1}
        return wants, dict(zip(network.outputs, answers, strict=True)), time.perf_counter() - begin
    raise problem


# --- what its answers mean ---


def _meaning(answers: Mapping[str, np.ndarray], size: tuple[int, int], names: list[str]) -> Meaning:
    """From their names, shapes and numbers. `names`: of the classes, if the file says them."""
    flat = {name: values[0] if values.ndim > 2 and len(values) == 1 else values for name, values in answers.items()}
    boxes = _boxes_in(flat)
    if boxes:
        return _apart(flat, boxes)
    pixels = {name: found for name, values in flat.items() if (found := _pixels_in(values, size)) is not None}
    tables = {name: values for name, values in flat.items() if values.ndim == 2 and min(values.shape) != 1}
    if tables := {name: values for name, values in tables.items() if name not in pixels}:
        whole = {name: flat[name] for name in pixels if flat[name].ndim == 3 and _is_like(flat[name].shape[1:], size)}
        largest = max(tables, key=lambda name: tables[name].size)
        return _together(tables, largest, whole, sum(map(bool, names)))
    if pixels:
        return _for_each_pixel(pixels, names)
    raise NodeError(
        "This network says something about a whole image, and not where anything is.",
        hint=f"Nodoscope has no node for that yet. The network answers with {_listed_answers(answers)}.",
    )


def _pixels_in(values: np.ndarray, size: tuple[int, int]) -> np.ndarray | None:
    """Classes x rows x columns, or rows x columns with the number of a class for each pixel. None: something else."""
    if values.ndim == 3 and not _is_like(values.shape[1:], size) and _is_like(values.shape[:2], size):
        values = np.moveaxis(values, 2, 0)  # as in networks from Keras
    if values.ndim == 3 and _is_like(values.shape[1:], size):
        return values[0] if len(values) == 1 and _are_numbers(values) else values
    if values.ndim == 2 and _is_like(values.shape, size):
        return values if _are_numbers(values) else values[None]
    return None


def _are_numbers(values: np.ndarray) -> bool:
    """Of classes. A single class can have finished pixels, with 0 or 1 for each of them."""
    return values.dtype.kind in "iu" or bool(values.max() > 1 and (values == np.rint(values)).all())


def _for_each_pixel(pixels: Mapping[str, np.ndarray], names: list[str]) -> Meaning:
    """Scores say more than the numbers of classes. Of several outputs, the first large one is the finished one."""
    count = len(names)
    scores = [name for name, values in pixels.items() if values.ndim == 3]
    fit = [name for name in scores if count and len(pixels[name]) in (count, count + 1)]
    if not scores:
        name, values = next(iter(pixels.items()))
        output = {"layout": "pixels", "scores": name, "finish": "none"}
        return Meaning("segment", output, -max(2, int(values.max()) + 1), one=True)
    name = max(fit or scores, key=lambda name: pixels[name].size)
    values = pixels[name].reshape(len(pixels[name]), -1).astype("float64")
    slots, done = len(values), bool(values.min() >= 0 and values.max() <= 1)
    if slots > 1 and done:
        one = np.allclose(values.sum(axis=0), 1, atol=0.01)
    else:
        # Raw numbers of a class for itself are far below 0 where there is nothing.
        nothing = "" in names[:slots]
        one = slots > 1 and (nothing or slots > MANY or bool(np.median(values.max(axis=0)) > 0))
    output = {"layout": "pixels", "scores": name, "finish": "none" if done else "softmax" if one else "sigmoid"}
    return Meaning("segment", output, slots, one=one)


def _boxes_in(flat: Mapping[str, np.ndarray]) -> str:
    """The output that has nothing but four numbers for each box."""
    found = [name for name, values in flat.items() if values.ndim == 2 and 4 in values.shape]
    named = [name for name in found if re.search("box|det", name.lower())]
    if len(flat) < 2:
        return ""
    return (named or found or [""])[0]


def _apart(flat: Mapping[str, np.ndarray], boxes: str) -> Meaning:
    """Boxes, scores and classes in different outputs."""
    places = _upright(flat[boxes], 4)
    count, others = len(places), {name: values for name, values in flat.items() if name != boxes}
    single = [name for name, values in others.items() if values.size == count and max(values.shape, default=0) == count]
    tables = [name for name, values in others.items() if values.ndim == 2 and count in values.shape]
    masks = next((name for name, values in others.items() if values.ndim == 3 and len(values) == count), "")
    output = {"boxes": boxes, **_written(places)} | ({"masks": masks} if masks else {})
    if tables := [name for name in tables if name not in single]:
        values = flat[tables[0]]
        scores = values if len(values) == count else values.T
        finish, empty = _finish(scores)
        output |= {"layout": "boxes", "scores": tables[0], "finish": finish}
        return Meaning("detect", output, scores.shape[1], empty, count > FINISHED)
    if not single:
        raise _unknown(flat)
    labels = [name for name in single if others[name].dtype.kind in "iu" or re.search("label|class|cls", name.lower())]
    scores = [name for name in single if name not in labels]
    if not scores:
        raise _unknown(flat)
    output |= {"layout": "list", "scores": scores[0]} | ({"labels": labels[0]} if labels else {})
    highest = int(others[labels[0]].max(initial=0)) + 1 if labels else 1
    return Meaning("detect", output, -highest)


def _together(lines: Mapping[str, np.ndarray], name: str, whole: Mapping[str, np.ndarray], named: int) -> Meaning:
    """Boxes, scores and classes next to each other in one output."""
    values = lines[name]
    swapped = 0 < values.shape[0] < values.shape[1]
    values = values.T if swapped else values
    masks = next((each for each, basic in whole.items() if len(basic) < values.shape[1] - 4), "")
    columns, count = values.shape[1] - (len(whole[masks]) if masks else 0), len(values)
    output = {"boxes": name} | ({"masks": masks} if masks else {})
    is_whole = [bool((values[:, at] == np.rint(values[:, at])).all()) for at in range(min(6, columns))]
    if columns == 6 and count <= FINISHED and is_whole[5] and not swapped:
        highest = int(values[:, 5].max(initial=0)) + 1
        return Meaning("detect", {"layout": "list", **output, **_written(values[:, :4])}, -highest)
    if columns == 6 and count <= FINISHED and is_whole[0] and not swapped:
        raise NodeError(
            "This network writes the class first, then the score, then the box. Nodoscope can't read that yet.",
            hint="If you can, save it with the box first, then the score, then the class.",
        )
    if columns < 5:
        raise _unknown(lines)
    # Older kinds of YOLO say how certain it is that there is anything, and put a candidate on each line.
    certainty = columns - 5 == named if named and named in (columns - 4, columns - 5) else columns > 5 and not swapped
    finish, _ = _finish(values[:, 4:columns])
    places = values[:, :4]
    if count > FINISHED and np.abs(places).max(initial=0) < 32 and (places < -0.5).mean() > 0.05:
        raise NodeError(
            "The boxes of this network aren't finished: they are small numbers that still need a calculation.",
            hint="Export it again with this calculation inside. For YOLOX, that is --decode_in_inference.",
        )
    output |= {"layout": "table", "finish": finish, **_written(places)} | ({"certainty": True} if certainty else {})
    return Meaning("detect", output, columns - (5 if certainty else 4), None, True)


def _is_like(shape: Sequence[int], size: tuple[int, int]) -> bool:
    """Do these rows and columns show the whole image, with pixels that are at most 32 times larger?"""
    (high, wide), (width, height) = shape, size
    return 32 * high >= height and 32 * wide >= width and abs(high * width / (wide * height) - 1) < 0.05


def _upright(values: np.ndarray, columns: int) -> np.ndarray:
    return values if values.shape[1] == columns else values.T


def _written(boxes: np.ndarray) -> dict[str, str]:
    """Corners or middle and size, and in which unit."""
    if not len(boxes):  # networks that find nothing in noise finish their objects themselves, in pixels
        return {"corners": "ltrb", "unit": "px"}
    boxes = boxes.astype("float64")
    ordered = (boxes[:, 2] >= boxes[:, 0]) & (boxes[:, 3] >= boxes[:, 1])
    return {
        "corners": "ltrb" if ordered.mean() > 0.99 else "centre",
        "unit": "share" if 0 < boxes.max() <= 1.5 else "px",
    }


def _finish(scores: np.ndarray) -> tuple[str, int | None]:
    """What is left to do with these scores, and which of the classes is the background."""
    if not scores.size:
        return "none", None
    scores = scores.astype("float64")
    done = scores.min() >= 0 and scores.max() <= 1
    best = scores.argmax(axis=1)
    rivals = scores.shape[1] > 1 and (
        np.allclose(scores.sum(axis=1), 1, atol=0.01) if done else np.median(scores.max(axis=1)) > 0
    )
    empty = next((at for at in (scores.shape[1] - 1, 0) if (best == at).mean() > SURE), None) if rivals else None
    return "none" if done else "sigmoid" if empty is None else "softmax", empty


def _unknown(answers: Mapping[str, np.ndarray]) -> NodeError:
    return NodeError(
        "Nobody can tell from this file what the answers of the network mean.",
        hint=f"It answers with {_listed_answers(answers)}. If you know it, write a card: https://nodoscope.github.io/docs/spec/models/",
    )


def _listed_answers(answers: Mapping[str, np.ndarray]) -> str:
    return ", ".join(
        f"{name} ({' x '.join(map(str, values.shape)) or 'one number'})" for name, values in answers.items()
    )


def _listed_ports(ports: list[Port]) -> str:
    return ", ".join(f"{port.name} ({' x '.join(str(side or 'any') for side in port.shape)})" for port in ports)


# --- names ---


def _beside(path: Path) -> dict[str, Any]:
    """What lies next to the file, as in the folders of Hugging Face: settings, and names of classes."""
    found: dict[str, Any] = {}
    for folder in [path.parent, *([path.parent.parent] if path.parent.name == "onnx" else [])]:
        for file in [*(folder / f"{name}.json" for name in ("config", "preprocessor_config")), folder / "labels.txt",
                     folder / "classes.txt"]:  # fmt: skip
            try:
                if file.name in found or file.stat().st_size > LARGEST_NOTE:
                    continue
                text = file.read_text(encoding="utf-8-sig")
                found[file.name] = json.loads(text) if file.suffix == ".json" else text
            except (OSError, ValueError, RecursionError):
                continue
    return {name: value for name, value in found.items() if isinstance(value, str | dict)}


def _names(about: Mapping[str, str], beside: Mapping[str, Any]) -> list[str]:
    """Of the classes. An empty one isn't a result."""
    config = beside.get("config.json", {})
    for text in [
        *(about.get(key) for key in ("names", "labels", "classes", "id2label", "class_names")),
        *(config.get(key) for key in ("id2label", "names", "labels", "classes")),
        *(beside.get(name) for name in ("labels.txt", "classes.txt")),
    ]:
        if names := _listed(text):
            return names
    return []


def _listed(value: Any) -> list[str]:
    """In whatever form somebody has written them: a list, numbers with names, or a line for each."""
    if isinstance(value, str):
        text = value.strip()[:LARGEST_NOTE]
        if text[:1] in ("[", "{", "("):
            for read in (json.loads, ast.literal_eval):
                try:
                    return _listed(read(text))
                except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
                    continue
            return []
        return _listed([part.strip() for part in re.split(r"\n" if "\n" in text else "[,;]", text) if part.strip()])
    if isinstance(value, Mapping):
        try:
            places = {int(place): name for place, name in value.items()}
        except (ValueError, TypeError):
            return []
        if not places or min(places) < 0 or max(places) >= 10_000:
            return []
        value = [places.get(at, "") for at in range(max(places) + 1)]
    if not isinstance(value, list | tuple):
        return []
    names = [str(each.get("name", "")) if isinstance(each, Mapping) else str(each) for each in value]
    plain = [re.sub(r"[\s_-]+", " ", name).strip().lower() for name in names]
    nothing = {*NO_CLASS, *(f"{word} {name}" for word in ("no", "not", "non") for name in plain if name)}
    names = ["" if each in nothing else name.strip() for name, each in zip(names, plain, strict=True)]
    return names if any(names) else []


def _coco(slots: int) -> list[str]:
    """Most public networks have learned these 80 things, and some of them leave gaps between them."""
    names = json.loads((CARDS / "dfine-s.json").read_bytes())["classes"]
    if slots == len(names):
        return names
    every = iter(names)
    spread = ["" if at in LEFT_OUT else next(every) for at in range(91)]
    return spread + [""] * (slots - 91)


def _classes(names: list[str], found: Meaning) -> tuple[list[str], bool]:
    """One name for each place, and whether the file knows them."""
    slots, known = abs(found.slots), bool(names)
    if found.slots <= 0:  # finished objects, and nobody knows how many classes there are
        names = names or [f"class {number}" for number in range(slots)]
    elif not names and slots in (80, 91, 92):
        names, known = _coco(slots), True
    elif len(names) == slots - 1:
        at = slots - 1 if found.empty is None else found.empty
        names = [*names[:at], "", *names[at:]]
    elif len(names) != slots:
        names, known = [f"class {number}" for number in range(slots)], False  # as in the files for the training
    if found.empty is not None and len(names) > 1:
        names = [*names[: found.empty], "", *names[found.empty + 1 :]]
    return _different(names), known


def _classes_of_pixels(names: list[str], found: Meaning) -> tuple[list[str], bool]:
    """The same for a network that says of every pixel what it is."""
    slots, real = abs(found.slots), [name for name in names if name]
    if not names and slots == 21:
        names = ["", *VOC.split(", ")]
    elif slots == 1 and len(real) == 1:
        names = real
    elif len(names) == slots - 1 and found.one:
        names = ["", *names]
    if len(names) == slots or (names and found.slots < 0):
        return _different(names), True
    if slots == 1:
        return ["object"], False
    first = "" if found.one else "class 0"
    return [first, *(f"class {number}" for number in range(1, slots))], False


def _different(names: list[str]) -> list[str]:
    """Two classes with one name would become one in every table."""
    used: set[str] = set()
    result = []
    for name in names:
        new, number = name, 2
        while new and new in used:
            new, number = f"{name} {number}", number + 1
        used.add(new)
        result.append(new)
    return result if any(result) else ["object", *result[1:]]


def _licence(about: Mapping[str, str], ultralytics: bool) -> dict[str, str]:
    name = (about.get("license") or about.get("licence") or "").split(" License")[0].split(" (")[0].strip()[:60]
    if not name:
        return {}
    note = "Ultralytics says that this also applies to models that you have trained with its programs."
    use = "yes" if name in FREE else "no" if "-NC" in name.upper() else "unclear"
    return {"licence": name, "commercial": use} | ({"licence_note": note} if ultralytics else {})


# --- a first try ---


def attempt(
    path: Path,
    card: dict[str, Any],
    image: str | dict[str, Any],
    *,
    part: int = 0,
    place: Sequence[float] | None = None,
    map_in_parts: bool = False,
    search: bool = False,
    stopped: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    """What the network says of an image, or of a part of it: the one with this number, or the one around `place`.

    The image is a file, or what a node has made. With `map_in_parts`, the image decides whether the network sees all of
    it at once. With `search`, this also finds out how the network wants its images.
    """
    said: list[dict[str, str]] = []

    def hear(kind: str, /, **values: Any) -> None:
        if kind == "say" and values not in said:
            said.append(values)

    tried = None
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as folder:
        ctx = Context(folder, threads=THREADS, send=hear, cancelled=stopped)
        with closing(load(image) if isinstance(image, dict) else open_image(ctx, File(image))) as opened:
            if map_in_parts and _is_like_a_map(opened, card["input"]):
                card = {**card, "looks_at": "tiles"}
            if search:
                quiet = Context(folder, threads=THREADS, send=_ignore, cancelled=stopped)
                neighbours = _neighbours(Path(image["path"] if isinstance(image, dict) else image))
                model = Model(path, {**card, "input": _plainly(card["input"])})
                pictures = _pictures(quiet, model, _looks(quiet, opened, model, part, place), neighbours)
                card, tried = _best_way(quiet, path, card, pictures)
            found = _try(ctx, opened, path, card, part, place)
            whole = opened.width, opened.height
    seen = found.look.seen
    size = np.array([seen.width, seen.height])
    kind, picture = photo(_as_people_see(seen, card["input"]))
    return {
        "card": {**card, "classes": found.classes},
        "picture": f"data:{kind};base64,{base64.b64encode(picture).decode()}",
        "ratio": found.look.ratio,
        "width": whole[0],
        "height": whole[1],
        "part": found.look.part,
        "seconds": found.seconds,
        "said": said,
        "tried": tried,
        "objects": [] if found.objects is None else _listed_objects(found.objects, found.classes, size),
        "pixels": None if found.pixels is None else _packed(found.pixels),
        "colours": [] if found.pixels is None else colours_of_classes(len(found.classes)),
    }


def _listed_objects(objects: Found, classes: list[str], size: np.ndarray) -> list[dict[str, Any]]:
    shapes = [None] * len(objects.boxes) if objects.shapes is None else objects.shapes
    return [
        {
            "name": classes[objects.kinds[at]],
            "score": round(float(objects.scores[at]), 4),
            "box": (objects.boxes[at] / np.tile(size, 2)).round(5).tolist(),
            "outline": _rings(shapes[at], size),
        }
        for at in np.argsort(-objects.scores, kind="stable")[:MOST]
    ]


def _packed(said: Said) -> dict[str, Any]:
    kinds, scores = said.kinds.astype("<u2"), np.rint(255 * said.scores).astype("uint8")
    packed = {name: base64.b64encode(each.tobytes()).decode() for name, each in (("kinds", kinds), ("scores", scores))}
    return {"width": kinds.shape[1], "height": kinds.shape[0], **packed}


def _is_like_a_map(image: Image, wants: dict[str, Any]) -> bool:
    """Nobody trains a network with whole maps, because there is nothing to see if they are as small as its input."""
    larger = max(image.width / wants["width"], image.height / wants["height"])
    return larger > LARGER and (image.info.crs is not None or image.width * image.height > LARGEST_PHOTO)


class Look(NamedTuple):
    """What the network gets of an image."""

    seen: Seen
    ratio: float  # width by height, in the image
    part: dict[str, Any] | None = None  # which one, and where it is. None: this is the whole image


class Said(NamedTuple):
    """What a network says of the pixels of an image, in as many places as we want to know."""

    kinds: np.ndarray  # rows x columns. The number of the most likely class, or `NOTHING`
    scores: np.ndarray  # of this class, from 0 to 1


class Try(NamedTuple):
    look: Look
    classes: list[str]  # may be more than before
    seconds: float
    objects: Found | None = None
    pixels: Said | None = None


def _try(ctx: Context, image: Image, path: Path, card: dict[str, Any], part: int, place: Sequence[float] | None) -> Try:
    model = Model(path, card)
    network, look = Network(ctx, model), next(_looks(ctx, image, model, part, place), None)
    if look is None:
        raise NodeError(f"{image.name} is empty: none of its pixels holds data.", hint="Choose another image.")
    if card["task"] == "segment":
        begin = time.perf_counter()
        pixels, count = _said(network, model, look.seen, SHOWN)
        return Try(look, _with_unknown(model.classes, count), time.perf_counter() - begin, pixels=pixels)
    classes, count = model.classes, len(model.classes)
    if card["output"]["layout"] == "list":
        classes = _with_unknown(classes, FINISHED)
        model = Model(path, {**card, "classes": classes})
    detector = Detector(network, model, [], min(LOW, card["score"]), card["overlap"])
    begin = time.perf_counter()
    objects = detector(look.seen.picture)
    seconds = time.perf_counter() - begin
    objects = look.seen.only(objects)
    used = max(count, int(objects.kinds.max(initial=0)) + 1)
    return Try(look, classes[:used], seconds, objects)


def _said(network: Network, model: Model, seen: Seen, most: int) -> tuple[Said, int]:
    """With at most so many places in a row or column. And how many classes there are, which can be more than named."""
    (answer,) = network(seen.picture, [model.card["output"]["scores"]])
    values, count = answer[0] if answer.ndim > 2 and len(answer) == 1 else answer, len(model.classes)
    found = _pixels_in(values, seen.picture.shape[:0:-1])
    if count > 1 and found is not None and found.ndim == 2:  # only the numbers of the classes
        count = max(count, int(found.max()) + 1)
        model = Model(model.path, {**model.card, "classes": _with_unknown(model.classes, count)})
    step = max(1, max(seen.width, seen.height) / most)
    x, y = ((np.arange(max(1, round(length / step))) + 0.5) * step for length in (seen.width, seen.height))
    kinds, scores = Sorter(network, model).read(seen, answer).best(x, y)
    kinds = kinds.astype("int32")
    if seen.there is not None:
        kinds[~seen.there[y.astype("int64")][:, x.astype("int64")]] = NOTHING
    return Said(kinds, scores), count


def _with_unknown(classes: list[str], count: int) -> list[str]:
    """A network can find a class of which nobody has told us yet."""
    return _different([*classes, *(f"class {number}" for number in range(len(classes), count))])


def _looks(
    ctx: Context, image: Image, model: Model, part: int = 0, place: Sequence[float] | None = None
) -> Iterator[Look]:
    """All of the image, or the parts of it that hold data: those around `place`, or this one and then the next."""
    eyes = Eyes(ctx, image, model)
    if model.card["looks_at"] == "image":
        yield Look(eyes.whole(ctx, image), image.width / image.height)
        return
    by = factors(ctx, image, model)
    size = np.array([new_length(image.width, by[0]), new_length(image.height, by[1])])
    windows = [tile.window for tile in tiles(*size.tolist(), (eyes.width, eyes.height), (0, 0))]
    corners = np.array(windows)
    order = _order(corners[:, :2] + corners[:, 2:] / 2, size, part % len(windows), place)
    for number, at in order:
        ctx.check()
        if seen := eyes.part(image, windows[at], by):
            left, top, wide, high = windows[at]
            box = np.array([left, top, left + wide, top + high]) / np.tile(size, 2)
            about = None if len(windows) == 1 else {"number": number, "box": box.round(5).tolist()}
            yield Look(seen, wide * by[0] / (high * by[1]), about)


def _order(
    middles: np.ndarray, size: np.ndarray, first: int, place: Sequence[float] | None
) -> Iterator[tuple[int | None, int]]:
    """Numbers of parts, and which one each is. Without a place, each is far away from the ones before it."""
    if place is not None:
        away = np.linalg.norm(middles - size * place, axis=1)
        yield from ((None, int(at)) for at in np.argsort(away, kind="stable"))
        return
    free = np.ones(len(middles), bool)
    for number in range(len(middles)):
        spot = [_along(number + 1, base) if number else 0.5 for base in (2, 3)]
        away = np.linalg.norm(middles - size * spot, axis=1)
        at = int(np.where(free, away, np.inf).argmin())
        free[at] = False
        if number >= first:
            yield number, at
    if first:  # and from the beginning
        yield from islice(_order(middles, size, 0, None), first)


def _along(number: int, base: int) -> float:
    """Points that fill a line evenly, however many there are: 1/2, 1/4, 3/4, 1/8 ..."""
    found, share = 0.0, 1.0
    while number:
        share /= base
        found += number % base * share
        number //= base
    return found


# --- how a network wants its images ---


def _best_way(
    ctx: Context, path: Path, card: dict[str, Any], pictures: list[Seen]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The card with the brightness and the order of colours that suit the network, and how sure that is.

    In the right way, a network finds the same things in an image and in its mirror image. In a wrong one it finds
    little, or hundreds of things that are different each time. Networks for pixels are less clear: they often say
    nearly the same in similar ways, so there the user gets a small picture of each.
    """
    now, coloured, pixels = card["input"], _is_coloured(card["input"]), card["task"] == "segment"
    same, plain = _in_order(now, COLOURS) if coloured else now, _plainly(now)
    shown: list[tuple[dict[str, Any], Said]] = []  # what it says of the first picture

    def say(way: dict[str, Any], seen: Seen) -> Said:
        ctx.check()
        model, picture = Model(path, {**card, "input": way}), _prepared(seen.picture, plain["channels"], way)
        return _said(Network(ctx, model), model, seen._replace(picture=picture), SMALL)[0]

    def steady(way: dict[str, Any], number: int) -> float:
        try:
            return judged(way, number)
        except NotNumbers:  # it can't work with such numbers, so they aren't what it wants
            return 0.0

    def judged(way: dict[str, Any], number: int) -> float:
        seen = pictures[number]
        if pixels:
            one, other = say(way, seen), say(way, _mirrored(seen))
            if not number:
                shown.append((way, one))
            return max(0.0, alikeness(one, Said(*(each[:, ::-1] for each in other)), card["score"]))
        ctx.check()
        model = Model(path, {**card, "input": way})
        detector = Detector(Network(ctx, model), model, [], NOTICED, card["overlap"])
        return steadiness(detector, _prepared(seen.picture, plain["channels"], way))

    ways, often = _brightness(plain, Network(ctx, Model(path, card)).takes), OFTEN if pixels else {}
    mine = next((name for name, way in ways.items() if way == same), "of the card")
    ways[mine] = same
    names, weights = list(ways), [often.get(name, 1.0) for name in ways]
    points, looked = _compared(
        len(names), len(pictures), lambda way, image: weights[way] * steady(ways[names[way]], image)
    )
    best, stays = max(points, key=points.__getitem__), WRITTEN if now["mean"] else 1 if pixels else USUAL
    if names.index(mine) in points and stays * points[names.index(mine)] >= points[best]:
        best = names.index(mine)
    found, way = points[best] > (BY_CHANCE * weights[best] * looked if pixels else 0), ways[names[best]]
    if found and coloured:
        turned, seldom = _in_order(way, COLOURS[::-1]), BLUE_FIRST if pixels else 1 / USUAL
        others = weights[best] * sum(steady(turned, number) for number in range(looked))
        if others * (1 / seldom if now["channels"] == turned["channels"] else seldom) > points[best]:
            way = turned
    way = way if found else now
    tried = {"images": looked, "found": found, "changed": way != now}
    if pixels and found:
        orders = (COLOURS, COLOURS[::-1]) if coloured else (plain["channels"],)
        every = [_in_order(each, order) for order in orders for each in ways.values()]
        tried["ways"] = []
        for each in every:
            known = next((said for way, said in shown if way == each), None)
            with suppress(NotNumbers):
                tried["ways"].append({"input": each, "pixels": _packed(known or say(each, pictures[0]))})
    return {**card, "input": way}, tried


def _compared(ways: int, images: int, judge: Callable[[int, int], float]) -> tuple[dict[int, float], int]:
    """The points of the best ways, and for how many images. Those that fall far behind don't take any more time."""
    points, end = dict.fromkeys(range(ways), 0.0), time.perf_counter() + LONGEST
    for image in range(images):
        for way in points:
            points[way] += judge(way, image)
        most = max(points.values())
        if image + 1 >= ENOUGH and most > 0:
            points = {way: found for way, found in points.items() if found >= most / 2}
        if time.perf_counter() > end:
            return points, image + 1
    return points, images


def _pictures(ctx: Context, model: Model, looks: Iterator[Look], neighbours: list[Path]) -> list[Seen]:
    """What the network could see: the image or parts of it, and if that is little, others from its folder."""
    found = [look.seen for look in islice(looks, VIEWS)]
    for file in neighbours:
        if len(found) == VIEWS:
            break
        try:
            with closing(open_image(ctx, File(file))) as other:
                found += [look.seen for look in islice(_looks(ctx, other, model), 1)]
        except (NodeError, OSError):  # it can't be read, or it has other channels
            continue
    return found


def _neighbours(file: Path) -> list[Path]:
    """Some other images from the same folder. They are spread over it, because photos in a row show the same."""
    near = sorted(each for each in file.parent.glob(f"*{file.suffix}") if each.name != file.name and each.is_file())
    return [near[at] for at in np.linspace(0, len(near) - 1, min(len(near), VIEWS - 1)).astype(int)]


def _is_coloured(wants: dict[str, Any]) -> bool:
    return sorted(wants["channels"]) == sorted(COLOURS)


def _plainly(wants: dict[str, Any]) -> dict[str, Any]:
    """The same input with numbers from 0 to 1, and red first. A picture like this can become one for any other way."""
    wants = _in_order(wants, COLOURS) if _is_coloured(wants) else wants
    return {**wants, "white": 1.0, "mean": [], "sd": []}


def _brightness(plain: dict[str, Any], takes: str) -> dict[str, dict[str, Any]]:
    """The usual ones, for a network that takes numbers of this kind."""
    if takes == "uint8":
        return {"0 to 255": {**plain, "white": 255.0}}
    half = [0.5] * len(plain["channels"])
    ways = {"0 to 1": plain, "0 to 255": {**plain, "white": 255.0}, "-1 to 1": {**plain, "mean": half, "sd": half}}
    return ways | ({"ImageNet": {**plain, "mean": MEAN, "sd": SPREAD}} if plain["channels"] == COLOURS else {})


def _in_order(way: dict[str, Any], channels: list[str]) -> dict[str, Any]:
    """The same way with its channels in another order. Each keeps its own numbers."""
    places = [way["channels"].index(name) for name in channels]
    return way | {name: [way[name][at] for at in places] for name in ("channels", "mean", "sd") if way.get(name)}


def _prepared(picture: np.ndarray, channels: list[str], way: dict[str, Any]) -> np.ndarray:
    """A picture from 0 to 1 as this way wants it."""
    picture = picture[[channels.index(name) for name in way["channels"]]] * np.float32(way["white"])
    mean, spread = (
        np.array(way[name] or empty, "float32").reshape(-1, 1, 1) for name, empty in (("mean", 0), ("sd", 1))
    )
    return np.ascontiguousarray((picture - mean) / spread, "float32")


def _mirrored(seen: Seen) -> Seen:
    there = None if seen.there is None else seen.there[:, ::-1]
    left = seen.picture.shape[2] - seen.left - seen.width
    return seen._replace(picture=seen.picture[..., ::-1], there=there, left=left)


def alikeness(one: Said, other: Said, score: float) -> float:
    """How well two answers agree beyond chance: Cohen's kappa. 1: in every pixel, 0: no better than chance.

    If both say the same class everywhere, that tells nothing, so it is 0 as well.
    """
    first, second = (
        np.where(each.scores >= score, each.kinds, -1)[(one.kinds != NOTHING) & (other.kinds != NOTHING)]
        for each in (one, other)
    )
    names, numbers = np.unique(np.concatenate([first, second]), return_inverse=True)
    if len(names) < 2:
        return 0.0
    pairs = np.bincount(len(names) * numbers[: first.size] + numbers[first.size :], minlength=len(names) ** 2)
    shares = pairs.reshape(len(names), -1) / first.size
    chance = float(shares.sum(axis=0) @ shares.sum(axis=1))
    return (float(np.trace(shares)) - chance) / (1 - chance)


def steadiness(detector: Detector, picture: np.ndarray) -> float:
    """More for everything that a network finds in a picture and in its mirror image, less for what is only in one."""
    one, other = detector(picture), detector(picture[..., ::-1])
    one, other = (each.where(np.argsort(-each.scores, kind="stable")[:NOTED]) for each in (one, other))
    boxes = other.boxes.copy()
    boxes[:, [0, 2]] = picture.shape[2] - boxes[:, [2, 0]]
    alike = shared(one.boxes[:, None], boxes[None]) * (one.kinds[:, None] == other.kinds[None])
    free, total = np.ones(len(boxes), bool), 0.0
    for row, score in zip(alike, one.scores, strict=True):
        at = int((row * free).argmax()) if len(row) else -1
        if at >= 0 and row[at] * free[at] > 0.5:
            free[at] = False
            total += (score + other.scores[at]) ** 2 / 2
        else:
            total -= score**2
    return float(total - (other.scores[free] ** 2).sum())


# --- for the eye ---


def _as_people_see(seen: Seen, wants: dict[str, Any]) -> np.ndarray:
    """The picture that the network got, in the usual colours and without what was filled."""
    picture = seen.picture[:, seen.top : seen.top + seen.height, seen.left : seen.left + seen.width]
    mean, spread = np.array(wants["mean"] or 0, "float32"), np.array(wants["sd"] or 1, "float32")
    picture = (np.moveaxis(picture, 0, -1) * spread + mean) / wants["white"]
    names = wants["channels"]
    bands = [names.index(name) for name in COLOURS] if set(COLOURS) <= set(names) else [0]
    return np.rint(np.clip(picture[..., bands], 0, 1) * 255).astype("uint8")


def _rings(shape: Any, size: np.ndarray) -> list[list[float]]:
    """The outlines of an object as x, y, x, y ... from 0 to 1. Holes are left out."""
    if shape is None:
        return []
    parts = shapely.get_parts(shapely.simplify(shape, 0.7))
    return [(shapely.get_coordinates(part.exterior) / size).round(4).ravel().tolist() for part in parts if part.area]
