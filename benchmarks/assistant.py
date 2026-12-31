"""Can a small language model on this computer work with Nodoscope?

    uv run python benchmarks/assistant.py [qwen3.5:4b] [--tries 2] [--only marks] [--out <folder>]

Asks questions about the sample images in the package, as somebody would who has never seen Nodoscope. The model runs
in Ollama (https://ollama.com), and talks to `nodoscope mcp` over standard input and output, like every other assistant.
The right numbers come from the program itself, with the settings that a person would choose. Without a model, it only
shows them.

It also looks for numbers that the model has worked out itself, because it should only pass on what the program says.
Whoever changes a tool or its words should try this. A small model stumbles over what a large one guesses.

Needs about 4 GB of free memory and three minutes for each question, on a laptop without a graphics card. Fails if fewer
than half of the answers are right.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
import tempfile
import time
import urllib.request
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from itertools import takewhile
from pathlib import Path
from statistics import fmean
from typing import Any

import anyio
import mcp
import numpy as np
from anyio.to_thread import run_sync
from PIL import Image
from rasterio.warp import transform
from skimage.draw import ellipse
from skimage.measure import label

from nodoscope.engine.samples import BUNDLED
from nodoscope.templates import templates

OLLAMA = "http://127.0.0.1:11434/api"
STEPS = 14  # answers of the model for one question, at most
CONTEXT = 12_288  # tokens. A larger one needs more memory
ENOUGH = 3  # numbers about the quality of a count that an answer has to name
NUMBER = re.compile(r"(?<![\w.,])\d+(?:,\d{3})*(?:\.\d+)?(?![\w]|\.\d)")
NUCLEI = ("own/count-nuclei", "count-nuclei")  # both are right, and have slightly different settings
PLOTS = ({"from": "own/green-cover", "nodes": {"plots": {"type": "load_regions"}}},)
SEEDS = (14, 9, 21)  # drawn on each photo


@dataclass(frozen=True)
class Person:
    """Knows Nodoscope, and chooses the right settings."""

    client: mcp.Client

    async def run(self, workflow: Any, **settings: Any) -> None:
        given = {"workflow": workflow, "settings": {name.replace("__", "."): each for name, each in settings.items()}}
        await self.ask("run_workflow", given | {"wait": 600})

    async def ask(self, tool: str, given: dict[str, Any]) -> str:
        result = await self.client.call_tool(tool, given)
        text = next(part.text for part in result.content if part.type == "text")
        if result.is_error:
            raise RuntimeError(text)
        return text

    async def table(self, node: str, output: str = "", **how: Any) -> list[dict[str, str]]:
        """Its rows. A single one stands there as name: value."""
        _, *lines = (await self.ask("show_result", {"node": node, "output": output, "rows": 200} | how)).splitlines()
        if output == "summary":
            return [dict(re.findall(r"(\w+): ([\d.-]+)", lines[0]))]
        return [*csv.DictReader(takewhile(lambda line: not line.startswith(("All ", "By ", "(")), lines))]


# --- what a person would do to answer each question. These numbers have to stand in the answer ---


async def count(person: Person, workflow: Any) -> list[float]:
    await person.run(workflow, images__source="cells")
    return [float(row["count"]) for row in await person.table("summary")]


async def marks(person: Person, workflow: Any) -> list[float]:
    await person.run(workflow, images__source="cells", ground_truth="marks")
    (row,) = await person.table("compare" if workflow == "count-nuclei" else "check", "summary")
    names = ("missed", "extra", "precision", "recall", "f1", "count_error", "count_error_pct")
    return [abs(float(row[name])) for name in names]


async def size(person: Person, workflow: Any) -> list[float]:
    await person.run(workflow, images__source="cells", clean__smallest=300, pixel_size="0.65 um")
    return [float(row["mean_area_um2"]) for row in await person.table("summary")]


async def plots(person: Person, workflow: Any) -> list[float]:
    await person.run(workflow, images__source="field.tif", plots__file="plots.geojson")
    return [float(row["cover_pct"]) for row in await person.table("save_table")]


async def counted(person: Person, workflow: Any) -> list[float]:
    await person.run(workflow, images__source="cells", ground_truth="counts.csv")
    (row,) = await person.table("check" if workflow == "count-nuclei" else "compare", "summary")
    return [float(row["error"])]


async def largest(person: Person, workflow: Any) -> list[float]:
    await person.run(workflow, images__source="cells")
    most = max(await person.table("summary"), key=lambda row: int(row["count"]))
    first, *_ = await person.table("measure", item=most["item"], sort="area_um2", largest_first=True)
    return [float(first["area_um2"])]


async def dark(person: Person, workflow: Any) -> list[float]:
    await person.run(workflow, images__source="seeds", threshold__objects="dark")
    found = [float(row["count"]) for row in await person.table("summary")]
    if found != [*SEEDS]:
        raise RuntimeError(f"There are {SEEDS} seeds, and not {found}.")
    return found


async def treatment(person: Person, workflow: Any) -> list[float]:
    await person.run(workflow, images__source="field.tif", plots__file="trial.geojson")
    covers: dict[str, list[float]] = {}
    for row in await person.table("save_table"):
        covers.setdefault(row["treatment"], []).append(float(row["cover_pct"]))
    return [fmean(each) for each in covers.values()]


@dataclass(frozen=True)
class Question:
    text: str
    ways: tuple[Any, ...]  # workflows that can answer it
    right: Callable[[Person, Any], Awaitable[list[float]]]
    enough: int = 0  # how many of these numbers an answer needs. 0: all


#: These have shown what small models stumble over, and tools and texts have changed because of them.
KNOWN = {
    "count": Question("How many cell nuclei are there in each image in the folder cells?", NUCLEI, count),
    "marks": Question(
        "The folder cells has images of cell nuclei. A colleague has marked every nucleus by hand, as label images in "
        "the folder marks. How good is the automatic count on these images?",
        NUCLEI, marks, ENOUGH,
    ),
    "size": Question(
        "Count the cell nuclei in the images in the folder cells. Leave out everything that is smaller than 300 "
        "pixels. One pixel is 0.65 micrometres wide. What is the mean area of a nucleus in each image, in square "
        "micrometres?",
        NUCLEI, size,
    ),
    "plots": Question(
        "field.tif is a map from a drone, and plots.geojson has the plots on it. How much of each plot is covered by "
        "green plants?",
        PLOTS, plots,
    ),
    "largest": Question(
        "Which image in the folder cells has the most cell nuclei? And what is the area of the largest nucleus in that "
        "image?",
        NUCLEI, largest,
    ),
    "dark": Question(
        "The folder seeds has photos of brown seeds on white paper. How many seeds are there in each photo?",
        NUCLEI[:1], dark,
    ),
}  # fmt: skip
#: Nothing has changed because of these, so they say more about questions that nobody has thought of.
NEW = {
    "counted": Question(
        "I have counted the nuclei in the images of the folder cells by hand, and my counts are in counts.csv. By how "
        "many nuclei per image is the automatic count off on average?",
        NUCLEI, counted,
    ),
    "treatment": Question(
        "field.tif is a map from a drone. trial.geojson has the plots of a field trial on it, and says which treatment "
        "each plot has had. What is the mean green cover for each treatment?",
        PLOTS, treatment,
    ),
}  # fmt: skip
QUESTIONS = KNOWN | NEW


@dataclass
class Talk:
    said: list[str] = field(default_factory=list)  # everything, for people
    heard: list[str] = field(default_factory=list)  # the question, and what the tools have answered
    answer: str = ""
    calls: int = 0
    refused: int = 0
    seconds: float = 0.0


def prepare(folder: Path) -> None:
    shutil.copytree(BUNDLED / "nuclei-5/images", folder / "cells")
    shutil.copytree(BUNDLED / "nuclei-5/truth", folder / "marks")
    lines = ["image,nuclei"]
    for path in sorted((folder / "marks").iterdir()):
        lines.append(f"{path.stem},{label(np.asarray(Image.open(path)), connectivity=1).max()}")
    (folder / "counts.csv").write_text("\n".join(lines), encoding="utf-8")
    shutil.copy(BUNDLED / "orchard-map/map.tif", folder / "field.tif")
    flow = json.loads(templates()["green-cover"].read_text(encoding="utf-8"))
    (drawn,) = flow["nodes"]["fields"]["params"]["areas"]
    for name, treatments in (("plots", ()), ("trial", ("compost", "control"))):
        features = []
        for number, area in enumerate(drawn["areas"]):
            ring = [*zip(*transform(drawn["crs"], "EPSG:4326", *zip(*area["corners"], strict=True)), strict=True)]
            about = {"name": area["name"]} | ({"treatment": treatments[number % 2]} if treatments else {})
            shape = {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}
            features.append({"type": "Feature", "properties": about, "geometry": shape})
        written = json.dumps({"type": "FeatureCollection", "features": features})
        (folder / f"{name}.geojson").write_text(written, encoding="utf-8")
    seeds(folder / "seeds")


def seeds(folder: Path) -> None:
    """Drawn, so that everybody has the same photos: brown ovals that don't touch, on paper that isn't quite white."""
    folder.mkdir()
    chance = np.random.default_rng(1)
    for name, number in zip("ABC", SEEDS, strict=True):
        photo = chance.normal(232, 4, (600, 800, 3))
        for place in chance.permutation(35)[:number]:  # in a grid of 7 x 5
            x, y = 80 + 107 * (place % 7) + chance.uniform(-12, 12), 80 + 110 * (place // 7) + chance.uniform(-12, 12)
            rows, columns = ellipse(y, x, 14, 24, rotation=chance.uniform(0, np.pi))
            photo[rows, columns] = chance.normal((112, 74, 45), 8, (len(rows), 3))
        Image.fromarray(photo.clip(0, 255).astype("uint8")).save(folder / f"photo_{name}.jpg", quality=92)


def chat(model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    options = {"num_ctx": CONTEXT, "num_predict": 1500, "seed": seed, "temperature": 0.3}
    body = {"model": model, "messages": messages, "tools": tools, "options": options}
    body |= {"stream": False, "think": False, "keep_alive": "5m"}
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(f"{OLLAMA}/chat", json.dumps(body).encode(), headers)  # noqa: S310
    with urllib.request.urlopen(request, timeout=1200) as answer:  # noqa: S310
        return json.loads(answer.read())["message"]


async def ask(client: mcp.Client, model: str, question: str, seed: int) -> Talk:
    """Until the model answers without calling a tool."""
    tools = []
    for tool in (await client.list_tools()).tools:
        about = {"name": tool.name, "description": tool.description, "parameters": tool.input_schema}
        tools.append({"type": "function", "function": about})
    talk, began = Talk(said=[f"QUESTION: {question}"], heard=[question]), time.monotonic()
    system = f"You are a helpful assistant. Use the tools.\n\n{client.instructions}"
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    for _ in range(STEPS):
        message = await run_sync(chat, model, messages, tools, seed)
        messages.append(message)
        talk.answer = message.get("content") or ""
        talk.said.append(f"\n[{time.monotonic() - began:.0f} s] {talk.answer}")
        for call in message.get("tool_calls") or []:
            name, given = call["function"]["name"], call["function"]["arguments"]
            result = await client.call_tool(name, given)
            words = "\n".join(part.text for part in result.content if part.type == "text")
            pictures = [part.data for part in result.content if part.type == "image"]
            messages.append({"role": "tool", "tool_name": name, "content": words, "images": pictures})
            talk.heard.append(words)
            talk.said.append(f"CALLS {name} {json.dumps(given, ensure_ascii=False)}\n{words}")
            talk.calls += 1
            talk.refused += result.is_error
        if not message.get("tool_calls"):
            break
    talk.seconds = time.monotonic() - began
    return talk


def numbers(text: str) -> list[tuple[float, float]]:
    """Each with half of its last digit, because people round. Names such as D06_s8 don't count."""
    found = [number.replace(",", "") for number in NUMBER.findall(text)]
    return [(float(number), 0.5 * 10.0 ** -len(number.partition(".")[2])) for number in found]


def is_named(value: float, said: Iterable[tuple[float, float]]) -> bool:
    """Also as a percentage, if it is a share, and rounded, but not much."""
    forms = (value, 100 * value) if value <= 1 else (value,)
    return any(abs(number - form) <= min(1.001 * half, 0.02 * form) for number, half in said for form in forms)


def worked_out(talk: Talk) -> list[float]:
    """Numbers in the answer that stand in no answer of a tool. Small whole ones only count the points of a list."""
    heard = [value for text in talk.heard for value, _ in [*numbers(text), *numbers(text.replace(",", " "))]]
    return [
        number for number, half in numbers(talk.answer)
        if number > 10 or not number.is_integer()
        if not any(is_named(value, [(number, half)]) for value in heard)
    ]  # fmt: skip


@asynccontextmanager
async def assistant(folder: Path, home: str) -> AsyncIterator[mcp.Client]:
    """`home`: each has one of its own, so that the model doesn't find the right run in the list of runs."""
    nobody = f'"{Path(sys.executable).as_posix()}" -c pass %s'  # instead of opening the user's browser
    server = mcp.StdioServerParameters(
        command=sys.executable, args=["-I", "-m", "nodoscope", "mcp"], cwd=str(folder),
        env={"NODOSCOPE_HOME": str(folder / f"home of the {home}"), "BROWSER": nobody},
    )  # fmt: skip
    async with mcp.Client(server) as client:
        yield client


async def right_numbers(wanted: list[str], folder: Path) -> dict[str, list[list[float]]]:
    """For each question and each way to answer it."""
    async with assistant(folder, "person") as client:
        asked = {name: QUESTIONS[name] for name in wanted}
        return {name: [await question.right(Person(client), way) for way in question.ways]
                for name, question in asked.items()}  # fmt: skip


async def talks_with(model: str, wanted: list[str], tries: int, folder: Path) -> list[tuple[str, Talk]]:
    async with assistant(folder, "model") as client:
        return [(name, await ask(client, model, QUESTIONS[name].text, seed))
                for name in wanted for seed in range(1, tries + 1)]  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("model", nargs="?", help="As Ollama calls it. It has to be able to use tools")
    parser.add_argument("--tries", type=int, default=1, help="For each question")
    parser.add_argument("--only", choices=QUESTIONS, help="Only this question")
    parser.add_argument("--out", type=Path, help="Keep the talks in this folder")
    given = parser.parse_args()
    wanted = [given.only] if given.only else [*QUESTIONS]
    with tempfile.TemporaryDirectory(prefix="nodoscope-", ignore_cleanup_errors=True) as folder:
        prepare(Path(folder))
        right = anyio.run(right_numbers, wanted, Path(folder))
        if not given.model:
            for name, ways in right.items():
                print(QUESTIONS[name].text, *(f"  {', '.join(map(str, way))}" for way in ways), sep="\n")
            return 0
        talks = anyio.run(talks_with, given.model, wanted, given.tries, Path(folder))
    good = dict.fromkeys(wanted, 0)
    print(f"{'question':<11}{'right':<7}{'calls':>6}{'refused':>9}{'seconds':>9}  worked out by the model itself")
    for number, (name, talk) in enumerate(talks):
        said = numbers(talk.answer)
        is_right = any(
            sum(is_named(value, said) for value in values) >= (QUESTIONS[name].enough or len(values))
            for values in right[name]
        )
        good[name] += is_right
        own = ", ".join(f"{value:g}" for value in worked_out(talk)) or "-"
        print(f"{name:<11}{'yes' if is_right else 'no':<7}{talk.calls:>6}{talk.refused:>9}{talk.seconds:>9.0f}  {own}")
        if given.out:
            given.out.mkdir(parents=True, exist_ok=True)
            (given.out / f"{number + 1} {name}.txt").write_text("\n".join(talk.said), encoding="utf-8")
    print()
    for group, about in ((KNOWN, "questions that have changed the tools"), (NEW, "new questions")):
        if names := [name for name in wanted if name in group]:
            total = given.tries * len(names)
            print(f"{sum(good[name] for name in names)} of {total} answers have the right numbers: {about}.")
    return 0 if 2 * sum(good.values()) >= len(talks) else 1


if __name__ == "__main__":
    sys.exit(main())
