"""Small, fast nodes that show every way in which items can travel. Values are single numbers in text files."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict
from typing import Annotated, Literal, NamedTuple

import numpy as np

from nodoscope_sdk import (
    Classes,
    Collection,
    Context,
    Draw,
    Expand,
    File,
    Image,
    Labels,
    Model,
    Models,
    NodeError,
    Picker,
    Several,
    Story,
    Table,
    node,
)


def number(table: Table) -> float:
    return float(table["value"].sum())


@node(id="fake_pack.load", version="1.0.0", name="Load", category="Test")
def load(ctx: Context, file: Annotated[File, Picker(".txt", ".shp", many=True)]) -> Table:
    """Read one number from a file."""
    text = file.path.read_text(encoding="utf-8").strip()
    if text == "broken":
        raise NodeError(f"{file.name} is broken.", hint="Take another one.")
    return Table({"value": [float(text)]}, name=file.name)


@node(id="fake_pack.add", version="1.0.0", name="Add", category="Test")
def add(ctx: Context, table: Table, amount: float = 1.0, fail_at: float | None = None) -> Table:
    """Add a number. Fails for one value, if you want that."""
    value = number(table)
    if value == fail_at:
        raise ValueError(f"{value:g} isn't allowed")
    return Table({"value": [value + amount]}, name=table.name)


@node(id="fake_pack.pair", version="1.0.0", name="Pair", category="Test")
def pair(ctx: Context, left: Table, right: Table, extra: Table | None = None) -> Table:
    """Ten times the left number, plus the right one."""
    return Table({"value": [10 * number(left) + number(right) + (0 if extra is None else number(extra))]})


@node(id="fake_pack.gather", version="1.0.0", name="Gather", category="Test")
def gather(ctx: Context, tables: Collection[Table], note: Annotated[File | None, Picker(".txt")] = None) -> Table:
    """One row per item. The note is only written down."""
    if note:
        ctx.log(note.path.read_text(encoding="utf-8"))
    return Table({"item": list(tables), "value": [number(table) for table in tables.values()]})


@node(id="fake_pack.survey", version="1.0.0", name="Survey", category="Test", program="opendronemap")
def survey(ctx: Context, table: Table) -> Table:
    """The same number. It says that it needs a program, but it works without."""
    ctx.log(f"It should be at {ctx.program.address}")
    return table


@node(
    id="fake_pack.join",
    version="1.0.0",
    name="Join",
    category="Test",
    program="[tables!=1] opendronemap",
    method=("[tables!=1] The {tables} tables were joined.", "[tables=1] There was one table."),
    cite=("[tables!=1] https://example.org/join",),
)
def join(ctx: Context, tables: Collection[Table], more: Table | None = None) -> Table:
    """The sum. With only one table, there is nothing to join, so it doesn't need the program."""
    return Table({"value": [sum(number(table) for table in tables.values())]})


@node(id="fake_pack.relate", version="1.0.0", name="Relate", category="Test")
def relate(ctx: Context, table: Table, all: Collection[Table]) -> Table:
    """Each number divided by the sum of all."""
    return Table({"value": [number(table) / sum(number(other) for other in all.values())]})


@node(id="fake_pack.split", version="1.0.0", name="Split", category="Test")
def split(ctx: Context, table: Table, parts: int = 2) -> Expand[Table]:
    """Several tables from one."""
    value = number(table)
    if value < 0:
        raise NodeError("Negative numbers can't be split.")
    for part in range(int(value) if parts == 0 else parts):
        yield f"part_{part}", Table({"value": [value + part / 10]})


@node(id="fake_pack.above", version="1.0.0", name="Above", category="Test")
def above(ctx: Context, tables: Collection[Table], least: float = 0.0) -> Expand[Table]:
    """Those that are at least so large. It needs all tables at once, and what it gives is about one of them each."""
    for name, table in tables.items():
        if number(table) >= least:
            yield name, Table({"value": [number(table)]})


class Halves(NamedTuple):
    low: Table
    high: Table


@node(id="fake_pack.halves", version="1.0.0", name="Halves", category="Test")
def halves(ctx: Context, table: Table) -> Halves:
    """Two outputs."""
    return Halves(Table({"value": [number(table) / 2]}), Table({"value": [number(table) * 2]}))


@node(id="fake_pack.write", version="1.0.0", name="Write", category="Test", saves=True)
def write(ctx: Context, table: Table, kind: Literal["txt", "png", "geojson", "html"] = "txt") -> File:
    """A file for the results folder."""
    file = File.new(f"{ctx.key}.{kind}")
    if kind == "txt":
        file.path.write_text(f"{number(table):g}", encoding="utf-8")
    elif kind == "geojson":
        file.path.write_text('{"type": "FeatureCollection", "features": []}', encoding="utf-8")
    elif kind == "html":
        file.path.write_text(f"<html><body><h1>{number(table):g}</h1></body></html>", encoding="utf-8")
    else:
        from PIL import Image as Pillow

        Pillow.fromarray(np.full((8, 8), number(table), "uint8")).save(file.path)
    return file


@node(id="fake_pack.report", version="1.0.0", name="Report", category="Output", saves=True)
def report(
    ctx: Context,
    story: Story,
    tables: Several[Table] | None = None,
    files: Several[File] | None = None,
    title: str = "",
) -> File:
    """What came in, and how it was made."""
    came = [
        (f"{wire.title} {wire.label}".strip(), wire.node, wire.output, {key: number(t) for key, t in wire.items()})
        for wire in tables or []
    ]
    names = [(wire.title, [file.name for file in wire.values()]) for wire in files or []]
    file = File.new("report.json")
    file.path.write_text(json.dumps({"tables": came, "written": names, **asdict(story)}), encoding="utf-8")
    return file


@node(
    id="fake_pack.slow",
    version="1.0.0",
    name="Slow",
    category="Test",
    cite=("[steps!=1] 10.1109/TSMC.1979.4310076", "https://example.org/slow"),
    method=("[steps=1] It took a short break.", "[steps!=1] It took {steps} breaks.", "Each was {pause} s long."),
)
def slow(ctx: Context, table: Table, steps: int = 10, pause: float = 0.01) -> Table:
    """Takes a while and says how far it is."""
    ctx.warn(f"{ctx.key} is slow.")
    for _ in ctx.each(range(steps), text="Waiting"):
        time.sleep(pause)
    return table


@node(id="fake_pack.accelerated", version="1.0.0", name="Accelerated", category="Test", device="gpu")
def accelerated(ctx: Context, table: Table) -> Table:
    """Says when and where it ran."""
    started = time.time()
    time.sleep(0.05)
    return Table({"value": [number(table)], "started": [started], "ended": [time.time()], "device": [ctx.device]})


@node(id="fake_pack.large", version="1.0.0", name="Large", category="Test", at_once=1)
def large(ctx: Context, table: Table) -> Table:
    """Uses all processors, and keeps something for its next task."""
    started = time.time()
    made = ctx.keep("network", time.time)
    time.sleep(0.05)
    return Table(
        {
            "value": [number(table)],
            "started": [started],
            "ended": [time.time()],
            "threads": [ctx.threads],
            "process": [os.getpid()],
            "made": [made],
        }
    )


@node(id="fake_pack.picture", version="1.0.0", name="Picture", category="Test")
def picture(ctx: Context, table: Table) -> Image:
    """A small grey image."""
    return Image(np.full((4, 4), int(number(table)), "uint8"), pixel_size=None)


@node(id="fake_pack.load_picture", version="1.0.0", name="Load picture", category="Test")
def load_picture(ctx: Context, file: Annotated[File, Picker(".txt", many=True)]) -> Image:
    """A small image that is as bright as the number in the file."""
    return Image(np.full((4, 4), int(file.path.read_text(encoding="utf-8")), "uint8"), pixel_size=None, name=file.name)


@node(id="fake_pack.mark", version="1.0.0", name="Mark", category="Test")
def mark(ctx: Context, image: Image) -> Labels:
    """Everything is one object."""
    return Labels(np.ones((image.height, image.width), "uint8"), like=image)


@node(id="fake_pack.corners", version="1.0.0", name="Corners", category="Test")
def corners(ctx: Context, image: Image, areas: Annotated[list, Draw("areas", on="image")]) -> Table:
    """How many corners somebody has drawn."""
    return Table({"value": [sum(len(area["corners"]) for sheet in areas for area in sheet["areas"])]})


@node(id="fake_pack.dots", version="1.0.0", name="Dots", category="Test")
def dots(ctx: Context, image: Image, points: Annotated[list, Draw("points", on="image")]) -> Table:
    """How many points somebody has set."""
    return Table({"value": [sum(len(sheet.get("points", [])) for sheet in points)]})


@node(id="fake_pack.correct", version="1.0.0", name="Correct", category="Test", passes=True, learns=("by_hand",))
def correct(ctx: Context, table: Table, by_hand: Table, extra: Table | None = None) -> Table:
    """The number, plus what somebody has counted. Until then, only the number."""
    return Table({"value": [number(table) + number(by_hand)]})


@node(id="fake_pack.compare", version="1.0.0", name="Compare", category="Check")
def compare(ctx: Context, found: Table, real: Table) -> Table:
    """How far apart two numbers are."""
    return Table({"value": [number(found) - number(real)]})


@node(id="fake_pack.recognise", version="1.0.0", name="Recognise", category="Test")
def recognise(
    ctx: Context,
    table: Table,
    model: Annotated[Model, Models("detect")],
    kinds: Annotated[list[str], Classes("model")] = (),
) -> Table:
    """The number, times what is in the file of the model, plus the number of chosen classes."""
    return Table({"value": [number(table) * float(model.path.read_bytes()) + len(kinds or model.classes)]})


@node(id="fake_pack.tell", version="1.0.0", name="Tell", category="Test")
def tell(ctx: Context, table: Table, text: str = "") -> Table:
    """Says a text, and returns its input."""
    ctx.warn(f"Reads {text} for {table.name}")
    return table
