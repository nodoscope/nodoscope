"""What the tools say. Short, because a model on a laptop can't read much, and complete enough that it needn't guess."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from html.parser import HTMLParser
from statistics import fmean
from typing import Any

from nodoscope.about import usual, written
from nodoscope.contracts import (
    Column,
    Input,
    NodeChanged,
    NodeInfo,
    NodeUse,
    Param,
    PixelSize,
    Problem,
    RunRecord,
    Workflow,
)
from nodoscope.contracts.api import RowsPage
from nodoscope.engine.graph import ALL, listed
from nodoscope.engine.story import UNITS
from nodoscope.settings import settings_of, titles
from nodoscope.terminal import time_left
from nodoscope_sdk.units import METRES
from nodoscope_sdk.units import PixelSize as PixelWidth

MOST = 6000  # characters of an answer
SAME = 3  # of one kind that are listed, such as warnings of one node
LOST = ("failed", "skipped", "incomplete")  # states of nodes without a result, although they took part
KINDS = 12  # groups of rows, such as treatments, that get their own sums and means
PLACES = {"x", "y", "left", "top", "right", "bottom", "longitude", "latitude"}
NAMES = {"object", "row", "column", "number"}
IN_FILES = "Has somebody marked or counted the objects in files? Then run again with ground_truth."
IMAGES, SCALE = "core.load_images", "core.set_scale"
MARKS = ("core.load_labels", "core.load_objects")  # nodes for what a person has marked
NONE: Mapping[str, str] = {}
POINT = re.compile(r"^- (.+?)(?=\n- |\n\n|\Z)", re.DOTALL | re.MULTILINE)
WORD = re.compile(r"\*\*(\w+)\*\*")
#: A small model would only pass the advice on.
ADVISED = "If a warning advises another setting, change it and run again before you tell the user a result."


def several(count: int, word: str) -> str:
    return f"{count:,} {word}" if count == 1 else f"{count:,} {word}s"


def short(value: Any) -> str:
    """A cell of a table. Four digits are enough to talk about it, and the files have all of them."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.0f}" if abs(value) >= 1000 else f"{value:.4g}"
    return str(value)


def cut(text: str, most: int = MOST) -> str:
    """The end is missing if it is too long, and the text says so."""
    return text if len(text) <= most else f"{text[:most].rsplit(chr(10), 1)[0]}\n(cut here, the whole text is longer)"


# --- tables ---


def name_of(column: Column) -> str:
    """With its unit. Names of measured columns end in it, but places in an image don't."""
    unit = column.unit
    return f"{column.name} [{unit}]" if unit and not column.name.endswith(unit) else column.name


def table(page: RowsPage, *, places: bool = True) -> str:
    """As CSV. `places`: also the columns that say where something is."""
    wanted = [number for number, column in enumerate(page.columns) if places or not _is_place(column)]
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow([name_of(page.columns[number]) for number in wanted])
    writer.writerows([short(row[number]) for number in wanted] for row in page.rows)
    return text.getvalue().rstrip("\n")


def one_row(page: RowsPage) -> str:
    """A table with a single row is easier to read like this. What isn't known is left out."""
    cells = zip(page.columns, page.rows[0], strict=True)
    return ", ".join(f"{name_of(column)}: {short(cell)}" for column, cell in cells if cell is not None)


def measured(column: Column) -> bool:
    """Does its mean say something? That of years, or of the numbers of plots, doesn't. The report has the same rule."""
    if _is_name(column) or column.name.startswith("sd_"):
        return False
    return column.kind == "number" or (column.kind == "whole" and (bool(column.unit) or _is_count(column)))


def groups(column: Column) -> bool:
    """Can it say which rows belong together, such as a treatment or a block?"""
    return column.kind in ("text", "whole") and not _is_name(column) and not measured(column)


def _is_name(column: Column) -> bool:
    """It says which one it is, or where."""
    return column.name in NAMES or _is_place(column)


def _is_place(column: Column) -> bool:
    """In a file for people the name has a unit, such as left_px."""
    name, _, unit = column.name.rpartition("_")
    return column.name in PLACES or (name in PLACES and unit in ("px", *METRES))


def _is_count(column: Column) -> bool:
    return column.name == "count" or column.name.startswith("count_")


def _adds_up(column: Column) -> bool:
    if column.name.startswith(("area_", "covered_")):
        return True
    return column.kind == "whole" and _is_count(column) and "_per_" not in column.name


def all_rows(columns: Sequence[Column], values: Mapping[str, Sequence[Any]]) -> str:
    """Sums and means, because a language model must not work them out itself. `values`: whole columns."""
    count = len(next(iter(values.values()), ()))
    numbers = [column for column in columns if measured(column)]
    parts = [text for column in numbers if (text := _together(column, values[column.name]))]
    lines = [f"All {several(count, 'row')}: {'; '.join(parts)}"] if parts else []
    for column in filter(groups, columns):
        kinds: dict[Any, list[int]] = {}
        for row, kind in enumerate(values[column.name]):
            kinds.setdefault(kind, []).append(row)
        if 1 < len(kinds) <= min(KINDS, count // 2):
            lines.append(f"By {column.name}: {'; '.join(_by_kind(kinds, numbers, values))}")
    return "\n".join(lines)


def _together(column: Column, values: Iterable[Any]) -> str:
    known = [value for value in values if value is not None]
    if not known:
        return ""
    text = f"mean {short(fmean(known))}, {short(min(known))} to {short(max(known))}"
    return f"{name_of(column)}: " + (f"sum {short(sum(known))}, " if _adds_up(column) else "") + text


def _by_kind(
    kinds: Mapping[Any, Sequence[int]], columns: Iterable[Column], values: Mapping[str, Sequence[Any]]
) -> Iterator[str]:
    yield f"rows {_each({kind: len(rows) for kind, rows in kinds.items()})}"
    for column in columns:
        given = values[column.name]
        known = {kind: [given[row] for row in rows if given[row] is not None] for kind, rows in kinds.items()}
        if _adds_up(column):
            yield f"sum of {column.name} {_each({kind: sum(found) for kind, found in known.items()})}"
        yield f"mean {column.name} {_each({kind: fmean(found) if found else None for kind, found in known.items()})}"


def _each(numbers: Mapping[Any, float | None]) -> str:
    return ", ".join(
        f"{'(empty)' if name is None else name} {'unknown' if number is None else short(number)}"
        for name, number in numbers.items()
    )


def meanings(info: NodeInfo, nodes: Iterable[NodeInfo], columns: Sequence[Column]) -> dict[str, str]:
    """What the numbers of a check mean, by column: in its own words, or in those of another check that it names. Only
    there does the same word mean the same."""
    found: dict[str, str] = {}
    for each in (info, *(other for other in nodes if other.category == "Check" and other.name in info.help)):
        for point in POINT.findall(each.help):
            words = [f"_{word}_" for word in WORD.findall(point)]
            for column in columns:
                if column.name not in found and any(word in f"_{column.name}_" for word in words):
                    found[column.name] = " ".join(point.replace("**", "").split())
    return found


# --- workflows ---


def nodes(flow: Workflow, infos: Mapping[str, NodeInfo], states: Mapping[str, NodeChanged]) -> str:
    """One line for each, and one for all that are switched off. Their settings would only invite somebody to guess."""
    shown = titles(flow, infos.get)
    lines = [
        _node(name, shown[name], use, infos.get(use.type), states.get(name), _wired(flow, name))
        for name in in_order(flow)
        if (use := flow.nodes[name]).mode == "run"
    ]
    if off := [name for name, use in flow.nodes.items() if use.mode != "run"]:
        names = ", ".join(f"{name} ({shown[name]})" for name in off)
        lines.append(f"Switched off, because most images don't need them: {names}. A setting switches its node on")
    return "\n".join([*lines, *_apart(flow)])


def _apart(flow: Workflow) -> Iterator[str]:
    """These have parameters of their own, because they can need new nodes. A small model overlooks what doesn't look
    like a setting."""
    runs = [use.type for use in flow.nodes.values() if use.mode == "run"]
    if IMAGES in runs and SCALE not in runs:
        yield 'pixel_size=(as the files say, unless the user says something else, such as "1.2 mm")'
    if not {*MARKS} & {*runs}:
        yield "ground_truth=(files in which a person has marked or counted the objects, if there are some)"


def in_order(flow: Workflow) -> list[str]:
    """Each node after those that it needs, and otherwise as in the file."""
    needs = {name: {wire.from_[0] for wire in flow.wires if wire.to[0] == name} for name in flow.nodes}
    order: dict[str, None] = {}
    while left := [name for name in needs if name not in order]:
        ready = [name for name in left if needs[name] <= {*order, name}]
        order |= dict.fromkeys(ready[:1] or left)  # a circle has no order, and the check says that it is one
    return [*order]


def _wired(flow: Workflow, name: str) -> set[str]:
    return {wire.to[1] for wire in flow.wires if wire.to[0] == name}


def _node(
    name: str, title: str, use: NodeUse, info: NodeInfo | None, state: NodeChanged | None, wired: set[str]
) -> str:
    kind = use.type.removeprefix("core.")
    text = f"{name} ({title})" if info and info.name == title else f"{name} ({title}, {kind})"
    if state and state.state == "open":
        text += " waits for a person"
    if info is None:
        return f"{text}. It isn't installed"
    settings = [_setting(each, use) for each in settings_of(info) if each.name not in wired]
    return f"{text}: {', '.join(filter(None, settings))}" if any(settings) else text


def _setting(kind: Param | Input, use: NodeUse) -> str:
    """Nothing about one that nobody has set and nobody has to set, nor about a rare one with its usual value."""
    value = use.params.get(kind.name)
    if isinstance(kind, Input):  # files or a model
        chosen = listed(value, 3) if isinstance(value, list) else value
        return "" if kind.optional and not chosen else f"{kind.name}={chosen or '(has to be chosen)'}"
    if kind.kind in ("areas", "points"):
        return f"{kind.name}={'drawn by a person' if value else '(nothing drawn yet)'}"
    if value is None and not kind.advanced:
        value = kind.default
    if value in (None, "", []):
        return "" if kind.optional or kind.default is not None else f"{kind.name}=(has to be set)"
    return f"{kind.name}={written(value)}" + (f" {UNITS.get(kind.unit, kind.unit)}" if kind.unit else "")


def settings(info: NodeInfo) -> str:
    """In short, with what one can choose, and the usual values."""
    return f"Settings: {', '.join(map(_choice, settings_of(info)))}" if settings_of(info) else "No settings"


def _choice(kind: Param | Input) -> str:
    if isinstance(kind, Input):
        return f"{kind.name} ({'files' if kind.picker else 'a model'})"
    choices = " | ".join(choice.value for choice in kind.choices)
    return f"{kind.name}={usual(kind)}" + (f" ({choices})" if choices else "")


def switched_on(old: Workflow, new: Workflow, infos: Mapping[str, NodeInfo]) -> str:
    """Settings do that, too."""
    shown = titles(new, infos.get)
    return "\n".join(
        f"{shown[name]} ({name}) is switched on now."
        for name, use in new.nodes.items()
        if use.mode == "run" and name in old.nodes and old.nodes[name].mode != "run"
    )


def scale(record: RunRecord, sizes: Mapping[str, PixelSize | None], node: str, item: str) -> str:
    """How large a pixel is, and who says so. An assistant may have guessed it, or forgotten what the user has said,
    and then every size is wrong. `sizes`: of the pictures that the nodes have made of this item. `node`: whose table
    it is about."""
    flow = record.workflow
    before = {name: [wire.from_[0] for wire in flow.wires if wire.to[0] == name] for name in flow.nodes}

    def pictures(name: str) -> Iterator[str]:
        """The nearest nodes before this one that have made some."""
        for each in before[name]:
            yield from [each] if each in sizes else pictures(each)

    name = node if node in sizes else next(pictures(node), "")
    if not name:
        return ""
    size = sizes[name]
    if size is None:
        return "Nobody knows how large a pixel is, so sizes are in pixels. If the user does, run again with pixel_size."
    while first := next((each for each in pictures(name) if sizes[each] == size), ""):
        name = first
    who, text = record.nodes[name], f"One pixel is {PixelWidth(size.x, size.y, size.unit)} wide"
    if who.type == SCALE:
        return f"{text}, as set in {who.name} ({name}). If the user hasn't said that, all sizes are wrong."
    source = f"after {who.name} ({name})" if before[name] else f"as the file of {item} says"
    return f"{text}, {source}. If the user has told you another size, run again with pixel_size."


def problems(found: Iterable[Problem]) -> str:
    return "\n".join(f"{each.level}: {each.message} {each.hint}".rstrip() for each in found)


# --- runs ---


def progress(states: Sequence[NodeChanged], shown: Mapping[str, str]) -> str:
    """Where a run is that still works."""
    text = f"About {100 * share(states):.0f} % is done."
    for each in sorted((each for each in states if each.state == "running"), key=lambda each: each.share)[:SAME]:
        items = f"{each.done} of {each.total}" if each.total and each.total > 1 else f"{100 * each.share:.0f} %"
        left = f", {time_left(each.left)}" if each.left is not None else ""
        text += f" {shown.get(each.node, each.node)}: {items}{left}."
    return text


def share(states: Iterable[NodeChanged]) -> float:
    """How much of a run is done, roughly: every node counts the same."""
    works = [each for each in states if each.state in ("running", "waiting", "done", "cached")]
    shares = [1.0 if each.state in ("done", "cached") else each.share for each in works]
    return sum(shares) / len(shares) if shares else 0.0


def troubles(record: RunRecord, states: Iterable[NodeChanged], hints: Mapping[str, str] = NONE) -> str:
    """What failed, what is missing, and what the nodes warn about. `hints`: what to do about a node that failed."""
    lines = []
    for name, node in record.nodes.items():
        if node.failed:
            lines.append(f"{node.name} ({name}) failed{_for(node.failed, node.items)} {hints.get(name, '')}".rstrip())
        if node.warnings:
            texts = {item: " ".join(said) for item, said in node.warnings.items()}
            lines.append(f"{node.name} ({name}) warns{_for(texts, node.items)}")
    if any(node.warnings for node in record.nodes.values()):
        lines.append(ADVISED)
    for each in states:
        if each.state == "incomplete":
            lines.append(f"{record.nodes[each.node].name} ({each.node}) can't go on. {each.text}".rstrip())
    if left_out := dict.fromkeys(item for items in record.continued_without.values() for item in items):
        lines.append(f"The results were made without {listed(left_out)}, because of errors.")
    return "\n".join(lines)


def _for(texts: Mapping[str, str], items: int) -> str:
    """Often the same words about many images."""
    if items == 1 or [*texts] == [ALL]:
        return f": {next(iter(texts.values()))}"
    same: dict[str, list[str]] = {}
    for item, text in texts.items():
        same.setdefault(text, []).append(item)
    quoted = [f"{listed(names, 3)}: {text}" for text, names in [*same.items()][:SAME]]
    more = [f"and {len(same) - SAME} other messages."] if len(same) > SAME else []
    return f" for {len(texts)} of {several(items, 'item')}. {' '.join([*quoted, *more])}"


def trust(record: RunRecord, infos: Mapping[str, NodeInfo], checks: Mapping[str, int]) -> str:
    """Can one rely on the numbers? `checks`: how many images each check could compare."""
    fair = [name for name, count in checks.items() if count and not record.nodes[name].used_by]
    if fair:
        return f"Validated: compared with what a person has marked or counted, see {listed(fair)}."
    nobody = "Not validated: nobody knows how good these numbers are. Say so to the user."
    compare = {
        name: node for name, node in record.nodes.items() if (info := infos.get(node.type)) and info.category == "Check"
    }
    if lost := [f"{node.name} ({name})" for name, node in compare.items() if node.state in LOST]:
        return f"{nobody} {listed(lost)} has no result, see below."
    for name, count in checks.items():
        if count and (other := record.nodes[name].used_by):
            taught = f"{record.nodes[name].name} uses the counts from which {record.nodes[other].name} has learned"
            return f"{nobody} {taught}, so it looks better than it is."
    for name, node in compare.items():
        if node.state == "open" and any(param.kind == "points" for param in infos[node.type].params):
            return (
                f"{nobody} {IN_FILES} Otherwise a person has to count two or three images: in the editor, "
                f'"Set points" in "{node.name}" ({name}). open_editor opens it. Then run again.'
            )
    return f"{nobody} {IN_FILES}"


# --- a report ---


class _Reader(HTMLParser):
    """The words of a page that a node has made, without its pictures and its form."""

    BREAKS = frozenset(
        ("p", "div", "section", "h1", "h2", "h3", "h4", "li", "tr", "table", "figure", "figcaption", "br")
    )
    HIDDEN = frozenset(("style", "script", "head", "svg", "nav", "details"))  # details: versions, hashes of files

    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: Sequence[tuple[str, str | None]]) -> None:
        if tag in self.HIDDEN:
            self._hidden += 1
        elif not self._hidden:
            self.text.append("\n" if tag in self.BREAKS else " | " if tag in ("td", "th") else " ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN:
            self._hidden -= 1
        elif tag in self.BREAKS and not self._hidden:
            self.text.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.text.append(" ".join(data.split("\n")))


def words(page: bytes) -> str:
    """Of a web page."""
    reader = _Reader()
    reader.feed(page.decode("utf-8", errors="replace"))
    lines = [" ".join(line.split()).removeprefix("| ") for line in "".join(reader.text).split("\n")]
    return "\n".join(line for line in lines if line)
