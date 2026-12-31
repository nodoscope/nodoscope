"""The manual inside the program, and what the program tells the documentation about itself.

    uv run python scripts/website.py               # makes the manual: into .cache/site/pages, and into the package
    uv run python scripts/website.py --show        # and opens it in the browser, until Ctrl+C
    uv run python scripts/website.py --reference   # writes documentation/reference/, for the web site
    uv run python scripts/website.py --check       # is that one up to date? Before a release, it has to be

The guides are in a repository of their own, https://github.com/nodoscope/docs, which is also the web site. It is in the
folder documentation/ as a Git submodule, so every version of the program has the guides that fit to it.

The pages about nodes and templates are made here, from the nodes and the workflows themselves. For the manual, that
happens each time. The web site is about the released version, so its copy changes only with --reference.
documentation/scripts/make_site.py puts both parts together, and checks every link.

The server shows the pages at /manual/, also without the internet, and the editor has links to them. It finds them in
manual.json. A page may run only the scripts that this file knows.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import re
import shutil
import sys
import tempfile
from base64 import b64encode
from collections.abc import Iterable
from functools import cache
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

from nodoscope.contracts import Input, ModelCard, NodeInfo, Output, Param, Workflow
from nodoscope.contracts.export import SCHEMA
from nodoscope.engine.carry import open_workflow
from nodoscope.engine.packs import core_pack
from nodoscope.engine.samples import BUNDLED, DONE
from nodoscope.engine.story import reference, sentences, split, written
from nodoscope.server.manual import MANUAL, Manual
from nodoscope.templates import OWN, picture_of, templates

ROOT = Path(__file__).resolve().parents[1]
DOCS, PLACE = ROOT / "documentation", ROOT / ".cache" / "site"
if not (DOCS / "scripts/make_site.py").is_file():
    raise SystemExit("The guides are missing. This gets them: git submodule update --init")
sys.path.insert(0, str(DOCS / "scripts"))

import make_site  # noqa: E402
from make_site import towards, with_links  # noqa: E402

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
#: What travels on the wires, in the words of documentation/guide/files.md
TYPES = "guide/files.md#what-travels-on-the-wires"
KEYS, WORDS = ROOT / "frontend/src/canvas/keys.ts", ROOT / "frontend/src/i18n/en.json"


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


def out_of(page: str, target: str) -> str:
    """From a page that is made here to a guide. It is in documentation/reference/, so links work on GitHub too."""
    return towards(f"reference/{page}", target)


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
    return [f"**{port.label}**", f"[{port.type}]({out_of(page, TYPES)})", " ".join(filter(None, more))]


def usual_text(node: NodeInfo) -> list[str]:
    """What the methods section of a report says about this node, as long as nobody changes its settings."""

    plain = {"count": 1} | {port.name: not port.optional for port in node.inputs}
    plain |= {param.name: param.default for param in node.params}
    shown = {param.name: written(param, param.default) for param in node.params}
    return sentences(node.method, SimpleNamespace(plain=plain, shown=shown))  # type: ignore[arg-type]


def node_page(node: NodeInfo) -> str:
    page, names = f"nodes/{slug(node.id)}.md", pages_of()
    parts = [f"# {node.name}", with_links(node.help, page, names, help=True)]
    for title, advanced in (("Settings", False), ("More settings", True)):
        chosen = [param for param in node.params if param.advanced == advanced]
        if chosen:
            rows = [[f"**{param.label}**", about_setting(param), usual(param)] for param in chosen]
            parts += [
                f"## {title}",
                with_links(table(["Setting", "What it does", "Usually"], rows), page, names, help=True),
            ]
    for title, ports in (("What it needs", node.inputs), ("What it gives", node.outputs)):
        if ports:
            rows = [about_port(port, page) for port in ports]
            parts += [f"## {title}", with_links(table(["Name", "Type", "What it is"], rows), page, names, help=True)]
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
    settings = [
        f"`{param.name}`"
        + (f" ({', '.join(f'`{choice.value}`' for choice in param.choices)})" if param.choices else "")
        for param in node.params
    ]
    parts += [
        "## In a workflow file",
        f"Its type is `{node.id}`, version {node.version}."
        + (f" The names of its settings: {', '.join(settings)}." if settings else " It has no settings.")
        + f" See [the command line]({out_of(page, 'guide/command-line.md')}).",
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


def template_page(name: str) -> str:
    """The site puts the picture and what people have written about it at the marks."""
    page = f"templates/{name}.md"
    own, samples = flows()[name]
    parts = [f"# {own.name}", own.description, "<!-- picture -->"]
    card = card_of(own)
    if card and not card.file.url:
        parts.append(
            f'!!! note "It appears when its model is there"\n    The model *{card.name}* can\'t be downloaded yet. The '
            "editor shows this template as soon as somebody has added the model."
        )
    guide = [note_text(own, note.text, page) for note in own.notes]
    parts += [
        "<!-- guide -->",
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
            if each in RECORDED:
                parts.append(f"<!-- demo of {each} -->")
    parts += [
        "## Without the editor",
        "For another folder, or for many of them. "
        f"[The command line]({out_of(page, 'guide/command-line.md')}) says more.",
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
    sample = json.loads((BUNDLED / "animals-12" / DONE).read_text(encoding="utf-8"))
    photos = sorted(sample["photos"].values(), key=lambda photo: photo["title"].casefold())
    rows = [(f"[{as_it_is(photo['title'])}]({photo['page']})", as_it_is(photo["by"])) for photo in photos]
    return table(["Photo", "By"], rows)


# --- for the documentation ---


def about() -> dict:
    """The page for each name, and the pages in their order."""
    by_category = {
        category: [f"nodes/{slug(node.id)}.md" for node in nodes().values() if node.category == category]
        for category in CATEGORIES
    }
    return {"names": pages_of(), "nodes": by_category, "templates": [f"templates/{name}.md" for name in flows()]}


def write_reference(folder: Path) -> None:
    """Everything that documentation/reference/ holds."""

    def put(place: str, text: str) -> None:
        (folder / place).parent.mkdir(parents=True, exist_ok=True)
        (folder / place).write_text(text, encoding="utf-8", newline="\n")

    put("names.json", json.dumps(about(), ensure_ascii=False, indent=1) + "\n")
    for part, make in {"keys": key_table, "models": model_list, "photos": photo_list}.items():
        put(f"parts/{part}.md", make() + "\n")
    for node in nodes().values():
        put(f"nodes/{slug(node.id)}.md", node_page(node))
    put("nodes/index.md", node_list())
    put("templates/index.md", template_list())
    files = {ICON: "images/icon.svg", SOCIAL: "images/social.jpg", SCHEMA: "spec/schema.json"}
    for name in flows():
        put(f"templates/{name}.md", template_page(name))
        files[picture_of(name)] = f"images/templates/{name}.webp"
    for path, place in files.items():
        (folder / place).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, folder / place)


def differences(new: Path, old: Path) -> list[str]:
    """What isn't the same in two folders."""
    there = {path.relative_to(top).as_posix() for top in (new, old) for path in top.rglob("*") if path.is_file()}
    same, *_ = filecmp.cmpfiles(new, old, there, shallow=False)
    return sorted(there - {*same})


def write(folder: Path, online: bool = False) -> dict[str, str]:
    """All pages as text, with the newest reference. Returns the title of each page."""
    with tempfile.TemporaryDirectory() as place:
        write_reference(Path(place))
        return make_site.write(folder, Path(place), online)


def build() -> Path:
    """The manual as a web site."""
    shutil.rmtree(PLACE / "reference", ignore_errors=True)
    write_reference(PLACE / "reference")
    return make_site.build(PLACE, PLACE / "reference", online=False)


# --- the manual inside the program ---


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
    listed = Manual(pages=found, scripts=sorted(reader.found))
    (manual / "manual.json").write_text(listed.model_dump_json(indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the manual, or tell the documentation about the program.")
    parser.add_argument("--show", action="store_true", help="open the manual in the browser")
    parser.add_argument("--reference", action="store_true", help="only write documentation/reference/")
    parser.add_argument("--check", action="store_true", help="only see whether documentation/reference/ is up to date")
    given = parser.parse_args()
    if given.check:
        with tempfile.TemporaryDirectory() as new:
            write_reference(Path(new))
            if old := differences(Path(new), make_site.REFERENCE):
                raise SystemExit(f"Out of date in documentation/reference/: {', '.join(old)}")
        print("documentation/reference/ is up to date.")
    elif given.reference:
        shutil.rmtree(make_site.REFERENCE, ignore_errors=True)
        write_reference(make_site.REFERENCE)
        print("documentation/reference/ is written. Commit it there, and then the submodule here.")
    else:
        pages = build()
        put_into_program(pages)
        files = [path for path in pages.rglob("*") if path.is_file()]
        size = sum(path.stat().st_size for path in files) / 1e6
        print(f"{pages.relative_to(ROOT)}: {len(files)} files, {size:.1f} MB")
        if given.show:
            make_site.show(pages)
