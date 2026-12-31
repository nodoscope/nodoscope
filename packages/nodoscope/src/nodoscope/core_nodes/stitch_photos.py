from __future__ import annotations

import contextlib
import difflib
import hashlib
import io
import json
import math
import re
import shlex
import time
import uuid
from collections import Counter
from collections.abc import Collection as Several
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple

import numpy as np
from scipy.spatial import cKDTree

from nodoscope.core_nodes import _camera, _nodeodm
from nodoscope.core_nodes._checks import several
from nodoscope.core_nodes._nodeodm import NoAnswer, Refused, Service
from nodoscope.core_nodes._open import open_image
from nodoscope.core_nodes._opendronemap import Installed
from nodoscope_sdk import (
    Advanced,
    Cancelled,
    Choices,
    Collection,
    Context,
    File,
    Image,
    Label,
    NodeError,
    Number,
    Picker,
    node,
)
from nodoscope_sdk.raster import TIFF_ENDINGS

Stitcher = Service | Installed
VERSION = "1.0.0"
MAP, SHOTS = "odm_orthophoto/odm_orthophoto.tif", "odm_report/shots.geojson"
USUAL = "http://127.0.0.1:3000"  # where the service is if nobody says anything else
FEWEST = 3  # photos, and also ground control points
FINEST = 0.1  # cm. OpenDroneMap makes the pixels as fine as those of the photos, but never finer
PAUSE = 1.0  # seconds between two questions how far it is
LOST = 180  # seconds without an answer until the node gives up
MOST_LEFT_OUT = 0.05  # of the photos. Usually, the first and the last ones of a flight
SMALLEST = 20  # photos in a group. Fewer hold together badly
NEIGHBOURS = 8  # photos around each one that a group takes from the groups beside it
#: Bytes that OpenDroneMap 3.6.2 needs for each pixel of a photo, in each process. Measured
FOR_PHOTO = 25
LAST = 200  # lines that people can read if it fails
#: The address of a computer that gets the photos. A workflow can come from anybody, so none may choose where they go
ELSEWHERE = "sm-cluster"
PLACE = "NODOSCOPE_NODEODM"  # a setting of the computer: the address of the service, if it isn't the usual one


class _Step(NamedTuple):
    """A part of the work of OpenDroneMap."""

    begins: str  # with this line
    fast: int  # so much of the whole time is over then, in %, with the fast method. Measured
    exact: int
    text: str
    each: str = ""  # it prints a line like this for each photo, or for each pair of photos


STEPS = (
    _Step("Initializing", 0, 0, "Getting ready"),
    _Step("Running dataset stage", 1, 3, "Reading the photos"),
    _Step(" detect_features ", 2, 4, "Looking for details in the photos", "Found .+ points in|Skip recomputing"),
    _Step(" match_features ", 17, 11, "Comparing pairs of photos", "DEBUG: Matching .+ and "),
    _Step(" create_tracks ", 28, 14, "Finding out where each photo was taken", "Adding .+ to the reconstruction"),
    _Step(" export_geocoords ", 60, 28, "Straightening the photos", "Undistorting image"),
    _Step("Running openmvs stage", 73, 31, "Measuring how high everything is"),
    _Step("Running odm_meshing stage", 73, 67, "Building the surface"),
    _Step("Running mvs_texturing stage", 74, 80, "Laying the photos on the surface"),
    _Step("Running odm_georeferencing stage", 92, 96, "Finding the place on the ground"),
    _Step("Running odm_dem stage", 92, 97, "Measuring how high everything is"),
    _Step("Running odm_orthophoto stage", 92, 97, "Drawing the map"),
    _Step("Running odm_report stage", 99, 99, "Packing the map"),
    _Step("Running merge stage", 100, 100, "Joining the groups"),  # only if there are groups
)
#: In a flight that is stitched in groups, this is done for one group after the other, and what comes afterwards as well
POSITIONS = 4
JOINING = 93  # in %, when all groups are ready


@node(
    id="core.stitch_photos",
    version=VERSION,
    name="Stitch photos",
    category="Prepare",
    at_once=1,
    program="[photos!=1] opendronemap",
    cite=("[photos!=1] https://github.com/OpenDroneMap/ODM",),
    method=(
        "[photos!=1] [method=fast] The {photos} photos were stitched to one map with OpenDroneMap, with its fast "
        "orthophoto method.",
        "[photos!=1] [method=exact] The {photos} photos were stitched to one map with OpenDroneMap, with a model of "
        "the surface.",
        "[photos!=1] [points] Ground control points were used.",
        "[photos!=1] The pixels of the map were set to {size}.",
        "[photos!=1] They were stitched in groups of about {group} photos, which were joined afterwards.",
        "[photos!=1] These settings of OpenDroneMap were changed: {more}.",
    ),
)
def stitch_photos(
    ctx: Context,
    photos: Collection[Image],
    points: Annotated[File | None, Label("Ground control points"), Picker(".txt")] = None,
    method: Annotated[
        Literal["fast", "exact"], Choices(fast="Fast, for fields", exact="Exact, for trees and buildings")
    ] = "fast",
    size: Annotated[float | None, Label("Pixel size"), Number(min=FINEST, unit="cm")] = None,
    group: Annotated[int | None, Label("Photos at once"), Number(min=SMALLEST), Advanced] = None,
    more: Annotated[str, Label("Other settings"), Advanced] = "",
) -> Image:
    """Make one map of the photos from a drone flight. A map that is finished already goes through as it is.

    The photos have to overlap. For fields, 70 % is enough, and for trees and buildings about 80 %. Connect Load images
    directly, because only the camera's own files say where the photos were taken.

    The map has real sizes, and it is on the right place of the ground. But the positions of most drones are off by a
    few metres. If your plots come from another map, use ground control points, or draw the plots on this one.

    OpenDroneMap does the work, a free program that the editor brings after a click. It took 11 minutes for 86 photos on
    a laptop with 16 GB of memory. If you close Nodoscope in the meantime, the next run goes on where this one was. A
    flight that is too large for the memory is stitched in groups.

    Args:
        photos: All photos of one flight, or one finished map
        points: Places that you measured on the ground, in a file like gcp_list.txt of OpenDroneMap
        method: Exact needs much more time and memory
        size: Of the map. Empty means as fine as the photos
        group: Empty means as many as fit into the memory. Where two groups meet, the map can be off by a few decimetres
        more: Of OpenDroneMap, as in its documentation, for example --rolling-shutter --feature-quality ultra
    """
    finished = next((image for image in photos.values() if image.info.crs), None)
    if finished and len(photos) == 1:
        size = f" It keeps its pixels of {finished.pixel_size}." if finished.pixel_size else ""
        ctx.log(f"{finished.name} is a finished map, so there was nothing to stitch.{size}")
        if points:
            ctx.warn(f"The ground control points weren't used, because {finished.name} is a finished map.")
        return finished
    if finished:
        raise NodeError(
            f"{finished.name} is a finished map. Only photos can be stitched.",
            hint='Choose one map, or all photos of a flight. For several maps, choose "Bypass" in the menu of this '
            "node.",
        )
    if len(photos) < FEWEST:
        raise NodeError(
            f"{several(len(photos), 'photo is', 'photos are')} not enough for a map.",
            hint="Connect all photos of a flight. This node also needs all of them if you only try something. "
            "A finished map works as well if its file says where it is, as GeoTIFF files do.",
        )
    files = _names(photos)
    marks = _marks(points, files) if points else ""
    stitcher, about = _find(ctx)
    settings = _settings(stitcher, method, size, more)
    if about.get("maxImages") and len(files) > about["maxImages"]:
        raise NodeError(f"This OpenDroneMap takes at most {about['maxImages']:,} photos, and here are {len(files):,}.")
    seen = _read(ctx, files.values())
    without = [photo.name for photo in seen if photo.place is None]
    if len(without) == len(files) and not marks:
        if size:
            raise NodeError(
                "These photos don't say where they were taken, so nobody knows how large a pixel is.",
                hint="Leave the pixel size empty, or connect a file with ground control points.",
            )
        ctx.warn("The photos don't say where they were taken. So the map has no place on the ground, and no scale.")
    elif without and not marks:
        ctx.warn(f"{several(len(without), 'photo has', 'photos have')} no position, such as {without[0]}.")
    pixels = max(photo.pixels for photo in seen)
    settings = _groups(ctx, seen, group, stitcher, about, pixels) | settings
    task = _identity([photo.sha256 for photo in seen], [VERSION, *files, settings, marks])
    settings = _processes(stitcher, about, pixels) | settings
    try:
        if not stitcher.goes_on(task):
            _send(ctx, stitcher, task, files, settings, marks)
        _wait(ctx, stitcher, task, _Said(method, len(files), stitcher.more_memory))
        image = _bring(ctx, stitcher, task, files)
        _forget(stitcher, task)
    except (Cancelled, NodeError):
        _forget(stitcher, task)
        raise
    except NoAnswer as problem:
        raise NodeError(
            f"OpenDroneMap doesn't answer any more: {problem}",
            hint="Is Docker still running? Run this again. What OpenDroneMap has done so far isn't lost.",
        ) from problem
    except Refused as problem:
        raise NodeError(f"OpenDroneMap says: {problem}") from problem
    ctx.log(f"Stitched by OpenDroneMap {about['engineVersion']}.")
    return image


# --- before it starts ---


def _names(photos: Collection[Image]) -> dict[str, Path]:
    """The files of the camera, by a name for each that OpenDroneMap can use. Usually it is the one of the file."""
    paths: dict[str, Path] = {}
    for item, photo in photos.items():
        if photo.path is None or not _from_camera(photo.path):
            raise NodeError(
                f"{photo.name} isn't the file of a camera any more.",
                hint="Connect Load images directly to this node, without other nodes in between.",
            )
        paths[item] = photo.path
    often = Counter(_plain(path.name).casefold() for path in paths.values())
    found: dict[str, Path] = {}
    for item, path in paths.items():
        name = _plain(path.name)
        if often[name.casefold()] > 1:  # photos from several folders
            name = f"{_plain(str(Path(item).with_suffix('')))}_{len(found)}{path.suffix}"
        found[name] = path
    return found


def _plain(name: str) -> str:
    """Ground control points are in a file with spaces between its columns, so a name can't have any."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)


def _from_camera(path: Path) -> bool:
    """Other nodes save their images as TIFF files, which don't name a camera."""
    return path.suffix.lower() not in TIFF_ENDINGS or bool(_camera.read(path).maker)


@dataclass(frozen=True)
class _Photo:
    name: str
    sha256: str
    pixels: int
    place: tuple[float, float] | None  # latitude and longitude, in degrees


def _read(ctx: Context, paths: Several[Path]) -> list[_Photo]:
    found = []
    for path in ctx.each(paths, text="Reading the photos"):
        with path.open("rb") as file:
            sha256 = hashlib.file_digest(file, "sha256").hexdigest()
        camera = _camera.read(path)
        found.append(_Photo(path.name, sha256, math.prod(camera.size), camera.place))
    return found


def _marks(file: File, photos: dict[str, Path]) -> str:
    """The ground control points, with the names that the photos have for OpenDroneMap."""
    known: dict[str, list[str]] = {}
    for name, path in photos.items():
        known.setdefault(_plain(path.name).casefold(), []).append(name)
    text = file.path.read_text(encoding="utf-8-sig", errors="replace")
    lines = [(at, line.strip()) for at, line in enumerate(text.splitlines(), 1)]
    lines = [(at, line) for at, line in lines if line and not line.startswith("#")]
    hint = "Its first line names the projection, such as EPSG:32630. Each other line has x, y and height, then the "
    hint += "column and row of the pixel, and the name of the photo."
    if not lines or (len(lines[0][1].split()) >= 6 and "+" not in lines[0][1]):
        raise NodeError(f"{file.name} doesn't begin with a projection.", hint=hint)
    found, places, strangers = [lines[0][1]], set(), []
    for at, line in lines[1:]:
        parts = line.split()
        try:
            numbers = [float(part) for part in parts[:5]]
        except ValueError:
            numbers = []
        if len(numbers) < 5 or len(parts) < 6:
            raise NodeError(f"Line {at} of {file.name} isn't a ground control point.", hint=hint)
        same = known.get(_plain(parts[5]).casefold(), [])
        if len(same) > 1:
            raise NodeError(f"{file.name} names {parts[5]}, but there are {len(same)} photos with this name.")
        if not same:
            strangers.append(parts[5])
            continue
        places.add(tuple(numbers[:3]))
        found.append("\t".join([*parts[:5], same[0], *parts[6:]]))
    if len(places) < FEWEST:
        lacking = f" It names photos that aren't here, such as {strangers[0]}." if strangers else ""
        raise NodeError(
            f"{file.name} has {several(len(places), 'point', 'points')} on these photos, but {FEWEST} are needed."
            + lacking,
            hint="Five points or more are better, and each of them should be on at least three photos.",
        )
    return "\n".join([*found, ""])


def _find(ctx: Context) -> tuple[Stitcher, dict[str, Any]]:
    """OpenDroneMap, if it is there."""
    if ctx.program.folder:
        program = Installed(Path(ctx.program.folder), Path(ctx.program.work))
        return program, program.about()
    service = Service(ctx.program.address or USUAL)
    try:
        about = service.about()
    except NoAnswer as problem:
        missing = ctx.program.missing or f"OpenDroneMap doesn't answer at {service.address}."
        raise NodeError(f"{missing} It makes the map.", hint=ctx.program.hint) from problem
    except Refused as problem:
        raise NodeError(f"OpenDroneMap at {service.address} says: {problem}") from problem
    if about is None:
        raise NodeError(
            f"Another program answers at {service.address}, where OpenDroneMap should be.",
            hint=f"Start OpenDroneMap with another number, such as 3001, and set {PLACE} to http://127.0.0.1:3001",
        )
    return service, about


def _groups(
    ctx: Context, photos: list[_Photo], group: int | None, stitcher: Stitcher, about: dict[str, Any], pixels: int
) -> dict[str, Any]:
    """OpenDroneMap can stitch a flight in groups. That needs less memory, but each group is a little off by itself."""
    places = [photo.place for photo in photos if photo.place]
    if group is None:
        # Always the same on this computer, whatever else is open. Otherwise the next run couldn't go on
        memory = about.get("totalMemory") or 0
        each = stitcher.for_map * pixels
        if not memory or len(places) < len(photos) or each * _as_photos(len(photos)) < 0.9 * memory:
            return {}
        group = SMALLEST
        while each * _as_photos(1.4 * (group + 1)) < 0.75 * memory:  # with the photos around it
            group += 1
        if group < len(photos):
            ctx.warn(
                f"The photos are stitched in groups of about {group}, because OpenDroneMap has only {memory / 1e9:.1f} "
                "GB of memory for the whole map. Where two groups meet, it can be off by a few decimetres."
            )
    if group >= len(photos):
        return {}
    if len(places) < len(photos):
        raise NodeError(
            "Only photos that say where they were taken can be stitched in groups.",
            hint='Leave "Photos at once" empty.',
        )
    middle = math.cos(math.radians(places[0][0]))
    ground = np.array([(north, east * middle) for north, east in places]) * 111_320  # metres
    nearest, _ = cKDTree(ground).query(ground, k=NEIGHBOURS + 1)  # the first is the photo itself
    return {"split": group, "split-overlap": max(1, round(float(np.median(nearest[:, -1])), 1))}


def _as_photos(count: float) -> float:
    """The size of a map of so many photos, in photos. They show mostly what their neighbours show too: about three
    quarters in the direction of flight, and two thirds across it."""
    along = math.sqrt(1.7 * count)
    across = count / along
    return (1 + (along - 1) / 4) * (1 + (across - 1) / 3)


def _processes(stitcher: Stitcher, about: dict[str, Any], pixels: int) -> dict[str, Any]:
    """OpenDroneMap would use one for each core. With large photos, that needs too much memory."""
    cores, memory = about.get("cpuCores") or 0, about.get("totalMemory") or 0
    if isinstance(stitcher, Installed):  # it shares the memory with everything else that is open
        memory = max(memory / 2, about["availableMemory"])
    most = int(0.6 * memory / (FOR_PHOTO * pixels))
    return {"max-concurrency": max(1, min(cores, most))} if cores and memory else {}


def _settings(stitcher: Stitcher, method: str, size: float | None, more: str) -> dict[str, Any]:
    known = stitcher.options()
    usual = {
        "fast-orthophoto": method == "fast",
        "skip-3dmodel": True,
        "skip-report": True,
        "optimize-disk-space": True,
        "orthophoto-resolution": size or FINEST,
    }
    return {name: value for name, value in usual.items() if name in known} | _given(more, known)


def _given(text: str, known: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """As people write them in a terminal: --feature-quality ultra --rolling-shutter. Or: feature-quality=ultra"""
    try:
        words = iter([word.strip(",;") for word in shlex.split(text)])
    except ValueError as problem:
        raise NodeError(f"Other settings can't be read: {problem}.") from problem
    found: dict[str, Any] = {}
    for word in filter(None, words):
        name, has_value, value = word.lstrip("-").partition("=")
        if name not in known:
            near = difflib.get_close_matches(name, known, 3)
            raise NodeError(
                f'OpenDroneMap has no setting "{name}".',
                hint=f"Do you mean {' or '.join(near)}?" if near else "See https://docs.opendronemap.org/arguments",
            )
        if known[name]["type"] == "bool":
            found[name] = value.lower() not in ("false", "no", "off", "0")
            continue
        value = value if has_value else next(words, "")
        if not value:
            raise NodeError(f'The setting "{name}" of OpenDroneMap needs a value, such as --{name} 3.')
        if name == ELSEWHERE:
            raise NodeError(
                f'Workflows don\'t use "{name}", because it sends the photos to another computer.',
                hint=f"To stitch there, start OpenDroneMap on it, and set {PLACE} to its address.",
            )
        # For each group of photos, OpenDroneMap starts itself again through a shell, with quotes around each setting
        # but without a look at what is inside. So a workflow could run a command there.
        if not re.fullmatch(r"[\w.+-]+", value):
            hint = "Only letters, numbers and . + - _ are possible, and no files, addresses or JSON."
            raise NodeError(f'"{value}" can\'t be the value of "{name}".', hint=hint)
        found[name] = value
    return found


def _identity(hashes: list[str], more: list[Any]) -> str:
    """Always the same for the same photos and settings, so that the next run finds what an earlier one has started."""
    content = hashlib.sha256(json.dumps([hashes, more]).encode())
    return str(uuid.UUID(bytes=content.digest()[:16], version=4))


# --- while it works ---


def _send(
    ctx: Context, stitcher: Stitcher, task: str, photos: dict[str, Path], settings: dict[str, Any], marks: str
) -> None:
    stitcher.forget(task)  # what an earlier run left behind
    stitcher.begin(task, settings, [MAP, SHOTS])
    for name, path in ctx.each(photos.items(), total=len(photos), text="Giving the photos to OpenDroneMap"):
        with path.open("rb") as file:
            stitcher.add(task, name, file, path.stat().st_size)
    if marks:
        content = marks.encode()
        stitcher.add(task, "gcp_list.txt", io.BytesIO(content), len(content))
    stitcher.start(task)


class _Said:
    """What OpenDroneMap has printed, and how far it is."""

    def __init__(self, method: str, photos: int, more_memory: str) -> None:
        self.lines: list[str] = []
        self._more_memory = more_memory
        self._begins = [getattr(step, method) for step in STEPS] + [100]
        self._start = self._since = time.monotonic()  # of all, and of this step
        self._step, self._percent = 0, 0.0
        self._photos, self._done, self._total = photos, 0, photos
        self._group, self._groups = 0, 0  # this one, and how many there are

    def add(self, lines: list[str]) -> None:
        self.lines += lines
        for line in lines:
            print(line)  # into the log of this process
            if found := re.search(r"split into (\d+) submodels", line):
                self._groups, self._photos = int(found[1]), 0  # it doesn't say how many are in the first group
            elif found := re.search(r"(Reconstructing|Processing) .*submodel_(\d+)", line):
                self._group = int(found[2]) + 1
                self._begin(POSITIONS if found[1] == "Reconstructing" else POSITIONS + 1)
            elif found := re.search(r"Found (\d+) usable images", line):
                self._photos = self._total = int(found[1])
            elif found := re.search(r"Matching (\d+) image pairs", line):
                self._total = int(found[1])
            elif (each := STEPS[self._step].each) and re.search(each, line):
                self._done += 1
            else:
                for number, step in enumerate(STEPS):
                    if step.begins in line and self._can_begin(number):
                        self._begin(number)

    def _can_begin(self, number: int) -> bool:
        """For each group, it starts itself anew and does everything again, but the first steps are done already."""
        if number == len(STEPS) - 1:
            return self._step == number - 1
        return number >= POSITIONS or not self._groups

    def _begin(self, number: int) -> None:
        self._step, self._since = number, time.monotonic()
        self._done, self._total = 0, self._photos

    @property
    def text(self) -> str:
        text = STEPS[self._step].text
        if self._done and self._total:
            text += f": {min(self._done, self._total):,} of {self._total:,}"
        if self._group and POSITIONS <= self._step < len(STEPS) - 1:
            text = f"Group {self._group} of {self._groups}: {text[0].lower()}{text[1:]}"
        return text

    @property
    def percent(self) -> float:
        begin, end = self._span()
        if STEPS[self._step].each:
            share = min(1, self._done / max(1, self._total or self._done))
        else:  # it doesn't say how far it is. So this goes by the time that everything before has taken
            speed = begin / max(1, self._since - self._start)
            share = min(0.9, speed * (time.monotonic() - self._since) / max(1, end - begin))
        self._percent = max(self._percent, begin + share * (end - begin))
        return self._percent

    def _span(self) -> tuple[float, float]:
        """Where this step begins and ends, in % of all the work."""
        begin, end = self._begins[self._step : self._step + 2]
        if not self._group:
            return begin, end
        if self._step == len(STEPS) - 1:
            return JOINING, 100
        first, last = self._begins[POSITIONS], self._begins[POSITIONS + 1]
        until = last
        if self._step > POSITIONS:
            first, last, until = last, 100, JOINING
        before = first + (until - first) * (self._group - 1) / self._groups
        scale = (until - first) / (last - first) / self._groups
        return before + (begin - first) * scale, before + (end - first) * scale

    def failure(self, problem: str) -> NodeError:
        errors = [re.match(r"(?:\[ERROR\]|run\.py: error:) *(.*)", line) for line in self.lines]
        why = " ".join(error[1] for error in errors if error).replace(" The program will now exit.", "")
        details = "\n".join(self.lines[-LAST:])
        if re.search("No space left on device|not enough space on the disk", details):
            return NodeError("The disk is full.", hint="A large flight needs some gigabytes.", details=details)
        if "out of memory" in why or "memory" in problem:  # the second if OpenDroneMap itself was ended
            hint = f'{self._more_memory}, or set "Photos at once" to a smaller number. Or choose the fast method.'
            return NodeError("OpenDroneMap needs more memory than there is.", hint=hint, details=details)
        return NodeError("OpenDroneMap can't make a map of these photos.", hint=why or problem, details=details)


def _wait(ctx: Context, stitcher: Stitcher, task: str, said: _Said) -> None:
    silent = 0.0
    while True:
        try:
            state = stitcher.state(task, len(said.lines))
            silent = 0
        except NoAnswer:
            silent = silent or time.monotonic()
            if time.monotonic() - silent > LOST:
                raise
            ctx.check()
            time.sleep(PAUSE)
            continue
        if state is None:
            raise NodeError("OpenDroneMap has lost this task.", hint="Was it started anew? Then run this again.")
        said.add(state.lines)
        if state.code == _nodeodm.DONE:
            return
        if state.code == _nodeodm.STOPPED:
            raise NodeError("Somebody has stopped this task in OpenDroneMap.")
        if state.code == _nodeodm.FAILED:
            raise said.failure(state.problem)
        waits = state.code == _nodeodm.QUEUED
        ctx.progress(said.percent, 100, "Waiting for other tasks of OpenDroneMap" if waits else said.text)
        time.sleep(PAUSE)


def _forget(stitcher: Stitcher, task: str) -> None:
    """It doesn't matter much if this fails, because OpenDroneMap deletes old tasks after two days."""
    with contextlib.suppress(NoAnswer, Refused):
        stitcher.forget(task)


# --- afterwards ---


def _bring(ctx: Context, stitcher: Stitcher, task: str, photos: dict[str, Path]) -> Image:
    path, shots = ctx.folder / "map.tif", ctx.folder / "shots.json"
    for here, total in stitcher.fetch(task, {MAP: path, SHOTS: shots}):
        ctx.progress(here, total, "Fetching the map")
    if not path.is_file():
        raise NodeError("OpenDroneMap has made no map.", hint="Look at Other settings on this node.")
    used = set(photos)
    if shots.is_file():
        used = {each["properties"]["filename"] for each in json.loads(shots.read_text(encoding="utf-8"))["features"]}
        shots.unlink()
    lacking = [name for name in photos if name not in used]
    if lacking:
        text = f"{several(len(lacking), 'photo has', 'photos have')} no part in the map, such as {lacking[0]}."
        if len(lacking) > MOST_LEFT_OUT * len(photos):
            ctx.warn(f"{text} So a part of the field may be missing.")
        else:
            ctx.log(text)
    image = open_image(ctx, File(path, "map.tif"))
    if image.path != path:  # it is a copy
        path.unlink()
    if image.info.transform and image.info.transform[2] == image.info.transform[5] == 0:
        # Then nothing says where the photos were taken. So that other programs can open the map, OpenDroneMap puts it
        # on the equator, and says that a pixel has 10 cm.
        image = image.with_info(crs=None, transform=None, pixel_size=None)
    return image
