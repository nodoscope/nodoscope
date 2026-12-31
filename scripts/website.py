"""The documentation, as a web site and as the manual inside the program.

    uv run python scripts/website.py            # into .cache/site/pages, and into the package
    uv run python scripts/website.py --show     # and opens it in the browser, until Ctrl+C
    uv run python scripts/website.py --online   # only into .cache/site/pages, with links to the demo

The pages come from docs/. Those about nodes and templates are made from the nodes and the workflows themselves, so they
are never out of date. docs/templates/<template>.md has what a workflow can't say, such as how high a drone may fly.

The server shows the same pages at /manual/, also without the internet, and the editor has links to them. It finds them
in manual.json. A page may run only the scripts that this file knows.

The demo in the browser is only on the web site, where scripts/demo.py puts it after --online. Whoever reads the manual
has the program already.

On every page, the name of a node or a template in *asterisks* becomes a link to its page. A link to a file outside of
docs/ goes to GitHub, and an address of the site becomes the way to that page. So all links also work on GitHub. The
build fails if a link, an anchor or a picture leads nowhere. Files that Git ignores aren't part of the documentation, so
somebody can keep notes of their own in docs/.
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from base64 import b64encode
from collections.abc import Callable, Iterable
from functools import cache, partial
from hashlib import sha256
from html.parser import HTMLParser
from importlib.metadata import distribution
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from zensical_ui import get_theme_dir

from nodoscope.contracts import Input, ModelCard, NodeInfo, Output, Param, Workflow
from nodoscope.engine.carry import open_workflow
from nodoscope.engine.packs import core_pack
from nodoscope.engine.samples import BUNDLED, DONE
from nodoscope.engine.story import reference, sentences, split, written
from nodoscope.server.manual import MANUAL, Manual
from nodoscope.templates import OWN, picture_of, templates

ROOT = Path(__file__).resolve().parents[1]
DOCS, PLACE = ROOT / "docs", ROOT / ".cache" / "site"
SITE, REPOSITORY = "https://nodoscope.github.io/nodoscope/", "https://github.com/nodoscope/nodoscope"
DEMO = f"{SITE}demo/"
RECORDED = ("count-nuclei", "count-trees-map", "green-cover")  # what the demo shows, as in scripts/demo.py
ICON = ROOT / "frontend" / "public" / "icon.svg"
#: What other sites show beside a link to one of our pages. frontend/e2e/film.ts makes it
SOCIAL = ROOT / ".github" / "images" / "social.jpg"
#: The order of the categories on the page with all nodes, which is that of the work
CATEGORIES = ("Input", "Prepare", "Segment", "Detect", "Measure", "Check", "Output")
ABOUT = {
    "Input": "Files, and what you draw",
    "Prepare": "Make images ready",
    "Segment": "Say of every pixel whether it belongs to something",
    "Detect": "Find objects with a trained model",
    "Measure": "Count, measure and compare",
    "Check": "Is it right?",
    "Output": "Pictures, charts, files and reports",
}
COMMERCIAL = {
    "yes": "Commercial use is allowed",
    "unclear": "It is unclear whether commercial use is allowed",
    "no": "Not for commercial use",
}
#: What travels on the wires, in the words of docs/guide/files.md
TYPES = "guide/files.md#what-travels-on-the-wires"
#: From other places of the repository into the site
ALSO = {"CHANGELOG.md": "changelog.md", "CONTRIBUTING.md": "contributing.md"}
KEYS, WORDS = ROOT / "frontend/src/canvas/keys.ts", ROOT / "frontend/src/i18n/en.json"
CODE = re.compile(r"(?m)^(?: {4}.*\n?)+|^```(?s:.*?)^```|`[^`\n]+`|\[[^\]]*\]\([^)]*\)|^#.*$")
UNIT = re.compile(r"(?<=\d) (?=(?:%|°|[nµmck]?m[²³]?|ha|[kMG]B|MP|px|s|min|h)(?!\w))")


def slug(node: str) -> str:
    return node.partition(".")[2].replace("_", "-")


@cache
def nodes() -> dict[str, NodeInfo]:
    return dict(sorted(core_pack().nodes.items(), key=lambda item: item[1].name))


@cache
def flows() -> dict[str, tuple[Workflow, dict[str, Workflow]]]:
    """For each template: the one for somebody's own images, and those that do the same with samples."""
    samples = {name: open_workflow(path) for name, path in templates().items()}
    return {
        name: (open_workflow(path), {each: flow for each, flow in samples.items() if OWN.get(each, each) == name})
        for name, path in templates(own=True).items()
    }


@cache
def pages_of() -> dict[str, str]:
    """The page for each name that a text may use."""
    found = {node.name: f"nodes/{slug(node.id)}.md" for node in nodes().values()}
    for name, (own, samples) in flows().items():
        found |= {flow.name: f"templates/{name}.md" for flow in (own, *samples.values())}
    return found


# --- links ---


def towards(page: str, target: str) -> str:
    """The way from one page of the site to another one."""
    place, _, anchor = target.partition("#")
    way = os.path.relpath(place, PurePosixPath(page).parent.as_posix()).replace(os.sep, "/")
    return f"{way}#{anchor}" if anchor else way


def outside_code(text: str, change: Callable[[str], str]) -> str:
    """Changes everything but code, links and titles."""
    parts, at = [], 0
    for found in CODE.finditer(text):
        parts += [change(text[at : found.start()]), found[0]]
        at = found.end()
    return "".join([*parts, change(text[at:])])


def names_in(*, help: bool) -> re.Pattern[str]:
    """Names in *asterisks*. In the `help` of nodes also those without, as in frontend/src/graph/help.ts: a name of
    several words, and a single one such as Threshold only within a sentence, because each one begins with a capital."""
    stars = r"(?<![\w*])\*([^*]{3,60})\*(?![\w*])"
    if not help:
        return re.compile(f"{stars}|((?!))")
    names = sorted(map(re.escape, pages_of()), key=len, reverse=True)
    long, short = ("|".join(name for name in names if (" " in name) == several) for several in (True, False))
    return re.compile(rf"{stars}|((?<![\w*])(?:{long})(?![\w*])|(?<=[a-z0-9,] )(?:{short})(?![\w*]))")


def with_links(text: str, page: str, *, help: bool = False) -> str:
    """The names of nodes and templates become links, in each part of a page only the first time."""
    seen: set[str] = set()

    def link(found: re.Match[str]) -> str:
        name = " ".join((found[1] or found[2]).split())
        target = pages_of().get(name)
        if not target or target == page or name in seen:
            return found[0]
        seen.add(name)
        return f"[{found[0]}]({towards(page, target)})"

    wanted = names_in(help=help)
    parts = re.split(r"(?m)^(?=#)", text)
    found = []
    for part in parts:
        seen.clear()
        found.append(outside_code(part, partial(wanted.sub, link)))
    return "".join(found)


@cache
def ignored() -> set[Path]:
    """What is in docs/ on this computer only. Without Git, that is nothing."""
    there = [path.relative_to(ROOT).as_posix() for path in (ROOT / "docs").rglob("*") if path.is_file()]
    asked = subprocess.run(
        ["git", "check-ignore", "--stdin", "-z"], cwd=ROOT, input="\0".join(there).encode(), capture_output=True
    )
    return {ROOT / name for name in asked.stdout.decode().split("\0") if name}


def moved(text: str, origin: Path, page: str) -> str:
    """Links of a file in the repository, from where it is on the site."""

    def move(found: re.Match[str]) -> str:
        target, _, anchor = found[2].partition("#")
        if target.startswith(SITE) and not target.startswith(DEMO):
            place = target.removeprefix(SITE).strip("/")
            place = f"{place}/index.md" if place in ("nodes", "templates") else f"{place}.md"
            return f"{found[1]}({towards(page, f'{place}#{anchor}' if anchor else place)})"
        if not target or re.match(r"[a-z]+:", target):
            return found[0]
        path = (origin.parent / target).resolve()
        if not path.exists() or path in ignored():
            raise SystemExit(f"{origin.relative_to(ROOT)}: there is no {target}")
        inside = path.relative_to(ROOT).as_posix()
        if path.is_relative_to(DOCS) and path.is_file():
            way = towards(page, path.relative_to(DOCS).as_posix())
        elif path.parent == picture_of("any").parent and path.suffix == ".webp":
            way = towards(page, f"images/templates/{path.name}")
        elif inside in ALSO:
            way = towards(page, ALSO[inside])
        else:
            way = f"{REPOSITORY}/{'tree' if path.is_dir() else 'blob'}/main/{inside}"
        return f"{found[1]}({way}{f'#{anchor}' if anchor else ''})"

    return re.sub(r"(\[(?:[^\[\]]|\[[^\]]*\]\([^)]*\))*\])\(([^)\s]+)\)", move, text)


def with_units(text: str) -> str:
    """A line never ends between a number and its unit."""
    return outside_code(text, partial(UNIT.sub, "\u00a0"))


def with_large_pictures(text: str) -> str:
    """The editor has small letters, so a click on a picture of it opens it in its own size."""
    return re.sub(r"(?m)^(!\[[^\]]*\]\(((?:\.\./)*images/[\w-]+\.webp)\))$", r"[\1](\2)", text)


# --- nodes ---


def table(titles: Iterable[str], rows: Iterable[Iterable[str]]) -> str:
    head = [*titles]
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join(f"| {' | '.join(cell.replace('|', '&#124;') for cell in line)} |" for line in lines)


def as_it_is(text: str) -> str:
    """Also if somebody is called _name_, which would be a name in italics."""
    return re.sub(r"([\\_*\[\]<])", r"\\\1", text)


def first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", " ".join(text.split("\n\n")[0].split()), maxsplit=1)[0]


def sentence(text: str) -> str:
    return text if not text or text[-1] in ".!?" else f"{text}."


def about_setting(param: Param) -> str:
    parts = [sentence(" ".join(param.help.split()))]
    unit = written(param.model_copy(update={"kind": "number"}), 1).partition(" ")[2]
    least, most = ("" if value is None else f"{value:,.10g}" for value in (param.min, param.max))
    match param.kind:
        case "choice":
            parts.append(f"Choose *{'*, *'.join(choice.label for choice in param.choices)}*.")
        case "number" | "whole" if least or most:
            parts.append(sentence(f"From {least}" + (f" to {most}" if most else "") if least else f"Up to {most}"))
        case "areas" | "points":
            parts.append("You draw it in the viewer.")
    if unit and param.default is None:
        parts.append(f"In {unit}.")
    return " ".join(filter(None, parts))


def usual(param: Param) -> str:
    if param.default is None and param.usual:
        return "as on the card of the model"
    return written(param, param.default) or ("not set" if param.optional else "**you choose**")


def about_port(port: Input | Output, page: str) -> list[str]:
    more = [sentence(port.help)]
    if isinstance(port, Input):
        more += ["Not needed."] if port.optional else []
        more += ["Takes any number of wires."] if port.several else ["Gets all images at once."] if port.all else []
        more += ["You can choose files on the node itself."] if port.picker else []
    elif port.expands:
        more.append("One image can become several.")
    return [f"**{port.label}**", f"[{port.type}]({towards(page, TYPES)})", " ".join(filter(None, more))]


def usual_text(node: NodeInfo) -> list[str]:
    """What the methods section of a report says about this node, as long as nobody changes its settings."""

    plain = {"count": 1} | {port.name: not port.optional for port in node.inputs}
    plain |= {param.name: param.default for param in node.params}
    shown = {param.name: written(param, param.default) for param in node.params}
    return sentences(node.method, SimpleNamespace(plain=plain, shown=shown))  # type: ignore[arg-type]


def node_page(node: NodeInfo) -> str:
    page = f"nodes/{slug(node.id)}.md"
    parts = [f"# {node.name}", with_links(node.help, page, help=True)]
    for title, advanced in (("Settings", False), ("More settings", True)):
        chosen = [param for param in node.params if param.advanced == advanced]
        if chosen:
            rows = [[f"**{param.label}**", about_setting(param), usual(param)] for param in chosen]
            parts += [f"## {title}", with_links(table(["Setting", "What it does", "Usually"], rows), page, help=True)]
    for title, ports in (("What it needs", node.inputs), ("What it gives", node.outputs)):
        if ports:
            rows = [about_port(port, page) for port in ports]
            parts += [f"## {title}", with_links(table(["Name", "Type", "What it is"], rows), page, help=True)]
    if said := usual_text(node):
        parts += ["## What a report says about it", f"> {' '.join(said)}"]
        if node.cite:
            found = [reference(split(each)[1]) for each in node.cite]
            parts += ["\n".join(f"- {each.text or each.link} <{each.link}>" for each in found)]
    used = [
        name
        for name, (own, samples) in flows().items()
        if any(use.type == node.id for flow in (own, *samples.values()) for use in flow.nodes.values())
    ]
    if used:
        links = [f"[{flows()[name][0].name}]({towards(page, f'templates/{name}.md')})" for name in used]
        parts += ["## Templates that use it", "\n".join(f"- {link}" for link in links)]
    names = [
        f"`{param.name}`"
        + (f" ({', '.join(f'`{choice.value}`' for choice in param.choices)})" if param.choices else "")
        for param in node.params
    ]
    parts += [
        "## In a workflow file",
        f"Its type is `{node.id}`, version {node.version}."
        + (f" The names of its settings: {', '.join(names)}." if names else " It has no settings.")
        + f" See [the command line]({towards(page, 'guide/command-line.md')}).",
    ]
    return "\n\n".join(parts) + "\n"


def node_list() -> str:
    parts = [
        "# All nodes",
        f"A node is one step of a workflow. These {len(nodes())} come with Nodoscope. Double-click the canvas to add "
        "one. The same texts are in the editor: right-click a node and choose **What it does**, or press <kbd>I</kbd>.",
    ]
    for category in CATEGORIES:
        rows = [
            [f"[{node.name}]({slug(node.id)}.md)", first_sentence(node.help)]
            for node in nodes().values()
            if node.category == category
        ]
        parts += [f"## {category}", f"{ABOUT[category]}.", table(["Node", "What it does"], rows)]
    return "\n\n".join(parts) + "\n"


# --- templates ---


def card_of(flow: Workflow) -> ModelCard | None:
    return next(iter(flow.requires.models.values()), None)


def note_text(flow: Workflow, text: str, page: str) -> str:
    """The guide of a workflow. Quoted names are nodes by their titles, or words that one sees in the editor."""
    titles = {use.title or nodes()[use.type].name: use.type for use in flow.nodes.values()}

    def link(found: re.Match[str]) -> str:
        name = found[1]
        kind = titles.get(name) or next((node.id for node in nodes().values() if node.name == name), None)
        return f"[**{name}**]({towards(page, f'nodes/{slug(kind)}.md')})" if kind else f"**{name}**"

    return re.sub(r'"([^"]+)"', link, text)


def steps_of(flow: Workflow, page: str) -> str:
    """Its frames, and the nodes in them."""
    lines = []
    for frame in flow.groups:
        inside = [
            use
            for use in flow.nodes.values()
            if frame.ui.x <= use.ui.x < frame.ui.x + (frame.ui.width or 0)
            and frame.ui.y <= use.ui.y < frame.ui.y + (frame.ui.height or 0)
        ]
        links = [
            f"[{use.title or nodes()[use.type].name}]({towards(page, f'nodes/{slug(use.type)}.md')})"
            + ({"bypass": " (switched off)", "mute": " (switched off)"}.get(use.mode, ""))
            for use in inside
        ]
        lines.append(f"- **{frame.title}:** {', '.join(links)}")
    return "\n".join(lines)


def template_page(name: str, online: bool = False) -> str:
    page = f"templates/{name}.md"
    own, samples = flows()[name]
    ours = DOCS / "templates" / f"{name}.md"
    picture, _, text = moved(ours.read_text(encoding="utf-8"), ours, page).partition("\n## ")
    parts = [f"# {own.name}", own.description, picture.strip()]
    card = card_of(own)
    if card and not card.file.url:
        parts.append(
            f'!!! note "It appears when its model is there"\n    The model *{card.name}* can\'t be downloaded yet. The '
            "editor shows this template as soon as somebody has added the model."
        )
    parts.append(with_links(f"## {text}", page).strip())
    guide = [note_text(own, note.text, page) for note in own.notes]
    parts += [
        "## Step by step",
        "Press **Templates** at the left of the editor and choose **Use your own images**, then this template. It asks "
        "for your images, and the same guide opens beside the canvas:",
        "\n\n".join(guide),
        "## What is in it",
        steps_of(own, page),
    ]
    if samples:
        parts.append("## With sample images")
        for each, flow in samples.items():
            parts.append(f"*{flow.name}*: {flow.description}")
            if online and each in RECORDED:
                parts.append(f"[Try it in the browser]({DEMO}?show={each}), without installing anything.")
    parts += [
        "## Without the editor",
        "For another folder, or for many of them. [The command line](../guide/command-line.md) says more.",
        f'    nodoscope run own/{name} --set {first_images(own)}.source="my images"',
    ]
    return "\n\n".join(parts) + "\n"


def first_images(flow: Workflow) -> str:
    return next(node for node, use in flow.nodes.items() if use.type == "core.load_images")


TEMPLATES = """\
# Templates

A template is a finished workflow for one job, with a guide that says what to look at and what to change. Press
**Templates** at the left of the editor. **Try with sample images** shows what comes out, and **Use your own images**
begins with yours.

{table}

Nothing fits? Begin with the one that is closest, and exchange nodes. [All nodes](../nodes/index.md) are listed with
what they do.
"""


def template_list() -> str:
    rows = [[f"[{own.name}]({name}.md)", first_sentence(own.description)] for name, (own, _) in flows().items()]
    return TEMPLATES.format(table=table(["You want to", "What it does"], rows))


# --- what is filled into the guides ---


def key_table() -> str:
    """All keys, from the list that the editor itself uses."""
    words = json.loads(WORDS.read_text(encoding="utf-8"))
    pattern = r"id: '\w+', keys: \[('[^']+'(?:, '[^']+')*)\], text: '([\w.]+)', group: '(\w+)'"
    found = re.findall(pattern, KEYS.read_text(encoding="utf-8"))
    parts = []
    for group in dict.fromkeys(group for *_, group in found):
        rows = [
            [" or ".join(map(shown_keys, re.findall(r"'([^']+)'", keys))), words[text]]
            for keys, text, belongs in found
            if belongs == group
        ]
        parts += [f"**{words[f'keys.{group}']}**", table(["Keys", "What they do"], rows)]
    mouse = [name for name in words if re.fullmatch(r"mouse\.\w+", name) and f"{name}.how" in words]
    rows = [[words[f"{name}.how"], words[name]] for name in mouse]
    parts += [f"**{words['mouse']}**", table(["What you do", "What it is for"], rows)]
    return "\n\n".join(parts)


def shown_keys(keys: str) -> str:
    return "+".join(f"<kbd>{'Ctrl' if key == 'Mod' else key}</kbd>" for key in keys.split("+"))


def length(metres: float, unit: str) -> str:
    return (
        f"{metres * {'nm': 1e9, 'um': 1e6, 'mm': 1000, 'cm': 100, 'm': 1}[unit]:.4g} {'µm' if unit == 'um' else unit}"
    )


def model_list() -> str:
    """The cards of the models that come with Nodoscope, and of those that we have made."""
    places = [ROOT / "packages/nodoscope/src/nodoscope/models", ROOT / "training/cards"]
    cards = [json.loads(path.read_text(encoding="utf-8")) for place in places for path in sorted(place.glob("*.json"))]
    parts = []
    for card in (ModelCard.model_validate(each) for each in cards):
        size = f"{(card.file.bytes or 0) / 1e6:.0f} MB"
        names = [name for name in card.classes if name]
        finds = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
        rows = [
            ("Finds", finds),
            ("Trained with", card.trained_on),
            ("Size of a pixel", length(card.pixel_size, card.unit) if card.pixel_size else ""),
            ("Accuracy", card.accuracy),
            ("Licence", f"{card.licence}. {COMMERCIAL[card.commercial]}"),
            ("Download", size if card.file.url else f"{size}. It can't be downloaded yet"),
            ("More about it", f"<{card.page}>" if card.page else ""),
            ("To cite", " ".join(f"<{reference(each).link}>" for each in card.cite)),
        ]
        table_of = table(["On its card", "What it says"], [row for row in rows if row[1]])
        parts += [f"### {card.name}", card.about, table_of]
    return "\n\n".join(parts)


def photo_list() -> str:
    """Who has taken the photos of animals. The sample has a file about them."""
    about = json.loads((BUNDLED / "animals-12" / DONE).read_text(encoding="utf-8"))
    photos = sorted(about["photos"].values(), key=lambda photo: photo["title"].casefold())
    rows = [(f"[{as_it_is(photo['title'])}]({photo['page']})", as_it_is(photo["by"])) for photo in photos]
    return table(["Photo", "By"], rows)


FILLED = {"<!-- keys -->": key_table, "<!-- models -->": model_list, "<!-- photos -->": photo_list}
ONLINE = {
    "<!-- demo -->": f"**[Try it in the browser]({DEMO})**, without installing anything. The demo plays three "
    "workflows that ran before. One counts nuclei under a microscope, one the trees in each block of an orchard, and "
    "one measures how green the fields around it are.",
    "<!-- libraries -->": "The demo is the editor of Nodoscope. "
    f"[The libraries in it, and their licences]({DEMO}licences.md)",
}


# --- the site ---


def is_about_the_work(page: str) -> bool:
    """On Nodoscope itself. Whoever counts plants doesn't want to find it."""
    return page in {"credits.md", "licences.md", *ALSO.values()} or page.startswith("spec/")


def write(folder: Path, online: bool = False) -> dict[str, str]:
    """All pages, ready for the build. Returns the title of each page."""
    titles: dict[str, str] = {}

    def put(page: str, text: str) -> None:
        titles[page] = re.search(r"(?m)^# (.+)$", text)[1].strip()  # type: ignore[index]
        about = {"title": titles[page], "description": summary(text), "search": {"exclude": is_about_the_work(page)}}
        text = f"---\n{json.dumps(about, ensure_ascii=False)}\n---\n\n{with_units(text)}"  # JSON is YAML too
        (folder / page).parent.mkdir(parents=True, exist_ok=True)
        (folder / page).write_text(text, encoding="utf-8", newline="\n")

    for path in sorted(path for path in DOCS.rglob("*") if path.is_file() and path not in ignored()):
        page = path.relative_to(DOCS).as_posix()
        if page.startswith("templates/"):
            continue  # they are parts of the pages about templates
        if path.suffix == ".md":
            text = path.read_text(encoding="utf-8")
            for mark, make in FILLED.items():
                text = text.replace(mark, make()) if mark in text else text
            for mark, words in ONLINE.items():
                text = text.replace(mark, words if online else "")
            put(page, with_large_pictures(with_links(moved(text, path, page), page)))
        else:
            (folder / page).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, folder / page)
    for name, page in ALSO.items():
        put(page, with_links(moved((ROOT / name).read_text(encoding="utf-8"), ROOT / name, page), page))
    for node in nodes().values():
        put(f"nodes/{slug(node.id)}.md", node_page(node))
    for name in flows():
        put(f"templates/{name}.md", template_page(name, online))
        (folder / "images/templates").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(picture_of(name), folder / f"images/templates/{name}.webp")
    put("nodes/index.md", node_list())
    put("templates/index.md", template_list())
    put("licences.md", licences())
    shutil.copyfile(ICON, folder / "images/icon.svg")
    return titles


def summary(text: str, most: int = 200) -> str:
    """What a page is about, for search engines and for whoever gets a link to it: its first sentences."""
    for part in re.split(r"\n\s*\n", text.partition("\n")[2]):
        words = re.sub(r"\s+", " ", part.strip())
        if not re.match(r"[A-Z`*\[]", words) or words.startswith(("**[", "* ")):
            continue  # a heading, picture, table, list or box
        words = re.sub(r"<[^>]+>|[*`]", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", words))
        found = ""
        for sentence in re.split(r"(?<=[.?!]) ", words):
            if found and len(found) + len(sentence) >= most:
                break
            found = f"{found} {sentence}".strip()
        return found if len(found) <= most else f"{found[:most].rpartition(' ')[0]} …"
    return ""


def navigation(titles: dict[str, str], online: bool = False) -> list:
    """Every page has its place. Those for users come first."""
    inside = lambda start: [page for page in titles if page.startswith(start) and not page.endswith("index.md")]  # noqa: E731
    by_category = [
        {category: [f"nodes/{slug(node.id)}.md" for node in nodes().values() if node.category == category]}
        for category in CATEGORIES
    ]
    begin = ["guide/install.md", "guide/first-result.md", "guide/own-images.md"]
    guides = [
        "guide/editor.md", "guide/count-by-hand.md", "guide/drone-photos.md", "guide/plots.md", "guide/models.md",
        "guide/results.md", "guide/files.md", "guide/coming-from.md", "guide/command-line.md", "guide/assistant.md",
        "guide/privacy.md", "guide/help.md",
    ]  # fmt: skip
    project = ["changelog.md", "contributing.md", "credits.md", "licences.md"]
    found = [
        {"Home": "index.md"},
        *([{"Demo": DEMO}] if online else []),
        {"Start": begin},
        {"Templates": ["templates/index.md", *(f"templates/{name}.md" for name in flows())]},
        {"Guides": guides},
        {"Nodes": ["nodes/index.md", *by_category]},
        {"How good is it?": "benchmarks.md"},
        {
            "Project": [
                *project,
                {"File formats": ["spec/README.md", *(page for page in inside("spec/") if "README" not in page)]},
            ]
        },
    ]
    lost = set(titles) - set(re.findall(r"[\w./-]+\.md", json.dumps(found)))
    if lost:
        raise SystemExit(f"These pages aren't in the navigation: {', '.join(sorted(lost))}")
    return found


def settings(titles: dict[str, str], online: bool = False) -> dict:
    """For Zensical. It reads mkdocs.yml, and JSON is YAML too."""
    schemes = [("default", "light", "weather-sunny", "Dark"), ("slate", "dark", "weather-night", "Light")]
    return {
        "site_name": "Nodoscope",
        "site_url": SITE,
        "site_description": "Turn drone and microscope images into counts, sizes and maps that someone else can check",
        "copyright": "Text and pictures: GPL-3.0, except for photos below which somebody else is named. Nodoscope is "
        "an independent project, not affiliated with Comfy Org, OpenDroneMap or any other project that is named here.",
        "docs_dir": "docs",
        "exclude_docs": "!/templates/",  # otherwise a folder with this name is left out
        "site_dir": "pages",
        "nav": navigation(titles, online),
        "theme": {
            "variant": "modern",
            "font": False,  # otherwise every visitor asks a server of Google
            "logo": "images/icon.svg",
            "favicon": "images/icon.svg",
            "features": [
                "navigation.tabs", "navigation.top", "navigation.footer", "navigation.indexes", "toc.follow",
                "search.highlight", "content.code.copy",
            ],
            "palette": [
                {
                    "media": f"(prefers-color-scheme: {name})", "scheme": scheme, "primary": "teal", "accent": "teal",
                    "toggle": {"icon": f"material/{icon}", "name": f"{other} colours"},
                }
                for scheme, name, icon, other in schemes
            ],
        },
        "extra_css": ["site.css"],
        "markdown_extensions": [
            "admonition", "attr_list", "tables", "md_in_html", "pymdownx.details", "pymdownx.superfences",
            {"toc": {"permalink": True}},
        ],
    }  # fmt: skip


def build(place: Path = PLACE, online: bool = False) -> Path:
    for old in ("docs", "pages"):
        shutil.rmtree(place / old, ignore_errors=True)
    titles = write(place / "docs", online)
    (place / "mkdocs.yml").write_text(json.dumps(settings(titles, online), indent=1), encoding="utf-8")
    environment = {**os.environ, "NO_COLOR": "1"}
    command = [sys.executable, "-m", "zensical", "build", "--strict", "--clean"]
    done = subprocess.run(command, cwd=place, env=environment, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode:
        said = re.sub(r"\x1b\[[\d;]*m", "", done.stdout + done.stderr).partition("Traceback")[0]
        raise SystemExit(f"{said.strip()}\n\nThe site can't be built.")
    for page in (place / "pages").rglob("*.html"):
        text = for_listeners(page.read_text(encoding="utf-8"))
        page.write_text(with_preview(text) if online else text, encoding="utf-8", newline="\n")
    if online:
        shutil.copyfile(SOCIAL, place / "pages/images/social.jpg")
    return place / "pages"


def for_listeners(page: str) -> str:
    """Whoever hears a page instead of seeing it needs a name for each list of pages. The theme gives none to those that
    have a page of their own. And an empty corner of a table isn't the title of a column."""
    page = re.sub(r"<th([^>]*)></th>", r"<td\1></td>", page)
    begin = r'(<nav class="md-nav" data-md-level="\d" )aria-labelledby="(__nav_[\d_]+)_label"'
    title = r'([^>]*>\s*<label class="md-nav__title" for="\2">\s*<span[^>]*></span>\s*)([^<]+?)(\s*</label>)'
    return re.sub(begin + title, r'\1aria-label="\4"\3\4\5', page)


def with_preview(page: str) -> str:
    """Tells other sites, such as forums, what to show beside a link to this page."""
    parts = (
        r"<title>([^<]*?)(?: - Nodoscope)?</title>",
        r'name="description" content="([^"]*)"',
        r'"canonical" href="([^"]+)"',
    )
    title, about, address = (re.search(part, page) for part in parts)
    if not (title and about and address):
        return page  # that of an address which doesn't exist
    told = {
        "og:site_name": "Nodoscope", "og:type": "website", "og:url": address[1], "og:title": title[1],
        "og:description": about[1], "og:image": f"{SITE}images/social.jpg", "og:image:width": 1280,
        "og:image:height": 640, "og:image:alt": "A map of an orchard, with an outline around every tree",
    }  # fmt: skip
    tags = [f'<meta property="{name}" content="{value}">' for name, value in told.items()]
    tags += ['<meta name="twitter:card" content="summary_large_image">', "</head>"]
    return page.replace("</head>", "\n".join(tags), 1)


class Scripts(HTMLParser):
    """Those that stand inside a page. The browser runs them only if it is told their fingerprints."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.found: set[str] = set()
        self._parts: list[str] | None = None  # of the script that is being read

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        if tag == "script" and "src" not in given and given.get("type") in (None, "", "module"):
            self._parts = []
        if handlers := [name for name in given if name.startswith("on")]:
            raise SystemExit(f"The browser won't run {handlers[0]} of <{tag}> in the manual.")

    def handle_data(self, data: str) -> None:
        if self._parts is not None:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._parts is not None:
            self.found.add(b64encode(sha256("".join(self._parts).encode()).digest()).decode())
            self._parts = None


def licences() -> str:
    """Of what others have made and every page needs. They ask for these texts wherever their work goes."""
    icons = Path(get_theme_dir()) / ".icons"
    texts = {
        "Zensical": distribution("zensical-ui").read_text("licenses/LICENSE") or "",
        "Lucide": (icons / "lucide/LICENSE").read_text(encoding="utf-8"),
        "Material Design Icons": (icons / "material/LICENSE").read_text(encoding="utf-8"),
        "Font Awesome": (icons / "fontawesome/LICENSE.txt").read_text(encoding="utf-8"),
    }
    begin = "# Licences\n\nThese pages contain work by others. `assets/javascripts/LICENSE` is about their scripts."
    return "\n\n".join([begin, *(f"## {name}\n\n```text\n{text.strip()}\n```" for name, text in texts.items())]) + "\n"


#: What only a web site needs, and what no page uses
ONLY_ONLINE = ("404.html", "sitemap.xml", "classic", "git-revision-date-localized.*")


def put_into_program(pages: Path, manual: Path = MANUAL) -> None:
    if manual.exists():
        shutil.rmtree(manual)
    shutil.copytree(pages, manual, ignore=shutil.ignore_patterns(*ONLY_ONLINE))
    reader = Scripts()
    for page in manual.rglob("*.html"):
        reader.feed(page.read_text(encoding="utf-8"))
    places = {f"node/{node}": f"nodes/{slug(node)}.md" for node in nodes()}
    places |= {f"template/{name}": page for name, page in pages_of().items() if page.startswith("templates/")}
    guides = [path.relative_to(DOCS).as_posix() for path in (DOCS / "index.md", *sorted(DOCS.glob("guide/*.md")))]
    places |= {guide.removesuffix(".md"): guide for guide in guides}
    found = {name: re.sub(r"(^|/)index\.md$", r"\1", page).replace(".md", "/") for name, page in places.items()}
    if lost := [address for address in found.values() if not (manual / address / "index.html").is_file()]:
        raise SystemExit(f"The manual has no page {lost[0]}")
    about = Manual(pages=found, scripts=sorted(reader.found))
    (manual / "manual.json").write_text(about.model_dump_json(indent=1), encoding="utf-8", newline="\n")


def show(pages: Path) -> None:
    """With the address that it has on GitHub, because links to its files begin with it."""
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(pages))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        address = f"http://127.0.0.1:{server.server_port}/"
        print(f"{address}   Ctrl+C ends it")
        webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the documentation as a web site.")
    parser.add_argument("--show", action="store_true", help="open it in the browser")
    parser.add_argument("--online", action="store_true", help="with links to the demo, and not into the package")
    given = parser.parse_args()
    found = build(online=given.online)
    if not given.online:
        put_into_program(found)
    files = [path for path in found.rglob("*") if path.is_file()]
    print(f"{found.relative_to(ROOT)}: {len(files)} files, {sum(path.stat().st_size for path in files) / 1e6:.1f} MB")
    if given.show:
        show(found)
