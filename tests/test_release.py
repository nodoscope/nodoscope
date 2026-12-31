"""A release: the version, the changelog, and a workflow that publishes nothing by mistake."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = {path.name: yaml.safe_load(path.read_text(encoding="utf-8"))
             for path in (ROOT / ".github/workflows").glob("*.yml")}  # fmt: skip
CHANGELOG = """# Changelog

## Unreleased

### Added

- **One thing,** which needs
  two lines.
- Another one.

## 0.1.0 - 2027-01-15

The first one, in a sentence that is
rather long.

## 0.0.9

No day.
"""


def load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def release() -> ModuleType:
    """Its own for every test, because some change where it looks."""
    return load(ROOT / "scripts" / "release.py")


@pytest.fixture
def copy(release: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The same, with files that it may change."""
    for place in (*release.PLACES, *release.NOT_YET):
        (tmp_path / place).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / place).write_bytes((ROOT / place).read_bytes())
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda command, **_: None)
    return release


# --- the version ---


def test_the_version_is_the_same_everywhere(release: ModuleType) -> None:
    (version,) = {*release.versions().values()}
    nodes = json.loads((ROOT / "packages/nodoscope/src/nodoscope/core_nodes/nodes.json").read_text(encoding="utf-8"))
    locked = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]
    ours = [each["version"] for each in locked if each["name"] in ("nodoscope", "nodoscope-sdk")]
    assert [nodes["version"], nodes["sdk"], *ours] == [version] * 4


def test_a_version_comes_to_all_places(copy: ModuleType) -> None:
    copy.set_version("0.1.0rc1")
    assert {*copy.versions().values()} == {"0.1.0rc1"} and copy.problems("v0.1.0rc1") == []
    assert copy.read("CHANGELOG.md") == CHANGELOG, "only a final version gets a section"
    copy.set_version("0.2.0")
    day, text = copy.section("0.2.0", copy.read("CHANGELOG.md"))
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", day) and text.startswith("### Added") and text.endswith("Another one.")
    assert copy.section("Unreleased", copy.read("CHANGELOG.md")) == ("", "")
    before = copy.read("CHANGELOG.md")
    copy.set_version("0.2.0")
    assert copy.read("CHANGELOG.md") == before, "once more changes nothing"
    with pytest.raises(SystemExit, match="isn't a version"):
        copy.set_version("v0.2")


def test_what_speaks_against_a_release(copy: ModuleType) -> None:
    for tag in ("0.1.0", "v0.1", "v0.1.0.dev0", "main", "v0.1.0-rc1"):
        (only,) = copy.problems(tag)
        assert "isn't a tag such as v0.1.0" in only
    copy.set_version("0.0.9")
    found = copy.problems("v0.0.9")
    assert found[0] == "CHANGELOG.md has no section with a day for 0.0.9."
    copy.set_version("0.1.0")
    found = copy.problems("v0.1.0")
    assert found[:2] == [
        f"{place} doesn't lead to the demo." for place in ("README.md", "packages/nodoscope/README.md")
    ]
    assert len(found) == 2 + sum(map(len, copy.NOT_YET.values())), "each of these sentences isn't true any more"
    for place in copy.NOT_YET:
        copy.write(place, f"Something better, such as {copy.DEMO}\n")
    assert copy.problems("v0.1.0") == []
    assert len(copy.problems("v0.1.1")) == len(copy.PLACES) + 1


def test_the_pages_say_that_there_is_no_release_yet(release: ModuleType) -> None:
    """Or the search for these words would find nothing, and nobody would notice. Take them out of release.py after the
    first release."""
    if not release.section("0.1.0", release.read("CHANGELOG.md"))[0]:
        pages = {place: " ".join(release.read(place).split()) for place in release.NOT_YET}
        assert [text for place, texts in release.NOT_YET.items() for text in texts if text not in pages[place]] == []


# --- the page of a release ---


def test_the_notes_come_from_the_changelog(copy: ModuleType) -> None:
    text = copy.notes("0.1.0")
    assert "`uvx nodoscope@0.1.0`" in text and "`Nodoscope.zip`" in text and "for testers" not in text
    assert text.endswith("\n\nThe first one, in a sentence that is rather long.\n"), "GitHub keeps all line breaks"
    text = copy.notes("0.2.0rc1")
    assert text.startswith("This version is for testers.")
    assert text.endswith("### Added\n\n- **One thing,** which needs two lines.\n- Another one.\n")


def test_all_that_the_notes_name_is_there(release: ModuleType) -> None:
    notes = release.notes("0.2.0rc1")
    assert f"({release.SITE}guide/install/)" in notes and "/blob/v0.2.0rc1/SECURITY.md)" in notes
    assert all(link.startswith("https://") for link in re.findall(r"\]\(([^)]+)\)", notes))
    assert (ROOT / "documentation/guide/install.md").is_file()
    release_job = json.dumps(WORKFLOWS["publish-pypi.yml"]["jobs"]["page"])
    assert f"dist/{release.KIT}" in release_job and "dist/notes.md" in release_job


# --- what PyPI shows ---


@pytest.mark.parametrize("package", ["nodoscope", "nodoscope-sdk"])
def test_the_pages_on_pypi(package: str) -> None:
    """Their links have to be whole addresses, because PyPI doesn't know our folders."""
    folder = ROOT / "packages" / package
    text = (folder / "README.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)]+)\)", text)
    assert links and all(link.startswith("https://") for link in links)
    pages = re.findall(r"https://nodoscope\.github\.io/docs/([\w/.-]*)", text)
    for page in pages:
        name = page.rstrip("/")
        where = [ROOT / "documentation" / each for each in (name, f"{name}.md", f"reference/{name}/index.md")]
        assert any(path.is_file() for path in where), page
    assert pages
    about = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert {"Homepage", "Repository", "Documentation", "Changelog", "Issues"} == {*about["urls"]}
    assert about["authors"][0]["name"] == "Nodoscope" and about["maintainers"] and "GPL-3.0-only" in about["license"]


def test_the_example_for_people_who_write_nodes_works(tmp_path: Path) -> None:
    from nodoscope_sdk import Image

    text = (ROOT / "packages/nodoscope-sdk/README.md").read_text(encoding="utf-8")
    (code,) = re.findall(r"```python\n(.+?)```", text, re.DOTALL)
    (tmp_path / "example.py").write_text(code, encoding="utf-8")
    bright = load(tmp_path / "example.py").bright
    assert bright(None, Image(np.array([[90, 110], [200, 10]], np.uint8)), 100).read().tolist() == [[0, 1], [1, 0]]


# --- the workflow ---


def test_all_actions_are_pinned() -> None:
    """A tag of somebody else's repository can move. A commit can't."""
    ours = "$/.github/"
    files = [*(ROOT / ".github/workflows").glob("*.yml"), *(ROOT / ".github/actions").glob("*/action.yml")]
    assert "action.yml" in {path.name for path in files}
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            if used := re.search(r"uses: (\S+)(.*)", line):
                if not used[1].startswith(ours):
                    assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", used[1]), f"{path.name}: {line}"
                    assert re.fullmatch(r" # v\d+(\.\d+)+", used[2]), f"{path.name}: which version is it? {line}"


def test_nothing_is_published_from_a_private_repository() -> None:
    """Neither to PyPI nor as a site or a release. Without this, a tag by mistake would do it."""
    public = "github.event.repository.visibility == 'public'"
    writing = {}
    for name in ("publish-pypi.yml", "site.yml"):
        flow = WORKFLOWS[name]
        assert flow["permissions"] == {}, "each job says what it needs"
        for job, about in flow["jobs"].items():
            if "write" in {*about["permissions"].values()} or "environment" in about:
                writing[f"{name} {job}"] = about["if"]
    assert len(writing) == 7 and all(public in condition for condition in writing.values())
    assert all("||" not in condition for condition in writing.values())
    tagged = {name for name, condition in writing.items() if "github.event_name == 'push'" in condition}
    assert {*writing} - tagged == {"site.yml publish"}, "a rehearsal has no tag"


def test_a_person_agrees_before_anything_is_on_pypi() -> None:
    jobs = WORKFLOWS["publish-pypi.yml"]["jobs"]
    after = lambda job: {job}.union(*(after(each) for each in _needs(jobs[job])))  # noqa: E731
    for job in ("testpypi-sdk", "testpypi", "pypi-sdk", "pypi", "page", "site"):
        assert {"checks", "build", "try", "pages", "rules"} <= after(job), job
    assert "if" not in jobs["pages"], (
        "a rehearsal also records the demo, so it can't fail for the first time in a release"
    )
    assert after("pypi") >= {"testpypi", "pypi-sdk"}, "the app needs the SDK"
    (rules,) = jobs["rules"]["steps"]
    guarded = re.search(r"for name in (.+); do", rules["run"])[1].split()
    assert guarded == ["pypi-sdk", "pypi"] and "required_reviewers" in rules["run"]
    sent = {job: step.get("with", {}).get("repository-url", "https://pypi.org") for job, about in jobs.items()
            for step in about.get("steps", []) if "gh-action-pypi-publish" in step.get("uses", "")}  # fmt: skip
    assert {job for job, address in sent.items() if "test.pypi.org" not in address} == {*guarded}


def _needs(job: dict[str, Any]) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else needs


def test_pypi_gets_a_different_environment_for_each_project() -> None:
    """It refuses two new projects with the same one. Whoever sets them up there types exactly these."""
    jobs = WORKFLOWS["publish-pypi.yml"]["jobs"]
    projects = {about["environment"]["name"]: about["environment"]["url"] for about in jobs.values()
                if about.get("environment", {}).get("name", "github-pages") != "github-pages"}  # fmt: skip
    assert projects == {
        "pypi-sdk": "https://pypi.org/p/nodoscope-sdk",
        "pypi": "https://pypi.org/p/nodoscope",
        "testpypi-sdk": "https://test.pypi.org/p/nodoscope-sdk",
        "testpypi": "https://test.pypi.org/p/nodoscope",
    }
