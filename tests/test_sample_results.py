"""The workflows for the samples in the package, run for real. What the documentation says about them must come out."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from nodoscope.engine.carry import open_workflow
from nodoscope.templates import templates

ROOT = Path(__file__).parents[1]
SAME = 3  # another processor may round a few objects differently

pytestmark = [pytest.mark.xdist_group("processes"), pytest.mark.timeout(300)]


def start(home: Path, *command: str) -> str:
    env = os.environ | {"NODOSCOPE_HOME": str(home), "PYTHONUTF8": "1", "NO_COLOR": "1"}
    done = subprocess.run([sys.executable, *command], cwd=ROOT, env=env, capture_output=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def numbers(pattern: str, text: str) -> list[int]:
    found = re.search(pattern, " ".join(text.split()))
    assert found, f"{pattern}\nisn't in\n{text}"
    return [int(number) for number in found.groups()]


def close(one: list[int], other: list[int]) -> bool:
    return all(abs(a - b) <= SAME for a, b in zip(one, other, strict=True))


def test_the_first_result(tmp_path: Path) -> None:
    start(tmp_path / "home", "-m", "nodoscope", "run", "count-nuclei", "--out", str(tmp_path / "out"))
    report = numbers(
        r"had marked (\d+) objects\. (\d+) of them were found \(recall 0\.(\d\d)\)\. \d+ of the (\d+) objects that "
        r"were found are real \(precision 0\.(\d\d)\)",
        re.sub(r"<[^>]+>", "", (tmp_path / "out/report.html").read_text(encoding="utf-8")),
    )
    marked, right, recall, found, precision = report
    guide = (ROOT / "documentation/guide/first-result.md").read_text(encoding="utf-8")
    said = numbers(
        r"have marked (\d+) nuclei in these five images\. The computer has found (\d+), and (\d+) of them are real\. "
        r"So (\d+) % of what it found is right .{1,20}, and it found (\d+) % of what there is",
        guide,
    )
    assert close(said, [marked, found, right, precision, recall])


def test_trees_on_the_small_map(tmp_path: Path) -> None:
    """Judged by the pattern in which they were planted, because nobody has counted them."""
    text = start(tmp_path / "home", "benchmarks/orchard.py", "--small")
    trees, elsewhere = numbers(r"found (\d+) trees\. (\d+) of them aren't", text)
    places, one, none, more = numbers(r"has (\d+) places: (\d+) with one tree, (\d+) without, and (\d+) with", text)
    page = (ROOT / "documentation/benchmarks.md").read_text(encoding="utf-8")
    assert places == numbers(r"\| (\d+) places in the pattern", page)[0]
    said = [
        numbers(rf"\| {row}[^|]*\| \d+ \| (\d+) \|", page)[0]
        for row in ("With exactly one tree", "With more than one", "Without a tree", "Found where no tree should be")
    ]
    assert close(said, [one, more, none, elsewhere])
    notes = " ".join(note.text for note in open_workflow(templates()["count-trees-map"]).notes)
    assert close(numbers(r"right for (\d+) of 100 trees", notes), [100 * one // trees])
