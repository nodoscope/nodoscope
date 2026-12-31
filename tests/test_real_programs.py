"""The real OpenDroneMap: uv run pytest -m live -s tests/test_real_programs.py

It has to be there already. Only if NODOSCOPE_INSTALL is "yes", the first test brings it, as a click in the editor does.
That is for clean computers: .github/workflows/programs.yml
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from PIL import Image as Pillow
from typer.testing import CliRunner

from nodoscope import cli, programs
from nodoscope.contracts import write_workflow
from nodoscope.core_nodes._open import open_image
from nodoscope.engine.home import home
from nodoscope.engine.samples import get
from nodoscope_sdk import Context, File

from .engine.tools import flow

pytestmark = [pytest.mark.live, pytest.mark.timeout(3000)]


@pytest.mark.skipif(os.environ.get("NODOSCOPE_INSTALL") != "yes", reason="nobody has asked for it")
def test_it_comes_after_a_click() -> None:
    assert programs.look().state == "missing"
    began = time.monotonic()

    def say(step: str = "", done: int = 0) -> None:
        if step:
            print(f"{time.monotonic() - began:.0f} s: {step}")

    programs.start(say)
    print(f"{time.monotonic() - began:.0f} s: ready. {programs.place()}")
    assert programs.look().state == "here"


@pytest.fixture(scope="module")
def photos(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Some of the sample, with a quarter of their width and what the camera has written into them. Downloads 630 MB."""
    if programs.look().state != "here":
        pytest.skip("OpenDroneMap isn't ready on this computer")
    source, folder = get("orchard", home() / "samples") / "photos", tmp_path_factory.mktemp("flight")
    for path in sorted(source.iterdir())[:30]:
        with Pillow.open(path) as photo:
            small = photo.resize((photo.width // 4, photo.height // 4), Pillow.Resampling.LANCZOS)
            small.save(folder / path.name, quality=92, exif=photo.info["exif"])
    return folder


@pytest.mark.parametrize("group", [None, 20])
def test_a_map(photos: Path, tmp_path: Path, group: int | None) -> None:
    nodes = {
        "photos": ("load_images", {"source": str(photos)}),
        "map": ("stitch_photos", {"group": group}),
        "save": ("export_image", {}, {"title": "map"}),
    }
    workflow = flow(nodes, "photos.image > map.photos", "map.image > save.image", pack="core")
    file, out, began = tmp_path / "map.nodoscope.json", tmp_path / "out", time.monotonic()
    file.write_text(write_workflow(workflow), encoding="utf-8")
    done = CliRunner().invoke(cli.app, ["run", str(file), "--out", str(out)])
    assert done.exit_code == 0, done.output
    image = open_image(Context(tmp_path, send=lambda *_, **__: None), File(out / "map.tif"))
    size = image.pixel_size.x
    square = sum(int(image.valid(tile.window).sum()) for tile in image.tiles(2048)) * size**2
    print(f"{time.monotonic() - began:.0f} s for a map of {square:,.0f} m², {size * 100:.2f} cm per pixel")
    assert image.info.crs == "EPSG:32630" and size == pytest.approx(0.053, abs=0.002)  # four times those of the photos
    assert square == pytest.approx(38_000, rel=0.05)
    record = json.loads((out / "run.json").read_bytes())
    assert not any(node["warnings"] for node in record["nodes"].values())
