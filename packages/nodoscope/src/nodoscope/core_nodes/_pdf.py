"""A report as a PDF, made with typst. All texts go there as data, so nothing in them can be taken for a command."""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typst

from nodoscope.core_nodes._charts import BLUE, FAINT, INK, SOFT
from nodoscope.core_nodes._document import (
    Block,
    Box,
    Column,
    Details,
    Document,
    Grid,
    Heading,
    Listing,
    Numbers,
    Pictures,
    References,
    Text,
)
from nodoscope.core_nodes._font import BOLD, PLAIN, font
from nodoscope_sdk import Context, NodeError

WIDTHS = {"a4": 170.0, "letter": 175.9}  # millimetres between the margins
POINT = 25.4 / 72  # millimetres
#: For archives and for programs that read aloud. A PDF like that also holds its fonts.
STANDARDS = ["a-3a", "ua-1"]
SIZE, SMALL, PAD = 7.5, 6.5, 9.0  # points: letters in a table, those in a wide one, and the space around a column
WIDEST = 150.0  # points, for a column of texts if there are other columns
BESIDE = 0.27  # of the width, for the names in a listing
WHOLE = 15  # rows, up to which a table isn't divided between two pages
ENDS = "_-./\\,;: "  # after these, a long word can go on in the next line

TEMPLATE = (
    """
#let data = json("/data.json")
#let ink = rgb("INK")
#let soft = rgb("SOFT")
#let faint = rgb("FAINT")
#let blue = rgb("BLUE")
#let amber = rgb("#b36200")
#set document(title: data.title, date: datetime(..data.day))
#set text(font: ("Libertinus Serif", "DejaVu Sans"), size: 10.5pt, fill: ink, lang: "en")
#set par(leading: 0.62em, spacing: 0.95em)
#set page(
  paper: if data.paper == "a4" { "a4" } else { "us-letter" },
  margin: (x: 20mm, top: 18mm, bottom: 19mm),
  footer: context {
    set text(font: "DejaVu Sans", size: 7pt, fill: soft)
    grid(columns: (1fr, auto), column-gutter: 5mm, data.short, counter(page).display("1 / 1", both: true))
  },
)
#let sans(size, ..more, body) = text(font: "DejaVu Sans", size: size, ..more, body)
#show title: set text(font: "DejaVu Sans", size: 17pt)
#show title: set block(below: 4mm)
#show heading: set text(font: "DejaVu Sans")
#show heading: set block(sticky: true)
#show heading.where(level: 1): set text(size: 12pt)
#show heading.where(level: 1): set block(above: 8mm, below: 3.5mm)
#show heading.where(level: 2): set text(size: 9pt)
#show heading.where(level: 2): set block(above: 6mm, below: 3mm)
#show link: set text(fill: rgb("#1a5fb4"))

#let paragraphs(parts) = for each in parts { par(each) }

#let tile((name, value, unit)) = block(width: 100%, inset: 3mm, stroke: 0.5pt + faint, radius: 1mm, breakable: false, {
  sans(14pt, weight: "bold", value)
  if unit != "" { sans(9pt, " " + unit) }
  linebreak()
  sans(7pt, fill: soft, name)
})

#let figure-of(each) = block(width: each.width * 1mm, breakable: false, {
  image(each.path, width: 100%, alt: each.about)
  if each.caption != "" { block(above: 1.5mm, sans(7pt, fill: soft, each.caption)) }
})

#let show-block(each) = {
  if each.kind == "Heading" {
    heading(level: each.level, each.text)
  } else if each.kind == "Text" {
    if each.soft { set text(fill: soft); paragraphs(each.parts) } else { paragraphs(each.parts) }
  } else if each.kind == "Box" {
    let colour = if each.warns { amber } else { blue }
    block(
      width: 100%, inset: (left: 4mm, rest: 3mm), stroke: (left: 2.5pt + colour), breakable: false, above: 5mm,
      below: 5mm, fill: if each.warns { rgb("#fdf3e3") } else { rgb("#edf4fd") },
      { strong(each.title); parbreak(); paragraphs(each.parts) },
    )
  } else if each.kind == "Numbers" {
    if each.title != "" { block(above: 5mm, below: 2mm, sticky: true, sans(8pt, fill: soft, each.title)) }
    grid(columns: (1fr,) * 4, gutter: 2.5mm, ..each.entries.map(tile))
  } else if each.kind == "Grid" {
    set text(font: "DejaVu Sans", size: each.size * 1pt)
    set par(leading: 0.45em)
    block(above: 3mm, below: 3mm, breakable: each.rows.len() > WHOLE, table(
      columns: each.widths.map(one => one * 1pt),
      align: each.numbers.map(one => if one { right } else { left }),
      inset: (x: 4pt, y: 3pt),
      stroke: none,
      table.header(repeat: true, ..each.titles.map(one => table.cell(align: bottom, text(fill: soft, one)))),
      table.hline(stroke: 0.7pt + ink),
      ..each.rows.enumerate().map(((number, row)) => (
        if number > 0 { (table.hline(stroke: 0.4pt + faint),) } else { () }, row,
      )).flatten(),
    ))
    if each.note != "" { block(above: 2mm, sans(7pt, fill: soft, each.note)) }
  } else if each.kind == "Pictures" {
    for one in each.pictures { block(below: 4mm, figure-of(one)) }
    if each.note != "" { block(above: 2.5mm, sans(7pt, fill: soft, each.note)) }
  } else if each.kind == "Listing" {
    set text(font: "DejaVu Sans", size: SIZEpt)
    set par(leading: 0.5em, spacing: 0.65em)
    grid(
      columns: (BESIDE * 100%, 1fr), column-gutter: 4mm, row-gutter: 3mm,
      ..each.entries.map(((name, lines)) => (strong(name), paragraphs(lines))).flatten()
    )
  } else if each.kind == "References" {
    set par(leading: 0.55em)
    set text(size: 9.5pt)
    grid(
      columns: (auto, 1fr), column-gutter: 2.5mm, row-gutter: 2.5mm,
      ..each.entries.enumerate(start: 1).map(((number, parts)) => ([[#number]], {
        for (words, safe) in parts { if safe { link(words) } else { words } }
      })).flatten()
    )
  } else if each.kind == "Details" {
    heading(level: 2, each.title)
    for one in each.blocks { show-block(one) }
  }
}

#title()
#sans(8pt, fill: soft, data.about)
#for each in data.blocks { show-block(each) }
""".replace("INK", INK)
    .replace("SOFT", SOFT)
    .replace("FAINT", FAINT)
    .replace("BLUE", BLUE)
    .replace("SIZEpt", f"{SIZE}pt")
    .replace("WHOLE", str(WHOLE))
    .replace("BESIDE", str(BESIDE))
)


def write_pdf(ctx: Context, document: Document, path: Path, paper: str) -> None:
    folder = ctx.folder / "pdf"
    folder.mkdir()
    made = datetime.fromtimestamp(document.made, UTC)
    maker = _Maker(folder, WIDTHS[paper] / POINT)
    data = {
        "title": document.title,
        "short": document.title if len(document.title) <= 90 else f"{document.title[:88]}…",
        "about": document.about,
        "paper": paper,
        "day": {"year": made.year, "month": made.month, "day": made.day},
        "blocks": [maker.block(each) for each in document.blocks],
    }
    (folder / "data.json").write_text(json.dumps(data), encoding="utf-8")
    for each in (PLAIN, BOLD):  # not all of matplotlib's: one of them has an empty box for every letter there is
        shutil.copyfile(each, folder / each.name)
    problems = []
    for own, standards in ((True, STANDARDS), (False, STANDARDS), (False, [])):
        try:
            made_pdf = typst.compile(
                TEMPLATE.encode(),
                root=folder,
                font_paths=[folder],
                ignore_system_fonts=own,
                pdf_standards=standards,
                timestamp=int(document.made),
            )
            break
        except typst.TypstError as error:  # most likely a letter that these fonts don't have
            problems.append(re.sub(r"\S*[\\/].*__typst_py_bytes__", "report", error.diagnostic))
    else:
        raise NodeError("The PDF can't be written.", details="\n\n".join(problems))
    if not standards:
        ctx.log("The PDF isn't made for archives (PDF/A), because no font has all of its letters.")
    path.write_bytes(made_pdf)
    shutil.rmtree(folder)


class _Maker:
    """What the template gets: plain values, and columns that fit on the paper."""

    def __init__(self, folder: Path, room: float) -> None:
        self._folder, self._room, self._copied = folder, room, 0

    def block(self, block: Block) -> dict[str, Any]:
        return {"kind": type(block).__name__, **getattr(self, f"_{type(block).__name__.lower()}")(block)}

    def _heading(self, block: Heading) -> dict[str, Any]:
        return asdict(block)

    def _text(self, block: Text) -> dict[str, Any]:
        return {"soft": block.soft, "parts": paragraphs(block.text)}

    def _box(self, block: Box) -> dict[str, Any]:
        return {"title": block.title, "warns": block.warns, "parts": paragraphs(block.text)}

    def _numbers(self, block: Numbers) -> dict[str, Any]:
        return {"title": block.title, "entries": block.parts()}

    def _pictures(self, block: Pictures) -> dict[str, Any]:
        found = []
        for picture in block.pictures:
            self._copied += 1
            name = f"{self._copied}{picture.path.suffix}"
            shutil.copyfile(picture.path, self._folder / name)
            found.append({**asdict(picture), "path": f"/{name}"})
        return {"pictures": found, "note": block.note}

    def _listing(self, block: Listing) -> dict[str, Any]:
        rest = self._room * (1 - BESIDE) - 12
        return {
            "entries": [
                [_broken(name, self._room * BESIDE, SIZE), [_broken(line, rest, SIZE) for line in lines]]
                for name, lines in block.entries
            ]
        }

    def _references(self, block: References) -> dict[str, Any]:
        return {"entries": block.parts()}

    def _details(self, block: Details) -> dict[str, Any]:
        return {"title": block.title, "blocks": [self.block(each) for each in block.blocks]}

    def _grid(self, block: Grid) -> dict[str, Any]:
        """As many columns as there is room for. The names of the others stand below."""
        size = SIZE
        if sum(_width(column, size) for column in block.columns) > self._room:
            size = SMALL
        widths, used = [], 0.0
        for column in block.columns:
            wide = _width(column, size)
            if widths and used + wide > self._room:
                break
            widths.append(min(wide, self._room))
            used += widths[-1]
        shown, hidden = block.columns[: len(widths)], block.columns[len(widths) :]
        for number, column in enumerate(shown):  # what is left helps those that would need more lines
            more = 0 if column.number else max(0.0, _longest(column.cells, size) + PAD - widths[number])
            more = min(more, self._room - used)
            widths[number] += more
            used += more
        cells = [
            column.cells if column.number else [_broken(cell, wide - PAD, size) for cell in column.cells]
            for column, wide in zip(shown, widths, strict=True)
        ]
        note = block.note
        if hidden:
            names = ", ".join(column.title for column in hidden)
            note = f"{note} There is no room for these columns: {names}.".strip()
        return {
            "size": size,
            "widths": widths,
            "numbers": [column.number for column in shown],
            "titles": [column.title for column in shown],
            "rows": [list(row) for row in zip(*cells, strict=True)],
            "note": note,
        }


def paragraphs(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"\n\s*\n", text.strip()) if part.strip()]


def _measured(text: str, size: float) -> float:
    """In points, with the letters of the tables."""
    return font(100).getlength(text) * size / 100


def _longest(texts: Iterable[str], size: float) -> float:
    return max((_measured(text, size) for text in texts), default=0.0)


def _width(column: Column, size: float) -> float:
    longest, words = _longest(column.cells, size), _longest(column.title.split(), size)
    return PAD + max(longest if column.number else min(longest, WIDEST), words)


def _broken(text: str, room: float, size: float) -> str:
    """Long names of files have no spaces, so nothing else would know where to begin a new line."""
    if _measured(text, size) <= room:
        return text
    return re.sub(r"\S+", lambda word: "\n".join(_parts(word[0], room, size)), text)


def _parts(word: str, room: float, size: float) -> Sequence[str]:
    found = []
    while _measured(word, size) > room:
        most = max(1, next(end for end in range(len(word), 0, -1) if end == 1 or _measured(word[:end], size) <= room))
        end = next((at for at in range(most, most // 2, -1) if word[at - 1] in ENDS), most)
        found.append(word[:end])
        word = word[end:]
    return [*found, word]
