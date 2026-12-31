"""The first page that people see on GitHub. It isn't part of the web site, whose build looks after all other pages."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def places(page: Path) -> set[str]:
    """What GitHub calls the headings of a page in its links."""
    headings = re.findall(r"(?m)^#+ (.+)$", page.read_text(encoding="utf-8"))
    return {re.sub(r"[^\w\- ]", "", heading).strip().lower().replace(" ", "-") for heading in headings}


def test_all_links_and_pictures_are_there() -> None:
    links = re.findall(r'(?:\]\(|href="|src="|srcset=")([^)"]+)', README)
    inside = [link.partition("#") for link in links if "://" not in link]
    assert len(inside) > 30
    assert [path for path, _, _ in inside if not (ROOT / path).exists()] == []
    assert [f"{path}#{place}" for path, _, place in inside if place and place not in places(ROOT / path)] == []


def test_the_numbers_are_those_of_the_benchmark_page() -> None:
    known = (ROOT / "docs/benchmarks.md").read_text(encoding="utf-8")
    rows = [row for row in README.splitlines() if re.match(r"\| [A-Z].+\| \d+ (images|photos)", row)]
    assert len(rows) == 3
    for number in re.findall(r"\d+(?:[.,]\d+)*", "".join(rows)):
        assert re.search(rf"(?<![\d.,]){re.escape(number)}(?![\d]|[.,]\d)", known), number
