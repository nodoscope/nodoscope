"""Write the JSON Schema and the TypeScript types of all contracts.

uv run python -m nodoscope.contracts.export            # write both files
uv run python -m nodoscope.contracts.export --check    # exit 1 if one of them is out of date
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from nodoscope.contracts import api
from nodoscope.contracts.artifacts import Item
from nodoscope.contracts.base import Contract
from nodoscope.contracts.drawing import Sheet
from nodoscope.contracts.messages import FromWorker, ToWorker
from nodoscope.contracts.nodes import Catalog
from nodoscope.contracts.run import Event, Problem, RunRecord
from nodoscope.contracts.workflow import Workflow

ROOT = Path(__file__).resolve().parents[5]
SCHEMA = Path(__file__).with_name("schema.json")
TYPES = ROOT / "frontend" / "src" / "api" / "contracts.gen.ts"


class Sent(Contract):
    """By the server or a worker. It always has every field."""

    catalog: Catalog
    item: Item
    problem: Problem
    event: Event
    record: RunRecord
    to_worker: ToWorker
    from_worker: FromWorker
    refusal: api.Refusal
    library: api.Library
    check: api.CheckResult
    item_view: api.ItemView
    item_list: api.ItemList
    saved: api.SavedResults
    pyramid: api.Pyramid
    rows: api.RowsPage
    folder: api.FolderView
    opened: api.OpenedWorkflow
    handover: api.Handover
    upload: api.Upload
    template: api.TemplateInfo
    model: api.ModelInfo
    draft: api.ModelDraft
    trial: api.ModelTrial
    system: api.SystemInfo
    assistant: api.AssistantSetup
    invitation: api.Invitation
    message: api.ServerMessage


class Received(Contract):
    """By the server. What has a default value may be left out, as in a workflow file."""

    workflow: Workflow
    sheet: Sheet
    check: api.CheckRequest
    run: api.RunRequest
    save: api.SaveRequest
    save_workflow: api.SaveWorkflow
    add_model: api.AddModel
    look_at_model: api.LookAtModel
    try_model: api.TryModel


def build_schema() -> dict[str, Any]:
    sent, received = Sent.model_json_schema(mode="serialization"), Received.model_json_schema(mode="validation")
    definitions = joined(sent["$defs"], received["$defs"])
    for definition in definitions.values():
        for field in definition.get("properties", {}).values():
            field.pop("title", None)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Nodoscope contracts",
        "$defs": dict(sorted(definitions.items())),
    }


def joined(sent: dict[str, Any], received: dict[str, Any]) -> dict[str, Any]:
    """A contract may go in both directions, but two different ones can't share a name."""

    def shape(definition: dict[str, Any]) -> dict[str, Any]:
        return {name: value for name, value in definition.items() if name != "required"}

    twice = [name for name in sent.keys() & received.keys() if shape(sent[name]) != shape(received[name])]
    if twice:
        raise ValueError(f"There are two different contracts called {' and '.join(sorted(twice))}.")
    return {**sent, **received}


def type_of(schema: dict[str, Any], indent: str = "") -> str:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[1]
    if "const" in schema:
        return quote(schema["const"])
    if "enum" in schema:
        return " | ".join(quote(value) for value in schema["enum"])
    for union in ("anyOf", "oneOf"):
        if union in schema:
            return " | ".join(type_of(option, indent) for option in schema[union])
    match schema.get("type"):
        case "array" if "prefixItems" in schema:
            return "[" + ", ".join(type_of(item, indent) for item in schema["prefixItems"]) + "]"
        case "array":
            inner = type_of(schema.get("items", {}), indent)
            return f"({inner})[]" if " | " in inner else f"{inner}[]"
        case "object" if "properties" in schema:
            return fields_of(schema, indent)
        case "object":
            extra = schema.get("additionalProperties") or next(iter(schema.get("patternProperties", {}).values()), {})
            names = schema.get("propertyNames", {})
            key = type_of(names) if "$ref" in names else "string"
            return f"Record<{key}, {type_of(extra, indent) if isinstance(extra, dict) else 'unknown'}>"
        case "string":
            return "string"
        case "integer" | "number":
            return "number"
        case "boolean":
            return "boolean"
        case "null":
            return "null"
    return "unknown"


def quote(value: object) -> str:
    return "'" + value.replace("'", "\\'") + "'" if isinstance(value, str) else json.dumps(value)


def fields_of(schema: dict[str, Any], indent: str) -> str:
    required = set(schema.get("required", []))
    lines = []
    for name, field in schema["properties"].items():
        if text := field.get("description"):
            lines.append(f"{indent}  /** {text} */")
        lines.append(f"{indent}  {name}{'' if name in required else '?'}: {type_of(field, indent + '  ')}")
    return "{\n" + "\n".join(lines) + f"\n{indent}}}" if lines else "Record<string, never>"


def render_types(schema: dict[str, Any]) -> str:
    parts = ["// Written by `uv run python -m nodoscope.contracts.export` from the Python models. Don't edit.\n"]
    for name, definition in schema["$defs"].items():
        text = " ".join(definition.get("description", "").split())
        parts.append((f"/** {text} */\n" if text else "") + f"export type {name} = {type_of(definition)}\n")
    return "\n".join(parts)


def render() -> dict[Path, str]:
    schema = build_schema()
    return {SCHEMA: json.dumps(schema, indent=2, ensure_ascii=False) + "\n", TYPES: render_types(schema)}


def main() -> int:
    stale = [path for path, text in render().items() if not path.is_file() or path.read_text(encoding="utf-8") != text]
    if "--check" in sys.argv:
        for path in stale:
            print(f"{path.relative_to(ROOT)} is out of date. Run: uv run python scripts/generate.py")
        return 1 if stale else 0
    for path, text in render().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"{'wrote' if path in stale else 'unchanged'} {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
