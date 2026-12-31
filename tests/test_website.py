"""The documentation: what it calls a thing is what the editor calls it, and every node and template has a page.

The guides are in documentation/, a repository of its own. Whether every link on the site leads somewhere is checked
when it is built: `documentation/scripts/make_site.py`.
"""

import base64
import hashlib
import importlib.util
import json
import re
import shutil
import tomllib
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image

from nodoscope.engine.carry import open_workflow
from nodoscope.engine.packs import core_pack
from nodoscope.engine.samples import BUNDLED, DONE
from nodoscope.server.manual import read_manual
from nodoscope.templates import OWN, templates

ROOT = Path(__file__).resolve().parents[1]
DOCS, EDITOR = ROOT / "documentation", ROOT / "frontend/src"
GUIDES = [DOCS / "index.md", *sorted(DOCS.glob("guide/*.md")), *sorted(DOCS.glob("templates/*.md"))]
WORDS: dict[str, str] = json.loads((EDITOR / "i18n/en.json").read_text(encoding="utf-8"))

#: In *italics* are the names of nodes, templates and choices. And these, which are explained where they stand,
TERMS = {"node", "wires", "model", "regions", "precision", "recall", "pipeline", "module", "image set"}
#: and those that belong to other programs
ELSEWHERE = {
    "Test mode", "Properties", "Unblock", "OK", "Extract All…", "Terminal", "Read me first", "Start Nodoscope",
    "Start Nodoscope.command", "Use graphics acceleration when available",
}  # fmt: skip


@pytest.fixture(scope="module")
def website() -> ModuleType:
    spec = importlib.util.spec_from_file_location("website", ROOT / "scripts" / "website.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def plain(name: str) -> str:
    """'Use this folder ({n} files)' is called **Use this folder** in a text."""
    return " ".join(name.split()).partition(" (")[0].rstrip("….").casefold()


def names() -> tuple[set[str], set[str]]:
    """Of nodes, templates and choices, and those of everything that can be pressed or set."""
    nodes = core_pack().nodes.values()
    flows = [open_workflow(path) for own in (True, False) for path in templates(own=own).values()]
    titles = {node.name for node in nodes} | {flow.name for flow in flows}
    titles |= {choice.label for node in nodes for param in node.params for choice in param.choices}
    others = {each.label for node in nodes for each in (*node.params, *node.inputs, *node.outputs)}
    others |= {
        title
        for flow in flows
        for title in (*(use.title for use in flow.nodes.values()), *(frame.title for frame in flow.groups))
        if title
    }
    return {plain(name) for name in titles}, {plain(name) for name in titles | others | set(WORDS.values())}


TITLES, NAMES = names()


def prose(path: Path) -> str:
    """Without code, which has asterisks that mean something else."""
    return re.sub(r"(?ms)^```.*?^```|^(?: {4,}.*\n)+|`[^`\n]+`", "", path.read_text(encoding="utf-8"))


def test_the_guides_are_there():
    """Otherwise the tests below would have nothing to look at, and pass."""
    assert len(GUIDES) > 20 and all(guide.is_file() for guide in GUIDES), "git submodule update --init"


@pytest.mark.parametrize("guide", GUIDES, ids=lambda path: path.stem)
def test_what_a_guide_names_is_really_called_that(guide: Path):
    text = prose(guide)
    # Bold words that end with a sign are a heading within the text. All others are names.
    bold = [found for found in re.findall(r"\*\*([^*]+)\*\*", text) if found[-1] not in ".,:?" and found[0] not in '["']
    assert [name for name in bold if plain(name) not in NAMES] == []
    italic = re.findall(r"(?<![\w*])\*([^*]+)\*(?![\w*])", text)
    assert [
        name for name in italic if plain(name) not in TITLES and " ".join(name.split()) not in TERMS | ELSEWHERE
    ] == []


@pytest.mark.parametrize("guide", GUIDES, ids=lambda path: path.stem)
def test_steps_keep_their_numbers(guide: Path):
    """What stands between two steps and isn't indented, such as a table, ends the list. The page then begins with 1."""
    last = 0
    for line in guide.read_text(encoding="utf-8").splitlines():
        if step := re.match(r"(\d+)\. ", line):
            assert int(step[1]) == last + 1, line
        if line and not line.startswith("   "):
            last = int(step[1]) if step else 0


def test_no_line_ends_between_a_number_and_its_unit(website: ModuleType, tmp_path: Path):
    text = "It missed 11 % of 565, in 4 s, with 0.65 µm and 3 m² `4 GB`, and 3 mistakes."
    assert website.make_site.with_units(text) == text.replace("11 %", "11\u00a0%").replace("4 s", "4\u00a0s").replace(
        "0.65 µm", "0.65\u00a0µm"
    ).replace("3 m²", "3\u00a0m²")
    website.write(tmp_path)
    assert "10\u00a0%" in (tmp_path / "guide/assistant.md").read_text(encoding="utf-8")


def test_every_node_and_template_has_a_page_that_can_be_found(website: ModuleType, tmp_path: Path):
    titles = website.write(tmp_path)
    for node in core_pack().nodes.values():
        page = f"nodes/{node.id.partition('.')[2].replace('_', '-')}.md"
        assert titles[page] == node.name
        text = (tmp_path / page).read_text(encoding="utf-8").replace("\u00a0", " ")
        assert [
            label for label in (each.label for each in (*node.params, *node.inputs)) if f"**{label}**" not in text
        ] == []
    for name, path in templates(own=True).items():
        assert titles[f"templates/{name}.md"] == open_workflow(path).name
    website.make_site.navigation(titles, website.about())  # stops if it leaves a page out


def test_every_page_says_what_it_is_about(website: ModuleType, tmp_path: Path):
    """Search engines show it below the title, and forums beside a link."""
    for page, title in website.write(tmp_path, online=True).items():
        about = json.loads((tmp_path / page).read_text(encoding="utf-8").splitlines()[1])
        assert about["title"] == title
        assert 25 < len(about["description"]) <= 200, page
        assert re.search(r"[*`<>\[\]]|\(http|:$", about["description"]) is None, page


def test_a_link_to_a_page_shows_a_title_and_a_picture(website: ModuleType):
    begin = '<head>\n<meta name="description" content="Is it &quot;right&quot;?">\n<title>How good? - Nodoscope</title>'
    make_site = website.make_site
    address = f"{make_site.SITE}benchmarks/"
    page = make_site.with_preview(f'{begin}\n<link rel="canonical" href="{address}">\n</head>\n<body>')
    tags = r'<meta (?:property|name)="([\w:]+)" content="([^"]*)" ?/?>'
    told = dict(re.findall(tags, page.partition("</head>")[0]))
    assert told["og:title"] == "How good?" and told["og:url"] == address
    assert told["og:description"] == told["description"] == "Is it &quot;right&quot;?"
    assert make_site.with_preview(f"{begin}</head>") == f"{begin}</head>"  # an address that doesn't exist
    with Image.open(website.SOCIAL) as picture:
        assert picture.size == (int(told["og:image:width"]), int(told["og:image:height"]))
    assert website.SOCIAL.stat().st_size < 1e6  # GitHub takes no larger one

    demo = (ROOT / "frontend/demo.html").read_text(encoding="utf-8")
    there = dict(re.findall(tags, demo))
    assert set(told) <= set(there)
    title = re.search(r"<title>(.+)</title>", demo)
    assert there["og:title"] == (title and title[1]) and there["og:description"] == there["description"]
    assert there["og:url"] == make_site.DEMO and f'<link rel="canonical" href="{make_site.DEMO}" />' in demo
    assert there["og:image"] == told["og:image"]


def test_only_the_web_site_leads_to_the_demo(
    website: ModuleType, script: Callable[[str], ModuleType], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Whoever reads the manual has the program already, and may have no internet."""
    make_site = website.make_site
    monkeypatch.setattr(make_site, "RELEASED", True)
    for online in (True, False):
        folder = tmp_path / str(online)
        titles = website.write(folder, online)
        leading = {path.stem for path in folder.rglob("*.md") if make_site.DEMO in path.read_text(encoding="utf-8")}
        recorded = {OWN.get(scene.template, scene.template) for scene in script("demo").SCENES}
        assert leading == ({"index", "credits", *recorded} if online else set())
    assert make_site.DEMO in json.dumps(make_site.navigation(titles, website.about(), demo=True))
    assert make_site.DEMO not in json.dumps(make_site.navigation(titles, website.about()))
    demo = (EDITOR / "demo/main.tsx").read_text(encoding="utf-8")
    assert f"reach.manual = '{make_site.SITE}'" in demo
    ways = re.findall(r"reach\.manual\}([\w/-]+)/`", (EDITOR / "demo/Bar.tsx").read_text(encoding="utf-8"))
    assert len(ways) == 2 and {f"{way}.md" for way in ways} <= set(titles)  # and the demo leads back


def test_before_the_release_no_page_leads_to_the_demo(website: ModuleType, tmp_path: Path):
    """It is published together with the first release."""
    make_site = website.make_site
    if make_site.RELEASED:
        pytest.skip("it is released")
    website.write(tmp_path, online=True)
    pages = {path.stem: path.read_text(encoding="utf-8") for path in tmp_path.rglob("*.md")}
    assert [name for name, text in pages.items() if make_site.DEMO in text] == []
    assert "<!-- demo" not in "".join(pages.values())
    assert f"[SECURITY.md]({make_site.PROGRAM}/blob/main/SECURITY.md)" in pages["privacy"], "the source code is public"


def test_all_links_also_work_on_github(website: ModuleType, tmp_path: Path):
    """There, the pages about nodes and templates are in reference/, beside the guides."""
    docs = tmp_path / "docs"
    shutil.copytree(DOCS, docs, ignore=shutil.ignore_patterns(".git", ".site", "reference"))
    website.write_reference(docs / "reference")
    seen = 0
    for page in docs.rglob("*.md"):
        for link in re.findall(r"\]\(([^)\s]+)\)", prose(page)):
            if not re.match(r"[a-z]+:|#", link):
                seen += 1
                assert (page.parent / link.partition("#")[0]).is_file(), f"{page.relative_to(docs)}: {link}"
    assert seen > 500


def test_a_link_to_something_that_isnt_on_the_site(website: ModuleType):
    moved = website.make_site.moved
    assert moved("[a](../spec/run.md#b)", "guide/x.md", "guide/x.md") == "[a](../spec/run.md#b)"
    assert moved("[a](../../guide/files.md)", "reference/nodes/x.md", "nodes/x.md") == "[a](../guide/files.md)"
    assert moved(f"[a]({website.make_site.SITE}nodes/)", "guide/x.md", "guide/x.md") == "[a](../nodes/index.md)"
    for link in ("../README.md", "../LICENSE", "../../README.md", "none.md", "../scripts/make_site.py", "../guide"):
        with pytest.raises(SystemExit, match="there is no"):
            moved(f"[a]({link})", "guide/x.md", "guide/x.md")


def test_what_is_out_of_date_in_the_reference(website: ModuleType, tmp_path: Path):
    new, old = tmp_path / "new", tmp_path / "old"
    for folder in (new, old):
        website.write_reference(folder)
    assert website.differences(new, old) == []
    (old / "nodes/threshold.md").write_text("# Threshold", encoding="utf-8")
    (old / "nodes/gone.md").write_text("# Gone", encoding="utf-8")
    (old / "names.json").unlink()
    assert website.differences(new, old) == ["names.json", "nodes/gone.md", "nodes/threshold.md"]


def test_the_site_and_the_manual_are_made_by_the_same_version():
    """Of the program that makes pages from text files."""
    script = (DOCS / "scripts/make_site.py").read_text(encoding="utf-8")
    wanted = re.findall(r"zensical==[\d.]+", script)
    ours = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["dependency-groups"]
    assert len(wanted) == 1 and wanted[0] in json.dumps(ours)


def test_everybody_whose_images_we_show_has_a_name_on_the_site(website: ModuleType, tmp_path: Path):
    """NOTICE is only in the package. The demo leads to this page, because it shows the images without any names."""
    website.write(tmp_path)
    page = (tmp_path / "credits.md").read_text(encoding="utf-8").replace("\\", "")
    sources = re.findall(r"https://[^\s)]+", (ROOT / "NOTICE").read_text(encoding="utf-8"))
    assert len(sources) > 8 and [source for source in sources if source not in page] == []
    photos = json.loads((BUNDLED / "animals-12" / DONE).read_text(encoding="utf-8"))["photos"].values()
    assert [photo for photo in photos if f"[{photo['title']}]({photo['page']}) | {photo['by']} |" not in page] == []


def test_the_list_of_keys_is_complete(website: ModuleType):
    keys = re.findall(r"\{ id: '(\w+)'", (EDITOR / "canvas/keys.ts").read_text(encoding="utf-8"))
    rows = [line for line in website.key_table().splitlines() if line.startswith("| <kbd>")]
    assert len(rows) == len(keys) > 30


def test_the_same_names_lead_to_other_nodes_as_in_the_editor(website: ModuleType):
    for case in json.loads((ROOT / "tests/shared/names.json").read_text(encoding="utf-8"))["texts"]:
        linked = website.make_site.with_links(case["text"], "nodes/none.md", website.pages_of(), help=True)
        assert re.findall(r"\[([^\]]+)\]\(", linked) == case["names"], case["text"]


def test_the_editor_leads_only_to_pages_and_titles_that_exist(website: ModuleType):
    links = [
        dict(re.findall(r'(page|at)="([^"]+)"', link))
        for path in EDITOR.rglob("*.tsx")
        for link in re.findall(r"<ManualLink\b[^>]*>", path.read_text(encoding="utf-8"))
    ]
    fixed = [link for link in links if "page" in link]  # the others are about any node or template
    assert len(links) > len(fixed) > 1
    for link in fixed:
        titles = re.findall(r"(?m)^#+ (.+)$", (DOCS / f"{link['page']}.md").read_text(encoding="utf-8"))
        assert link.get("at", "") in {"", *(re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") for title in titles)}


def test_the_manual_in_the_program(website: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """It has all pages, and the server allows exactly the scripts that are inside of them."""
    docs, pages, manual = (tmp_path / name for name in ("docs", "pages", "manual"))
    monkeypatch.setattr(website, "DOCS", docs)
    monkeypatch.setattr(website, "nodes", lambda: {"core.add_colour": None})
    named = {"Add colour": "nodes/add-colour.md", "Count seeds": "templates/count.md"}
    monkeypatch.setattr(website, "pages_of", lambda: named)
    script = "if (1 < 2) go('ä')"
    content = (
        f'<script>{script}</script><p>More</p><script src="a.js"></script><script type="application/json">1</script>'
    )
    for name in ("index", "guide/plots"):
        (docs / name).parent.mkdir(parents=True, exist_ok=True)
        (docs / f"{name}.md").write_text("# A title", encoding="utf-8")
    for page in ("", "guide/plots/", "nodes/add-colour/", "templates/count/"):
        (pages / page).mkdir(parents=True, exist_ok=True)
        (pages / page / "index.html").write_text(content, encoding="utf-8")
    (pages / "404.html").write_text("<script>other()</script>", encoding="utf-8")
    website.put_into_program(pages, manual)
    found = read_manual(manual)
    assert found.pages == {
        "index": "", "guide/plots": "guide/plots/", "node/core.add_colour": "nodes/add-colour/",
        "template/Count seeds": "templates/count/",
    }  # fmt: skip
    assert found.scripts == [base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()]
    assert not (manual / "404.html").exists()

    (pages / "index.html").write_text('<a onclick="go()">', encoding="utf-8")
    with pytest.raises(SystemExit, match="onclick"):
        website.put_into_program(pages, manual)
    shutil.rmtree(pages / "nodes")
    (pages / "index.html").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit, match="no page nodes/add-colour"):
        website.put_into_program(pages, manual)
    assert read_manual(manual).pages == {}  # rather none than half of it
