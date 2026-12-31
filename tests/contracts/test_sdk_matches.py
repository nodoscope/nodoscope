"""The SDK writes plain JSON, so that packs don't need Pydantic. The app's models must accept all of it."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from nodoscope.contracts import Catalog, Item
from nodoscope.contracts.messages import Done, Failed, Progress, Ready, RunTask, Say, from_worker
from nodoscope_sdk import Image, Labels, Objects, PixelSize, Table
from nodoscope_sdk.inspect import PROTOCOL, catalog
from nodoscope_sdk.worker import run, save


@pytest.mark.parametrize("pack", ["fake_pack", "evil_pack"])
def test_a_catalog(pack: str) -> None:
    found = Catalog.model_validate_json(json.dumps(catalog(pack)))
    assert found.pack == pack and found.nodes


def given(folder: Path, value: object, kind: str) -> Item:
    return Item.model_validate({"key": "a", "artifact": save(value, kind, folder, "given", "file:1")})


def messages(folder: Path, function: str, item: Item, port: str = "table", **params) -> list:
    """Through JSON in both directions, as over the pipe."""
    folder.mkdir()
    task = RunTask(task="t", function=function, key="a", params=params, inputs={port: item}, folder=str(folder))
    sent: list = []

    def send(kind: str, /, **values) -> None:
        sent.append(from_worker.validate_json(json.dumps({"type": kind, **values})))

    run(json.loads(task.model_dump_json()), send, lambda: False)
    return sent


def test_a_task(tmp_path: Path) -> None:
    item = given(tmp_path, Table({"value": [3.0]}, name="a.txt"), "Table")
    say, *steps, done = messages(tmp_path / "1", "fake_pack:slow", item, steps=3, pause=0.0)
    assert isinstance(say, Say) and all(isinstance(step, Progress) for step in steps) and isinstance(done, Done)
    (failed,) = messages(tmp_path / "2", "fake_pack:add", item, fail_at=3.0)
    assert isinstance(failed, Failed) and failed.message == "ValueError: 3 isn't allowed"
    done = messages(tmp_path / "3", "fake_pack:split", item, parts=3)[-1]
    assert [one.key for one in done.outputs["table"]] == ["part_0", "part_1", "part_2"]


def test_what_images_and_objects_say_about_themselves(tmp_path: Path) -> None:
    image = Image(
        np.zeros((4, 6, 3), "uint8"),
        pixel_size=PixelSize.of(2, "cm"),
        crs="EPSG:32617",
        transform=(0.02, 0, 500000, 0, -0.02, 900000),
        band_names=("red", "green", "blue"),
        name="map.tif",
    )
    raster = given(tmp_path, image, "Image").artifact.raster
    assert (raster.width, raster.height, raster.bands, raster.pixel_size.unit) == (6, 4, 3, "cm")
    assert raster.objects is None
    assert given(tmp_path, Labels(np.array([[0, 1, 4]])), "Labels").artifact.raster.objects == 2
    rows = given(tmp_path, Objects({"object": [1], "area_cm2": [2.5]}, image), "Objects").artifact.rows
    assert [(column.name, column.kind, column.unit) for column in rows.columns] == [
        ("object", "whole", None),
        ("area_cm2", "number", "cm2"),
    ]
    assert rows.raster == raster


def test_ready_and_protocol() -> None:
    from nodoscope.contracts.messages import PROTOCOL as OURS

    assert PROTOCOL == OURS
    from_worker.validate_python({"type": "ready", "protocol": 1, "sdk": "0.1.0", "python": "3.12.1", "pid": 1})
    assert Ready.model_fields.keys() == {"type", "protocol", "sdk", "python", "pid"}
