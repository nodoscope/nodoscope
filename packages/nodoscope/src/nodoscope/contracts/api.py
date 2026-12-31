"""What the server and the editor tell each other. See documentation/spec/http.md."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue

from nodoscope.contracts.artifacts import Column, Raster, Rows
from nodoscope.contracts.base import Contract, NodeName, PortName, ProgramName, WireType
from nodoscope.contracts.models import ModelCard, ModelInput
from nodoscope.contracts.nodes import NodeInfo
from nodoscope.contracts.run import Event, NodeChanged, NodeState, Problem, RunState, SystemRecord
from nodoscope.contracts.workflow import Workflow

Share = Annotated[float, Field(ge=0, le=1)]


class Refusal(Contract):
    """The body of every answer that isn't a success."""

    message: str
    hint: str = ""
    code: str = Field(description='For programs, for example "gone". They are listed in documentation/spec/http.md')


# --- nodes ---


class Library(Contract):
    categories: list[str] = Field(description="In the order in which people need them")
    nodes: list[NodeInfo]
    accepts: dict[WireType, list[WireType]] = Field(description="What can be connected to an input, by its type")
    manual: dict[str, str] = Field(
        description="Pages of the manual, and where they are below /manual/. Their names: index, node/<id>, "
        "template/<name of the workflow>, and guides such as guide/models. Empty if nobody has built it"
    )


# --- check and run ---


class FlowRequest(Contract):
    """What to look at or to run."""

    workflow: Workflow
    folder: str | None = Field(None, description="Where relative paths in the workflow start")
    only: list[str] | None = Field(None, description="Limit it to these items. The results are partial")
    continue_without: bool | list[str] = Field(
        False, description="Go on although items are missing. True, or the names of the items that the user gave up"
    )


class CheckRequest(FlowRequest):
    client: str = Field("", max_length=100, description="Any name for a page. Its newer check ends its older one")
    number: int = Field(
        0,
        ge=0,
        description="Counts the checks of a client, because one can overtake another on the way. 0 stands for the next",
    )
    after: list[str] = Field(
        [],
        description="The check, or also the run, whose results the page shows now. The most important one comes first",
    )


class CheckResult(Contract):
    results: str = Field(description="Id of the results that exist already")
    problems: list[Problem]
    nodes: list[NodeChanged]
    samples: list[str] = Field(description="Sample data that the workflow needs and that isn't on this computer")
    models: list[str] = Field(description="Models that the workflow needs and that aren't on this computer")
    computers: list[str] = Field(
        description="Other computers that hold chosen files, and that nobody has named yet. They haven't been asked"
    )
    programs: list[ProgramName] = Field(
        description="Programs that nodes need which have something to do. They may be running, or not"
    )


class RunRequest(FlowRequest):
    first: str | None = Field(None, description="The item that the user is looking at. It is ready before the others")
    quiet: bool = Field(
        False,
        description="Nobody asked for it: the page wants to show files that were chosen just now. No history keeps it",
    )


class RunInfo(Contract):
    id: str
    name: str
    state: RunState | Literal["queued"]
    created: str = Field(description="Time in UTC, ISO 8601")
    seconds: float | None = Field(None, description="Missing until it has finished")
    only: list[str] | None = None
    saved: str | None = Field(None, description="The folder with its results")
    message: str = Field("", description="Why it ended, if that wasn't the fault of a node")
    quiet: bool = Field(False, description="Nobody asked for it, so nobody needs to hear that it was done")


class RunView(Contract):
    """Everything that a client needs to show a run, for example after the page was loaded again."""

    info: RunInfo
    nodes: list[NodeChanged]
    n: int = Field(description="Number of the last event that is part of this")


# --- results ---


class ResultItem(Contract):
    """An item without its place on this computer."""

    key: str
    id: str = Field(description="Of the artifact. The same id always means the same content")
    type: WireType
    name: str
    raster: Raster | None
    rows: Rows | None
    together: int | None = Field(
        None,
        description="If it isn't about one of several items: how many of them it was made from. A map of 86 photos has "
        "86, and so has everything that is made from the map. Missing for a table with rows for each item",
    )


class Said(Contract):
    level: Literal["info", "warning"]
    text: str


class OlderResult(Contract):
    """What a node had made of an item before the last changes."""

    outputs: dict[PortName, list[ResultItem]]


class ItemResult(Contract):
    """What one node made of one item."""

    key: str
    state: NodeState
    message: str = Field("", description="Why it failed")
    hint: str = ""
    log: str = ""
    because: NodeName | None = Field(None, description="If it was skipped: the node where the trouble began")
    said: list[Said] = []
    outputs: dict[PortName, list[ResultItem]] = Field(
        {}, description="An output is empty if the node made something, but nothing of it is about this item"
    )
    older: OlderResult | None = Field(None, description="Only in a check, and only if there is no result now")


class ItemView(Contract):
    """What every node made of the item that somebody is looking at."""

    key: str = Field(description="The item. If the request didn't name one, the first. Empty as long as there is none")
    nodes: dict[NodeName, ItemResult] = Field(description="Nodes that have nothing to do with this item are missing")


class ItemList(Contract):
    """All items of a node, as two lists of the same length."""

    keys: list[str]
    states: list[NodeState]
    warnings: dict[str, list[NodeName]] = Field(description="Items with a warning, and the nodes that say one")


class SaveRequest(Contract):
    folder: str | None = Field(None, description="If it is missing: a new one, next to the workflow")
    replace: bool = Field(False, description="Replace earlier results in this folder. Other files in it stay")


class SavedResults(Contract):
    folder: str
    files: list[str]


# --- looking at results ---


class Channel(Contract):
    """The brightness of one band, so that a dim image can be shown bright. Measurements don't change."""

    name: str
    least: float
    most: float
    low: float = Field(description="Shown as black, unless the user changes it")
    high: float = Field(description="Shown as white")
    counts: list[int] = Field(description="How many pixels have which brightness, from least to most")


class ShownClass(Contract):
    """A class of objects in a label image, and how it is painted."""

    name: str
    objects: int
    colour: tuple[int, int, int] = Field(description="Red, green and blue. The same in every image with these classes")


class Pyramid(Contract):
    """An image in several sizes, cut into tiles. In level n, one pixel covers 2^n pixels of the image."""

    width: int
    height: int
    tile: int = Field(description="Width and height of a tile")
    levels: int
    colour: bool = Field(description="Red, green and blue. Otherwise one channel is shown at a time")
    gaps: bool = Field(description="Are there parts without data, such as around a map? They are transparent")
    places: list[float] | None = Field(
        None,
        description="Longitude and latitude of 17 x 17 places on a map, row by row from corner to corner. All other "
        "places are in between. Missing if nobody knows where the image is",
    )
    channels: list[Channel]
    classes: list[ShownClass] = Field(
        [],
        description="Of labels, if there are at least two. They decide the colours. Otherwise each object has its own",
    )


class RowsPage(Contract):
    total: int
    offset: int = Field(description="Place of the first of these rows, in the order that was asked for")
    columns: list[Column]
    rows: list[list[JsonValue]]
    numbers: list[int] = Field(description="Place of each row in the table. It connects a row with its outline")


# --- files on this computer ---


class Place(Contract):
    """A folder that is offered as a starting point."""

    name: str
    path: str
    kind: Literal["home", "folder", "drive", "sample", "recent"]


class FileEntry(Contract):
    name: str
    path: str
    bytes: int
    changed: float = Field(description="Seconds since 1970")


class FolderView(Contract):
    path: str
    name: str
    parents: list[Place] = Field(description="From the drive to the folder above this one")
    folders: list[Place]
    files: list[FileEntry]
    more: int = Field(description="So many files could be used as well, but the list would be too long")
    others: dict[str, int] = Field(
        description='How many files can\'t be used here, by the end of their names: ".czi". The most frequent is first'
    )
    sample: str | None = Field(
        description='If it belongs to sample data: its name in a workflow, "sample:nuclei/images"'
    )


# --- workflows ---


class OpenedWorkflow(Contract):
    workflow: Workflow
    path: str | None = Field(description="The file it is in. Missing for templates and for files dropped on the page")
    folder: str | None = Field(description="Where its relative paths start")


class Handover(Contract):
    """A workflow that a program has ready for the next page, such as one that an assistant has set up."""

    opened: OpenedWorkflow
    unsaved: bool = Field(True, description="It isn't what the file holds, or there is no file")


class SaveWorkflow(Contract):
    workflow: Workflow
    path: str
    folder: str | None = Field(None, description="Where its relative paths start now")
    replace: bool = False


class Upload(Contract):
    """A new folder for files that were dropped on the page."""

    id: str
    folder: str


class TemplateInfo(Contract):
    id: str
    name: str
    description: str
    nodes: int
    samples: list[str]
    download: int = Field(description="Bytes of its models and sample data that aren't on this computer yet")
    picture: bool = Field(description="There is a small picture of its result")


# --- sample data and models ---


class SampleInfo(Contract):
    id: str
    title: str
    about: str
    page: str
    licence: str
    cite: str
    bytes: int = Field(description="Size of the download")
    state: Literal["here", "missing", "loading", "failed"]
    done: int = Field(0, description="Bytes that are there")
    message: str = ""


class ModelInfo(Contract):
    card: ModelCard
    own: bool = Field(description="The user has added it")
    state: Literal["here", "missing", "loading", "failed"]
    done: int = Field(0, description="Bytes that are there")
    message: str = ""
    fits: bool | None = Field(
        None, description="Is there enough free memory for it now? Missing if nobody has measured it"
    )


class ProgramInfo(Contract):
    """A separate program that some nodes need, and whether it is ready, which is what `here` means."""

    id: ProgramName
    title: str
    page: str
    licence: str
    bytes: int = Field(description="Size of the download, which is needed only once")
    state: Literal["here", "missing", "loading", "failed"]
    installs: bool = Field(
        False, description="It is installed, and a node starts it. Otherwise it is a service, which has to run"
    )
    step: Literal["docker", "download", "unpack", "start", "install"] | None = Field(
        None, description="What happens now, as long as it is loading. `docker`: Docker itself starts"
    )
    done: int = Field(0, description="Bytes that are there")
    message: str = Field("", description="Why it can't be started, or why that has failed")
    get: str = Field("", description="A page with something that the user has to install first")
    startable: bool = Field(True, description="Nodoscope can try to start it")


class AddModel(Contract):
    card: ModelCard
    path: str | None = Field(
        None, description="The user's file, which is copied. Missing: get it from where the card says"
    )


# --- describing a network that somebody brings ---


class LookAtModel(Contract):
    path: str = Field(description="Of a file with a network")
    cards: list[ModelCard] = Field([], description="That the workflow brings along. One of them may be about this file")


class NetworkPort(Contract):
    """An input or output of a network, as its file describes it."""

    name: str
    kind: str = Field(description="Of its numbers, such as float32")
    shape: list[int | None] = Field(description="Missing: any size")


class ModelDraft(Contract):
    """A card, as far as the file tells. The user checks it with an image before the model is added."""

    path: str = Field(description="Of the file to add. If the network was in two files, this is a copy with everything")
    card: ModelCard
    known: bool = Field(False, description="Somebody has described this file already, so nothing had to be guessed")
    open: list[Literal["classes", "input", "looks_at"]] = Field(
        [], description="Parts of the card about which the file says nothing"
    )
    more: bool = Field(False, description="There can be more classes. The network only gives the number of each")
    maker: str = Field("", description="The program that wrote the file, if it says so and always writes it in one way")
    inputs: list[NetworkPort] = []
    outputs: list[NetworkPort] = []


class TryModel(Contract):
    """What does a network find in an image?"""

    card: ModelCard
    path: str | None = Field(None, description="Of its file. Missing: the model is on this computer already")
    file: str | None = Field(None, description="Of the image")
    artifact: str | None = Field(None, description="Instead of a file: an image that a node has made")
    part: int = Field(
        0,
        ge=0,
        description="If the network looks at parts of a larger image: which one. 0 is in the middle, and the others "
        "are spread over the image. Those without data are left out",
    )
    place: tuple[Share, Share] | None = Field(
        None, description="Instead of a number: the part around this place, from the left and from the top"
    )
    map_in_parts: bool = Field(
        False,
        description="Look at parts of an image if it is a map, or larger than any photo, whatever the card says. For "
        "as long as nobody has decided that",
    )
    search: bool = Field(False, description="First find out which brightness and order of colours the network needs")


class FoundObject(Contract):
    name: str
    score: float
    box: tuple[float, float, float, float] = Field(description="Left, top, right, bottom, as shares of the picture")
    outline: list[list[float]] = Field(description="Rings of x, y, x, y ... as shares of the picture")


class SeenPixels(Contract):
    """What a network says of every pixel. Both lists are bytes in base64, from left to right and from top to bottom."""

    width: int = Field(description="Of these lists. The picture can have more pixels")
    height: int
    kinds: str = Field(
        description="The number of the most likely class, with 16 bits each, the lower ones first. 65535: the image "
        "has no data there"
    )
    scores: str = Field(description="Its score, with 8 bits each. 255 means 1")


class SeenPart(Contract):
    number: int | None = Field(description="Missing: the user has chosen the place")
    box: tuple[float, float, float, float] = Field(description="Left, top, right, bottom, as shares of the image")


class SeenWay(Contract):
    input: ModelInput = Field(description="Only the brightness and the order of the colours differ")
    pixels: SeenPixels


class WaySearch(Contract):
    images: int = Field(description="So many were looked at, or parts of one")
    found: bool = Field(description="In at least one way, the network finds the same things in mirrored images")
    changed: bool = Field(description="Another way than that of the card is better")
    ways: list[SeenWay] = Field(
        [],
        description="What a network for pixels says of the picture in each of the usual ways, in fewer pixels. Often "
        "only a person can see which one is right",
    )


class ModelTrial(Contract):
    card: ModelCard = Field(description="With everything that this has found out")
    picture: str = Field(description="What the network has seen, as the address of an image")
    ratio: float = Field(
        description="Width by height of what the picture shows. The network may see it in another shape"
    )
    width: int = Field(description="Of the whole image, in pixels")
    height: int
    part: SeenPart | None = Field(None, description="Missing: the picture shows the whole image")
    seconds: float
    objects: list[FoundObject] = Field(
        description="At most 500, the best first, also those below the score of the card"
    )
    pixels: SeenPixels | None = Field(
        None, description="Instead of objects, if the network says of every pixel what it is"
    )
    colours: list[tuple[int, int, int]] = Field(
        [],
        description="Red, green and blue, for the first class with a name, for the second one and so on. Label images "
        "have the same ones",
    )
    said: list[Said] = []
    tried: WaySearch | None = None


# --- this computer ---


class SystemInfo(Contract):
    system: SystemRecord
    workers: int
    cache_bytes: int
    cache_limit: int
    folder: str = Field(description="Where the server was started. New files are saved here unless the user says so")


class AssistantSetup(Contract):
    """What programs with an AI assistant want to be told, so that they start `nodoscope mcp`. With whole paths of this
    computer."""

    line: str = Field(description="The command itself, as somebody types it")
    claude_code: str = Field(description="A command that adds it to Claude Code")
    codex: str = Field(description="A command that adds it to Codex")
    file: str = Field(description="JSON for the file in which many programs list their servers, such as Claude Desktop")
    lm_studio: str = Field(description="A link with which LM Studio asks the user whether to add it")


class Invitation(Contract):
    """Opens one page, once. So the key itself never appears in a list of programs or a browser history."""

    key: str
    version: str = Field(description="Of the server that is running")


class PageProblem(Contract):
    """A mistake of the page itself. It goes into the log, so that a problem report has it."""

    text: str = Field(max_length=10_000, description="What JavaScript says about it, and where it happened")


# --- what the server tells by itself ---


class Hello(Contract):
    """The first message of a connection."""

    type: Literal["hello"] = "hello"
    version: str
    pictures: str = Field(description="Part of the address of every picture. Changes when they are drawn differently")
    runs: list[RunInfo]
    current: RunView | None = Field(description="The run that is working now, or the last one")


class RunsChanged(Contract):
    type: Literal["runs"] = "runs"
    runs: list[RunInfo]


class RunNews(Contract):
    type: Literal["event"] = "event"
    event: Event


class SampleNews(Contract):
    type: Literal["sample"] = "sample"
    sample: SampleInfo


class ProgramNews(Contract):
    type: Literal["program"] = "program"
    program: ProgramInfo


class ModelNews(Contract):
    type: Literal["model"] = "model"
    model: ModelInfo


class ModelGone(Contract):
    """The user has removed one of their own models."""

    type: Literal["model_gone"] = "model_gone"
    id: str


ServerMessage = Annotated[
    Hello | RunsChanged | RunNews | SampleNews | ProgramNews | ModelNews | ModelGone, Field(discriminator="type")
]
