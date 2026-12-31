"""The view process as the server uses it: a real process, questions in parallel, and what happens when it ends."""

from __future__ import annotations

import asyncio
import io
import json
import time
from pathlib import Path

import numpy as np
import psutil
import pytest
from PIL import Image as Pillow
from PIL import UnidentifiedImageError
from tests import networks

from nodoscope.core_nodes._networks import Network
from nodoscope.errors import Trouble
from nodoscope.view.client import View
from nodoscope.view.process import Viewer, explain, noted_if_long
from nodoscope_sdk import Cancelled, Image, Table


def described(thing: Image | Table, folder: Path, name: str) -> dict:
    """As the server knows it."""
    path = thing.save(folder, name)
    raster = thing.info.to_json() if isinstance(thing, Image) else None
    rows = thing.describe() if isinstance(thing, Table) else None
    return {"id": name, "type": thing.wire, "path": str(path), "name": name, "raster": raster, "rows": rows}


def test_a_picture_that_a_node_drew_has_tiles_too(tmp_path: Path) -> None:
    Pillow.new("RGB", (700, 300), (10, 200, 30)).save(tmp_path / "drawn.png")
    (tmp_path / "notes.txt").write_text("not a picture")
    drawn, notes = (
        {"id": name, "type": "File", "path": str(tmp_path / name), "name": name, "raster": None, "rows": None}
        for name in ("drawn.png", "notes.txt")
    )
    viewer = Viewer()
    about = json.loads(viewer.do_describe(drawn)[1])
    assert (about["width"], about["height"], about["colour"]) == (700, 300, True)
    kind, data = viewer.do_tile(drawn, level=0, x=1, y=0, channel=None, low=None, high=None)
    with Pillow.open(io.BytesIO(data)) as tile:
        assert (kind, tile.size, tile.getpixel((0, 0))) == ("image/png", (188, 300), (10, 200, 30))
    with pytest.raises(UnidentifiedImageError) as error:
        viewer.do_describe(notes)
    assert "can't be shown as a picture" in explain(error.value)["message"]


def slow_network(folder: Path, rounds: int) -> dict[str, object]:
    """A question about a network that needs some time for every image."""
    Pillow.new("RGB", (64, 64)).save(folder / "a.png")
    path = networks.slow(folder / "slow.onnx", rounds)
    output = {"layout": "boxes", "boxes": "boxes", "scores": "scores"}
    card = networks.model(path, classes=["bee"], input={"width": 64, "height": 64}, output=output, score=0.5).card
    return {"path": str(path), "card": card, "image": str(folder / "a.png")}


def test_a_search_stops_if_nobody_waits_for_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Otherwise the next question has to wait until all ways to show the network an image are through."""
    about, looks, real = slow_network(tmp_path, rounds=1), [], Network.__call__
    monkeypatch.setattr(Network, "__call__", lambda *each: looks.append(each) or real(*each))
    viewer = Viewer()
    viewer.do_try_model(search=True, **about)
    assert len(looks) > 7
    looks.clear()
    viewer.stopped = lambda: len(looks) >= 3
    with pytest.raises(Cancelled):
        viewer.do_try_model(search=True, **about)
    assert len(looks) <= 4  # it asks before it shows an image and its mirror image


@pytest.mark.xdist_group("processes")
def test_the_process_hears_that_nobody_waits_any_more(tmp_path: Path) -> None:
    about, view = slow_network(tmp_path, rounds=150), View(tmp_path / "logs")

    async def questions() -> None:
        async def ask(**more: object) -> float:
            found = json.loads((await view.ask("try_model", **about, **more))[1])
            assert len(found["objects"]) == 1
            return found["seconds"]  # for one look at the image

        once = await ask()
        asked = [asyncio.create_task(ask(search=True)) for _ in range(4)]
        await asyncio.sleep(once)
        for each in asked:
            each.cancel()
        begin = time.perf_counter()
        once = await ask()
        # Otherwise four searches come first, and each of them looks more than seven times. The time for one look is
        # measured in the same moment, because a computer with other work can be three times slower a second later.
        assert time.perf_counter() - begin < 10 * once
        assert not view._process.waiting

    try:
        asyncio.run(questions())
    finally:
        view.close()


@pytest.mark.xdist_group("processes")
def test_the_process(tmp_path: Path) -> None:
    photo = described(Image(np.zeros((900, 1200, 3), "uint8")), tmp_path, "photo")
    table = described(Table({"value": [1, 2, 3]}), tmp_path, "table")
    where = {"level": 0, "channel": None, "low": None, "high": None}
    view = View(tmp_path / "logs")

    async def questions() -> None:
        view.warm_up()
        about, *tiles, rows = await asyncio.gather(
            view.ask("describe", artifact=photo),
            *(view.ask("tile", artifact=photo, x=x, y=y, **where) for x in range(3) for y in range(2)),
            view.ask("rows", artifact=table, offset=1, limit=1, sort=None, down=False),
        )
        assert json.loads(about[1])["width"] == 1200 and json.loads(rows[1])["rows"] == [[2]]
        assert [kind for kind, _ in tiles] == ["image/png"] * 6 and all(data[:4] == b"\x89PNG" for _, data in tiles)
        with pytest.raises(Trouble, match="outside the image"):
            await view.ask("tile", artifact=photo, x=9, y=0, **where)
        with pytest.raises(Trouble, match="isn't a table"):
            await view.ask("column", artifact=photo, name="value")

        first = view._process
        asked = [asyncio.create_task(view.ask("tile", artifact=photo, x=0, y=0, **where)) for _ in range(20)]
        await asyncio.sleep(0)
        first.kill()
        answers = await asyncio.gather(*asked, return_exceptions=True)
        assert all(isinstance(answer, tuple | Trouble) for answer in answers)
        for _ in range(100):
            if first.ended:
                break
            await asyncio.sleep(0.05)
        kind, _ = await view.ask("preview", artifact=photo, size=100)  # a new process
        assert kind == "image/jpeg" and view._process is not first

    try:
        asyncio.run(questions())
        pid = view._process.pid
    finally:
        view.close()
    until = time.monotonic() + 5
    while psutil.pid_exists(pid) and time.monotonic() < until:
        time.sleep(0.05)
    assert not psutil.pid_exists(pid)


def test_the_log_says_what_hangs(capfd: pytest.CaptureFixture[str]) -> None:
    with noted_if_long(seconds=60):
        pass
    assert not capfd.readouterr().err
    with noted_if_long(seconds=0.05):
        time.sleep(0.5)
    assert "test_the_log_says_what_hangs" in capfd.readouterr().err
