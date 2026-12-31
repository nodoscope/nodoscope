"""A stand-in for NodeODM, for tests without Docker. It answers like version 3.6.2, but its map is always the same.

with NodeODM() as service:
    monkeypatch.setenv("NODOSCOPE_NODEODM", service.address)  # for the server
    call.program = Program(address=service.address)  # for a node without a server

Each question about a task brings it one step further, so tests don't depend on time.
"""

from __future__ import annotations

import io
import itertools
import json
import re
import threading
import zipfile
from dataclasses import dataclass, field
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self
from urllib.parse import parse_qs, urlsplit

import numpy as np
import PIL.Image

from nodoscope.core_nodes._gdal import rasterio
from nodoscope_sdk import Collection, Image

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-5][0-9a-f]{3}-[089ab][0-9a-f]{3}-[0-9a-f]{12}")
MAP, SHOTS = "odm_orthophoto/odm_orthophoto.tif", "odm_report/shots.geojson"
FAILS = "[ERROR]   The program could not process this dataset using the current settings. Check that the images have "
FAILS += "enough overlap. The program will now exit."
OPTIONS = {
    "fast-orthophoto": "bool",
    "skip-3dmodel": "bool",
    "skip-report": "bool",
    "optimize-disk-space": "bool",
    "rolling-shutter": "bool",
    "orthophoto-resolution": "float",
    "feature-quality": "enum",
    "max-concurrency": "int",
    "min-num-features": "int",
    "split": "int",
    "split-overlap": "float",
    "boundary": "string",
    "primary-band": "string",
    "sm-cluster": "string",
}


@dataclass
class Task:
    options: dict[str, Any]
    wanted: list[str]
    files: dict[str, bytes] = field(default_factory=dict)
    code: int = 0  # 0: it waits for photos
    seen: int = 0  # how often somebody asked for its state

    @property
    def photos(self) -> list[str]:
        return [name for name in self.files if not name.endswith(".txt")]


class NodeODM:
    def __init__(self, token: str = "", wrong: str = "", left_out: int = 0, lines: int = 3, port: int = 0) -> None:
        self.token, self.wrong, self.left_out, self.lines = token, wrong, left_out, lines
        self.why = "Cannot process dataset"  # what it says itself if it fails
        self.memory = 8_000_000_000
        self.tasks: dict[str, Task] = {}
        self.asked: list[str] = []  # paths, without the number of the task
        self.hidden = 0  # so many requests get no answer
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                service.answer(self)

            do_POST = do_GET

            def log_message(self, *_: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self._server.daemon_threads = True

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}"

    def __enter__(self) -> Self:
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    # --- answers ---

    def answer(self, request: BaseHTTPRequestHandler) -> None:
        parts = urlsplit(request.path)
        query = {name: values[-1] for name, values in parse_qs(parts.query).items()}
        content = request.rfile.read(int(request.headers.get("Content-Length") or 0))
        found = UUID.search(parts.path)
        path = parts.path.replace(f"/{found[0]}", "") if found else parts.path
        self.asked.append(path)
        if self.hidden:
            self.hidden -= 1
            request.close_connection = True
            return
        try:
            if self.token and query.get("token") != self.token:
                raise ValueError("Invalid authentication token: ")
            form = _form(request.headers["Content-Type"], content) if content else {}
            result = self._do(path, found[0] if found else "", request.headers, form, query)
        except ValueError as problem:
            result = {"error": str(problem)}
        kind = "application/zip" if isinstance(result, bytes) else "application/json; charset=utf-8"
        data = result if isinstance(result, bytes) else json.dumps(result).encode()
        request.send_response(200)
        request.send_header("Content-Type", kind)
        request.send_header("Content-Length", str(len(data)))
        request.end_headers()
        request.wfile.write(data)

    def _do(self, path: str, name: str, headers: Any, form: dict[str, Any], query: dict[str, str]) -> Any:
        if path == "/info":
            about = {"version": "3.6.2", "engineVersion": "3.6.2", "engine": "odm", "maxImages": None}
            return about | {"cpuCores": 8, "totalMemory": self.memory}
        if path == "/options":
            return [{"name": option, "type": kind, "value": ""} for option, kind in OPTIONS.items()]
        if path == "/task/new/init":
            name = headers.get("set-uuid", "")
            if not UUID.fullmatch(name) or (name in self.tasks and self.tasks[name].code):
                raise ValueError(f"Invalid set-uuid: {name}")
            options = {each["name"]: each["value"] for each in json.loads(form["options"])}
            if options.get("feature-quality") == "best":
                raise ValueError(json.dumps([{"name": "feature-quality", "error": "Invalid value best"}]))
            old = self.tasks.get(name)
            self.tasks[name] = Task(options, json.loads(form["outputs"]), old.files if old else {})
            return {"uuid": name}
        name = form.get("uuid", name)
        task = self.tasks.get(name)
        if path in ("/task/new/upload", "/task/new/commit"):
            if task is None or task.code:
                raise ValueError("Invalid uuid (not found)")
            if path.endswith("upload"):
                for file, data in form["images"]:
                    while file in task.files:  # it keeps both
                        file = file.replace(".", "_.", 1)
                    task.files[file] = data
                return {"success": True}
            if not task.files:
                del self.tasks[name]
                raise ValueError("Need at least 1 file.")
            task.code = 10
            return {"uuid": name}
        if task is None or not task.code:
            raise ValueError(f"{name} not found")
        if path == "/task/info":
            return self._state(name, task, int(query.get("with_output", 0)))
        if path == "/task/remove":
            del self.tasks[name]
            return {"success": True}
        if path == "/task/download/all.zip":
            if task.code != 40:
                raise ValueError("Asset not ready")
            return self._archive(task)
        raise ValueError(f"The stand-in for NodeODM doesn't know {path}")

    def _state(self, name: str, task: Task, line: int) -> dict[str, Any]:
        task.seen += 1
        lines = printed(task.photos)
        lines += [self.wrong] if self.wrong else []
        status: dict[str, Any] = {"code": task.code}
        if task.code == 10 and task.seen > 1:
            task.code = 20
        if task.code == 20:
            here = min(len(lines), (task.seen - 1) * self.lines)
            if here == len(lines):
                task.code = 30 if self.wrong else 40
            lines = lines[:here]
            status = {"code": task.code} | ({"errorMessage": self.why} if task.code == 30 else {})
        elif task.code == 10:
            lines = []
        progress = 100 if task.code >= 30 else len(lines)
        return {"uuid": name, "status": status, "progress": progress, "output": lines[line:]}

    def _archive(self, task: Task) -> bytes:
        shots = [{"properties": {"filename": photo}} for photo in task.photos[self.left_out :]]
        placed = len(task.files) > len(task.photos) or any(_has_place(task.files[photo]) for photo in task.photos)
        files = {MAP: a_map(placed), SHOTS: json.dumps({"features": shots}).encode()}
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for name in task.wanted:
                archive.writestr(name, files[name])
        return data.getvalue()


def _form(kind: str, content: bytes) -> dict[str, Any]:
    if not kind.startswith("multipart/form-data"):
        return {name: values[-1] for name, values in parse_qs(content.decode()).items()}
    found: dict[str, Any] = {}
    for part in BytesParser(policy=HTTP).parsebytes(f"Content-Type: {kind}\r\n\r\n".encode() + content).iter_parts():
        about = part["Content-Disposition"].params
        data = part.get_payload(decode=True)
        if "filename" in about:
            found.setdefault(about["name"], []).append((about["filename"], data))
        else:
            found[about["name"]] = data.decode()
    return found


# --- what goes in and what comes out ---


def printed(photos: list[str], groups: int = 0) -> list[str]:
    """The lines of version 3.6.2 that say how far it is, and some others. The photos can be stitched in groups."""

    def program(does: str) -> str:
        return f'[INFO]    running "/code/SuperBuild/install/bin/opensfm/bin/opensfm" {does} "/data/opensfm"'

    def begins(count: int) -> list[str]:
        lines = ["[INFO]    Initializing ODM 3.6.2", "[INFO]    Running dataset stage"]
        lines += [f"[INFO]    Found {count} usable images", "[INFO]    Running split stage"]
        return lines + ([] if groups and count == len(photos) else ["[INFO]    Running merge stage"])

    def finds(some: list[str]) -> list[str]:
        lines = [program("create_tracks"), program("reconstruct")]
        return lines + [f"2026-12-25 14:16:48,805 INFO: Adding {photo} to the reconstruction" for photo in some]

    def draws(some: list[str]) -> list[str]:
        lines = [program("export_geocoords --reconstruction")]
        lines += [f"2026-12-25 14:18:14,325 DEBUG: Undistorting image {photo}" for photo in some]
        lines += ["[INFO]    Finished opensfm stage", "[INFO]    Running odm_filterpoints stage"]
        for stage in ("odm_meshing", "mvs_texturing", "odm_georeferencing", "odm_dem", "odm_orthophoto", "odm_report"):
            lines += [f"[INFO]    Running {stage} stage", f"[INFO]    Finished {stage} stage"]
        return [*lines, "[INFO]    Running odm_postprocess stage"]

    lines = [*begins(len(photos)), "[INFO]    Running opensfm stage", program("detect_features")]
    lines += [f"2026-12-25 14:25:13,777 DEBUG: Found 2905 points in {n}.79s" for n, _ in enumerate(photos)]
    pairs = [f"{one} and {other}" for one, other in itertools.pairwise(photos)]
    lines += [program("match_features"), f"2026-12-25 14:25:15,084 INFO: Matching {len(pairs)} image pairs"]
    lines += [f"2026-12-25 14:25:16,560 DEBUG: Matching {pair}.  Matcher: FLANN" for pair in pairs]
    if not groups:
        return lines + finds(photos) + draws(photos)
    lines.append(f"[INFO]    Dataset has been split into {groups} submodels. Reconstructing each submodel...")
    parts = [photos[n::groups] for n in range(groups)]
    for n, part in enumerate(parts):
        lines += [f"[INFO]    Reconstructing /data/submodels/submodel_{n:04}/opensfm", *finds(part)]
    lines.append("[INFO]    Aligning submodels...")
    for n, part in enumerate(parts):
        lines += [f"[INFO]    Processing submodel_{n:04}", *begins(len(part)), *draws(part)]
    return [*lines, "[INFO]    Running merge stage", "[INFO]    Running odm_postprocess stage"]


def _has_place(photo: bytes) -> bool:
    return bool(PIL.Image.open(io.BytesIO(photo)).getexif().get_ifd(0x8825))


def a_map(placed: bool) -> bytes:
    """40 x 30 pixels of 2 cm, in Spain. One corner is empty. Without a place, it says something that isn't true."""
    pixels = np.random.default_rng(1).integers(1, 255, (4, 30, 40), "uint8")
    pixels[3] = 255
    pixels[3, :5, :10] = 0
    place = rasterio.Affine(0.02, 0, 341346.6, 0, -0.02, 4589824.2) if placed else rasterio.Affine.scale(0.1, -0.1)
    about = {"driver": "GTiff", "width": 40, "height": 30, "count": 4, "dtype": "uint8", "crs": "EPSG:32630"}
    with rasterio.MemoryFile() as memory:
        with memory.open(**about, transform=place, photometric="RGB", alpha="YES", compress="deflate") as file:
            file.write(pixels)
        return bytes(memory.getbuffer())


def flight(folder: Path, count: int = 4, place: bool = True) -> Collection[Image]:
    paths = [photo(folder / f"DJI_{number:04}.JPG", number, place) for number in range(1, count + 1)]
    return Collection({path.stem: Image.open(path) for path in paths})


def photo(path: Path, number: int = 0, place: bool = True) -> Path:
    """A small photo with what a drone writes into it."""
    exif = PIL.Image.Exif()
    exif[271], exif[272] = "DJI", "FC6310"
    if place:
        exif.get_ifd(0x8825).update({1: "N", 2: (41.0, 26.0, 38.0 + number / 10), 3: "W", 4: (4.0, 53.0, 50.0)})
    pixels = np.random.default_rng(number).integers(0, 255, (30, 40, 3), "uint8")
    path.parent.mkdir(parents=True, exist_ok=True)
    PIL.Image.fromarray(pixels).save(path, exif=exif)
    return path
