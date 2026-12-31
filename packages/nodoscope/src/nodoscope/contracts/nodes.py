"""How a node describes itself. `python -m nodoscope_sdk.inspect` writes this, the server and the editor read it."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from nodoscope.contracts.base import Contract, Device, NodeId, PortName, ProgramName, Sha256, Version, WireType
from nodoscope.contracts.models import ModelTask


class Picker(Contract):
    """The user can choose files on the node itself instead of connecting a wire."""

    endings: list[str] = Field(description='File name endings in lower case, for example [".tif", ".png"]')
    many: bool = Field(False, description="A folder or several files, one item each")


class Input(Contract):
    name: PortName
    label: str
    type: WireType
    all: bool = Field(False, description="The node runs once and gets every item, instead of once per item")
    several: bool = Field(
        False,
        description="Any number of wires can end here, and the node gets what each of them brings, in the order of the "
        "workflow file. Only together with `all`",
    )
    optional: bool = False
    picker: Picker | None = None
    models: list[ModelTask] = Field(
        [], description="The user can choose a model for one of these tasks on the node itself. Only for Model"
    )
    help: str = ""


class Choice(Contract):
    value: str
    label: str


class Param(Contract):
    name: PortName
    label: str
    kind: Literal["number", "whole", "text", "switch", "choice", "column", "columns", "classes", "areas", "points"]
    default: JsonValue = Field(description="null means: not set. If it isn't optional, the user has to set it")
    help: str = ""
    optional: bool = Field(False, description="null is a valid value")
    min: float | None = None
    max: float | None = None
    step: float | None = None
    unit: str | None = Field(None, description='Shown after the field, for example "px"')
    slider: bool = False
    choices: list[Choice] = []
    lines: int = Field(1, description="Height of a text field")
    of: PortName | None = Field(
        None,
        description="For column and columns: the input that has these columns. For classes, and for numbers with "
        "usual: the model. For areas and points: the image that the user draws them on",
    )
    usual: str | None = Field(
        None, description="As long as this number isn't set, this entry of the card of the model counts, such as score"
    )
    numbers: bool = Field(False, description="For column and columns: only those that hold numbers")
    advanced: bool = Field(False, description='Shown under "More settings"')


class Output(Contract):
    name: PortName
    label: str
    type: WireType
    expands: bool = Field(False, description="One item in, several items out")
    help: str = ""


class NodeInfo(Contract):
    id: NodeId
    version: Version = Field(description="Higher whenever results change. Part of the cache key")
    name: str
    category: str
    help: str
    inputs: list[Input]
    params: list[Param]
    outputs: list[Output]
    device: Device = Field("cpu", description='"gpu" means: uses a graphics card if there is one')
    at_once: int = Field(
        0,
        ge=0,
        description="So many of its tasks may run at the same time, and they share all processors. Nodes with a limit "
        "wait for each other. 0: as many as there are workers",
    )
    saves: bool = Field(False, description="Its files belong in the results folder")
    passes: bool = Field(
        False,
        description="As long as somebody still has to draw or count for it, the nodes after it get its first input of "
        "the same type, as if it were bypassed",
    )
    learns: list[PortName] = Field(
        [],
        description="Inputs that decide how it does its work, such as counts by hand. A check behind it needs other "
        "ones. Otherwise it looks too good, and the editor and the report say so",
    )
    cite: list[str] = Field(
        [], description='DOIs of the methods behind this node. With "[method=otsu]" in front, only for this setting'
    )
    method: list[str] = Field(
        [],
        description="Sentences for the methods section of a paper, with settings in braces, for example "
        '"[method=median] Images were smoothed with a median filter ({size})." See documentation/spec/nodes.md',
    )
    story: bool = Field(False, description="The node gets the story of its inputs: how they were made, and from what")
    program: ProgramName | None = Field(
        None, description="The node talks to this program, which has to run. The user starts it with a click"
    )
    program_when: str = Field(
        "", description='Only then, for example "[photos!=1]". Conditions as in front of a sentence. Empty means always'
    )
    function: str = Field(description='Where the code is: "module:function"')
    code: Sha256 = Field(description="Hash of the node's own source files. Part of the cache key")


class Catalog(Contract):
    """All nodes of one pack, as written to its nodes.json."""

    protocol: Literal[1] = 1
    pack: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: str
    sdk: str
    uses: list[str] = Field(description="Installed packages that the code imports. The server looks up their versions")
    nodes: list[NodeInfo]
