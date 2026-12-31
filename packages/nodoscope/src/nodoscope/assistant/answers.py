"""The answers of the tools: what the server knows, in words and pictures."""

from __future__ import annotations

import io
import json
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from PIL import Image as Pillow

from nodoscope import about
from nodoscope.assistant import texts, written
from nodoscope.assistant.desk import OWN, Desk, Found
from nodoscope.assistant.texts import several
from nodoscope.contracts import NodeChanged, NodeInfo, Raster, RunRecord, Workflow
from nodoscope.contracts.api import (
    CheckResult,
    ItemResult,
    ItemView,
    ResultItem,
    RowsPage,
    RunInfo,
    RunView,
    SavedResults,
)
from nodoscope.engine.graph import ALL, listed
from nodoscope.errors import Trouble
from nodoscope.settings import READERS, titles
from nodoscope_sdk.units import PixelSize

WORKS = ("queued", "running")
GOOD = ("done", "cached")
OUT = ("muted", "open", "blocked")  # nodes that take no part in a run
PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff")
SHEETS = (".csv", ".xlsx")
ROWS, ALL_ROWS = 10, 15  # of a table for which nobody has asked, and how many it may have to be shown whole
FEW, HEAVY = 256, 1_500_000  # pixels of a side that a model can hardly see, and bytes of a picture

type Answer = str | tuple[str, bytes]  # words, or a picture and its format


# --- workflows ---


def workflows(at: Desk) -> str:
    text = ["Templates for the user's own images. The settings at the end of each line choose the files:"]
    for each in at.templates(own=True):
        choose = ", ".join(at.to_choose(at.open(OWN + each.id).flow))
        text.append(f"{OWN}{each.id}: {each.name}. {each.description} Settings: {choose}")
    text.append("\nTemplates with sample images. For other images, change the settings at the end:")
    for each in at.templates(own=False):
        chosen = ", ".join(at.chosen(at.open(each.id).flow))
        download = f" Needs a download of {each.download / 1e6:.0f} MB first." if each.download else ""
        text.append(f"{each.id}: {each.name}. {each.description}{download} Settings: {chosen}")
    text.append(
        "\nHow good is an automatic count? If a person has marked or counted the objects in files, give these to "
        "run_workflow as ground_truth, with any of these templates. Then it says how many are found, missed and "
        "invented. Otherwise the user counts a few images by hand in the editor.\n"
        f"Name files and folders as the user does. Relative ones begin in {at.here}."
    )
    if files := at.files():
        text += [f"\nWorkflow files in {at.here}:", *files]
    if runs := at.runs()[:5]:
        text += ["\nLast runs, the newest first:", *map(_run, runs)]
    return "\n".join(text)


def _run(info: RunInfo) -> str:
    when = info.created[:16].replace("T", " ")
    return f'{info.id}: "{info.name}", {info.state}, {when} UTC' + (f", saved in {info.saved}" if info.saved else "")


def look(at: Desk, found: Found, *, whole: bool = False) -> str:
    """What a workflow would do, and what it still needs. `whole`: also as a file, to change it."""
    flow, checked = found.flow, at.check(found)
    states = {each.node: each for each in checked.nodes}
    text = [f"{flow.name or 'Workflow'} ({found.name}). {flow.description}".strip()]
    text.append(
        f"\nNodes and the settings that matter (explain_node shows all):\n{texts.nodes(flow, at.nodes, states)}"
    )
    choose = at.to_choose(flow)
    if choose:
        example = json.dumps({choose[0]: "folder with images"})
        text.append(f"\nStill to choose: {', '.join(choose)}. For example with settings {example}")
    if others := [each for each in checked.problems if f"{each.node}.{each.port}" not in choose]:
        text.append(f"\n{texts.problems(others)}")
    text += [f"\n{found.said}"] if found.said else []
    if drawings := _drawings(at, flow, checked.nodes):
        text.append(f"\n{drawings}")
    if lacking := _lacking(at, checked):
        text.append(f"\n{lacking}")
    if notes := [note.text.strip() for note in flow.notes if note.text.strip()]:
        text += ["\nGuide, as the user sees it in the editor:", *notes]
    if whole:
        text.append(f"\nThe workflow itself, without what a person has drawn:\n{written.write(flow, at.nodes.get)}")
    return texts.cut("\n".join(text), (4 if whole else 1) * texts.MOST)


def _lacking(at: Desk, checked: CheckResult) -> str:
    """What has to be downloaded, installed or allowed first."""
    kinds = {"sample data": checked.samples, "model": checked.models}
    text = [f"the {kind} {listed(names)}" for kind, names in kinds.items() if names]
    text += [info.title for info in at.missing_programs(checked)]
    said = []
    if text:
        said.append(
            f"Not on this computer yet: {' and '.join(text)}. The user gets it with a click in the editor: open_editor."
        )
    if checked.computers:
        said.append(
            f"Files are on another computer: {listed(checked.computers)}. Nobody has asked it for anything yet. Only "
            "the user can allow that, with a click in the editor: open_editor."
        )
    return "\n".join(said)


def refuse(at: Desk, found: Found, checked: CheckResult) -> None:
    """A run with a mistake in it would waste time, and its results would lack something."""
    errors = [each for each in checked.problems if each.level == "error"]
    lacking = _lacking(at, checked)
    if errors or lacking:
        said = ("Nothing was run.", texts.problems(errors), _elsewhere(at, found.flow), lacking)
        raise Trouble("\n".join(filter(None, said)))


def _elsewhere(at: Desk, flow: Workflow) -> str:
    """What is in the folder where the assistant works, if it has put another folder in front of it."""
    meant = {}
    for place in at.chosen(flow):
        name, _, setting = place.partition(".")
        if near := at.nearby(flow.nodes[name].params[setting]):
            meant["ground_truth" if name.startswith("truth") else place] = near
    return f"Do you mean {json.dumps(meant, ensure_ascii=False)}? That is in {at.here}." if meant else ""


def nodes(at: Desk) -> str:
    """All of them, and how to put them together."""
    text = []
    for category in at.library.categories:
        text.append(f"{category}:")
        text += [f"{info.id}: {about.short(info)}" for info in at.library.nodes if info.category == category]
    others = [f"{kind} also takes {listed([each for each in kinds if each != kind])}"
              for kind, kinds in at.library.accepts.items() if len(kinds) > 1]  # fmt: skip
    text.append(f"\nA workflow of your own looks like this. Give it to any tool as `workflow`:\n{written.EXAMPLE}")
    text.append(
        "To change one that is there, write only what is new, and which nodes have to go. This one smooths the images "
        f"first, and leaves out a chart:\n{written.MORE}"
    )
    text.append(f"A wire goes from an output to an input of the same type. An input for {'; one for '.join(others)}.")
    return "\n".join(text)


def explain(at: Desk, wanted: str) -> str:
    """One node with all its settings, or in short those that the assistant could mean."""
    found = at.similar(wanted)
    try:
        info = at.node(wanted)
    except Trouble:
        if not found:
            raise
        info = found[0]
        if len(found) > 1:
            each = (f"{info.id}: {about.short(info)} {texts.settings(info)}" for info in found)
            return "\n".join([f'There is no node "{wanted}". These are similar:', *each])
    return "\n".join(line for line, _ in about.explain(info, models(at, info), cite=False))


def models(at: Desk, info: NodeInfo) -> str:
    """Those that a node could use, and what they find."""
    tasks = {task for port in info.inputs for task in port.models}
    found = [each for each in at.models() if each.card.task in tasks] if tasks else []
    here = {"here": "", "missing": " (not downloaded yet)"}
    return "one of: " + "; ".join(
        f"{each.card.id}{here.get(each.state, '')}: {listed(list(filter(None, each.card.classes)), 4)}"
        for each in found
    )  # fmt: skip


# --- runs ---


@dataclass(frozen=True)
class Made:
    """What a node has made, for one item or for all of them."""

    node: str
    port: str
    title: str
    info: NodeInfo
    pieces: list[ResultItem]  # usually one

    @property
    def result(self) -> ResultItem:
        return self.pieces[0]

    @property
    def place(self) -> str:
        return f"{self.node}.{self.port}"

    @property
    def kind(self) -> str:
        if self.result.type == "File":
            ending = PurePath(self.result.name).suffix.lower()
            kinds = dict.fromkeys(PICTURES, "picture") | dict.fromkeys(SHEETS, "table") | {".html": "report"}
            return kinds.get(ending, "file")
        return {"Table": "table", "Regions": "table", "Objects": "objects"}.get(self.result.type, "picture")

    @property
    def columns(self) -> list[str]:
        return [column.name for column in self.result.rows.columns] if self.result.rows else []

    @property
    def compared(self) -> str:
        """The column of a check that says how much it could compare."""
        if self.info.category != "Check" or not self.result.rows or self.result.rows.count != 1:
            return ""
        return next((name for name in ("images", "compared") if name in self.columns), "")

    def is_answer(self, alone: bool) -> bool:
        """Counts and measurements of images, plots or classes. Not the table of all objects, and nothing that somebody
        has loaded or drawn. `alone`: there is only one image."""
        if self.result.type not in ("Table", "Regions") or not self.result.rows or not self.result.rows.count:
            return False
        if self.info.category == "Check":  # for each image or class, or an assistant invents it
            return self.result.key == ALL and self.result.rows.count > 1
        return self.info.category == "Measure" and (alone or self.result.key == ALL)

    def says_more(self, other: Made) -> bool:
        """The same rows, with more columns."""
        rows, others = self.result.rows, other.result.rows
        return bool(rows and others and rows.count == others.count and {*self.columns} > {*other.columns})

    def size(self) -> str:
        """In a few words, for a list."""
        if self.result.rows:
            return several(self.result.rows.count, "row")
        return self.result.name if self.result.type == "File" else self.kind

    def holds(self) -> str:
        """For a list as well. Asked for the size of the largest object, a small model has read one off a chart, and
        then given a mean, because "table" didn't tell it that each object has a row somewhere."""
        if self.kind != "objects" or not self.result.rows:
            return self.kind
        known = [texts.name_of(column) for column in self.result.rows.columns if texts.measured(column)]
        return f"a row for each object{f', with {listed(known, 3, "and more")}' if known else ''}"


def _made(at: Desk, view: ItemView, shown: Mapping[str, str], kinds: Mapping[str, str]) -> list[Made]:
    """By all nodes. `shown`: their titles, and `kinds`: their types."""
    return [
        Made(node, port, shown[node], at.nodes[kinds[node]], pieces)
        for node, result in view.nodes.items()
        if result.state in GOOD
        for port, pieces in result.outputs.items()
        if pieces
    ]


def progress(at: Desk, view: RunView) -> str:
    """How far a run is that isn't finished."""
    if view.info.state == "queued":
        return "It waits for another run."
    return texts.progress(view.nodes, titles(at.open(view.info.id).flow, at.nodes.get))


def results(at: Desk, name: str) -> str:
    """The most important numbers of a run, whether one can trust them, and what else there is."""
    view = at.run(name)
    info = view.info
    if info.state == "stopped":
        return f"Run {name} was stopped. What is finished is kept, so the next run continues from there."
    if info.message:
        return f"Run {name} failed. {info.message}"
    record, items = at.record(name), {each.node: each.total or 0 for each in view.nodes}
    kinds = {node: each.type for node, each in record.nodes.items()}
    names = max((at.items(name, node).keys for node, total in items.items() if total > 1), key=len, default=[])
    failed = {item for node in record.nodes.values() for item in node.failed}
    example = at.item(name, next((each for each in names if each not in failed), ""))
    made = _made(at, example, {node: each.name for node, each in record.nodes.items()}, kinds)
    checks, tables = {}, []
    for each in (summaries := [each for each in made if each.compared]):
        page = at.rows(each.result, limit=1)
        checks[each.node] = int(page.rows[0][each.columns.index(each.compared)] or 0)
        meanings = dict.fromkeys(texts.meanings(each.info, at.library.nodes, page.columns).values())
        tables.append("\n".join([f"{each.place} ({each.title})", texts.one_row(page), *meanings]))
    numbers = [each for each in made if not each.compared and each.is_answer(alone=items.get(each.node) == 1)]
    numbers = [each for each in numbers if not any(other.says_more(each) for other in numbers)]
    if not numbers:  # each image has its own, and only a file for people has all of them
        numbers = [each for each in made if each.kind == "table" and each.result.type == "File"]
    for each in sorted(numbers, key=lambda each: each.info.category != "Check"):
        limit = ALL_ROWS if each.result.rows and each.result.rows.count <= ALL_ROWS else ROWS
        tables.append(f"{each.place} ({each.title}), {each.size()}\n{_table(at, each, limit, places=False)}")
    text = [f'Run {name}, "{info.name}", {_ended(info)}']
    if info.only:
        text.append(f"It was only about {listed(info.only)}.")
    text += [
        texts.trust(record, at.nodes, checks),
        _scale(record, example, numbers),
        texts.troubles(record, view.nodes, _hints(at, record)),
        _drawings(at, record.workflow, view.nodes),
    ]
    if info.state == "incomplete":
        text.append(f'If the user agrees, finish without them: run_workflow(workflow="{name}", without_failed=true).')
    text += [f"\n{table}" for table in _within(tables, texts.MOST - 2000)]
    text.append(_others([each for each in made if each not in (*summaries, *numbers)], alone=not names))
    if names:
        text.append(f"{several(len(names), 'item')}: {listed(names, 12)}")
    if any(at.nodes[kind].saves for kind in kinds.values() if kind in at.nodes):
        text.append("Nothing is written into a folder yet. save_results does that.")
    return "\n".join(filter(None, text))


def _hints(at: Desk, record: RunRecord) -> dict[str, str]:
    """What to do about each node that failed, by its first item. It isn't in the record."""
    first = {node: next(iter(each.failed)) for node, each in record.nodes.items() if each.failed}
    return {node: at.item(record.id, "" if key == ALL else key).nodes[node].hint for node, key in first.items()}


def _scale(record: RunRecord, example: ItemView, numbers: list[Made]) -> str:
    """How large a pixel is, unless none of the numbers depends on it."""
    sizes = {
        name: piece.raster.pixel_size
        for name, result in example.nodes.items()
        for pieces in result.outputs.values()
        for piece in pieces
        if piece.raster
    }
    measured = (
        each.node
        for each in numbers
        if each.result.rows and any(column.unit not in (None, "", "pct") for column in each.result.rows.columns)
    )
    return "\n".join(dict.fromkeys(texts.scale(record, sizes, node, example.key) for node in measured))


def _drawings(at: Desk, flow: Workflow, states: Iterable[NodeChanged]) -> str:
    """Areas that somebody has to draw first. Often they are in a file already, and then nobody has to."""
    shown = titles(flow, at.nodes.get)
    return "\n".join(
        f"{shown[each.node]} ({each.node}) waits for a person who draws in the editor. If they are in a file "
        "(GeoPackage, GeoJSON, shapefile or KML), run it with this setting: "
        + json.dumps({f"{each.node}.areas": "plots.gpkg"})
        for each in states
        if each.state == "open" and flow.nodes[each.node].type in READERS
    )


def _others(made: list[Made], alone: bool) -> str:
    """All other results as short lists. What a person would look at first comes first. `alone`: there is one image."""
    order = sorted(made, key=lambda each: (each.info.category != "Output", each.kind != "picture"))
    once = [f"{each.place} ({each.holds() if each.kind == 'objects' else each.size()})"
            for each in order if alone or each.result.key == ALL]  # fmt: skip
    each_item = [f"{each.place} ({each.holds()})" for each in order if not alone and each.result.key != ALL]
    text = [f"For each item: {', '.join(each_item)}"] if each_item else []
    text += [f"{'' if alone else 'Once: '}{', '.join(once)}"] if once else []
    return "\nMore, with show_result:\n" + "\n".join(text) if text else ""


def _within(parts: list[str], most: int) -> Iterator[str]:
    """As many as fit, but always the first."""
    for number, part in enumerate(parts):
        most -= len(part)
        if number and most < 0:
            left = ", ".join(each.partition(" (")[0] for each in parts[number:])
            yield f"({several(len(parts) - number, 'more table')}, with show_result: {left})"
            return
        yield part


def _ended(info: RunInfo) -> str:
    states = {"done": "is done", "failed": "has failed in part", "incomplete": "isn't complete"}
    return f"{states.get(info.state, info.state)} after {info.seconds or 0:.1f} s."


def saved(results: SavedResults) -> str:
    folders = Counter(name.partition("/")[0] for name in results.files if "/" in name)
    names = [name for name in results.files if "/" not in name]
    names += [f"{name}/ with {several(count, 'file')}" for name, count in folders.items()]
    return f"Saved in {results.folder}:\n" + "\n".join([*names, "run.json, which says how they were made"])


# --- one result ---


@dataclass(frozen=True)
class Rows:
    """Which part of a table somebody wants to see."""

    first: int = 0
    limit: int = 20
    sort: str = ""
    down: bool = False


def show(
    at: Desk,
    run: str,
    node: str,
    item: str = "",
    output: str = "",
    rows: Rows = Rows(),
    part: list[float] | None = None,
    size: int = 1024,
) -> Iterator[Answer]:
    """What a node has made of an item. Without an output: all that is short, and one picture."""
    flow = at.open(run).flow
    shown = titles(flow, at.nodes.get)
    name = _find(shown, node)
    if (place := output.rpartition("."))[0] in shown:  # with its node, as in the list of all results
        name, _, output = place
    view = at.item(run, item or _first(at, run, name))
    kinds = {each: use.type for each, use in flow.nodes.items()}
    made = [each for each in _made(at, view, shown, kinds) if each.node == name]
    if not made:
        what = f"{shown[name]} ({name}) has no result{f' for {item}' if item else ''}."
        raise Trouble(what, _why(at, run, name, view.nodes.get(name), shown))
    chosen = [each for each in made if output in ("", each.port)]
    if not chosen:
        raise Trouble(f'There is no output "{output}".', f"There are: {', '.join(each.port for each in made)}")
    order = {"table": 0, "report": 1, "picture": 2, "objects": 3, "file": 4}
    first = {each.kind: each for each in reversed(chosen)}
    for each in sorted(chosen, key=lambda each: order[each.kind]):
        long = (each.kind == "objects" and len(first) > 1) or (each is not first[each.kind] and each.kind != "table")
        if each.kind == "file":
            yield f"{each.place}: {each.result.name} is for people and other programs. save_results writes it."
        elif long:
            yield f'{each.place}: {each.size()}. For this one, use output="{each.port}".'
        else:
            yield from _one(at, each, rows, part, size)


def _one(at: Desk, made: Made, rows: Rows, part: list[float] | None, size: int) -> Iterator[Answer]:
    place = made.place + (f" of {made.result.key}" if made.result.key != ALL else "")
    if len(made.pieces) > 1:
        place += f", the first of {len(made.pieces)} pieces: {listed([each.key for each in made.pieces], 8)}"
    if made.kind == "picture":
        yield from _picture(at, made.result, place, part, size)
    elif made.kind == "report":
        page = at.client.ask("GET", "artifact/page", id=made.result.id)[1]
        yield texts.cut(f"{place}\n{texts.words(page)}", 2 * texts.MOST)
    else:
        yield texts.cut(f"{place}, {made.size()}\n{_table(at, made, rows.limit, rows)}")


def _table(at: Desk, made: Made, limit: int, rows: Rows = Rows(), *, places: bool = True) -> str:
    page = at.rows(made.result, rows.first, limit, rows.sort, rows.down)
    if page.total == 1:
        return texts.one_row(page)
    text = [texts.table(page, places=places) if page.rows else "There are no rows here."]
    if rest := page.total - rows.first - len(page.rows):
        text.append(f"({several(rest, 'more row')})")
    if made.info.category != "Check":  # it has a summary of its own
        text.append(texts.all_rows(page.columns, _columns(at, made.result, page)))
    return "\n".join(filter(None, text))


def _columns(at: Desk, result: ResultItem, page: RowsPage) -> dict[str, list[Any]]:
    """All values of those that can be added up, or that say which rows belong together."""
    wanted = [column.name for column in page.columns if texts.measured(column) or texts.groups(column)]
    if len(page.rows) < page.total:
        return {name: at.column(result, name) for name in wanted}
    places = {column.name: number for number, column in enumerate(page.columns)}
    return {name: [row[places[name]] for row in page.rows] for name in wanted}


def _first(at: Desk, run: str, node: str) -> str:
    """The first item of which this node has made something."""
    if node not in {each.node for each in at.run(run).nodes if each.state not in OUT}:
        return ""
    items = at.items(run, node)
    found = (key for key, state in zip(items.keys, items.states, strict=True) if state in GOOD and key != ALL)
    return next(found, "")


def _find(shown: Mapping[str, str], wanted: str) -> str:
    """By name, or by what the editor shows. An output behind it is no harm."""
    for text in (wanted.strip(), wanted.strip().rpartition(".")[0]):
        for name, title in shown.items():
            if text and text.casefold() in (name.casefold(), title.casefold()):
                return name
    raise Trouble(f'There is no node "{wanted}".', f"There are: {', '.join(shown)}")


def _why(at: Desk, run: str, name: str, result: ItemResult | None, shown: Mapping[str, str]) -> str:
    if result and result.message:
        return f"{result.message} {result.hint}".strip()
    if result and result.because:
        return f"It needs {shown.get(result.because, result.because)}, and that has failed."
    state = next((each for each in at.run(run).nodes if each.node == name), None)
    if state is None or state.state == "muted":
        return f'It is switched off. The settings {{"{name}": "run"}} switch it on.'
    if state.state == "open":
        return f"{state.text} Only the user can do that, in the editor: open_editor."
    return state.text or f"Its state is: {state.state}."


def _picture(at: Desk, result: ResultItem, place: str, part: list[float] | None, size: int) -> Iterator[Answer]:
    sides = ",".join(f"{side:g}" for side in part) if part else None
    kind, content = at.client.ask("GET", "artifact/preview", id=result.id, size=size, part=sides)
    picture = Pillow.open(io.BytesIO(content))
    text = f"{place}, {picture.width} × {picture.height} pixels"
    text += f", only the part {sides} (left, top, right, bottom)" if part else ""
    text += f". {_raster(result.raster, result.type)}" if result.raster else "."
    yield f"{text} Look at it, but take every number from a table."
    if kind == "image/jpeg" and max(picture.size) >= FEW:
        yield "jpeg", content
    else:
        yield _packed(picture)


def _packed(picture: Pillow.Image) -> tuple[str, bytes]:
    """In a format that every program can show, without holes, which some would paint black, and not too small."""
    if picture.has_transparency_data:
        whole = Pillow.new("RGBA", picture.size, "white")
        whole.alpha_composite(picture.convert("RGBA"))
        picture = whole
    picture = picture.convert("RGB")
    if (longest := max(picture.size)) < FEW:
        factor = -(-FEW // longest)
        picture = picture.resize((picture.width * factor, picture.height * factor), Pillow.Resampling.NEAREST)
    for name, options in (("png", {"optimize": True}), ("jpeg", {"quality": 85})):
        file = io.BytesIO()
        picture.save(file, name, **options)
        if file.tell() < HEAVY:
            break
    return name, file.getvalue()


def _raster(raster: Raster, kind: str) -> str:
    size = raster.pixel_size
    text = f"The whole image has {raster.width:,} × {raster.height:,}"
    text += (
        f", and one is {PixelSize(size.x, size.y, size.unit)} wide." if size else ", and nobody knows how large one is."
    )
    if kind == "Labels" and raster.objects is not None:
        text += f" {several(raster.objects, 'object')}, each in its own colour."
    return text
