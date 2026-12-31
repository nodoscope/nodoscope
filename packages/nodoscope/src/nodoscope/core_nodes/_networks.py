"""Networks in ONNX files, and what their answers mean. The layouts are in documentation/spec/models.md."""

from __future__ import annotations

import math
import os
import re
from types import ModuleType
from typing import Any, NamedTuple

import cv2
import numpy as np
import shapely

from nodoscope.core_nodes._one_file import has_all_numbers
from nodoscope.core_nodes._outlines import outlines
from nodoscope_sdk import Context, Model, NodeError

NUMBERS = {"float": "float32", "float16": "float16", "double": "float64", "uint8": "uint8"}  # that an input can take
MANY = 0.9  # so much of what a network can find at once is suspicious: there may be more
LIMITS = 100  # lists of finished objects end at a round number of them


def _library() -> ModuleType:
    """ONNX Runtime. It would tell its makers how it is used, unless this is set before it is loaded."""
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    import onnxruntime

    onnxruntime.disable_telemetry_events()
    return onnxruntime


class NotNumbers(NodeError):
    """A network has failed. Nobody knows what is in this picture, so it mustn't look as if nothing was there."""

    def __init__(self, name: str) -> None:
        super().__init__(
            f"{name} has failed: for at least one part of the image, its answer isn't made of numbers.",
            hint="Something went wrong when this network was trained or exported. Export it again, or choose another.",
        )


class Network:
    """A network that is ready to work. It stays in memory for the next image."""

    def __init__(self, ctx: Context, model: Model) -> None:
        self._name, self._wants = model.name, model.card["input"]
        self._session = opened(ctx, model)
        inputs = {each.name: each for each in self._session.get_inputs()}
        self._main = self._wants["name"] or next(iter(inputs), "")
        if self._main not in inputs:
            raise self._differs(f'an input "{self._main}"', inputs)
        self._last = self._channels_last(inputs[self._main].shape)
        self._kinds = {name: self._numbers(each.type, name) for name, each in inputs.items() if name == self._main}
        for name, each in inputs.items():
            if name != self._main:
                self._kinds[name] = self._size_wanted(name, each)
        self.takes = self._kinds[self._main]  # what kind of numbers its image has
        self.outputs = [each.name for each in self._session.get_outputs()]

    def __call__(self, picture: np.ndarray, names: list[str]) -> list[np.ndarray]:
        """The outputs with these names, for one picture: channels x rows x columns."""
        for name in names:
            if name not in self.outputs:
                raise self._differs(f'an output "{name}"', self.outputs)
        picture = picture.transpose(1, 2, 0) if self._last else picture
        kind = self._kinds[self._main]
        picture = np.rint(picture) if kind == "uint8" else picture
        size = [[self._wants["width"], self._wants["height"]]]
        feeds = {name: np.array(size, wanted) for name, wanted in self._kinds.items() if name != self._main}
        feeds[self._main] = np.ascontiguousarray(picture[None], kind)
        try:
            return self._session.run(names, feeds)
        except Exception as error:
            size = f"{self._wants['width']} x {self._wants['height']}"
            raise NodeError(
                f"The network of {self._name} doesn't work with an image of {size} pixels: {_reason(error)}",
                hint="Its card may say something wrong about its input.",
            ) from error

    def _channels_last(self, shape: list[Any]) -> bool:
        """Does the input fit to the card? And are the channels at the end, as in networks from Keras?"""
        wide, high, channels = self._wants["width"], self._wants["height"], len(self._wants["channels"])
        if len(shape) != 4:
            raise self._wrong(f"an input with {len(shape)} dimensions instead of 4")
        if isinstance(shape[0], int) and shape[0] > 1:
            raise NodeError(
                f"The network of {self._name} always looks at {shape[0]} images together.",
                hint="Export it again for one image at a time.",
            )
        last = shape[3] == channels and shape[1] != channels
        found = [shape[3], shape[1], shape[2]] if last else shape[1:]
        if any(
            isinstance(size, int) and size != wanted for size, wanted in zip(found, (channels, high, wide), strict=True)
        ):
            has = " x ".join(str(size) if isinstance(size, int) else "any" for size in (found[2], found[1]))
            raise self._wrong(f"an input of {has} pixels and {found[0]} channels, not {wide} x {high} and {channels}")
        return last

    def _numbers(self, kind: str, name: str) -> str:
        inner = kind.removeprefix("tensor(").removesuffix(")")
        if inner not in NUMBERS:
            raise self._wrong(f'an input "{name}" for {inner}, not for an image')
        return NUMBERS[inner]

    def _size_wanted(self, name: str, about: Any) -> str:
        """Some networks want to know how large the image is, so that their boxes are in its pixels."""
        inner = about.type.removeprefix("tensor(").removesuffix(")")
        if len(about.shape) != 2 or about.shape[1] not in (2, None) or inner not in ("int64", "int32", "float"):
            raise NodeError(
                f'The network of {self._name} has an input "{name}", and nobody knows what it needs there.',
                hint="Only networks that need nothing but an image can be used.",
            )
        return "float32" if inner == "float" else inner

    def _differs(self, what: str, has: Any) -> NodeError:
        return NodeError(
            f"The card of {self._name} names {what}, but the file doesn't have it.",
            hint=f"It has {', '.join(has) or 'none'}. Correct the card.",
        )

    def _wrong(self, what: str) -> NodeError:
        return NodeError(
            f"The network of {self._name} has {what}.", hint="Its card doesn't fit to the file. Correct it."
        )


def opened(ctx: Context, model: Model) -> Any:
    """The session of ONNX Runtime. Loading takes half a second, so it is kept for a while."""
    return ctx.keep(("network", model.card["file"]["sha256"]), lambda: _load(model, ctx.threads))


def _load(model: Model, threads: int) -> Any:
    whole = has_all_numbers(model.path)
    if not whole:  # ONNX Runtime isn't asked, because it might open the files that this one names
        raise _useless(model.name, "PROTOBUF" if whole is None else "External data")
    library = _library()
    options = library.SessionOptions()
    options.intra_op_num_threads = threads
    options.log_severity_level = 4  # its errors come as exceptions, and nobody can use its warnings
    # Otherwise it keeps twice as much memory as it needs, also between the images, and is hardly faster.
    options.enable_cpu_mem_arena = False
    # Threads that wait would keep the processors busy, which others need to read the next part of the image.
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    try:
        return library.InferenceSession(str(model.path), options, providers=["CPUExecutionProvider"])
    except Exception as error:
        raise _useless(model.name, str(error)) from error


def _useless(name: str, reason: str) -> NodeError:
    """What ONNX Runtime says about a file that it can't load, in plain words."""
    if "External data" in reason:
        return NodeError(
            f"The numbers of {name} are in a second file, which isn't here.", hint="Export the network as one file."
        )
    if "opset version" in reason or "IR version" in reason:
        return NodeError(
            f"{name} was made for a newer version of ONNX than this program knows.",
            hint="Export it again with an older one, for example with opset 17.",
        )
    if found := re.search(r"([\w.]+:\w+)\([-\d]+\) is not a registered|No Op registered for (\w+)", reason):
        return NodeError(
            f"{name} uses a calculation that doesn't belong to ONNX: {found[1] or found[2]}.",
            hint="Export it again without operations of your own.",
        )
    if "PROTOBUF" in reason or "No graph was found" in reason:
        return NodeError(f"The file of {name} isn't an ONNX file, or it is damaged.")
    return NodeError(f"The file of {name} can't be used: {_reason(reason)}")


def _reason(error: object) -> str:
    """The first line that says something, without the places in the source code of ONNX Runtime."""
    line = str(error).strip().split("\n")[0]
    line = re.sub(r"^\[ONNXRuntimeError\] : \d+ : \w+ : (Load model from .* failed:)?", "", line)
    return re.sub(r"\S*onnxruntime\S*:\d+ \S+ ", "", line)[:300]


def wanted(model: Model, kinds: list[str] | None) -> list[str]:
    """The classes that the user has chosen, or all of them. Those without a name are nothing."""
    if unknown := [name for name in kinds or [] if name not in model.classes]:
        raise NodeError(f"{model.name} doesn't know {', '.join(unknown)}.", hint="Choose again what it should find.")
    return [name for name in model.classes if name and (not kinds or name in kinds)]


# --- networks that find objects ---


class Found(NamedTuple):
    """Objects in a picture, in its pixels."""

    boxes: np.ndarray  # N x 4: left, top, right, bottom
    kinds: np.ndarray  # numbers of their classes
    scores: np.ndarray  # from 0 to 1
    shapes: np.ndarray | None  # outlines, if the network gives them

    def where(self, chosen: np.ndarray) -> Found:
        return Found(*(None if column is None else column[chosen] for column in self))


class Detector:
    """A network, what its card says about its answers, and what the user wants to know."""

    def __init__(
        self,
        network: Network,
        model: Model,
        kinds: list[str],
        score: float,
        overlap: float | None,
        least: float | None = None,
    ) -> None:
        """`kinds`: only these classes, or all of them. `overlap`: from how much on two boxes are the same object.

        `least`: it also gives those objects that have a lower score than `score`, down to this one.
        """
        self._network, self._name = network, model.name
        self._input, self._output = model.card["input"], model.card["output"]
        self._largest = model.card.get("largest") or math.inf
        self._classes, names = model.classes, wanted(model, kinds)
        self._wanted = np.array([at for at, name in enumerate(self._classes) if name in names])
        self._score, self._least, self.overlap = score, score if least is None else least, overlap
        #: How many objects it can find in one picture, if it was about to reach that number. Otherwise 0
        self.full = 0

    def __call__(self, picture: np.ndarray) -> Found:
        about, layout = self._output, self._output["layout"]
        names = [name for name in (about[part] for part in ("boxes", "scores", "labels", "masks")) if name]
        answers = dict(zip(names, self._network(picture, names), strict=True))
        masks = answers[about["masks"]] if about["masks"] else None
        boxes, kinds, scores, mixes = getattr(self, f"_{layout}")(answers, masks)
        sure, numbers = scores >= self._score, np.isfinite(boxes).all(axis=1)
        if np.isnan(scores).any() or not numbers[sure].all():
            raise NotNumbers(self._name)
        rows = np.flatnonzero((scores >= self._least) & numbers)
        limited = layout == "boxes" or (layout == "list" and len(boxes) >= LIMITS and len(boxes) % LIMITS == 0)
        most, used = len(boxes), np.count_nonzero(sure)
        boxes = self._in_pixels(boxes[rows].astype("float64"))
        kinds, scores = kinds[rows], scores[rows].astype("float64")
        known = np.flatnonzero((boxes[:, 2:] - boxes[:, :2]).max(axis=1, initial=0) <= self._largest)
        rows, boxes, kinds, scores = rows[known], boxes[known], kinds[known], scores[known]
        if self.overlap is not None:
            best = without_doubles(boxes, kinds, scores, self.overlap)
            rows, boxes, kinds, scores = rows[best], boxes[best], kinds[best], scores[best]
        left = np.count_nonzero(scores >= self._score)
        if limited and used >= MANY * most and left >= used / 2:  # otherwise most of them are doubles
            self.full = most
        shapes = None if masks is None else self._shapes(masks, rows, mixes, boxes)
        return Found(boxes, kinds, scores, shapes)

    # --- the layouts. Each gives boxes, classes, scores, and numbers to mix an outline ---

    def _boxes(self, answers: dict[str, np.ndarray], masks: np.ndarray | None) -> tuple:
        boxes = self._lines(answers[self._output["boxes"]], 4, "boxes")
        scores = self._lines(answers[self._output["scores"]], len(self._classes), "scores")
        if len(boxes) != len(scores):
            raise self._confused(f"{len(boxes)} boxes, but scores for {len(scores)}")
        return boxes, *self._best(self._finished(scores)), None

    def _table(self, answers: dict[str, np.ndarray], masks: np.ndarray | None) -> tuple:
        shapes, sure = 0 if masks is None else masks.shape[-3], int(self._output["certainty"])
        table = self._lines(answers[self._output["boxes"]], 4 + sure + len(self._classes) + shapes, "candidates")
        scores = self._finished(table[:, 4 + sure : 4 + sure + len(self._classes)])
        if sure:
            certain = table[:, 4:5]
            scores = scores * (certain if self._output["finish"] == "none" else finished(certain, "sigmoid"))
        return table[:, :4], *self._best(scores), table[:, table.shape[1] - shapes :]

    def _list(self, answers: dict[str, np.ndarray], masks: np.ndarray | None) -> tuple:
        mixes = None
        if self._output["scores"]:
            boxes = self._lines(answers[self._output["boxes"]], 4, "boxes")
            scores = answers[self._output["scores"]].ravel()
            labels = answers[self._output["labels"]].ravel() if self._output["labels"] else np.zeros(len(scores))
            if not len(boxes) == len(scores) == len(labels):
                raise self._confused(f"{len(boxes)} boxes, {len(scores)} scores and {len(labels)} classes")
        else:
            table = answers[self._output["boxes"]]
            more = table.shape[-1] - 6 if masks is not None and masks.shape[-3] == table.shape[-1] - 6 else 0
            table = self._lines(table, 6 + more, "objects")
            boxes, scores, labels = table[:, :4], table[:, 4], table[:, 5]
            mixes = table[:, 6:] if more else None
        scores = finished(scores, self._output["finish"])
        there = scores >= self._score
        if not np.isfinite(labels[there]).all():
            raise NotNumbers(self._name)
        labels = np.nan_to_num(labels, nan=-1).astype("int64")  # some lists are filled up with lines without numbers
        if there.any() and not 0 <= labels[there].min() <= labels[there].max() < len(self._classes):
            raise NodeError(
                f"{self._name} has found something with the number {labels[there].max()}, but its card has only "
                f"{len(self._classes)} classes.",
                hint="Correct the list of classes. The first one has the number 0.",
            )
        return boxes, labels, np.where(np.isin(labels, self._wanted), scores, -1), mixes

    def _lines(self, values: np.ndarray, columns: int, what: str) -> np.ndarray:
        """Lines x columns, also if the file has them the other way round."""
        found = values[0] if values.ndim == 3 and len(values) == 1 else values
        if columns == 1 and found.size == max(found.shape, default=0):
            return found.reshape(-1, 1)
        if found.ndim == 2 and found.shape[0] == columns != found.shape[1]:
            return found.T
        if found.ndim != 2 or found.shape[1] != columns:
            raise self._confused(f"{' x '.join(map(str, values.shape))} numbers for the {what}, not {columns} for each")
        return found

    def _finished(self, scores: np.ndarray) -> np.ndarray:
        if self._output["finish"] == "softmax":
            scores = np.exp(scores - scores.max(axis=1, keepdims=True))
            return scores / scores.sum(axis=1, keepdims=True)
        return finished(scores, self._output["finish"])

    def _best(self, scores: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """A candidate is one object, so only its best class counts, among those that the user wants."""
        chosen = scores[:, self._wanted]
        at = chosen.argmax(axis=1) if len(chosen) else np.zeros(0, "int64")
        return self._wanted[at], chosen[np.arange(len(at)), at]

    def _in_pixels(self, boxes: np.ndarray) -> np.ndarray:
        if self._output["corners"] == "centre":
            middle, half = boxes[:, :2], boxes[:, 2:] / 2
            boxes = np.concatenate([middle - half, middle + half], axis=1)
        if self._output["unit"] == "share":
            boxes = boxes * np.tile([self._input["width"], self._input["height"]], 2)
        return boxes

    # --- outlines ---

    def _shapes(self, masks: np.ndarray, rows: np.ndarray, mixes: np.ndarray | None, boxes: np.ndarray) -> np.ndarray:
        """The outline of each object inside of its box, along the pixels of the picture."""
        size, level = (self._input["width"], self._input["height"]), 0.0
        if mixes is not None:
            basic = masks.reshape(-1, *masks.shape[-3:])[0]
            chosen = np.tensordot(mixes[rows].astype("float32"), basic.astype("float32"), axes=1)
        else:
            chosen = masks.reshape(-1, *masks.shape[-2:])[rows].astype("float32")
            level = 0.5 if self._output["finish"] == "none" else 0.0
        shapes = shapely.box(*boxes.T)  # if there is no pixel inside
        begin = np.clip(np.floor(boxes[:, :2]), 0, size).astype("int64")
        end = np.clip(np.ceil(boxes[:, 2:]), 0, size).astype("int64")
        for number, ((left, top), (right, bottom)) in enumerate(zip(begin, end, strict=True)):
            inside = cv2.resize(chosen[number], size, interpolation=cv2.INTER_LINEAR)[top:bottom, left:right] > level
            if inside.any():
                pieces = shapely.transform(outlines(inside)[1], lambda points, by=(left, top): points + by)
                shapes[number] = pieces[0] if len(pieces) == 1 else shapely.multipolygons(pieces)
        return shapes

    def _confused(self, what: str) -> NodeError:
        return NodeError(
            f"The network of {self._name} gives {what}.",
            hint=f"Its card doesn't fit to the file. It names {len(self._classes)} classes. If the network also has "
            "one for the background, add an empty name for it.",
        )


def finished(values: np.ndarray, how: str) -> np.ndarray:
    """Scores from 0 to 1, if each class stands for itself."""
    return 1 / (1 + np.exp(-np.clip(values.astype("float32"), -80, 80))) if how == "sigmoid" else values


def shared(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    """How much of their joint area two boxes have in common, from 0 to 1. For lines of boxes."""
    low, high = np.maximum(one[..., :2], other[..., :2]), np.minimum(one[..., 2:], other[..., 2:])
    both = np.prod(np.clip(high - low, 0, None), axis=-1)
    areas = [np.prod(np.clip(boxes[..., 2:] - boxes[..., :2], 0, None), axis=-1) for boxes in (one, other)]
    return both / np.maximum(areas[0] + areas[1] - both, 1e-9)


def without_doubles(boxes: np.ndarray, kinds: np.ndarray, scores: np.ndarray, most: float) -> np.ndarray:
    """The numbers of the best boxes. A box goes if a better one of its class shares more than `most` with it."""
    order, best = np.argsort(-scores, kind="stable"), []
    while len(order):
        first, rest = order[0], order[1:]
        best.append(first)
        order = rest[(kinds[rest] != kinds[first]) | (shared(boxes[first], boxes[rest]) <= most)]
    return np.array(best, "int64")
