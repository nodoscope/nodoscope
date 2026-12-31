"""A report as a web page: one file that holds its pictures, needs no other one, and runs nothing."""

from __future__ import annotations

import base64
from collections.abc import Iterable
from html import escape
from pathlib import Path

from nodoscope.core_nodes._charts import BLUE, FAINT, INK, SOFT
from nodoscope.core_nodes._document import (
    Block,
    Box,
    Details,
    Document,
    Grid,
    Heading,
    Listing,
    Numbers,
    Picture,
    Pictures,
    References,
    Text,
)
from nodoscope.core_nodes._pdf import paragraphs

KINDS = {".png": "image/png", ".jpg": "image/jpeg"}
#: Nothing may be loaded or run, whatever somebody has written into the name of a file
RULES = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
STYLE = (
    """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; background: #fff; color: INK; font: 16px/1.55 system-ui, -apple-system, "Segoe UI", Roboto,
  "Helvetica Neue", Arial, "Noto Sans", sans-serif; }
main { max-width: 860px; margin: 0 auto; padding: 40px 24px 64px; overflow-wrap: anywhere; }
h1 { font-size: 30px; line-height: 1.2; margin: 0 0 6px; }
h2 { font-size: 21px; margin: 44px 0 12px; }
h3 { font-size: 16px; margin: 30px 0 10px; }
p { margin: 0 0 12px; }
a { color: #1a5fb4; }
.soft, .note, figcaption, .from { color: SOFT; }
.note, figcaption, .from { font-size: 13px; }
.box { margin: 20px 0; padding: 12px 16px; border-left: 4px solid BLUE; background: #edf4fd; }
.box.warns { border-color: #b36200; background: #fdf3e3; }
.box p:last-child { margin: 0; }
.numbers { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 10px; margin: 0 0 16px; }
.numbers div { border: 1px solid FAINT; border-radius: 6px; padding: 10px 14px; }
.numbers dt { color: SOFT; font-size: 13px; order: 1; }
.numbers dd { margin: 0; font-size: 24px; font-weight: 650; line-height: 1.25; }
.numbers small { font-size: 16px; font-weight: 400; }
.numbers div { display: flex; flex-direction: column; justify-content: flex-end; }
.wide { overflow-x: auto; margin: 0 0 8px; }
table { border-collapse: collapse; font-size: 13.5px; font-variant-numeric: tabular-nums; }
th { text-align: left; vertical-align: bottom; font-weight: 500; color: SOFT; border-bottom: 1.5px solid INK; }
th, td { padding: 5px 10px; overflow-wrap: normal; }
td { border-bottom: 1px solid #ececec; vertical-align: top; max-width: 520px; overflow-wrap: break-word; }
.number { text-align: right; white-space: nowrap; }
th.number { white-space: normal; }
figure { margin: 0 0 16px; }
figure img { display: block; width: 100%; height: auto; }
.listing { display: grid; grid-template-columns: minmax(120px, 27%) 1fr; gap: 10px 18px; margin: 0 0 16px;
  font-size: 14px; }
.listing dt { font-weight: 600; }
.listing dd { margin: 0; }
.listing p { margin: 0 0 4px; }
.references { padding: 0; margin: 0; list-style: none; counter-reset: number; }
.references li { counter-increment: number; padding-left: 38px; margin: 0 0 8px; position: relative; }
.references li::before { content: "[" counter(number) "]"; position: absolute; left: 0; }
details { border-top: 1px solid FAINT; padding: 10px 0; }
details:last-of-type { border-bottom: 1px solid FAINT; }
summary { cursor: pointer; font-weight: 600; }
details > :nth-child(2) { margin-top: 12px; }
@media (max-width: 560px) { .listing { grid-template-columns: 1fr; } .listing dt { margin-top: 8px; } }
@media print { main { max-width: none; padding: 0; } .wide { overflow: visible; } figure { break-inside: avoid; } }
""".replace("INK", INK)
    .replace("SOFT", SOFT)
    .replace("FAINT", FAINT)
    .replace("BLUE", BLUE)
)


def write_page(document: Document, path: Path) -> None:
    lines = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        f'<meta http-equiv="Content-Security-Policy" content="{RULES}">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="generator" content="Nodoscope">',
        f"<title>{escape(document.title)}</title>",
        f"<style>{STYLE}</style>",
        "</head>",
        "<body>",
        "<main>",
        f"<h1>{escape(document.title)}</h1>",
        f'<p class="soft">{escape(document.about)}</p>',
        *(_written(block) for block in document.blocks),
        "</main>",
        "</body>",
        "</html>",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def _written(block: Block) -> str:
    match block:
        case Heading(text, level):
            return f"<h{level + 1}>{escape(text)}</h{level + 1}>"
        case Text(text, soft):
            return _paragraphs(text, ' class="soft"' if soft else "")
        case Box(title, text, warns):
            kind = "box warns" if warns else "box"
            return f'<div class="{kind}">\n<p><strong>{escape(title)}</strong></p>\n{_paragraphs(text)}\n</div>'
        case Numbers(_, title):
            tiles = "\n".join(
                f"<div><dt>{escape(name)}</dt><dd>{escape(value)}{f' <small>{escape(unit)}</small>' if unit else ''}"
                "</dd></div>"
                for name, value, unit in block.parts()
            )
            return f'{_note(title, "from")}<dl class="numbers">\n{tiles}\n</dl>'
        case Grid():
            return _grid(block)
        case Pictures(pictures, note):
            return f"{_figures(pictures)}\n{_note(note)}"
        case Listing(entries):
            rows = "\n".join(
                f"<dt>{escape(name)}</dt>\n<dd>{''.join(f'<p>{escape(line)}</p>' for line in lines)}</dd>"
                for name, lines in entries
            )
            return f'<dl class="listing">\n{rows}\n</dl>'
        case References():
            rows = "\n".join(
                f"<li>{''.join(_link(part) if link else escape(part) for part, link in parts)}</li>"
                for parts in block.parts()
            )
            return f'<ol class="references">\n{rows}\n</ol>'
        case Details(title, blocks):
            inside = "\n".join(map(_written, blocks))
            return f"<details>\n<summary>{escape(title)}</summary>\n{inside}\n</details>"


def _paragraphs(text: str, more: str = "") -> str:
    return "\n".join(f"<p{more}>{escape(part).replace(chr(10), '<br>')}</p>" for part in paragraphs(text))


def _note(text: str, kind: str = "note") -> str:
    return f'<p class="{kind}">{escape(text)}</p>\n' if text else ""


def _link(address: str) -> str:
    return f'<a href="{escape(address)}" target="_blank" rel="noreferrer">{escape(address)}</a>'


def _grid(block: Grid) -> str:
    kinds = [' class="number"' if column.number else "" for column in block.columns]
    names = zip(block.columns, kinds, strict=True)
    head = "".join(f'<th scope="col"{kind}>{escape(column.title)}</th>' for column, kind in names)
    rows = "\n".join(
        f"<tr>{_cells(row, kinds)}</tr>" for row in zip(*(column.cells for column in block.columns), strict=True)
    )
    return (
        f'<div class="wide" role="region" aria-label="{escape(block.about)}" tabindex="0">\n<table>\n'
        f"<thead><tr>{head}</tr></thead>\n<tbody>\n{rows}\n</tbody>\n</table>\n</div>\n{_note(block.note)}"
    )


def _cells(row: Iterable[str], kinds: list[str]) -> str:
    return "".join(f"<td{kind}>{escape(cell)}</td>" for cell, kind in zip(row, kinds, strict=True))


def _figures(pictures: Iterable[Picture]) -> str:
    return "\n".join(
        f'<figure style="max-width: {picture.width:.0f}mm">\n'
        f'<img alt="{escape(picture.about)}" src="{_data(picture.path)}">\n'
        f"{f'<figcaption>{escape(picture.caption)}</figcaption>' if picture.caption else ''}</figure>"
        for picture in pictures
    )


def _data(path: Path) -> str:
    return f"data:{KINDS[path.suffix]};base64,{base64.b64encode(path.read_bytes()).decode()}"
