"""Images and labels. They stay on disk, and a node reads the part it needs."""

from __future__ import annotations

import copy
import itertools
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any, TypeVar

import numpy as np

from nodoscope_sdk.context import NodeError, current
from nodoscope_sdk.tiff import TiffReader, TiffWriter
from nodoscope_sdk.units import PixelSize

#: The most bytes that `read()` loads at once. Larger images are read in tiles.
MOST_AT_ONCE = 2**30
#: Pillow goes by the content of a file, whatever its name says. For PostScript, it would start another program
PICTURES = ("PNG", "JPEG", "BMP")
#: From this number of pixels on, files bring smaller copies along. Otherwise showing one means reading all of it
LARGE = 2**25
TIFF_ENDINGS = (".tif", ".tiff", ".btf", ".tf8")

Window = tuple[int, int, int, int]
R = TypeVar("R", bound="Raster")


#: What isn't true any more for new pixels
UNKNOWN = {"mask_band": None, "nodata": None, "valid_pixels": None, "objects": None, "classes": ()}
#: What somebody can say about an image without changing its pixels
MEANING = ("pixel_size", "crs", "transform", "band_names")


@dataclass(frozen=True)
class RasterInfo:
    """Size and meaning of an image, without its pixels."""

    width: int
    height: int
    bands: int = 1
    dtype: str = "uint8"
    band_names: tuple[str, ...] = ()
    pixel_size: PixelSize | None = None
    crs: str | None = None
    transform: tuple[float, float, float, float, float, float] | None = None
    #: The band of the file that says which pixels hold data. It isn't counted in `bands`
    mask_band: int | None = None
    #: A value in the file that stands for no data
    nodata: float | None = None
    #: How many pixels hold data. None means all of them, as far as anybody knows
    valid_pixels: int | None = None
    #: Labels: how many objects there are, if it is known
    objects: int | None = None
    #: Labels: the name of each class, such as crop and weed, and how many objects it has. Those of the first class have
    #: the lowest numbers, then come those of the second one, and so on
    classes: tuple[tuple[str, int], ...] = ()

    def part(self, left: int, top: int, width: int, height: int) -> RasterInfo:
        """For new pixels that show a window of this image. The map position moves along."""
        moved = self.transform
        if moved is not None:
            a, b, c, d, e, f = moved
            moved = (a, b, c + a * left + b * top, d, e, f + d * left + e * top)
        return replace(self, width=width, height=height, transform=moved, **UNKNOWN)

    def resized(self, width: int, height: int) -> RasterInfo:
        """For new pixels that show the same view. Pixel size and map position are adjusted."""
        x, y = self.width / width, self.height / height
        size = self.pixel_size and PixelSize(self.pixel_size.x * x, self.pixel_size.y * y, self.pixel_size.unit)
        moved = self.transform
        if moved is not None:
            a, b, c, d, e, f = moved
            moved = (a * x, b * y, c, d * x, e * y, f)
        valid = None if self.valid_pixels is None else round(self.valid_pixels / (x * y))
        return replace(
            self, width=width, height=height, pixel_size=size, transform=moved, **UNKNOWN | {"valid_pixels": valid}
        )

    def to_json(self) -> dict[str, Any]:
        size = self.pixel_size
        return {
            "width": self.width,
            "height": self.height,
            "bands": self.bands,
            "dtype": self.dtype,
            "band_names": list(self.band_names),
            "pixel_size": size and {"x": size.x, "y": size.y, "unit": size.unit},
            "crs": self.crs,
            "transform": self.transform and list(self.transform),
            "mask_band": self.mask_band,
            "nodata": self.nodata,
            "valid_pixels": self.valid_pixels,
            "objects": self.objects,
            "classes": [{"name": name, "objects": count} for name, count in self.classes],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> RasterInfo:
        # An app that is newer than this package may know more.
        known = {field.name: data[field.name] for field in fields(cls) if field.name in data}
        known["band_names"] = tuple(data.get("band_names") or ())
        known["pixel_size"] = PixelSize(**data["pixel_size"]) if data.get("pixel_size") else None
        known["transform"] = tuple(data["transform"]) if data.get("transform") else None
        known["classes"] = tuple((each["name"], each["objects"]) for each in data.get("classes") or ())
        return cls(**known)


@dataclass(frozen=True)
class Tile:
    """A window of an image. Neighbouring tiles overlap, but every pixel is in the core of exactly one tile."""

    left: int
    top: int
    width: int
    height: int
    core: Window  # left, top, width, height, in the coordinates of the image

    @property
    def window(self) -> Window:
        return self.left, self.top, self.width, self.height

    def cut(self, pixels: np.ndarray) -> np.ndarray:
        """Cut something as large as the tile down to its core."""
        if pixels.shape[:2] != (self.height, self.width):
            raise ValueError(
                f"Expected {self.height} x {self.width} pixels, got {pixels.shape[0]} x {pixels.shape[1]}."
            )
        left, top, width, height = self.core
        x, y = left - self.left, top - self.top
        return pixels[y : y + height, x : x + width]


def tiles(width: int, height: int, size: int | tuple[int, int], overlap: int | tuple[int, int] = 0) -> Iterator[Tile]:
    """Windows that cover an area. `size` and `overlap` are in pixels, one number or one for each direction."""
    across, down = (size, size) if isinstance(size, int) else size
    share_x, share_y = (overlap, overlap) if isinstance(overlap, int) else overlap
    if not (0 <= share_x < across and 0 <= share_y < down):
        raise ValueError("The overlap must be smaller than the tiles.")
    for top, high, core_top, core_high in _spans(height, down, share_y):
        for left, wide, core_left, core_wide in _spans(width, across, share_x):
            yield Tile(left, top, wide, high, (core_left, core_top, core_wide, core_high))


def _spans(length: int, size: int, overlap: int) -> list[tuple[int, int, int, int]]:
    """Start and length of each tile along one side, then start and length of its core."""
    size, overlap = min(size, length), min(overlap, length - 1)
    step = size - overlap
    starts = [*range(0, length - size, step), length - size]
    edges = [0, *((a + size + b) // 2 for a, b in itertools.pairwise(starts)), length]
    return [
        (start, size, low, high - low) for start, (low, high) in zip(starts, itertools.pairwise(edges), strict=True)
    ]


class Raster:
    """What images and labels have in common."""

    wire = ""

    def __init__(
        self,
        pixels: Any,
        like: Raster | RasterInfo | None = None,
        *,
        valid: np.ndarray | None = None,
        name: str = "",
        **info: Any,
    ) -> None:
        """`valid` is True where there is data. Without it, that is taken over from `like`."""
        _only_meaning(info)
        pixels = self._prepare(np.asarray(pixels))
        if pixels.ndim == 3 and pixels.shape[2] == 1:
            pixels = pixels[..., 0]
        if pixels.ndim not in (2, 3) or 0 in pixels.shape:
            raise ValueError(f"Expected rows x columns, or rows x columns x bands, got the shape {pixels.shape}.")
        source = like.info if isinstance(like, Raster) else like
        height, width = pixels.shape[:2]
        bands = 1 if pixels.ndim == 2 else pixels.shape[2]
        if source is None:
            source = RasterInfo(width, height)
        elif (source.width, source.height) != (width, height):
            raise ValueError(
                f"The new pixels are {width} x {height}, but the image they are modelled on is {source.width} x "
                f"{source.height}. Use like=image.info.part(...) or like=image.info.resized(...)."
            )
        if bands != source.bands:
            source = replace(source, band_names=())
        counted = source.valid_pixels if valid is None else None
        if valid is None and isinstance(like, Raster) and like.masked:
            valid = like.valid()
        known = {**UNKNOWN, "valid_pixels": counted}
        if valid is not None:
            valid = np.asarray(valid, bool)
            if valid.shape != (height, width):
                raise ValueError(f"`valid` needs one value for each pixel, but its shape is {valid.shape}.")
            known["valid_pixels"] = int(np.count_nonzero(valid)) if counted is None else counted
            pixels, valid = self._without(pixels, valid)
            known["mask_band"] = None if valid is None else bands
        self.info = replace(source, **{"bands": bands, "dtype": pixels.dtype.name, **known, **info})
        self.name = name or (like.name if isinstance(like, Raster) else "")
        self.path: Path | None = None
        self._copy = 0  # of the smaller copies in the file. 0 is the image itself
        self._pixels: np.ndarray | None = pixels
        self._valid: np.ndarray | None = valid  # None if the pixels themselves say it, or if all are valid
        self._reader: TiffReader | None = None

    @staticmethod
    def _without(pixels: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        """Pixels without data become NaN, or 0 with a mask that says it."""
        if valid.all():
            return pixels, None
        decimals = pixels.dtype.kind == "f"
        shaped = valid if pixels.ndim == 2 else valid[..., None]
        return np.where(shaped, pixels, np.array(np.nan if decimals else 0, pixels.dtype)), None if decimals else valid

    @staticmethod
    def _prepare(pixels: np.ndarray) -> np.ndarray:
        return pixels.astype("uint8") if pixels.dtype == bool else pixels

    @classmethod
    def open(cls: type[R], path: str | Path, info: RasterInfo | None = None, name: str = "") -> R:
        """An image on disk. Without `info`, its size is read from the file and its pixel size is unknown."""
        self = cls.__new__(cls)
        self.path, self.name, self._copy = Path(path), name or Path(path).name, 0
        self._pixels, self._valid, self._reader = None, None, None
        self.info = info or self._look()
        return self

    def _look(self) -> RasterInfo:
        if self.path and self.path.suffix.lower() in TIFF_ENDINGS:
            reader = self._tiff()
            bands, mask = reader.bands, reader.alpha
            width, height, kind = reader.width, reader.height, reader.dtype.name
        else:
            pixels = self._load()
            height, width = pixels.shape[:2]
            bands, mask, kind = pixels[0, 0].size, None, pixels.dtype.name
            if self._valid is not None:
                bands, mask = bands + 1, bands
        return RasterInfo(width, height, bands - (mask is not None), kind, mask_band=mask)

    def _tiff(self) -> TiffReader:
        if self._reader is None:
            self._reader = TiffReader(self.path, self._copy)
        return self._reader

    @property
    def in_parts(self) -> bool:
        """Can a part be read without loading all of it?"""
        return self._pixels is None and self.path is not None and self.path.suffix.lower() in TIFF_ENDINGS

    def again(self: R) -> R:
        """The same image, for another thread. A file that is open can only be read in one place at a time."""
        other = copy.copy(self)
        other._reader = None
        return other

    def smaller(self: R) -> list[R]:
        """Smaller copies of the image, if the file brings some along, as many maps do. The largest is first."""
        found: list[R] = []
        for number, (width, height) in enumerate(self._tiff().copies if self.in_parts else [], 1):
            kept = {name: getattr(self.info, name) for name in ("mask_band", "nodata", "classes")}
            info = replace(self.info.resized(width, height), **kept, valid_pixels=None)
            other = type(self).open(self.path, info, self.name)
            other._copy = number
            found.append(other)
        return found

    def close(self) -> None:
        """Let go of the file, so that its owner can move or delete it. Reading opens it again."""
        if self._reader is not None:
            self._reader.close()
            self._reader = None

    def _load(self) -> np.ndarray:
        """PNG, JPEG and similar files can only be decoded as a whole."""
        if self._pixels is None:
            from PIL import Image as Pillow
            from PIL import ImageOps

            Pillow.MAX_IMAGE_PIXELS = None  # the limit below is in bytes, and the file belongs to the user
            with Pillow.open(self.path, formats=PICTURES) as picture:
                deep = 4 if picture.mode in ("I", "F") else 2 if picture.mode.startswith("I;16") else 1
                if picture.width * picture.height * len(picture.getbands()) * deep > MOST_AT_ONCE:
                    raise NodeError(f"{self.name} is too large for its format.", hint="Save it as a TIFF file.")
                clear = picture.mode in ("LA", "PA", "RGBA") or "transparency" in picture.info
                if clear:
                    picture = picture.convert("LA" if picture.mode in ("1", "L", "LA") else "RGBA")
                elif picture.mode in ("P", "CMYK", "YCbCr", "HSV", "LAB"):
                    picture = picture.convert("RGB")
                pixels = self._prepare(np.asarray(ImageOps.exif_transpose(picture)))
            if clear:
                self._valid = pixels[..., -1] > 0
                pixels = np.where(self._valid[..., None], pixels[..., :-1], pixels.dtype.type(0))
                pixels = pixels[..., 0] if pixels.shape[2] == 1 else pixels
            self._pixels = pixels
        return self._pixels

    # --- size and meaning ---

    @property
    def width(self) -> int:
        return self.info.width

    @property
    def height(self) -> int:
        return self.info.height

    @property
    def bands(self) -> int:
        return self.info.bands

    @property
    def dtype(self) -> np.dtype:
        return np.dtype(self.info.dtype)

    @property
    def pixel_size(self) -> PixelSize | None:
        return self.info.pixel_size

    def with_info(self: R, **changes: Any) -> R:
        """The same pixels with another meaning, without a copy: `image.with_info(pixel_size=PixelSize.of(2, "cm"))`"""
        _only_meaning(changes)
        other = copy.copy(self)
        other.info = replace(self.info, **changes)
        return other

    def __repr__(self) -> str:
        size = f", {self.pixel_size} per pixel" if self.pixel_size else ""
        return f"<{self.wire} {self.name!r}: {self.width} x {self.height}, {self.bands} x {self.info.dtype}{size}>"

    # --- pixels ---

    @property
    def masked(self) -> bool:
        """Can there be pixels without data? If not, there is no need to ask for them."""
        if self.info.valid_pixels == self.width * self.height:
            return False
        return self.info.mask_band is not None or self.info.nodata is not None or self.dtype.kind == "f"

    def read(self, window: Window | Tile | None = None, band: int | None = None) -> np.ndarray:
        """Rows x columns, or rows x columns x bands. `window` is (left, top, width, height) or a tile.

        Pixels without data are 0, or NaN in images with decimals.
        """
        pixels = self.look(window)[0]
        if pixels.ndim == 3 and band is not None:
            pixels = pixels[..., band]
        elif band not in (None, 0):
            raise IndexError(f"There is no band {band}. This image has one.")
        return pixels

    def valid(self, window: Window | Tile | None = None) -> np.ndarray:
        """True for each pixel that holds data. Outside of a map there is none."""
        left, top, width, height = self._inside(window)
        if not self.masked:
            return np.ones((height, width), bool)
        info = self.info
        if self.in_parts and info.mask_band is not None and info.nodata is None and self.dtype.kind != "f":
            self._limit(width * height)  # the channels don't matter, which saves most of the time
            return self._tiff().read(left, top, width, height, band=info.mask_band)[..., 0] > 0
        valid = self.look(window)[1]
        return np.ones((height, width), bool) if valid is None else valid

    def _inside(self, window: Window | Tile | None) -> Window:
        left, top, width, height = (0, 0, self.width, self.height) if window is None else _window(window)
        if left < 0 or top < 0 or width < 1 or height < 1 or left + width > self.width or top + height > self.height:
            raise ValueError(
                f"The window {left, top, width, height} isn't inside this {self.width} x {self.height} image."
            )
        return left, top, width, height

    def _limit(self, values: int) -> None:
        if values * self.dtype.itemsize > MOST_AT_ONCE:
            raise NodeError(
                f"This image is too large to load at once ({self.width} x {self.height} pixels).",
                hint="Crop it first, or make its pixels larger. If you wrote this node, use image.tiles().",
            )

    def look(self, window: Window | Tile | None = None) -> tuple[np.ndarray, np.ndarray | None]:
        """What `read` and `valid` give, in one step. None if all of these pixels hold data."""
        left, top, width, height = self._inside(window)
        self._limit(width * height * self.bands)
        if self.in_parts:
            pixels, valid = self._cleaned(self._tiff().read(left, top, width, height))
        else:
            part = slice(top, top + height), slice(left, left + width)
            pixels = self._load()[part].copy()  # so that a node may change it
            valid = None if self._valid is None else self._valid[part].copy()
            if valid is None and self.masked:
                valid = _finite(pixels)
        if pixels.ndim == 3 and pixels.shape[2] == 1:
            pixels = pixels[..., 0]
        return pixels, None if valid is None or valid.all() else valid

    def _cleaned(self, pixels: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        """All bands of the file come in. The channels go out, and which pixels hold data."""
        at, nodata, decimals = self.info.mask_band, self.info.nodata, pixels.dtype.kind == "f"
        channels = [band for band in range(pixels.shape[2]) if band != at]
        valid = None if at is None else pixels[..., at] > 0
        if nodata is not None:
            missing = pixels == nodata
            there = ~missing[..., channels].all(axis=2)
            valid = there if valid is None else valid & there
            if decimals:
                pixels[missing] = np.nan
        if decimals and self.masked:
            there = _finite(pixels[..., channels])
            valid = there if valid is None else valid & there
        if valid is not None and valid.all():
            valid = None
        if valid is None:
            return pixels if at is None else pixels[..., channels], None
        if decimals:
            pixels = pixels if at is None else pixels[..., channels]
            pixels[~valid] = np.nan
            return pixels, valid
        clean = np.empty((*valid.shape, len(channels)), pixels.dtype)
        for band, channel in enumerate(channels):
            np.multiply(pixels[..., channel], valid, out=clean[..., band])  # faster than any way to choose pixels
        return clean, valid

    def tiles(self, size: int = 1024, overlap: int = 0) -> Iterator[Tile]:
        """Windows that cover the image, each `size` pixels wide and high and sharing at least `overlap` pixels."""
        return tiles(self.width, self.height, size, overlap)

    @classmethod
    def writer(
        cls,
        like: Raster | RasterInfo,
        *,
        dtype: Any = None,
        bands: int | None = None,
        masked: bool = False,
        objects: int | None = None,
        classes: Mapping[str, int] | None = None,
        name: str = "",
        **info: Any,
    ) -> Writer:
        """Write a large result piece by piece.

        with Image.writer(like=image, dtype="float32", bands=1) as out:
            for tile in ctx.each(image.tiles(1024, overlap=32)):
                out.write(tile, work(image.read(tile)))
        return out.result

        Where `like` has no data, the result has none. With `masked`, you say it: `out.write(tile, pixels, valid)`.
        `objects` and `classes` are for labels.
        """
        _only_meaning(info)
        source = like.info if isinstance(like, Raster) else like
        if bands is not None and bands != source.bands:
            source = replace(source, bands=bands, band_names=())
        known = {**UNKNOWN, "valid_pixels": source.valid_pixels, "objects": objects, **_sorted(classes)}
        source = replace(source, **{"dtype": np.dtype(dtype or source.dtype).name, **known, **info})
        name = name or (like.name if isinstance(like, Raster) else "")
        mask = like if cls is not Labels and not masked and isinstance(like, Raster) and like.masked else None
        return Writer(cls, source, name, mask, masked or mask is not None)

    def save(self, folder: Path, name: str) -> Path:
        """Used by the app: write what is only in memory. A file on disk stays where it is."""
        if self.path is None:
            pixels = self._pixels if self._pixels.dtype.isnative else self._pixels.astype(self.dtype)
            path = folder / f"{name}.tif"
            writer = _file(path, self.info, type(self), alpha=self._valid is not None)
            try:
                writer.write(0, 0, pixels, self._valid)
                writer.close()
            except BaseException:
                writer.abort()
                raise
            self.path = path
        return self.path


def _file(path: Path, info: RasterInfo, kind: type[Raster], *, alpha: bool) -> TiffWriter:
    large = info.width * info.height > LARGE
    sizes = info.width, info.height, info.bands, info.dtype
    return TiffWriter(path, *sizes, alpha=alpha, copies=large, numbers=kind is Labels)


def _sorted(classes: Mapping[str, int] | None) -> dict[str, Any]:
    """What the info of labels says about their classes."""
    if not classes:
        return {}
    counts = tuple((str(name), int(count)) for name, count in classes.items())
    return {"classes": counts, "objects": sum(count for _, count in counts)}


def _only_meaning(info: dict[str, Any]) -> None:
    if wrong := info.keys() - set(MEANING):
        raise TypeError(f"{', '.join(sorted(wrong))} can't change without new pixels.")


def _finite(pixels: np.ndarray) -> np.ndarray:
    there = np.isfinite(pixels)
    return there if there.ndim == 2 else there.any(axis=2)


def _window(window: Window | Tile) -> Window:
    left, top, width, height = window.window if isinstance(window, Tile) else window
    return int(left), int(top), int(width), int(height)


class Image(Raster):
    """An image. `Image(pixels, like=other)` takes over the pixel size and map position of another one."""

    wire = "Image"


class Labels(Raster):
    """Whole numbers aligned to an image: 0 is background, and every object has its own number.

    The app shows how many objects there are. If you write them piece by piece, say it with `objects`:
    `Labels.writer(like=image, dtype="uint32", bands=1, objects=count)`.

    Objects can be of different classes. Then number them class by class, and say how many each class has:
    `Labels(pixels, like=image, classes={"crop": 12, "weed": 30})`. Here, 13 is the first weed.
    """

    wire = "Labels"

    @staticmethod
    def _prepare(pixels: np.ndarray) -> np.ndarray:
        if pixels.dtype.kind not in "bui":
            raise TypeError(f"Labels are whole numbers, got {pixels.dtype}.")
        if pixels.dtype.kind == "i" and pixels.size and pixels.min() < 0:
            raise ValueError("Labels can't be negative.")
        most = int(pixels.max()) if pixels.size else 0
        return pixels.astype("uint8" if most < 2**8 else "uint16" if most < 2**16 else "uint32", copy=False)

    @staticmethod
    def _without(pixels: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        """There is no object without data. Labels only remember how many pixels hold some."""
        return np.where(valid if pixels.ndim == 2 else valid[..., None], pixels, pixels.dtype.type(0)), None

    def __init__(
        self,
        pixels: Any,
        like: Raster | RasterInfo | None = None,
        *,
        valid: np.ndarray | None = None,
        classes: Mapping[str, int] | None = None,
        name: str = "",
        **info: Any,
    ) -> None:
        super().__init__(pixels, like, valid=valid, name=name, **info)
        if self.bands != 1:
            raise ValueError("Labels have one band.")
        self.info = replace(self.info, **_sorted(classes))
        if classes and (most := int(self._pixels.max())) > self.info.objects:
            raise ValueError(f"There is an object with the number {most}, but the classes have {self.info.objects}.")

    @property
    def classes(self) -> tuple[str, ...]:
        """Their names, if the objects are of different classes."""
        return tuple(name for name, _ in self.info.classes)

    def class_of(self, objects: Any) -> np.ndarray:
        """The class of each of these objects, or of the pixels that have these numbers. 1 is the first of `classes`.

        The background, which has the number 0, stays 0.
        """
        return np.searchsorted(np.cumsum([0, *(count for _, count in self.info.classes)]), objects)

    def count_classes(self, objects: Any) -> dict[str, int]:
        """How many of these objects each class has.

        A node that keeps some objects of these labels, in the same order, says so with it:
        `Labels.writer(like=labels, objects=len(kept), classes=labels.count_classes(kept))`.
        """
        counts = np.bincount(self.class_of(objects), minlength=len(self.classes) + 1)[1:]
        return dict(zip(self.classes, counts.tolist(), strict=True)) if self.classes else {}

    def save(self, folder: Path, name: str) -> Path:
        if self.info.objects is None and self._pixels is not None:
            self.info = replace(self.info, objects=_different(self._pixels))
        return super().save(folder, name)


def _different(pixels: np.ndarray) -> int:
    """How many numbers there are, without 0."""
    most = int(pixels.max())
    if most > 2**26:  # a list of all possible numbers would be too long
        numbers = np.unique(pixels)
        return len(numbers) - int(numbers[0] == 0)
    there = np.zeros(most + 1, bool)
    for top in range(0, len(pixels), 1024):  # whole images would become eight times as large in memory
        there[pixels[top : top + 1024]] = True
    return int(np.count_nonzero(there[1:]))


class Writer:
    """See `Image.writer`."""

    def __init__(self, kind: type[Raster], info: RasterInfo, name: str, mask: Raster | None, masked: bool) -> None:
        self._kind, self._name, self._mask, self._masked = kind, name, mask, masked
        self._decimals = np.dtype(info.dtype).kind == "f"
        band = info.bands if masked and not self._decimals and kind is not Labels else None
        self.info = replace(info, mask_band=band)
        folder = current().folder
        self._path = next(p for n in itertools.count(1) if not (p := folder / f"written_{n}.tif").exists())
        self._file = _file(self._path, info, kind, alpha=band is not None)
        self._valid = 0  # pixels
        self._result: Raster | None = None

    def write(self, where: Tile | Sequence[int], pixels: np.ndarray, valid: np.ndarray | None = None) -> None:
        """`where` is a tile, of which only the core is written, or (left, top). `valid` is True where there is data."""
        if isinstance(where, Tile):
            left, top, width, height = where.core
            if pixels.shape[:2] != (height, width):
                pixels = where.cut(pixels)
            if valid is not None and valid.shape != (height, width):
                valid = where.cut(valid)
        else:
            left, top = where[:2]
            height, width = pixels.shape[:2]
        pixels = pixels.astype(self.info.dtype, copy=False)
        if self._masked:
            if valid is None and self._mask is not None:
                valid = self._mask.valid((left, top, width, height))
            self._valid += width * height if valid is None else int(np.count_nonzero(valid))
        elif valid is not None:
            raise ValueError("Say with `masked=True` that there can be pixels without data.")
        self._file.write(left, top, pixels, valid)

    @property
    def result(self) -> Any:
        if self._result is None:
            raise RuntimeError("The image is finished after the `with` block.")
        return self._result

    def __enter__(self) -> Writer:
        return self

    def __exit__(self, kind: type[BaseException] | None, *_: object) -> None:
        if kind is None:
            self._file.close()
            counted = self.info.valid_pixels if self._mask else None
            info = replace(self.info, valid_pixels=self._valid if counted is None else counted)
            info = info if self._masked else self.info
            self._result = self._kind.open(self._path, info, self._name)
        else:
            self._file.abort()
