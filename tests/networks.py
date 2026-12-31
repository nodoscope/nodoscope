"""Small networks for tests, made of single operations, with answers that are easy to check. They need no training.

And images in which they find something. The browser tests use them too, see frontend/e2e/network.py.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
from PIL import Image as Pillow

from nodoscope.contracts.models import ModelCard
from nodoscope_sdk import Model

FLOAT = TensorProto.FLOAT


def save(
    path: Path,
    nodes: list[onnx.NodeProto],
    inputs: Mapping[str, tuple[int, list[Any]]],
    outputs: list[str],
    numbers: Mapping[str, np.ndarray] | None = None,
    opset: int = 17,
    says: Mapping[str, str] | None = None,
    second: str = "",
) -> Path:
    """An ONNX file. `inputs` have a type and a shape, and `numbers` are what a training would have found.

    `says`: notes in the file. `second`: the name of a file for the numbers, as PyTorch writes it.
    """
    graph = helper.make_graph(
        nodes,
        "test",
        [helper.make_tensor_value_info(name, *about) for name, about in inputs.items()],
        [helper.make_empty_tensor_value_info(name) for name in outputs],
        [numpy_helper.from_array(np.asarray(values), name) for name, values in (numbers or {}).items()],
    )
    made = helper.make_model(graph, opset_imports=[helper.make_opsetid("", opset)], ir_version=8)
    helper.set_model_props(made, dict(says or {}))
    if second:
        onnx.convert_model_to_external_data(made, location=second, size_threshold=0, convert_attribute=True)
        onnx.save_model(made, path)
    else:
        path.write_bytes(made.SerializeToString())
    return path


def model(path: Path, *, classes: list[str], input: dict, output: dict, **more: Any) -> Model:
    content = path.read_bytes()
    file = {"name": path.name, "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
    card = {"id": path.stem, "name": path.stem, "task": "detect", "looks_at": "image", **more}
    card = ModelCard.model_validate({**card, "file": file, "classes": classes, "input": input, "output": output})
    return Model(path, card.model_dump(mode="json"))


def saying(
    path: Path,
    answers: Mapping[str, np.ndarray],
    size: tuple[int, int] = (64, 48),
    channels: int = 3,
    kind: int = FLOAT,
    shape: list[Any] | None = None,
    seen: bool = True,
    **more: Any,
) -> Path:
    """A network that gives the same answers for every image, and as `seen` what it has got."""
    width, height = size
    nodes = [helper.make_node("Identity", ["images"], ["seen"])] if seen else []
    nodes += [helper.make_node("Identity", [f"{name}_"], [name]) for name in answers]
    numbers = {f"{name}_": values for name, values in answers.items()}
    shape = shape or [1, channels, height, width]
    return save(path, nodes, {"images": (kind, shape)}, [*(["seen"] if seen else []), *answers], numbers, **more)


def _failing(output: str, limit: float) -> tuple[list[onnx.NodeProto], dict[str, np.ndarray]]:
    """Makes `output` of `output`_, and none of its numbers is one if anything in the picture is above the limit.

    That happens to real networks with numbers of 16 bits, if they get larger ones than in their training.
    """
    nodes = [
        helper.make_node("ReduceMax", ["images"], ["brightest"], keepdims=0),
        helper.make_node("Sub", ["limit", "brightest"], ["below"]),
        helper.make_node("Sqrt", ["below"], ["root"]),
        helper.make_node("Mul", ["root", "never"], ["nothing_or_none"]),
        helper.make_node("Add", [f"{output}_", "nothing_or_none"], [output]),
    ]
    return nodes, {"limit": np.float32(limit), "never": np.float32(0)}


def rectangles(
    path: Path,
    size: int = 320,
    longest: int = 100,
    unsteady: float = 0.0,
    most: int = 300,
    light: tuple[float, float, float] = (1, 1, 1),
    limit: float = 1e9,
    **more: Any,
) -> Path:
    """Finds rectangles on a black background. Red, green and blue are its classes, and the brightness is the score.

    It sees only what is in its picture, so a rectangle at the edge gets a smaller box there. `unsteady`: how many
    pixels a box can be off, which depends on where in the picture it is, as with real networks. `light`: what each
    channel is multiplied by first. With 1 / 255 the network wants numbers up to 255, and it doesn't see one with 0.
    `limit`: with larger numbers in its picture, it fails.
    """
    nodes: list[onnx.NodeProto] = []

    def do(operation: str, inputs: list[str], output: str, **settings: Any) -> str:
        nodes.append(helper.make_node(operation, inputs, [output], **settings))
        return output

    side = np.arange(size, dtype="float32")
    y, x = np.meshgrid(side, side, indexing="ij")
    off = unsteady * np.stack([np.sin(k + 0.7 * x + 1.3 * y) for k in range(4)])
    until = size + 1 - np.arange(size + 1, dtype="float32")  # how far it is to the end
    numbers = {
        "dark": np.float32(0.25),
        "one": np.float32(1),
        "half": np.float32(0.5),
        "end": np.float32(size + 1),
        "corner_": np.array([[[[0, -9], [-9, 1]]]], "float32"),  # nothing on its left and above it
        "one_more": np.array([0, 0, 0, 0, 0, 0, 1, 1]),
        "until_x": until.reshape(1, 1, 1, -1),
        "until_y": until.reshape(1, 1, -1, 1),
        "zeros": np.array([0, 0]),
        "size": np.array([size, size]),
        "rows_columns": np.array([2, 3]),
        "begin": np.stack([x, y])[None],
        "off": off[None],
        "four": np.array([1, 4, -1]),
        "three": np.array([1, 3, -1]),
        "most": np.array([most]),
        "last": np.array([2]),
        "for_boxes": np.array([1, 1, 4]),
        "for_scores": np.array([1, 1, 3]),
        "share": np.float32(1 / size),
        "each": np.array(light, "float32").reshape(1, 3, 1, 1),
    }
    do("Mul", ["images", "each"], "picture")
    do("ReduceMax", ["picture"], "light", axes=[1], keepdims=1)
    do("Cast", [do("Greater", ["light", "dark"], "is_on")], "on", to=FLOAT)
    do("Conv", ["on", "corner_"], "corners", pads=[1, 1, 0, 0])
    do("Cast", [do("Greater", ["corners", "half"], "is_corner")], "corner", to=FLOAT)
    do("Pad", [do("Sub", ["one", "on"], "empty"), "one_more", "one"], "around")
    for way, kernel, pads in (("x", [1, longest + 1], [0, 0, 0, longest]), ("y", [longest + 1, 1], [0, 0, longest, 0])):
        do("Mul", ["around", f"until_{way}"], f"far_{way}")
        do("MaxPool", [f"far_{way}"], f"near_{way}", kernel_shape=kernel, pads=pads)
        do("Slice", [f"near_{way}", "zeros", "size", "rows_columns"], f"inner_{way}")
        do("Sub", ["end", f"inner_{way}"], f"end_{way}")
    do("Concat", ["begin", "end_x", "end_y"], "exact", axis=1)
    do("Add", ["exact", "off"], "all_boxes")
    do("MaxPool", ["picture"], "bright", kernel_shape=[3, 3], pads=[0, 0, 2, 2])  # edges can be mixed with black
    do("Mul", ["bright", "corner"], "all_scores")
    for what, shape in (("boxes", "four"), ("scores", "three")):
        do("Transpose", [do("Reshape", [f"all_{what}", shape], f"flat_{what}")], f"list_{what}", perm=[0, 2, 1])
    do("ReduceMax", ["list_scores"], "best", axes=[2], keepdims=0)
    nodes.append(helper.make_node("TopK", ["best", "most"], ["values", "rows"], axis=1))
    do("Unsqueeze", ["rows", "last"], "lines")
    for what in ("boxes", "scores"):
        do("Tile", ["lines", f"for_{what}"], f"at_{what}")
        do("GatherElements", [f"list_{what}", f"at_{what}"], f"chosen_{what}", axis=1)
    do("Mul", ["chosen_boxes", "share"], "boxes")
    do("Identity", ["chosen_scores"], "scores_")
    fails, about = _failing("scores", limit)
    inputs = {"images": (FLOAT, [1, 3, size, size])}
    return save(path, nodes + fails, inputs, ["boxes", "scores"], numbers | about, **more)


def colours(
    path: Path,
    size: tuple[int, int] = (320, 320),
    step: int = 1,
    nothing: float = 0.25,
    light: tuple[float, float, float] = (1, 1, 1),
    unsteady: float = 0.0,
    limit: float = 1e9,
    **more: Any,
) -> Path:
    """Says of every pixel how red, green and blue it is. Its first class is nothing, which is as bright as `nothing`.

    The answer has pixels that are `step` times as wide and high, as with many real networks, and isn't finished yet.
    `light`: what each channel is multiplied by first. With 1 / 255 the network wants numbers up to 255. `unsteady`: how
    much brighter a class can seem to be, which depends on where in the picture it is. `limit`: with larger numbers in
    its picture, it fails.
    """
    fails, about = _failing("pixels", limit)
    x, y = np.meshgrid(np.arange(size[0] // step), np.arange(size[1] // step))
    nodes = [
        helper.make_node("Mul", ["images", "each"], ["picture"]),
        helper.make_node("AveragePool", ["picture"], ["mean"], kernel_shape=[step, step], strides=[step, step]),
        helper.make_node("Pad", ["mean", "in_front", "nothing"], ["exact"]),
        helper.make_node("Add", ["exact", "off"], ["all"]),
        helper.make_node("Mul", ["all", "times"], ["pixels_"]),
        *fails,
    ]
    numbers = about | {
        "in_front": np.array([0, 1, 0, 0, 0, 0, 0, 0]),
        "nothing": np.float32(nothing),
        "off": np.stack([np.sin(k + 0.7 * x + 1.3 * y) for k in range(4)])[None].astype("float32")
        * np.float32(unsteady),
        "times": np.float32(10),
        "each": np.array(light, "float32").reshape(1, 3, 1, 1),
    }
    return save(path, nodes, {"images": (FLOAT, [1, 3, size[1], size[0]])}, ["pixels"], numbers, **more)


def photo(path: Path, seed: int, size: tuple[int, int], colours: Sequence[tuple[int, int, int]]) -> list[list[int]]:
    """Rectangles side by side on a background with dark noise, one of each colour. Gives their boxes.

    Their colours should be dim. With bright ones, a network finds them in whatever way it sees the image.
    """
    rng = np.random.default_rng(seed)
    (width, height), count = size, len(colours)
    values = rng.integers(0, 40, (height, width, 3)) * rng.integers(0, 2, (height, width, 1))
    boxes = []
    for number, colour in enumerate(colours):
        wide, high = rng.integers(30, 60, 2)
        left = number * width // count + int(rng.integers(5, width // count - 70))
        top = int(rng.integers(5, height - 70))
        values[top : top + high, left : left + wide] = colour
        boxes.append([left, top, left + int(wide), top + int(high)])
    Pillow.fromarray(values.astype("uint8")).save(path)
    return boxes


def slow(path: Path, rounds: int) -> Path:
    """Finds one thing in every image, after it has multiplied large tables so many times."""

    def about(name: str, kind: int = FLOAT, shape: list[int] | None = None) -> onnx.ValueInfoProto:
        return helper.make_tensor_value_info(name, kind, shape)

    once = helper.make_graph(
        [helper.make_node("MatMul", ["table", "large"], ["next"]), helper.make_node("Identity", ["go"], ["still"])],
        "once",
        [about("number", TensorProto.INT64, []), about("go", TensorProto.BOOL, []), about("table")],
        [about("still", TensorProto.BOOL, []), about("next")],
    )
    nodes = [
        helper.make_node("Loop", ["rounds", "", "large"], ["end"], body=once),
        helper.make_node("ReduceMax", ["end"], ["most"], keepdims=0),
        helper.make_node("Mul", ["scores_", "most"], ["scores"]),
        helper.make_node("Identity", ["boxes_"], ["boxes"]),
    ]
    numbers = {
        "rounds": np.array(rounds),
        "large": np.eye(800, dtype="float32"),
        "scores_": np.full((1, 1, 1), 0.9, "float32"),
        "boxes_": np.array([[[0.2, 0.2, 0.6, 0.6]]], "float32"),
    }
    return save(path, nodes, {"images": (FLOAT, [1, 3, 64, 64])}, ["boxes", "scores"], numbers)


def colour_model(path: Path, size: tuple[int, int] = (320, 320), step: int = 1, **more: Any) -> Model:
    return model(
        colours(path, size, step),
        classes=["", "red", "green", "blue"],
        input={"width": size[0], "height": size[1]},
        output={"layout": "pixels", "scores": "pixels", "finish": "softmax"},
        **{"task": "segment", "looks_at": "tiles", "score": 0, **more},
    )


def rectangle_model(path: Path, size: int = 320, *, longest: int = 100, unsteady: float = 0.0, **more: Any) -> Model:
    return model(
        rectangles(path, size, longest, unsteady),
        classes=["red", "green", "blue"],
        input={"width": size, "height": size},
        output={"layout": "boxes", "boxes": "boxes", "scores": "scores"},
        **{"looks_at": "tiles", "score": 0.3, **more},
    )
