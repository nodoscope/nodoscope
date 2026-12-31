"""The workflows that come with Nodoscope, and what their notes say."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from nodoscope.contracts import Workflow
from nodoscope.engine.carry import open_workflow
from nodoscope.engine.samples import needed
from nodoscope.templates import ENDING, FOLDER, templates

ROOT = Path(__file__).parents[1]
CORE = FOLDER.parent / "core_nodes"
KNOWN = {node["id"]: node for node in json.loads((CORE / "nodes.json").read_text(encoding="utf-8"))["nodes"]}
TEXTS = set(json.loads((ROOT / "frontend/src/i18n/en.json").read_text(encoding="utf-8")).values())
IN_REPORTS = {text for text in ("Not validated", "Validated") if text in (CORE / "report.py").read_text("utf-8")}
FILES = [*templates().values(), *templates(own=True).values()]


def may_name(flow: Workflow) -> set[str]:
    """The nodes of its workflow by their titles, their settings, and texts of the editor and of the report."""
    names = TEXTS | IN_REPORTS
    for use in flow.nodes.values():
        node = KNOWN[use.type]
        names.add(use.title or node["name"])
        for each in (*node.get("inputs", ()), *node.get("params", ())):
            names |= {each["label"], *(choice["label"] for choice in each.get("choices", ()))}
    used = {use.type for use in flow.nodes.values()}
    return names | {node["name"] for node in KNOWN.values() if node["id"] not in used}


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.relative_to(FOLDER).as_posix().removesuffix(ENDING))
def test_notes_call_things_by_their_names(path: Path) -> None:
    """In the guide of the editor, the quoted name of a node leads to it."""
    flow = open_workflow(path)
    for note in flow.notes:
        assert_names(note.text, flow)


def assert_names(text: str, flow: Workflow) -> None:
    names = may_name(flow)
    assert not re.search(r"(^|\s)'\w[^']*'", text), "names stand in double quotes"
    assert [name for name in re.findall(r'"([^"]+)"', text) if name not in names] == []


def test_the_demo_on_the_web_site_suits_its_templates(script: Callable[[str], ModuleType]) -> None:
    """Its guides call things by their names too, and what the template begins with is among the recorded values."""
    for scene in script("demo").SCENES:
        flow = open_workflow(templates()[scene.template])
        assert_names(scene.guide, flow)
        assert flow.nodes[scene.node].params[scene.setting] in scene.values
        assert {*scene.quick} <= {*scene.values} and flow.nodes[scene.node].params[scene.setting] == scene.quick[0]
        assert scene.muted in flow.nodes


@pytest.mark.parametrize("name", templates(own=True))
def test_a_template_for_own_images_waits_for_them(name: str) -> None:
    """It says what to do, and only one node asks for images."""
    flow = open_workflow(templates(own=True)[name])
    assert needed(flow) == [] and re.match(r"1\. .+\n2\. ", flow.notes[0].text)
    (begin,) = [use for use in flow.nodes.values() if use.type == "core.load_images"]
    assert not begin.params.get("source")


def test_the_others_have_samples() -> None:
    assert all(needed(open_workflow(path)) for path in templates().values())
