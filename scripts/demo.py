"""The demo on the web site: the real editor, which plays a recording instead of asking a server.

    npm run demo                                                    # in frontend/
    uv run --no-sync python scripts/demo.py <new folder> [--quick]

Writes the folder `demo` of the site. For that, Nodoscope runs three of its templates on this computer, with every
setting that a visitor can choose, and this keeps all that the server says. `frontend/src/demo/` plays it.
Needs some minutes and 3 GB of free memory.

With --quick, there are two settings for each template, and one image that can be tried alone. That is for the tests,
and so is `answers.json`: what the server says in some situations, for a comparison with the page.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path, PurePath
from typing import Any

from PIL import Image as Pillow

from nodoscope import __version__
from nodoscope.contracts import RunRecord, Workflow
from nodoscope.contracts.api import (
    CheckRequest,
    CheckResult,
    ItemList,
    ItemResult,
    ItemView,
    Library,
    ModelInfo,
    OpenedWorkflow,
    Pyramid,
    ResultItem,
    RowsPage,
    RunInfo,
    RunRequest,
    RunView,
    TemplateInfo,
)
from nodoscope.contracts.base import Contract
from nodoscope.core_nodes._look import GAMMA
from nodoscope.server.client import Client, find

PAGE = Path(__file__).resolve().parents[1] / ".cache" / "demo"  # where `npm run demo` puts it
PREVIEW = 512  # pixels, as canvas/Preview.tsx asks for it
ROWS = 1000  # of one answer
SERVERS = 2  # that work at the same time. Each needs about 1.5 GB of memory
PATIENCE = 90.0  # seconds until a server has started
ALONE = 10  # minutes until a server ends by itself, if this script has been stopped
LIGHT = {"node", "state", "done", "total", "cached", "warned", "text"}  # of what the server says about a node
PICTURES = (".png", ".jpg", ".jpeg")
NOTE = {"width": 584, "height": 190}  # on the canvas, so that a guide fits in
SHEETS = (".csv", ".xlsx")


@dataclass(frozen=True)
class Scene:
    """A template, and the setting that a visitor can change."""

    template: str
    node: str
    setting: str
    values: tuple[float, ...]
    step: float  # between two of them
    guide: str  # beside the canvas, instead of the notes of the template
    quick: tuple[float, float]  # the values for the tests
    muted: str  # a node that nothing else needs, for the tests


def steps(first: float, last: float, step: float) -> tuple[float, ...]:
    return tuple(round(first + step * number, 2) for number in range(round((last - first) / step) + 1))


SCENES = (
    Scene(
        "count-nuclei",
        node="threshold",
        setting="adjust",
        values=steps(0.5, 1.5, 0.05),
        step=0.05,
        guide="""1. Press "Run". Each node lights up while it works, and then shows its result.
2. Click on the picture in "Compare with ground truth". Blue outlines are right, yellow nuclei were missed, and orange \
ones are wrong.
3. Move "Adjust" in "Threshold", and press "Try on this image". Only the nodes behind it work again, and the numbers \
below the picture change.
4. Press "Run" again, now for all images. Then click on the file in "Report". It says how good the count is, and has a \
text for the methods section of a paper.""",
        quick=(0.85, 1.1),
        muted="save_counts",
    ),
    Scene(
        "count-trees-map",
        node="trees",
        setting="smallest",
        values=steps(0, 6, 0.5),
        step=0.5,
        guide="""1. Press "Run". Each node lights up while it works, and then shows its result.
2. Click on the picture in "Trees in each block". The map shows every tree that was counted. A row that you choose in \
the table is also chosen on the map.
3. Type 4 as "Smallest" in "Trees, no weeds", and press "Run" again. Now only trees of 4 m² or more count.
4. Click on the file in "Report". It has the numbers, the map, and a text for the methods section of a paper. It says \
"Not validated", because nobody has counted these trees by hand. On your own computer, you can do that in "Count by \
hand", and the report says how far off the count is.""",
        quick=(1.5, 3),
        muted="save_trees",
    ),
    Scene(
        "green-cover",
        node="plants",
        setting="value",
        values=steps(0, 6, 0.5),
        step=0.5,
        guide="""1. Press "Run". Each node lights up while it works, and then shows its result.
2. Click on the picture in "Cover of each field". The table below the map says how much of each field is green. A row \
that you choose there is also chosen on the map.
3. Type 4 as "Value" in "Green plants", and press "Run" again. Now only a stronger green counts as a plant.
4. Click on the file in "Report". It has the numbers, a map of the results, and a text for the methods section of a \
paper.""",
        quick=(2, 3),
        muted="save_fields",
    ),
)


@dataclass
class Take:
    """A run with one setting, for all images or for one of them."""

    value: float
    only: str | None
    view: RunView
    seconds: dict[str, float]
    items: dict[str, dict[str, Any]]  # by item and node, what the node has made
    lists: dict[str, ItemList]


@dataclass
class Shelf:
    """Where the results are kept, for all recorders. Each of these is a list of their short names."""

    out: Path
    kept: set[str] = field(default_factory=set)
    #: Only of runs with all images. A report about one image is as large, and rarely wanted
    pages: set[str] = field(default_factory=set)
    #: What people can save, with the settings that the template begins with. For all, they would take most of the space
    files: set[str] = field(default_factory=set)


@dataclass
class Recorder:
    """Talks to one server, and writes what it says."""

    client: Client
    shelf: Shelf

    def takes(self, scene: Scene, flow: Workflow, values: tuple[float, ...], quick: bool) -> Iterator[Take]:
        usual = flow.nodes[scene.node].params[scene.setting]
        for value in values:
            together = self.take(value, changed(scene, flow, value), files=value == usual)
            yield together
            for key in [*together.items][: 1 if quick else None]:
                yield self.take(value, changed(scene, flow, value), key)

    def take(self, value: float, flow: Workflow, only: str | None = None, files: bool = False) -> Take:
        run = finished(self.client, RunRequest(workflow=flow, only=[only] if only else None))
        name = run.info.id
        record = self.client.read(RunRecord, "GET", f"runs/{name}/record")
        lists = {
            each.node: listed(self.client.read(ItemList, "GET", f"results/{name}/nodes/{each.node}/items"))
            for each in run.nodes if each.total
        }  # fmt: skip
        keys = [only] if only else max((each.keys for each in lists.values()), key=len)
        return Take(
            value, only, run,
            {node: each.seconds for node, each in record.nodes.items()},
            {key: self._item(name, key, pages=not only, files=files) for key in keys},
            lists,
        )  # fmt: skip

    def _item(self, run: str, key: str, pages: bool, files: bool) -> dict[str, Any]:
        view = self.client.read(ItemView, "GET", f"results/{run}/item", key=key)
        found = {}
        for node, result in view.nodes.items():
            for item in chain.from_iterable(result.outputs.values()):
                name = short(item.id)
                folder = self.shelf.out / "made" / name
                if name not in self.shelf.kept:
                    self.shelf.kept.add(name)
                    folder.mkdir(parents=True, exist_ok=True)
                    self._write(item, folder)
                if pages and item.name.endswith(".html") and name not in self.shelf.pages:
                    self.shelf.pages.add(name)
                    (folder / "page.html").write_bytes(self.client.ask("GET", "artifact/page", id=item.id)[1])
                if files and item.type == "File" and name not in self.shelf.files:
                    self.shelf.files.add(name)
                    place = f"results/{run}/nodes/{node}/file"
                    (folder / item.name).write_bytes(self.client.ask("GET", place, artifact=item.id)[1])
            # Whether this server only had to remember it is nobody's business.
            found[node] = named(result) | {"state": "done"}
        return found

    def _write(self, item: ResultItem, folder: Path) -> None:
        """What the viewer shows of it."""
        ending = PurePath(item.name).suffix.lower() if item.type == "File" else ""
        if item.raster or ending in PICTURES:
            self._picture(item, folder)
        if item.rows or ending in SHEETS:
            write(folder / "rows.json", self._rows(item.id))
        if item.type in ("Objects", "Regions"):
            for what, query in (("points", {}), ("shapes", {"limit": 100_000})):
                (folder / f"{what}.bin").write_bytes(self.client.ask("GET", f"artifact/{what}", id=item.id, **query)[1])

    def _picture(self, item: ResultItem, folder: Path) -> None:
        about = self.client.read(Pyramid, "GET", "artifact/describe", id=item.id)
        write(folder / "about.json", plain(about))
        for level in range(about.levels):
            wide, high = (-(-side // (about.tile << level)) for side in (about.width, about.height))
            for x, y in ((x, y) for y in range(high) for x in range(wide)):
                tile = self.client.ask("GET", "artifact/tile", id=item.id, level=level, x=x, y=y)
                save_picture(folder / f"{level}-{x}-{y}.webp", *tile, photo=about.colour)
        preview = self.client.ask("GET", "artifact/preview", id=item.id, size=PREVIEW)
        save_picture(folder / "small.webp", *preview, photo=about.colour)

    def _rows(self, name: str) -> dict[str, Any]:
        """The whole table."""
        page = self.client.read(RowsPage, "GET", "artifact/rows", id=name, limit=ROWS)
        rows = page.rows
        while len(rows) < page.total:
            rows += self.client.read(RowsPage, "GET", "artifact/rows", id=name, offset=len(rows), limit=ROWS).rows
        return {"columns": [plain(column) for column in page.columns], "rows": rows}


def short(name: str) -> str:
    """Of a result, in the demo. The real one is long, and stands in every address."""
    return hashlib.blake2b(name.encode(), digest_size=6).hexdigest()


def named(result: ItemResult) -> dict[str, Any]:
    """With the short names."""

    def by_port(outputs: dict[str, list[ResultItem]]) -> dict[str, list[ResultItem]]:
        return {
            port: [each.model_copy(update={"id": short(each.id)}) for each in items] for port, items in outputs.items()
        }

    older = result.older and result.older.model_copy(update={"outputs": by_port(result.older.outputs)})
    return plain(result.model_copy(update={"outputs": by_port(result.outputs), "older": older}))


def listed(found: ItemList) -> ItemList:
    return found.model_copy(update={"states": ["done"] * len(found.keys)})


def changed(scene: Scene, flow: Workflow, value: float) -> Workflow:
    use = flow.nodes[scene.node]
    node = use.model_copy(update={"params": {**use.params, scene.setting: value}})
    return flow.model_copy(update={"nodes": {**flow.nodes, scene.node: node}})


def finished(client: Client, request: RunRequest) -> RunView:
    name = client.read(RunInfo, "POST", "runs", request).id
    while (view := client.read(RunView, "GET", f"runs/{name}")).info.state in ("queued", "running"):
        time.sleep(0.03)
    if view.info.state != "done":
        raise SystemExit(f"The run has ended with the state {view.info.state}. {view.info.message}")
    return view


def plain(thing: Contract) -> Any:
    return thing.model_dump(mode="json", by_alias=True)


def write(path: Path, content: Any) -> None:
    path.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def save_picture(path: Path, kind: str, content: bytes, photo: bool) -> None:
    """All in one format, which is smaller. Labels and measured images stay exact, as far as they were."""
    exact = kind == "image/png" and not photo
    Pillow.open(io.BytesIO(content)).save(path, "WEBP", lossless=exact, quality=60 if exact else 86, method=3)


# --- the whole recording ---


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--quick", action="store_true", help="for the tests")
    given = parser.parse_args()
    folder: Path = given.folder
    if folder.exists() and any(folder.iterdir()):
        raise SystemExit(f"There is something in {folder} already.")
    if not (PAGE / "demo.html").is_file():
        raise SystemExit("The page is missing. Type `npm run demo` in the folder frontend first.")
    shutil.copytree(PAGE, folder, dirs_exist_ok=True)
    (folder / "demo.html").rename(folder / "index.html")
    out = folder / "recording"
    out.mkdir()
    began = time.monotonic()
    with tempfile.TemporaryDirectory() as home:
        with running(Path(home) / "1") as one, running(Path(home) / "2") as two:
            shelf = Shelf(out)
            recorders = [Recorder(client, shelf) for client in (one, two)]
            recorded = [(scene, *record(scene, recorders, given.quick)) for scene in SCENES]
            write(out / "recording.json", recording(one, recorded, shelf))
        if given.quick:
            with running(Path(home) / "3") as fresh:
                answers = [each for scene, flow, takes in recorded for each in situations(fresh, scene, flow, takes)]
                scene, flow, _ = recorded[0]
                write(folder / "answers.json", {"steps": answers, **details(fresh, scene, flow, folder)})
    private(folder)
    files = [path.stat().st_size for path in folder.rglob("*") if path.is_file()]
    print(f"{folder}: {len(files)} files, {sum(files) / 1e6:.1f} MB, {time.monotonic() - began:.0f} s")


@contextmanager
def running(home: Path) -> Iterator[Client]:
    """A server without a window, with a folder of its own. So nothing of this computer gets into the recording."""
    home.mkdir(parents=True)
    command = [sys.executable, "-m", "nodoscope", "edit", "--no-browser", f"--end-after={ALONE}"]
    server = subprocess.Popen(command, env=os.environ | {"NODOSCOPE_HOME": str(home)}, stdout=subprocess.DEVNULL)
    until = time.monotonic() + PATIENCE
    while not (client := find(home)):
        if server.poll() is not None or time.monotonic() > until:
            raise SystemExit("Nodoscope doesn't start.")
        time.sleep(0.1)
    try:
        yield client
    finally:
        client.ask("POST", "end")
        server.wait(30)


def record(scene: Scene, recorders: list[Recorder], quick: bool) -> tuple[Workflow, list[Take]]:
    """The servers share the work."""
    flow = recorders[0].client.read(OpenedWorkflow, "GET", f"templates/{scene.template}").workflow
    note = flow.notes[0]
    note = note.model_copy(update={"text": scene.guide, "ui": note.ui.model_copy(update=NOTE)})
    flow = flow.model_copy(update={"notes": [note]})
    values = scene.quick if quick else scene.values
    shares = [values[n :: len(recorders)] for n in range(len(recorders))]
    with ThreadPoolExecutor(SERVERS) as pool:
        parts = pool.map(lambda recorder, share: [*recorder.takes(scene, flow, share, quick)], recorders, shares)
        return flow, sorted(chain.from_iterable(parts), key=lambda take: (take.value, take.only or ""))


def recording(client: Client, recorded: list[tuple[Scene, Workflow, list[Take]]], shelf: Shelf) -> dict[str, Any]:
    """What frontend/src/demo/standin.ts calls a Recording."""
    templates = {each.id: each for each in client.read(list[TemplateInfo], "GET", "templates")}
    own = client.read(list[TemplateInfo], "GET", "templates", own=True)
    for name in {scene.template for scene, *_ in recorded} | {each.id for each in own}:
        (shelf.out / f"{name}.webp").write_bytes(client.ask("GET", f"templates/{name}/picture")[1])
    pool: list[Any] = []
    places: dict[str, int] = {}

    def place(thing: Any) -> int:
        """In the list of all different answers. Most of them are the same for several settings."""
        text = json.dumps(thing, sort_keys=True)
        if text not in places:
            places[text] = len(pool)
            pool.append(thing)
        return places[text]

    scenes = []
    for scene, flow, takes in recorded:
        scenes.append(
            {
                "template": plain(templates[scene.template]),
                "workflow": plain(flow),
                "setting": {"node": scene.node, "name": scene.setting, "step": scene.step},
                "open": waiting(client, flow),
                "takes": [
                    {
                        "value": take.value,
                        "only": take.only,
                        "nodes": {
                            each.node: {
                                "total": each.total or 0,
                                "warned": each.warned,
                                "seconds": longest(takes, each.node, take.only is None),
                            }
                            for each in take.view.nodes
                            if each.state != "open"
                        },
                        "items": {
                            key: {node: place(made) for node, made in nodes.items()}
                            for key, nodes in take.items.items()
                        },
                        "lists": {node: place(plain(found)) for node, found in take.lists.items()},
                    }
                    for take in takes
                ],
            }
        )
    return {
        "version": __version__,
        "gamma": GAMMA,
        "library": plain(client.read(Library, "GET", "nodes")),
        "own": [plain(each) for each in own],
        "models": [plain(each) for each in client.read(list[ModelInfo], "GET", "models")],
        "scenes": scenes,
        "pool": pool,
        "pages": sorted(shelf.pages),
        "files": sorted(shelf.files),
    }


def waiting(client: Client, flow: Workflow) -> dict[str, Any]:
    """The nodes for which somebody still has to draw or count, with those that need them, and what the server says."""
    found = client.read(CheckResult, "POST", "check", CheckRequest(workflow=flow, client="demo"))
    return {
        each.node: {
            "text": each.text,
            "problems": [plain(problem) for problem in found.problems if problem.node == each.node],
        }
        for each in found.nodes if each.state == "open"
    }  # fmt: skip


def longest(takes: list[Take], node: str, together: bool) -> float:
    """The time that a node really needed. In all runs but the first, most of them only had to remember."""
    return max(take.seconds.get(node, 0.0) for take in takes if (take.only is None) == together)


# --- what the tests compare ---


def situations(client: Client, scene: Scene, flow: Workflow, takes: list[Take]) -> Iterator[dict[str, Any]]:
    """What the page would ask one after the other, and what the server says. frontend/e2e/demo.spec.ts asks the page's
    stand-in the same."""
    keys = next([*take.items] for take in takes if take.only is None)
    usual, other = (changed(scene, flow, value) for value in scene.quick)
    without = {**other.nodes, scene.muted: other.nodes[scene.muted].model_copy(update={"mode": "mute"})}
    muted = other.model_copy(update={"nodes": without})
    asked: list[tuple[str, Workflow, list[str] | None]] = [
        ("check", usual, None), ("run", usual, None), ("check", usual, None),
        ("check", other, None), ("run", other, keys[:1]), ("check", other, None),
        ("run", other, None), ("check", muted, None), ("run", muted, None), ("check", usual, None),
    ]  # fmt: skip
    names: list[str] = []
    before: list[int] = []  # the steps whose results the page shows. See shownBy in store/status.ts
    for number, (what, workflow, only) in enumerate(asked):
        if what == "check":
            after = [names[step] for step in before]
            request = CheckRequest(workflow=workflow, client="demo", after=after)
            found = client.read(CheckResult, "POST", "check", request)
            name, lights, problems = found.results, found.nodes, found.problems
        else:
            view = finished(client, RunRequest(workflow=workflow, only=only))
            name, lights, problems = view.info.id, view.nodes, []
        names.append(name)
        yield {
            "what": what,
            "workflow": plain(workflow),
            "only": only,
            "after": before,
            "nodes": [each.model_dump(include=LIGHT) for each in lights],
            "problems": [plain(each) for each in problems],
            "items": {
                key: {
                    node: named(result)
                    for node, result in client.read(ItemView, "GET", f"results/{name}/item", key=key).nodes.items()
                }
                for key in only or keys[:2]
            },
            "lists": {
                each.node: plain(client.read(ItemList, "GET", f"results/{name}/nodes/{each.node}/items"))
                for each in lights if each.state not in ("muted", "open")
            },
        }  # fmt: skip
        if what == "check":
            before = [number]
        elif only is None:
            before = [number, *before[-1:]]


def details(client: Client, scene: Scene, flow: Workflow, out: Path) -> dict[str, Any]:
    """Parts of tables, and tiles with another brightness. The page works these out by itself."""
    run = finished(client, RunRequest(workflow=changed(scene, flow, scene.quick[0]))).info.id
    made = client.read(ItemView, "GET", f"results/{run}/item").nodes
    (objects,), (image,) = made["measure"].outputs["objects"], made["images"].outputs["image"]
    orders: list[dict[str, Any]] = [
        {"limit": 20}, {"limit": 20, "offset": 20}, {"limit": 20, "sort": "area_um2"}, {"limit": 10, "around": 17},
        {"limit": 10, "sort": "area_um2", "down": True, "around": 3}, {"limit": 20, "sort": "solidity", "down": True},
    ]  # fmt: skip
    looks = ({"low": 150, "high": 900}, {"low": 300, "high": 2000}, {"low": 100, "high": 500})

    def shades(name: str, level: int, look: dict[str, int]) -> str:
        """What the server shows, as one number for each pixel."""
        content = client.ask("GET", "artifact/tile", id=image.id, level=level, x=0, y=0, **look)[1]
        (out / name).write_bytes(Pillow.open(io.BytesIO(content)).convert("L").tobytes())
        return name

    return {
        "tables": [
            {
                "id": short(objects.id),
                "query": {name: str(value).lower() for name, value in order.items()},
                "page": plain(client.read(RowsPage, "GET", "artifact/rows", id=objects.id, **order)),
            }
            for order in orders
        ],
        "tiles": [
            {
                "id": short(image.id), "level": level, "look": look,
                "usual": shades(f"usual-{level}.bin", level, {}),
                "file": shades(f"tile-{level}-{number}.bin", level, look),
            }
            for level in range(2) for number, look in enumerate(looks)
        ],
    }  # fmt: skip


def private(folder: Path) -> None:
    """Everybody can read these files, so the folders of this computer mustn't be in them."""
    home = Path.home()
    names = {str(home), home.as_posix(), str(home).replace("\\", "\\\\")}
    for path in folder.rglob("*"):
        if path.suffix in (".json", ".html") and any(name in path.read_text("utf-8") for name in names):
            raise SystemExit(f"{path} has a folder of this computer in it.")


if __name__ == "__main__":
    main()
