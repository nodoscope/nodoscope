"""What a report consists of. _page.py makes a web page of it, and _pdf.py a PDF, so both say the same."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Heading:
    text: str
    level: int = 1  # 1: a part of the report, 2: something in it


@dataclass(frozen=True)
class Text:
    text: str  # an empty line begins a new paragraph
    soft: bool = False  # less important


@dataclass(frozen=True)
class Box:
    """Something that nobody should miss."""

    title: str
    text: str
    warns: bool


@dataclass(frozen=True)
class Numbers:
    """The most important results, large. `title` says where they come from, if there are several of these."""

    entries: Sequence[tuple[str, str]]  # what it is, and the number with its unit, such as "356 µm²"
    title: str = ""

    def parts(self) -> list[tuple[str, str, str]]:
        """The unit on its own, because it can be smaller than the number."""
        return [(name, *value.partition(" ")[::2]) for name, value in self.entries]


@dataclass(frozen=True)
class Column:
    title: str
    cells: Sequence[str]
    number: bool = False


@dataclass(frozen=True)
class Grid:
    columns: Sequence[Column]
    about: str  # for people who can't see it
    note: str = ""


@dataclass(frozen=True)
class Picture:
    path: Path
    about: str  # for people who can't see it
    caption: str
    width: float  # millimetres
    height: float


@dataclass(frozen=True)
class Pictures:
    pictures: Sequence[Picture]
    note: str = ""


@dataclass(frozen=True)
class Listing:
    """Names, and what there is to say about each of them."""

    entries: Sequence[tuple[str, Sequence[str]]]


@dataclass(frozen=True)
class References:
    entries: Sequence[tuple[str, str]]  # a text and an address, numbered from 1

    def parts(self) -> list[list[tuple[str, bool]]]:
        """The words of each, and which of them are links: only those to the web, never javascript: and the like."""
        found = []
        for text, address in self.entries:
            words = re.split(r"(https://[^\s<>\"]*[\w/])", text)
            each = [(part, number % 2 == 1) for number, part in enumerate(words)]
            each += [(" " if text and address else "", False), (address, address.startswith("https://"))]
            found.append([(part, link) for part, link in each if part])
        return found


@dataclass(frozen=True)
class Details:
    """What only some readers want to know. It is folded on the page, and in small letters on paper."""

    title: str
    blocks: Sequence[Block]


Block = Heading | Text | Box | Numbers | Grid | Pictures | Listing | References | Details


@dataclass(frozen=True)
class Document:
    title: str
    about: str  # a line below the title
    blocks: Sequence[Block]
    made: float  # seconds since 1970
