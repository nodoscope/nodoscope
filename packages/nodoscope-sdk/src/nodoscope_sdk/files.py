"""Files that aren't images or tables: exports, reports, and whatever the user picks."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Generic, TypeVar

from nodoscope_sdk.context import current

T = TypeVar("T")
LONGEST = 120  # characters of a file name, because Windows limits the whole path to 260


def plain_name(name: str) -> str:
    """A file name that works on Windows, macOS and Linux, without folders and not too long."""
    plain = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().rstrip(".")
    if not plain.strip("_"):
        raise ValueError(f"{name!r} can't be a file name.")
    if re.match(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", plain, re.IGNORECASE):  # Windows keeps these for devices
        plain = "_" + plain
    if len(plain) > LONGEST:
        start, dot, ending = plain.rpartition(".")
        ending = dot + ending if start and len(ending) < 20 else ""
        code = hashlib.sha256(plain.encode()).hexdigest()[:8]
        plain = f"{plain[: LONGEST - len(ending) - 9]}_{code}{ending}"
    return plain


class File:
    wire = "File"

    def __init__(self, path: str | Path, name: str = "") -> None:
        self.path = Path(path)
        self.name = name or self.path.name

    @classmethod
    def new(cls, name: str) -> File:
        """A place for a new file. Write to `file.path`, then return the file.

        file = File.new(f"{ctx.key}.csv")
        file.path.write_text("...")

        Characters that a file name can't have on every system become "_", so the name of an item is always possible.
        """
        folder = current().folder / "files"
        folder.mkdir(exist_ok=True)
        return cls(folder / plain_name(name))

    @property
    def stem(self) -> str:
        return Path(self.name).stem

    def __repr__(self) -> str:
        return f"<{self.wire} {self.name!r}>"


class Model(File):
    """A trained network. `model.path` is its ONNX file, and `model.card` says what it needs and what it finds.

    The card is described in documentation/spec/models.md. For now, models come only from the user: they choose one on
    the node.
    """

    wire = "Model"

    def __init__(self, path: str | Path, card: Mapping[str, Any]) -> None:
        super().__init__(path, card["name"])
        self.card = card

    @property
    def classes(self) -> list[str]:
        """What it can find, in the order of the network. An empty name isn't a result."""
        return list(self.card["classes"])


class Collection(Mapping[str, T], Generic[T]):
    """Every item of an input, by key and in order. `for key, image in images.items(): ...`"""

    def __init__(self, items: Mapping[str, Any]) -> None:
        self._items = dict(items)

    def __getitem__(self, key: str) -> T:
        value = self._items[key]
        if callable(value):  # opened when it is needed
            value = self._items[key] = value()
        return value

    def __iter__(self) -> Iterator[str]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)


class Wire(Collection[T]):
    """What one of several wires brings. It is a Collection that knows where it comes from.

    `title` is the name of that node, and `label` the name of its output, if it has more than one.
    """

    def __init__(self, items: Mapping[str, Any], node: str, output: str, title: str, label: str = "") -> None:
        super().__init__(items)
        self.node, self.output, self.title, self.label = node, output, title, label


class Several(Sequence[Wire[T]], Generic[T]):
    """An input at which any number of wires can end, in the order of the workflow file.

    def report(ctx: Context, tables: Several[Table]) -> File:
        for wire in tables:
            print(wire.title)  # the name of the node where it begins
            for key, table in wire.items(): ...
    """

    def __init__(self, wires: Sequence[Wire[T]]) -> None:
        self._wires = list(wires)

    def __getitem__(self, number: Any) -> Any:
        return self._wires[number]

    def __len__(self) -> int:
        return len(self._wires)


class Expand(Generic[T]):
    """Return type of a node that turns one item into several.

    def cut(ctx: Context, image: Image) -> Expand[Image]:
        for tile in image.tiles(512):
            yield f"{tile.left}_{tile.top}", Image(image.read(tile), like=image.info.part(*tile.window))
    """
