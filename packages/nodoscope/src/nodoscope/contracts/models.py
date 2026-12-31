"""A model: a file with a trained network, and a card that says what it needs, what it finds, and who may use it.

See documentation/spec/models.md.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from nodoscope.contracts.base import Contract, LengthUnit, Sha256

#: detect: finds objects. segment: says of every pixel what it is.
type ModelTask = Literal["detect", "segment"]
ModelId = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]
#: Which layouts of answers belong to a task.
LAYOUTS = {"detect": ("boxes", "table", "list"), "segment": ("pixels",)}
#: What a layout can't do without.
NEEDED = {"boxes": ("boxes", "scores"), "table": ("boxes",), "list": ("boxes",), "pixels": ("scores",)}


class ModelFile(Contract):
    name: str = Field("model.onnx", pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}\.onnx$")
    sha256: Sha256
    bytes: int = Field(gt=0, lt=2**31, description="No ONNX file can be larger")
    url: str | None = Field(
        None,
        pattern=r"^https://[A-Za-z0-9.-]+(:\d+)?(/[!-\[\]-~]*)?$",
        description="Where it can be downloaded. Missing if the user brought it",
    )


class ModelInput(Contract):
    """What the network gets: images as decimals, N x channels x height x width."""

    name: str = Field("", description="Of this input in the file. Empty: the first one")
    width: int = Field(gt=0, le=8192, description="In pixels")
    height: int = Field(gt=0, le=8192)
    channels: list[str] = Field(
        ["red", "green", "blue"],
        min_length=1,
        max_length=32,
        description='In this order. "grey" is the brightness, or the channel that the user has chosen',
    )
    white: float = Field(1, gt=0, description="What the largest value of an 8-bit image becomes, for example 1 or 255")
    mean: list[float] = Field([], description="Then this is taken away from each channel")
    sd: list[float] = Field([], description="And each channel is divided by this")
    fit: Literal["stretch", "pad"] = Field(
        "stretch",
        description="If the whole image is shown and has another shape: stretch it, or keep its shape and pad the rest",
    )
    fill: float | None = Field(
        None, ge=0, le=1, description="Brightness of what is filled, from 0 to 1. Missing: the mean colour of the image"
    )
    resample: Literal["smooth", "linear"] = Field(
        "smooth",
        description="How an image is made smaller. smooth: a new pixel is a mean of all that it covers. "
        "linear: only of the four in its middle",
    )

    @model_validator(mode="after")
    def _one_for_each_channel(self) -> Self:
        for name in ("mean", "sd"):
            if len(getattr(self, name)) not in (0, len(self.channels)):
                raise ValueError(f"{name} needs one number for each channel")
        if 0 in self.sd:
            raise ValueError("sd can't be 0")
        return self


class ModelOutput(Contract):
    """Where the answers are. The names are those of the outputs in the file."""

    layout: Literal["boxes", "table", "list", "pixels"] = Field(
        description="boxes: candidates in two outputs, K x 4 and K x classes. table: candidates in one output, with "
        "the box and the scores next to each other. list: finished objects. pixels: classes x height x width, or the "
        "number of the class for each pixel"
    )
    boxes: str = Field("", description="Output with the boxes. A table, and a list in one piece, have only this one")
    scores: str = Field("", description="Output with the scores")
    labels: str = Field("", description="list: output with the numbers of the classes")
    masks: str = Field(
        "",
        description="Output with the outlines. If the lines of a table or list have more numbers than they need, these "
        "say how to mix each outline from the basic shapes in here. Otherwise it holds one picture for each candidate",
    )
    corners: Literal["ltrb", "centre"] = Field(
        "ltrb", description="ltrb: left, top, right, bottom. centre: x and y of the middle, width, height"
    )
    unit: Literal["share", "px"] = Field(
        "share", description="share: the width and height of the input are 1. px: pixels of the input"
    )
    finish: Literal["none", "sigmoid", "softmax"] = Field(
        "none",
        description="What is left to do, so that scores go from 0 to 1. sigmoid: each class for itself. softmax: all "
        "classes together, because only one can be true. One of them is usually the background",
    )
    certainty: bool = Field(
        False,
        description="table: a fifth number says how certain it is that there is anything. Scores are multiplied by it",
    )


class ModelCard(Contract):
    nodoscope_model: Literal[1] = Field(1, description="Number of this format")
    id: ModelId = Field(description="Workflows refer to it. A model with another file gets another id")
    name: str = Field(min_length=1, max_length=80)
    about: str = Field("", max_length=1000, description="What it finds, and in which images")
    task: ModelTask
    file: ModelFile
    classes: list[str] = Field(
        min_length=1,
        max_length=10_000,
        description="In the order of the network. An empty name stands for something that isn't a result, such as the "
        "background",
    )
    input: ModelInput
    output: ModelOutput

    looks_at: Literal["image", "tiles"] = Field(
        "tiles",
        description="How the images were made with which it was trained. image: whole ones, as small as the input. "
        "tiles: parts of larger ones",
    )
    pixel_size: float | None = Field(
        None,
        gt=0,
        description="tiles: how large their pixels were on the ground or in the sample, in metres. Every image gets "
        "pixels of this size",
    )
    coarsest: float | None = Field(
        None,
        gt=0,
        description="tiles: the largest pixels, in metres, with which it is as good as with pixel_size. An image with "
        "larger ones is used too, but the node says that small objects will be missing",
    )
    unit: LengthUnit = Field("cm", description="In which people want to read the pixel size")
    score: float = Field(
        0.5,
        ge=0,
        lt=1,
        description="Objects or pixels with a lower score don't count, unless the user says so. 0: the most likely "
        "class of a pixel always counts",
    )
    overlap: float | None = Field(
        None,
        gt=0,
        lt=1,
        description="If two boxes of a class share more than this of their joint area, only the better one counts. "
        "Missing: the network takes care of that",
    )
    largest: int | None = Field(
        None,
        gt=0,
        description="A box with a longer side than this, in pixels of the input, doesn't count, because no object from "
        "which it has learned was so large. Missing: all of them count",
    )

    licence: str = Field("", description="Of the file. An SPDX name where there is one")
    commercial: Literal["yes", "unclear", "no"] = Field("unclear", description="May it be used for commercial work?")
    licence_note: str = ""
    trained_on: str = ""
    accuracy: str = Field("", description="Always with the name of the data, and who measured it")
    page: str = Field("", pattern=r"^(https://\S+)?$")
    cite: list[str] = Field([], description="DOIs")
    memory_mb: int | None = Field(
        None, gt=0, description="What it needs while it works, measured without a graphics card"
    )
    seconds: float | None = Field(None, gt=0, description="For one tile, on a laptop with 8 cores")

    @model_validator(mode="after")
    def _makes_sense(self) -> Self:
        if self.output.layout not in LAYOUTS[self.task]:
            raise ValueError(f'the layout "{self.output.layout}" doesn\'t belong to the task "{self.task}"')
        for name in NEEDED[self.output.layout]:
            if not getattr(self.output, name):
                raise ValueError(f'the layout "{self.output.layout}" needs the name of the output with the {name}')
        named = [name for name in self.classes if name]
        if not named:
            raise ValueError("at least one class needs a name")
        if len(set(named)) < len(named):
            raise ValueError("every class needs a name of its own")
        if self.coarsest and self.coarsest < (self.pixel_size or math.inf):
            raise ValueError("coarsest needs a pixel_size that isn't larger")
        return self

    @property
    def fingerprint(self) -> str:
        """Changes with everything that can change a result, but not with what is only written for people."""
        own = {"file": self.file.sha256}
        what = {"task", "classes", "input", "output", "looks_at", "pixel_size", "score", "overlap", "largest"}
        parts = self.model_dump(mode="json", include=what)
        return hashlib.sha256(json.dumps(own | parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
