"""The first page that people see on GitHub. It isn't part of the web site, whose build looks after all other pages."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "documentation"
README = (ROOT / "README.md").read_text(encoding="utf-8")
SITE = "https://nodoscope.github.io/docs/"


def places(page: Path) -> set[str]:
    """What GitHub calls the headings of a page in its links."""
    headings = re.findall(r"(?m)^#+ (.+)$", page.read_text(encoding="utf-8"))
    return {re.sub(r"[^\w\- ]", "", heading).strip().lower().replace(" ", "-") for heading in headings}


def behind(link: str) -> Path | None:
    """The file that an address of the web site shows."""
    name = link.removeprefix(SITE).rstrip("/")
    found = [GUIDES / each for each in (name, f"{name}.md", f"{name}/README.md", f"{name}/index.md".lstrip("/"))]
    return next((path for path in found if path.is_file()), None)


def test_all_links_and_pictures_are_there() -> None:
    """GitHub doesn't show the files of a submodule, so links to a guide are whole addresses."""
    links = [link.partition("#") for link in re.findall(r'(?:\]\(|href="|src="|srcset=")([^)"]+)', README)]
    inside = {link: ROOT / (link or "README.md") for link, _, _ in links if "://" not in link}
    guides = {link: behind(link) for link, _, _ in links if link.startswith(SITE)}
    assert len(inside) > 10 and len(guides) > 10
    assert [link for link, path in (inside | guides).items() if not path or not path.exists()] == []
    assert [link for link in inside if link.startswith("documentation")] == []
    known = inside | guides
    assert [f"{link}#{at}" for link, _, at in links if at and link in known and at not in places(known[link])] == []


def test_the_numbers_are_those_of_the_benchmark_page() -> None:
    known = (GUIDES / "benchmarks.md").read_text(encoding="utf-8")
    rows = [row for row in README.splitlines() if re.match(r"\| [A-Z].+\| \d+ (images|photos)", row)]
    assert len(rows) == 3
    for number in re.findall(r"\d+(?:[.,]\d+)*", "".join(rows)):
        assert re.search(rf"(?<![\d.,]){re.escape(number)}(?![\d]|[.,]\d)", known), number
