"""The generated files are current, and the generator handles every form that the models use."""

from __future__ import annotations

import pytest

from nodoscope.contracts.export import ROOT, build_schema, joined, render, type_of


def test_generated_files_are_current() -> None:
    for path, text in render().items():
        assert path.read_text(encoding="utf-8") == text, (
            f"{path.relative_to(ROOT)} is out of date. Run: uv run python scripts/generate.py"
        )


def test_messages_can_be_told_apart() -> None:
    definitions = build_schema()["$defs"]
    for name in ("Ready", "Progress", "Done", "Failed", "RunTask", "NodeChanged", "RunFinished"):
        assert "type" in definitions[name]["required"], name


def test_a_workflow_may_leave_out_what_has_a_default() -> None:
    assert "groups" not in build_schema()["$defs"]["Workflow"].get("required", [])


def test_two_different_contracts_cannot_share_a_name() -> None:
    place = {"type": "object", "properties": {"path": {"type": "string"}}}
    both = joined({"Place": {**place, "required": ["path"]}}, {"Place": place, "Area": {"type": "object"}})
    assert set(both) == {"Place", "Area"}
    with pytest.raises(ValueError, match="two different contracts called Place"):
        joined({"Place": place}, {"Place": {"type": "array"}})


def test_types() -> None:
    assert type_of({"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "null"}]}}) == "(string | null)[]"
    assert type_of({"type": "array", "prefixItems": [{"type": "string"}, {"type": "integer"}]}) == "[string, number]"
    assert type_of({"type": "object", "additionalProperties": {"$ref": "#/$defs/Node"}}) == "Record<string, Node>"
    assert type_of({"enum": ["it's", 1]}) == "'it\\'s' | 1"
    assert type_of({}) == "unknown"
