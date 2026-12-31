"""`@node`, and the notes you can attach to a setting."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

F = TypeVar("F", bound=Callable[..., Any])

PROGRAMS = ("opendronemap",)
#: "[method=otsu] [!value] Some text": it only counts with these settings
CONDITION = re.compile(r"\[(!?)(\w+)(?:(!?=)([^\]]*))?\] *")


def split(text: str) -> tuple[str, str]:
    """The conditions in front of a text, and the text without them."""
    end = 0
    while found := CONDITION.match(text, end):
        end = found.end()
    return text[:end].strip(), text[end:]


@dataclass(frozen=True)
class Slider:
    """`Annotated[float, Slider(0, 20, 0.1, unit="px")]`"""

    min: float
    max: float
    step: float | None = None
    unit: str | None = None


@dataclass(frozen=True)
class Number:
    """Limits and unit of a number without a slider."""

    min: float | None = None
    max: float | None = None
    step: float | None = None
    unit: str | None = None


@dataclass(frozen=True)
class Text:
    lines: int = 1


@dataclass(frozen=True)
class Column:
    """`Annotated[str, Column("objects", numbers=True)]`: a column of the input `objects` that holds numbers.

    If the node gets the tables of all items together, the user can also choose "item", which is no column of the table.
    """

    of: str
    numbers: bool = False


@dataclass(frozen=True)
class Draw:
    """`Annotated[list, Draw("points", on="image")]`: what the user draws on the image of the input `image`.

    The node gets a list of sheets, as documentation/spec/nodes.md describes it, but only those for its own image. With
    points, it runs only for images on which somebody has set some.
    """

    what: Literal["areas", "points"]
    on: str


@dataclass(frozen=True)
class Label:
    """A better name for a setting than the one of the argument."""

    text: str


class Choices:
    """Names for the options of a Literal: `Choices(otsu="Otsu", li="Li, minimum cross entropy")`"""

    def __init__(self, **labels: str) -> None:
        self.labels = labels


class Picker:
    """`Annotated[File, Picker(".tif", ".png", many=True)]`: files that the user can choose on the node."""

    def __init__(self, *endings: str, many: bool = False) -> None:
        self.endings, self.many = tuple(ending.lower() for ending in endings), many


class Models:
    """`Annotated[Model, Models("detect")]`: a model that the user chooses on the node, for one of these tasks."""

    def __init__(self, *tasks: Literal["detect", "segment"]) -> None:
        self.tasks = tasks


@dataclass(frozen=True)
class Classes:
    """`Annotated[list[str], Classes("model")]`: some of what the model of the input `model` can find."""

    of: str


@dataclass(frozen=True)
class OnCard:
    """`Annotated[float | None, Number(0, 1), OnCard("model", "score")] = None`: what the card of a model may also say.

    As long as the setting is empty, the node takes `score` from the card of the input `model`. The editor shows it.
    """

    of: str
    entry: str


class Advanced:
    """`Annotated[int, Advanced]`: shown under "More settings"."""


def node(
    *,
    id: str,
    version: str,
    name: str,
    category: str,
    device: str = "cpu",
    at_once: int = 0,
    saves: bool = False,
    passes: bool = False,
    learns: tuple[str, ...] = (),
    cite: tuple[str, ...] = (),
    method: tuple[str, ...] = (),
    program: str = "",
) -> Callable[[F], F]:
    """Make a node of a function.

    @node(id="mypack.invert", version="1.0.0", name="Invert", category="Prepare")
    def invert(ctx: Context, image: Image) -> Image:
        '''Swap dark and bright.'''
        pixels = image.read()
        return Image(pixels.max() - pixels, like=image)

    id        never changes, because workflows refer to it
    version   higher whenever the results change
    device    "gpu" if the node uses a graphics card when there is one
    at_once   how many of its tasks may run at the same time, if each of them uses all processors or much memory. Such
              nodes wait for each other, and share the processors (`ctx.threads`). 0: as many as there are workers
    saves     True if its files belong in the results folder
    passes    True if it only makes its input better. Then the nodes after it get that input as long as somebody still
              has to draw or count what the node needs
    learns    names of the inputs that decide how it works, such as counts by hand to which it fits its result. A check
              behind it that uses the same ones would say that all is well, so the editor warns of that
    cite      DOIs of the methods behind the node
    method    sentences for the methods section of a paper, such as "Images were inverted."
    program   "opendronemap" if the node talks to it. The editor says it if that isn't running, and can start it

    `cite`, `method` and `program` can depend on settings: "[method=median] Images were smoothed with a median filter
    ({size}).". See documentation/spec/nodes.md.
    """
    if not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", id):
        raise ValueError(f'The id {id!r} should look like "mypack.my_node".')
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f'The version {version!r} of {id} should look like "1.0.0".')
    if device not in ("cpu", "gpu"):
        raise ValueError(f'The device of {id} is "cpu" or "gpu".')

    if at_once < 0:
        raise ValueError(f"At least one task of {id} has to run at once.")
    when, program = split(program)
    if (program or when) and program not in PROGRAMS:
        raise ValueError(f"Nodoscope doesn't know the program {program!r} of {id}, only {', '.join(PROGRAMS)}.")

    def mark(function: F) -> F:
        function.__nodoscope__ = {  # type: ignore[attr-defined]
            "id": id, "version": version, "name": name, "category": category, "device": device, "at_once": at_once,
            "saves": saves, "passes": passes, "learns": list(learns), "cite": list(cite), "method": list(method),
            "program": program or None, "program_when": when,
        }  # fmt: skip
        return function

    return mark
