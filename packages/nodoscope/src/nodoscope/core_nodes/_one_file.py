"""Networks in two files: what they calculate, and next to it the numbers. This makes one file of them.

PyTorch writes two files, unless somebody asks for one. An ONNX file is a message in the format of Protocol Buffers,
which means fields with a number, a kind and a length. Only the fields that lead to the numbers of a network are read
here. All others are copied as they are, so the same two files always give the same third one, whatever version of a
library somebody has. That matters, because workflows know a model by the hash of its file.
"""

from __future__ import annotations

import mmap
from collections.abc import Iterator
from pathlib import Path

from nodoscope_sdk import NodeError

#: In which fields there can be numbers, as in https://github.com/onnx/onnx/blob/main/onnx/onnx.proto
INSIDE = {
    "model": {7: "graph", 25: "function"},
    "graph": {1: "node", 5: "numbers", 15: "sparse"},
    "function": {7: "node", 11: "attribute"},
    "node": {5: "attribute"},
    "attribute": {5: "numbers", 6: "graph", 10: "numbers", 11: "graph", 22: "sparse", 23: "sparse"},
    "sparse": {1: "numbers", 2: "numbers"},
}
HERE, ELSEWHERE, WHICH = 9, 13, 14  # of numbers: themselves, the place where they are, and which of both is true
LARGEST = 2**31 - 1  # bytes that fit into one ONNX file


def in_one_file(path: Path, folder: Path) -> Path:
    """The file itself, or a copy in `folder` that also has the numbers from the other files next to it."""
    try:
        pieces = _Files(path).changed(_content(path), "model")
    except (ValueError, IndexError, RecursionError):  # not an ONNX file. Whoever opens it says that in plain words
        return path
    if pieces is None:
        return path
    if sum(map(len, pieces)) > LARGEST:
        raise NodeError(f"{path.name} is too large.", hint="Nodoscope can use networks with up to 2 GB.")
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / path.name).open("wb") as stream:
        for piece in pieces:
            stream.write(piece)
    return folder / path.name


def has_all_numbers(path: Path) -> bool | None:
    """No, if it names other files. Those could be anywhere. None: this isn't an ONNX file."""
    try:
        return not _names_others(_content(path), "model")
    except (ValueError, IndexError, RecursionError):  # not handed on, because it would keep the file open on Windows
        return None


def _names_others(message: memoryview, kind: str) -> bool:
    for field, _, content, end in _fields(message):
        if kind == "numbers":
            if field == ELSEWHERE or (field == WHICH and _number(message, content)[0] == 1):
                return True
        elif (inner := INSIDE[kind].get(field)) and _names_others(message[content:end], inner):
            return True
    return False


def _content(path: Path) -> memoryview:
    """Without reading it. It may be large, and most of it doesn't matter."""
    with path.open("rb") as stream:
        return memoryview(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))


class _Files:
    """A network, and the files next to it."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._others: dict[str, memoryview] = {}

    def changed(self, message: memoryview, kind: str) -> list[memoryview | bytes] | None:
        """The parts of a message that has all its numbers. None: it has them already."""
        if kind == "numbers":
            return self._numbers(message)
        pieces: list[memoryview | bytes] = []
        copied = 0
        for field, begin, content, end in _fields(message):
            inner = INSIDE[kind].get(field)
            new = self.changed(message[content:end], inner) if inner else None
            if new is not None:
                pieces += [message[copied:begin], _head(field, sum(map(len, new))), *new]
                copied = end
        return [*pieces, message[copied:]] if pieces else None

    def _numbers(self, message: memoryview) -> list[memoryview | bytes] | None:
        place: dict[str, str] = {}
        kept: list[memoryview | bytes] = []
        elsewhere = False
        for field, begin, content, end in _fields(message):
            if field == ELSEWHERE:
                entry = {
                    part: bytes(message[content:end][start:stop])
                    for part, _, start, stop in _fields(message[content:end])
                }
                place[entry.get(1, b"").decode()] = entry.get(2, b"").decode()
            elif field == WHICH:
                elsewhere = _number(message, content)[0] == 1
            elif field != HERE:
                kept.append(message[begin:end])
        if not elsewhere:
            return None
        other = self._other(place.get("location", ""))
        begin = int(place.get("offset") or 0)
        end = begin + int(place["length"]) if place.get("length") else len(other)
        if not 0 <= begin <= end <= len(other):
            raise NodeError(
                f"{place['location']} is shorter than {self._path.name} says.",
                hint="One of the files may be an old one.",
            )
        return [*kept, _head(HERE, end - begin), other[begin:end]]

    def _other(self, name: str) -> memoryview:
        """A file next to the network. A stranger's network could name any other, and that isn't read."""
        if name not in self._others:
            file = self._path.parent / name
            if not name or Path(name).name != name:
                raise NodeError(
                    f"The numbers of {self._path.name} are in another folder: {name}.", hint="Export it as one file."
                )
            if not file.is_file():
                raise NodeError(
                    f"The numbers of {self._path.name} are in a second file, {name}, and it isn't here.",
                    hint="Put both files into the same folder, or export the network as one file.",
                )
            self._others[name] = _content(file) if file.stat().st_size else memoryview(b"")
        return self._others[name]


# --- the format ---


def _fields(message: memoryview) -> Iterator[tuple[int, int, int, int]]:
    """The number of each field, where it begins, where its content begins, and where it ends."""
    at = 0
    while at < len(message):
        begin = at
        tag, at = _number(message, at)
        content, kind = at, tag & 7
        if kind == 0:
            _, at = _number(message, at)
        elif kind == 1:
            at += 8
        elif kind == 2:
            length, content = _number(message, at)
            at = content + length
        elif kind == 5:
            at += 4
        else:
            raise ValueError(f"unknown kind {kind}")
        if at > len(message):
            raise ValueError("cut off")
        yield tag >> 3, begin, content, at


def _number(message: memoryview, at: int) -> tuple[int, int]:
    """A whole number, seven bits in each byte, and where it ends."""
    value = 0
    for shift in range(0, 70, 7):
        byte = message[at]
        at += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, at
    raise ValueError("a number that doesn't end")


def _head(field: int, length: int) -> bytes:
    """What stands before the content of a field."""
    result = bytearray()
    for value in (field << 3 | 2, length):
        while value > 127:
            result.append(value & 127 | 128)
            value >>= 7
        result.append(value)
    return bytes(result)
