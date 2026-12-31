"""Read and write large TIFF images piece by piece, with little memory.

Reading uses tifffile for the format and decodes only the blocks that a window needs. Writing makes a tiled BigTIFF with
deflate compression, which GDAL, tifffile and napari can read. Blocks may arrive in any order.
"""

from __future__ import annotations

import itertools
import math
import struct
import threading
import zlib
from collections import OrderedDict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from weakref import WeakSet

import numpy as np
from isal import isal_zlib

from nodoscope_sdk.smaller import halved

TILE = 512
SMALLEST = 1024  # the longest side of the smallest copy is at most this
LEVEL = 2  # of ISA-L. Files are as small as with zlib's level 1, and written eight times as fast
KEEP_DECODED = 64 * 2**20  # bytes of decoded blocks to keep, because overlapping windows read them again

#: A file can belong to a set and name the others, which tifffile would open, wherever they are. Each file is an image.
ALONE = {"_multifile": False, "is_ndtiff": False, "is_mmstack": False}

SHORT, LONG, ASCII, LONG8 = 3, 4, 2, 16
FIELD = {SHORT: "<u2", LONG: "<u4", LONG8: "<u8"}
SAMPLE_FORMAT = {"u": 1, "i": 2, "f": 3}

Block = tuple[int, int, bytes | None]  # the number of its level, its number in there, and what the file holds of it


class TiffReader:
    """The first image of a TIFF file as rows x columns x bands, or one of its smaller copies."""

    def __init__(self, path: str | Path, copy: int = 0) -> None:
        """`copy`: 0 is the image itself, 1 the first one in `copies`, and so on."""
        import tifffile

        self._file = tifffile.TiffFile(path, **ALONE)
        _readers.add(self)
        page = self._file.pages[0] if copy == 0 else self._levels()[copy].keyframe
        if not isinstance(page, tifffile.TiffPage):  # pragma: no cover - the first page always is
            raise ValueError("This TIFF file has no readable image.")
        self.page = page
        self.planes, _, self.height, self.width, self.samples = page.shaped
        self.bands = self.planes * self.samples
        #: The band that says which pixels hold data, if there is one
        self.alpha = next((at for at, kind in self._extra() if int(kind) in (1, 2)), None)
        self.dtype = np.dtype(page.dtype)
        self.block_width = page.tilewidth if page.is_tiled else self.width
        self.block_height = page.tilelength if page.is_tiled else min(page.rowsperstrip, self.height)
        self._across = -(-self.width // self.block_width)
        self._down = -(-self.height // self.block_height)
        self._own = self._simple()
        self._decoded: OrderedDict[tuple[int, int], np.ndarray | None] = OrderedDict()
        self._held = 0

    def _simple(self) -> bool:
        """Is it compressed like the files of `TiffWriter`? Then this is several times as fast as tifffile."""
        page = self.page
        return (
            page.compression in (8, 32946)
            and (page.predictor == 1 or (page.predictor == 2 and self.dtype.kind in "ui"))
            and page.bitspersample == 8 * self.dtype.itemsize
            and page.fillorder == 1
            and page.parent.byteorder == "<"
            and page.shaped[1] == 1
        )

    def _levels(self) -> list[Any]:
        try:
            return self._file.series[0].levels
        except Exception:  # a file with several images that don't fit together
            return []

    @property
    def copies(self) -> list[tuple[int, int]]:
        """Width and height of the smaller copies that the file brings along, as large maps do. The largest is first."""
        return [(level.keyframe.imagewidth, level.keyframe.imagelength) for level in self._levels()[1:]]

    def _extra(self) -> list[tuple[int, int]]:
        """The bands after the colours, and what each of them means."""
        kinds = [*(self.page.extrasamples or ())]
        first = self.bands - len(kinds)
        return [*enumerate(kinds, first)] if first > 0 else []

    @property
    def supported(self) -> bool:
        """Can this compression be read with the installed packages? LZW and JPEG need more than the SDK brings."""
        import tifffile

        if self.page.compression == 1:
            return True
        try:
            return callable(tifffile.TIFF.DECOMPRESSORS[self.page.compression])
        except KeyError:
            return False

    @property
    def quick(self) -> bool:
        """Can a small window be read without decoding much more than that?"""
        return self.block_width * self.block_height <= 4 * 2**20 and self.block_width <= 2**13

    def read(self, left: int, top: int, width: int, height: int, band: int | None = None) -> np.ndarray:
        """Rows x columns x bands. With `band`, only this one."""
        out = np.zeros((height, width, self.bands if band is None else 1), self.dtype)
        apart = self.planes > 1  # each band has blocks of its own
        for row in range(top // self.block_height, (top + height - 1) // self.block_height + 1):
            for column in range(left // self.block_width, (left + width - 1) // self.block_width + 1):
                for plane in range(self.planes) if band is None or not apart else (band,):
                    block = self._block((plane * self._down + row) * self._across + column)
                    if block is None:  # an empty block stays zero
                        continue
                    y, x = row * self.block_height, column * self.block_width
                    y0, y1 = max(top, y), min(top + height, y + block.shape[0])
                    x0, x1 = max(left, x), min(left + width, x + block.shape[1])
                    to = slice(plane, plane + 1) if apart and band is None else slice(None)
                    of = slice(None) if apart or band is None else slice(band, band + 1)
                    found = block[y0 - y : y1 - y, x0 - x : x1 - x, of]
                    out[y0 - top : y1 - top, x0 - left : x1 - left, to] = found
        return out

    def _block(self, index: int) -> np.ndarray | None:
        at, size = self.page.dataoffsets[index], self.page.databytecounts[index]
        if size == 0:
            return None
        rows = self.block_height
        if not self.page.is_tiled:
            rows = min(rows, self.height - index % self._down * rows)
        place = (at, rows) if self._own else (-1, index)  # one empty block can stand for many
        if place in self._decoded:
            self._decoded.move_to_end(place)
            return self._decoded[place]
        handle = self._file.filehandle
        handle.seek(at)
        data = handle.read(size)
        if len(data) != size:
            raise OSError("The file ends too early. It may be damaged or still being copied.")
        try:
            if self._own:
                block = self._inflated(data, (rows, self.block_width, self.samples))
            else:
                segment, _, shape = self.page.decode(data, index, jpegtables=self.page.jpegtables)
                block = None if segment is None else np.asarray(segment).reshape(shape)[0]
        except (zlib.error, isal_zlib.error) as error:
            raise OSError("The file is damaged.") from error
        self._decoded[place] = block
        self._held += 0 if block is None else block.nbytes
        while self._held > KEEP_DECODED and len(self._decoded) > 1:
            _, old = self._decoded.popitem(last=False)
            self._held -= 0 if old is None else old.nbytes
        return block

    def _inflated(self, data: bytes, shape: tuple[int, int, int]) -> np.ndarray:
        count, size = math.prod(shape), self.dtype.itemsize
        plain = isal_zlib.decompressobj().decompress(data, count * size)  # never more than that, whatever it holds
        if len(plain) < count * size:
            raise OSError("The file is damaged.")
        block = np.frombuffer(plain, self.dtype, count).reshape(shape)
        if self.page.predictor == 1:
            return block
        differences = block.view(f"u{size}")
        return np.cumsum(differences, axis=1, dtype=differences.dtype).view(self.dtype)

    def close(self) -> None:
        self._file.close()


#: Those that still exist, so their files may be open
_readers: WeakSet[TiffReader] = WeakSet()


def let_go_of_files() -> None:
    for reader in list(_readers):
        reader.close()


class _Level:
    """The image, or a copy that is half as wide and high as the one before."""

    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.across, self.down = -(-width // TILE), -(-height // TILE)
        count = self.across * self.down
        self.offsets, self.sizes = np.zeros(count, "<u8"), np.zeros(count, "<u8")
        self.written = np.zeros(count, bool)
        self.open: dict[int, tuple[np.ndarray, int]] = {}  # block number: pixels, number of pixels still missing

    def size(self, row: int, column: int) -> tuple[int, int]:
        """How much of a block is inside the image: rows and columns."""
        return min(TILE, self.height - row * TILE), min(TILE, self.width - column * TILE)


class TiffWriter:
    """Write an image of any size. Each pixel is written once, in rectangles of any size and order."""

    def __init__(
        self,
        path: str | Path,
        width: int,
        height: int,
        bands: int = 1,
        dtype: object = "uint8",
        description: str = "",
        *,
        alpha: bool = False,
        copies: bool = False,
        numbers: bool = False,
    ) -> None:
        """`alpha`: the file gets one more band, which says which pixels hold data.

        `copies`: it also gets copies that are half as wide and high, a quarter, and so on, so that a program can show a
        large image without reading all of it. `numbers`: they are numbers of objects, which can't be mixed.
        """
        self.width, self.height, self.bands, self.alpha = int(width), int(height), int(bands) + alpha, alpha
        self.dtype, self._numbers = np.dtype(dtype), numbers
        if self.dtype.kind not in SAMPLE_FORMAT or self.dtype.itemsize > 8:
            raise TypeError(f"Images can't hold values of type {self.dtype}.")
        self._nothing = np.array(np.nan if self.dtype.kind == "f" else 0, self.dtype)
        self._empty: tuple[int, int] | None = None  # where the block is that stands for all empty ones, and its size
        self.description = description
        self._levels = [_Level(self.width, self.height)]
        while copies and max(self._levels[-1].width, self._levels[-1].height) > SMALLEST:
            self._levels.append(_Level(-(-self._levels[-1].width // 2), -(-self._levels[-1].height // 2)))
        self._pool, self._own, self._lock = ThreadPoolExecutor(4), threading.local(), threading.Lock()
        self._file = open(path, "wb")
        # The last number says where the directory is. It is filled in at the end.
        self._file.write(struct.pack("<2sHHHQ", b"II", 43, 8, 0, 0))

    def write(self, left: int, top: int, pixels: np.ndarray, valid: np.ndarray | None = None) -> None:
        """Where `valid` is false there is no data. Such pixels become 0, or NaN in an image with decimals."""
        pixels = np.asarray(pixels)
        if pixels.ndim == 2:
            pixels = pixels[..., None]
        height, width, bands = pixels.shape
        if bands != self.bands - self.alpha or pixels.dtype != self.dtype:
            raise ValueError(
                f"This image holds {self.bands - self.alpha} band(s) of {self.dtype}, but got {bands} band(s) of "
                f"{pixels.dtype}."
            )
        if left < 0 or top < 0 or left + width > self.width or top + height > self.height:
            raise ValueError("The rectangle reaches beyond the image.")

        def fill(place: tuple[int, int]) -> list[Block]:
            row, column = place
            y, x = row * TILE, column * TILE
            y0, y1 = max(top, y), min(top + height, y + TILE)
            x0, x1 = max(left, x), min(left + width, x + TILE)
            if self._levels[0].written[row * self._levels[0].across + column]:
                raise ValueError(f"Pixels near column {x0}, row {y0} were written twice.")
            of = slice(y0 - top, y1 - top), slice(x0 - left, x1 - left)
            part, there = pixels[of], None if valid is None else valid[of]
            return self._add(0, row, column, (y0 - y, x0 - x), part, there)

        rows = range(top // TILE, (top + height - 1) // TILE + 1)
        columns = range(left // TILE, (left + width - 1) // TILE + 1)
        # All threads are done before the caller may change its pixels.
        self._store(self._pool.map(fill, itertools.product(rows, columns)))

    def _add(
        self, number: int, row: int, column: int, at: tuple[int, int], pixels: np.ndarray, valid: np.ndarray | None
    ) -> list[Block]:
        """Put pixels into a block of one level. If nothing is missing then, it is ready, and so may be larger ones."""
        level = self._levels[number]
        index, (height, width) = row * level.across + column, pixels.shape[:2]
        with self._lock:
            if index not in level.open:
                size = level.size(row, column)
                if (height, width) == size:  # the usual case: all of it at once
                    block, missing = self._buffer(f"block {number}", self.dtype), height * width
                else:
                    block, missing = np.empty((TILE, TILE, self.bands), self.dtype), size[0] * size[1]
                block.fill(self._nothing)
                level.open[index] = block, missing
            block = level.open[index][0]
        self._fill(block[at[0] : at[0] + height, at[1] : at[1] + width], pixels, valid)
        with self._lock:
            missing = level.open[index][1] - height * width
            if missing > 0:
                level.open[index] = block, missing
                return []
            del level.open[index]
        return self._ready(number, row, column, block)

    def _fill(self, block: np.ndarray, pixels: np.ndarray, valid: np.ndarray | None) -> None:
        if valid is not None and valid.all():
            valid = None
        if self.alpha:
            most = np.iinfo(self.dtype).max
            block[..., -1] = most if valid is None else np.where(valid, np.array(most, self.dtype), 0)
            block = block[..., :-1]
        if valid is None:
            block[...] = pixels
        elif self.dtype.kind == "f":
            block[...] = np.where(valid[..., None], pixels, self._nothing)
        else:
            for band in range(block.shape[2]):
                np.multiply(pixels[..., band], valid, out=block[..., band])

    def _ready(self, number: int, row: int, column: int, block: np.ndarray) -> list[Block]:
        """Pack a block, and hand it on to the next smaller copy."""
        level = self._levels[number]
        index = row * level.across + column
        level.written[index] = True
        empty = np.isnan(block).all() if self.dtype.kind == "f" else not block.any()
        found: list[Block] = [(number, index, None if empty else self._compress(block))]
        if number + 1 < len(self._levels):
            height, width = level.size(row, column)
            pixels, valid = block[:height, :width], None
            if self.alpha:
                pixels, valid = pixels[..., :-1], pixels[..., -1] > 0
            at = row % 2 * TILE // 2, column % 2 * TILE // 2
            found += self._add(number + 1, row // 2, column // 2, at, *halved(pixels, valid, numbers=self._numbers))
        return found

    def _buffer(self, name: str, dtype: object) -> np.ndarray:
        """Each thread keeps its own. New memory for every block would let the threads wait for each other."""
        kept = self._own.__dict__
        if name not in kept:
            kept[name] = np.zeros((TILE, TILE, self.bands), dtype)
        return kept[name]

    def _compress(self, block: np.ndarray) -> bytes:
        block = block.astype(block.dtype.newbyteorder("<"), copy=False)
        if self.dtype.kind in "ui":  # store the difference to the pixel on the left, which compresses far better
            whole = block.view(f"<u{self.dtype.itemsize}")
            block = self._buffer("differences", whole.dtype)
            block[:, 0] = whole[:, 0]
            np.subtract(whole[:, 1:], whole[:, :-1], out=block[:, 1:])
        return isal_zlib.compress(block, LEVEL)

    def _store(self, ready: Iterable[list[Block]]) -> None:
        for number, index, data in itertools.chain.from_iterable(ready):
            level = self._levels[number]
            level.offsets[index], level.sizes[index] = self._nowhere() if data is None else self._put(data)

    def _put(self, data: bytes) -> tuple[int, int]:
        at = self._file.tell()
        self._file.write(data)
        return at, len(data)

    def _nowhere(self) -> tuple[int, int]:
        """One empty block stands for all of them."""
        if self._empty is None:
            self._empty = self._put(self._compress(np.full((TILE, TILE, self.bands), self._nothing)))
        return self._empty

    def close(self) -> None:
        """Finish the file. Pixels that were never written hold no data: they are 0, or NaN in images with decimals."""
        for number, level in enumerate(self._levels):
            blocks = [(number, *divmod(index, level.across), block) for index, (block, _) in level.open.items()]
            level.open.clear()
            self._store(self._pool.map(lambda each: self._ready(*each), blocks))
        self._pool.shutdown()
        for level in self._levels:
            if not level.written.all():
                level.offsets[~level.written], level.sizes[~level.written] = self._nowhere()
        self._directory()
        self._file.close()

    def abort(self) -> None:
        self._pool.shutdown(cancel_futures=True)
        self._file.close()

    def _directory(self) -> None:
        colour = self.bands - self.alpha >= 3 and self.dtype in (np.dtype("u1"), np.dtype("u2"))
        extra = self.bands - (3 if colour else 1)
        before = 8  # where the file says at which place the next part of the directory begins
        for number, level in enumerate(self._levels):
            tags = [
                (254, LONG, [int(number > 0)]),  # 1: a smaller copy
                (256, LONG, [level.width]),
                (257, LONG, [level.height]),
                (258, SHORT, [self.dtype.itemsize * 8] * self.bands),
                (259, SHORT, [8]),  # deflate
                (262, SHORT, [2 if colour else 1]),
                (270, ASCII, b"" if number else self.description.encode() + b"\0"),
                (277, SHORT, [self.bands]),
                (284, SHORT, [1]),
                (317, SHORT, [2 if self.dtype.kind in "ui" else 1]),
                (322, SHORT, [TILE]),
                (323, SHORT, [TILE]),
                (324, LONG8, level.offsets),
                (325, LONG8, level.sizes),
                (338, SHORT, [0] * (extra - self.alpha) + [2] * self.alpha),
                (339, SHORT, [SAMPLE_FORMAT[self.dtype.kind]] * self.bands),
            ]
            entries = []
            for tag, kind, values in tags:
                data = values if kind == ASCII else np.asarray(values, FIELD[kind]).tobytes()
                count = len(values)
                if count == 0 or (kind == ASCII and count == 1):
                    continue
                if len(data) > 8:
                    self._align()
                    at = self._file.tell()
                    self._file.write(data)
                    data = struct.pack("<Q", at)
                entries.append(struct.pack("<HHQ", tag, kind, count) + data.ljust(8, b"\0"))
            self._align()
            at = self._file.tell()
            self._file.write(struct.pack("<Q", len(entries)) + b"".join(entries) + struct.pack("<Q", 0))
            end = self._file.tell()
            self._file.seek(before)
            self._file.write(struct.pack("<Q", at))
            self._file.seek(end)
            before = end - 8

    def _align(self) -> None:
        self._file.write(b"\0" * (-self._file.tell() % 8))
