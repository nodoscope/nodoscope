"""Open image files of many kinds, with what they say about themselves: pixel size, place on the ground, empty parts."""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import cv2
import numpy as np
import tifffile
from tifffile import PHOTOMETRIC

from nodoscope.core_nodes import _maps
from nodoscope.core_nodes._areas import in_threads
from nodoscope.core_nodes._gdal import ColorInterp, MaskFlags, rasterio, windows
from nodoscope_sdk import Cancelled, Context, File, Image, NodeError, PixelSize, RasterInfo
from nodoscope_sdk.raster import MOST_AT_ONCE, TIFF_ENDINGS, Window
from nodoscope_sdk.tiff import ALONE, TiffReader

ENDINGS = (*TIFF_ENDINGS, ".png", ".jpg", ".jpeg", ".bmp")
WORLD = (".tfw", ".tifw", ".wld")  # files beside a TIFF file that say where it is
NODATA = 42113  # the tag of GDAL
AT_ONCE = 2**28  # bytes to copy in one step
CACHE = 64  # megabytes that rasterio may keep of a file. Its usual limit is 5 % of the memory
MOST_PLANES = 64
UNITS = {
    **dict.fromkeys(("nm", "nanometer", "nanometre"), "nm"),
    **dict.fromkeys(("um", "\u00b5m", "\u03bcm", "\\u00b5m", "micron", "microns", "micrometer", "micrometre"), "um"),
    **dict.fromkeys(("mm", "millimeter", "millimetre"), "mm"),
    **dict.fromkeys(("cm", "centimeter", "centimetre"), "cm"),
    **dict.fromkeys(("m", "meter", "metre"), "m"),
}
CLEAR = ColorInterp.alpha
NOWHERE = (1, 0, 0, 0, 1, 0)  # the coordinates of a file that isn't a map


def open_image(ctx: Context, file: File, *, zero_is_data: bool = False) -> Image:
    """A link to the file if parts of it can be read, otherwise a copy.

    With `zero_is_data`, a file can't say that 0 stands for no data.
    """
    try:
        opened = _tiff(ctx, file) if file.path.suffix.lower() in TIFF_ENDINGS else _picture(file)
        opened.name = file.name
        if zero_is_data and opened.info.nodata == 0:
            opened.info = replace(opened.info, nodata=None)
        _count_valid(ctx, opened)
    except (NodeError, Cancelled, MemoryError):
        raise
    except Exception as error:
        raise NodeError(
            f"{file.name} can't be read as an image.",
            hint="It may be damaged, or still being copied. Try to open it in another program.",
        ) from error
    return opened


def _count_valid(ctx: Context, image: Image) -> None:
    """A map is never a full rectangle. A density later needs to know how much of it there is."""
    if not image.masked or image.info.valid_pixels is not None:
        return

    def count(part: Image, window: Window) -> int:
        return int(np.count_nonzero(part.valid(window)))

    found = sum(in_threads(ctx, image, count, "Finding empty parts"))
    if not found:
        raise NodeError(f"{image.name} is empty. All of its pixels are marked as transparent or without data.")
    image.info = replace(image.info, valid_pixels=found)


def _named(image: Image, *, colour: bool, known: Iterable[str] = ()) -> Image:
    names = [*known]
    if len(names) != image.bands:
        names = ["red", "green", "blue"] if colour else []
        names += [f"c{number}" for number in range(len(names) + 1, image.bands + 1)] if image.bands > 1 else []
    return image.with_info(band_names=tuple(names))


# --- PNG, JPEG and BMP ---


def _picture(file: File) -> Image:
    if _is_deep(file.path):
        # Pillow would cut 16 bits per colour to 8. OpenCV can't open every path on Windows, so it gets the content.
        pixels = cv2.imdecode(np.fromfile(file.path, "uint8"), cv2.IMREAD_UNCHANGED)
        opened = Image(pixels[..., [2, 1, 0]], valid=pixels[..., 3] > 0 if pixels.shape[2] == 4 else None)
    else:
        opened = Image.open(file.path)  # decodes everything, so a damaged file fails here
    return _named(opened, colour=opened.bands > 2)


def _is_deep(path: Path) -> bool:
    """Is this a PNG file with 16 bits for each of several channels?"""
    with path.open("rb") as stream:
        begin = stream.read(26)
    return begin.startswith(b"\x89PNG") and begin[24] == 16 and begin[25] in (2, 4, 6)


# --- TIFF ---


def _tiff(ctx: Context, file: File) -> Image:
    with tifffile.TiffFile(file.path, **ALONE) as tiff:
        page, series = tiff.pages[0], tiff.series[0]
        ends = (start + size for start, size in zip(page.dataoffsets, page.databytecounts, strict=True))
        if max(ends) > tiff.filehandle.size:
            raise NodeError(f"{file.name} ends too early.", hint="It may be damaged, or still being copied.")
        whole = [other for other in tiff.series if not (other.pages[0].is_reduced or other.pages[0].is_mask)]
        if len(whole) > 1:
            ctx.warn(f"{file.name} holds {len(whole)} images of different sizes. Only the first one is used.")
        about, channels = {"pixel_size": _pixel_size(tiff)}, _channels(tiff)
        planes = {axis: n for axis, n in zip(series.axes, series.shape, strict=True) if axis not in "YXS" and n > 1}
        if planes:
            return _stack(file, series, planes, channels).with_info(**about)
        apart = any(other.is_mask for other in tiff.pages)  # which pixels hold data is in an image of its own
        nodata = None
        if tiff.is_geotiff or NODATA in page.tags or any(file.path.with_suffix(ending).exists() for ending in WORLD):
            place, nodata, names = _on_the_map(ctx, file)
            about, channels = about | place, channels or names
    colour = page.photometric in (PHOTOMETRIC.RGB, PHOTOMETRIC.YCBCR, PHOTOMETRIC.PALETTE)
    plain = page.photometric in (PHOTOMETRIC.RGB, PHOTOMETRIC.MINISBLACK) and page.dtype.kind in "uif" and not apart
    if plain and _in_parts(file.path):
        opened = Image.open(file.path)
        opened.info = replace(opened.info, nodata=nodata)
    else:
        opened = _copy(ctx, file.path, page)
    return _named(opened, colour=colour and opened.bands > 2, known=channels).with_info(**about)


def _on_the_map(ctx: Context, file: File) -> tuple[dict[str, Any], float | None, list[str]]:
    """Where the image is on the ground, the value for "no data", and the names of the channels."""
    with rasterio.open(file.path) as source:
        crs, place, nodata = source.crs, tuple(source.transform)[:6], source.nodata
        size = source.width, source.height
        bands = [each for each in zip(source.descriptions, source.colorinterp, strict=True) if each[1] != CLEAR]
    names = [text or colour.name for text, colour in bands]
    if len(set(names)) < len(names) or {"gray", "undefined"} & set(names):
        names = []
    if nodata is not None and not np.isfinite(nodata):  # not a number stands for no data anyway
        nodata = None
    if place == NOWHERE:
        return {}, nodata, names
    if not crs:
        ctx.warn(f"{file.name} has map coordinates, but doesn't say in which projection, so they aren't used.")
        return {}, nodata, names
    about = {"crs": _maps.name_of(crs), "transform": place}
    if found := _maps.pixel_size(crs, place, *size):
        about["pixel_size"] = found
    return about, nodata, names


def _in_parts(path: Path) -> bool:
    """Can the SDK read a small part of this file without decoding much more?"""
    reader = TiffReader(path)
    try:
        if reader.supported and reader.quick:
            reader.read(0, 0, 1, 1)
            return True
    except Exception:  # packed bits, or a kind of compression that needs more packages
        return False
    finally:
        reader.close()
    return False


def _copy(ctx: Context, path: Path, page: tifffile.TiffPage) -> Image:
    """Through rasterio, which knows more kinds of files."""
    with rasterio.Env(GDAL_CACHEMAX=CACHE), rasterio.open(path, num_threads=ctx.threads) as source:
        colours = None
        channels = [at for at, colour in enumerate(source.colorinterp, 1) if colour != CLEAR]
        masked = MaskFlags.all_valid not in source.mask_flag_enums[0]
        kind, bands = "uint8" if page.bitspersample == 1 else source.dtypes[0], len(channels)
        if page.photometric == PHOTOMETRIC.PALETTE:
            table = source.colormap(1)
            colours = np.array([table.get(value, (0, 0, 0))[:3] for value in range(256)], "uint8")
            kind, bands = "uint8", 3
        most = 2**page.bitspersample - 1 if page.photometric == PHOTOMETRIC.MINISWHITE else None
        info = RasterInfo(source.width, source.height, bands, kind)
        size, (rows, columns) = source.count * np.dtype(kind).itemsize, source.block_shapes[0]
        wide, high = max(1, AT_ONCE // (2048 * size) // 512) * 512, 2048
        if columns == source.width > wide:  # in strips. A part of a strip takes as long as all of it
            wide, high = columns, max(1, AT_ONCE // (columns * size) // rows) * rows
        with Image.writer(info, masked=masked) as out:
            starts = [*itertools.product(range(0, info.height, high), range(0, info.width, wide))]
            for top, left in ctx.each(starts, text="Unpacking"):
                window = windows.Window(left, top, min(wide, info.width - left), min(high, info.height - top))
                pixels = np.moveaxis(source.read(channels, window=window), 0, -1)
                valid = source.dataset_mask(window=window) > 0 if masked else None
                if colours is not None:
                    pixels = colours[pixels[..., 0]]
                elif most:  # stored like ink on paper: 0 is white
                    pixels = most - pixels
                out.write((left, top), pixels, valid)
    return out.result


def _stack(file: File, series: tifffile.TiffPageSeries, planes: dict[str, int], channels: list[str]) -> Image:
    """Channels, focus planes or time points in one file become the bands of one image."""
    count = int(np.prod(list(planes.values())))
    if count > MOST_PLANES:
        held = ", ".join(f"{n} {NAMES.get(axis, 'planes')}" for axis, n in planes.items())
        raise NodeError(
            f"{file.name} holds {held}. An image can have at most {MOST_PLANES} bands.",
            hint="Save the planes that you need as separate files, for example with Fiji.",
        )
    if series.nbytes > MOST_AT_ONCE:
        raise NodeError(f"{file.name} is too large for a file with several planes.", hint="Save each plane as a file.")
    try:
        pixels = series.asarray()
    except Exception:  # compressed in a way that only rasterio knows
        pages = [page.index + 1 for page in series.pages]
        parts = []
        for number in pages:
            with rasterio.open(f"GTIFF_DIR:{number}:{file.path}") as source:
                parts.append(np.moveaxis(source.read(), 0, -1))
        pixels = np.stack(parts).reshape(series.shape)
    axes = series.axes
    colours = series.shape[axes.index("S")] if "S" in axes else 1
    order = [*(axes.index(axis) for axis in "YX"), *(at for at, axis in enumerate(axes) if axis not in "YX")]
    pixels = pixels.transpose(order).reshape(pixels.shape[axes.index("Y")], pixels.shape[axes.index("X")], -1)
    steps = [[_step(axis, n, channels, planes) for n in range(size)] for axis, size in planes.items()]
    names = [" ".join(parts) for parts in itertools.product(*steps)]
    if colours > 1:
        names = [f"{name} {'red green blue alpha'.split()[n]}" for name in names for n in range(colours)]
    return Image(pixels, band_names=tuple(names))


NAMES = {"C": "channels", "Z": "focus planes", "T": "time points"}


def _step(axis: str, number: int, channels: list[str], planes: dict[str, int]) -> str:
    if axis == "C" and len(channels) == planes["C"]:
        return channels[number]
    return f"{axis.lower() if axis in NAMES else 'p'}{number + 1}"


def _channels(tiff: tifffile.TiffFile) -> list[str]:
    """What the channels are called, for example DAPI."""
    try:
        if tiff.is_ome:
            found = _ome(tiff, "Channel")
            names = [channel.get("Name", "") for channel in found]
            return names if all(names) and len(set(names)) == len(names) else []
        if tiff.is_stk and tiff.stk_metadata["NumberPlanes"] == 1:
            return [tiff.stk_metadata["Name"]] if tiff.stk_metadata.get("Name") else []
        if tiff.is_imagej:
            names = tiff.imagej_metadata.get("Labels") or []
            own = not any(re.match(r"[czt]:\d", name) for name in names)  # Fiji writes the place in the stack there
            return names if own and all(names) and len(set(names)) == len(names) else []
    except BAD_METADATA:
        pass
    return []


BAD_METADATA = (KeyError, ValueError, TypeError, IndexError, AttributeError, ZeroDivisionError, ElementTree.ParseError)


def _ome(tiff: tifffile.TiffFile, tag: str) -> list[ElementTree.Element]:
    """The elements with this name in the first image of an OME description."""
    root = ElementTree.fromstring(tiff.ome_metadata)  # noqa: S314 - expat refuses entities that grow without end
    pixels = next(entry for entry in root.iter() if entry.tag.endswith("}Pixels") or entry.tag == "Pixels")
    return [pixels] if tag == "Pixels" else [entry for entry in pixels if entry.tag.rpartition("}")[2] == tag]


def _pixel_size(tiff: tifffile.TiffFile) -> PixelSize | None:
    """Only what a microscope or a person measured. The print resolution of a file, such as 72 dpi, says nothing."""
    x = y = unit = None
    try:
        if tiff.is_ome:
            (pixels,) = _ome(tiff, "Pixels")
            x, y = pixels.get("PhysicalSizeX"), pixels.get("PhysicalSizeY")
            unit = pixels.get("PhysicalSizeXUnit", "um")
            if pixels.get("PhysicalSizeYUnit", "um") != unit:
                return None
        elif tiff.is_imagej:
            unit = tiff.imagej_metadata.get("unit")
            tags = tiff.pages[0].tags
            (dots_x, per_x), (dots_y, per_y) = tags["XResolution"].value, tags["YResolution"].value
            x, y = per_x / dots_x, per_y / dots_y
        elif tiff.is_stk:
            found = tiff.stk_metadata
            if found["SpatialCalibration"]:
                x, y, unit = found["XCalibration"], found["YCalibration"], found["CalibrationUnits"]
        elif tiff.is_metaseries:
            plane = tiff.metaseries_metadata["PlaneInfo"]
            if plane["spatial-calibration-state"]:
                x, y = plane["spatial-calibration-x"], plane["spatial-calibration-y"]
                unit = plane["spatial-calibration-units"]
        unit = UNITS.get(str(unit).strip().lower())
        return PixelSize.of(float(x), unit, float(y)) if unit and x and y else None
    except BAD_METADATA:
        return None
