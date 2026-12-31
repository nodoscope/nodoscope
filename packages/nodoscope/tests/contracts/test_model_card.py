"""The card of a model: what it refuses, and what counts as another model."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from pydantic import ValidationError

from nodoscope.contracts import ModelCard
from nodoscope.contracts.export import ROOT

CARD: dict[str, Any] = {
    "id": "wheat-heads",
    "name": "Wheat heads",
    "task": "detect",
    "file": {"sha256": "0" * 64, "bytes": 10},
    "classes": ["", "wheat head"],
    "input": {"width": 640, "height": 480, "mean": [0.5, 0.5, 0.5], "sd": [0.2, 0.2, 0.2]},
    "output": {"layout": "boxes", "boxes": "boxes", "scores": "scores"},
    "pixel_size": 0.001,
}
#: Another value for every field that can change a result
MATTERS: dict[str, Any] = {
    "task": "segment",
    "file": {"sha256": "1" * 64, "bytes": 10},
    "classes": ["wheat head", ""],
    "input": {"width": 480, "height": 480},
    "output": {"layout": "boxes", "boxes": "scores", "scores": "boxes"},
    "looks_at": "image",
    "pixel_size": 0.002,
    "score": 0.4,
    "overlap": 0.6,
    "largest": 300,
}
WORDS: dict[str, Any] = {
    "nodoscope_model": 1,
    "id": "wheat",
    "name": "Wheat",
    "about": "Finds heads.",
    "coarsest": 0.003,
    "unit": "mm",
    "licence": "MIT",
    "commercial": "yes",
    "licence_note": "Ask first.",
    "trained_on": "1,000 photos",
    "accuracy": "90 %",
    "page": "https://example.org/wheat",
    "cite": ["10.1/x"],
    "memory_mb": 100,
    "seconds": 0.5,
}


def test_the_example_in_the_docs_is_right() -> None:
    page = (ROOT / "documentation/spec/models.md").read_text(encoding="utf-8")
    example = re.search(r"```json\n(.+?)```", page, re.DOTALL)
    card = ModelCard.model_validate_json(example[1])
    assert card.id == "wheat-heads" and card.output.layout == "table"


def test_only_what_can_change_a_result_makes_another_model() -> None:
    assert set(MATTERS) | set(WORDS) == set(ModelCard.model_fields), "a new field: can it change a result?"
    card = ModelCard.model_validate(CARD)
    for name, value in MATTERS.items():
        output = {"output": {"layout": "pixels", "scores": "scores"}} if name == "task" else {}
        assert ModelCard.model_validate({**CARD, name: value, **output}).fingerprint != card.fingerprint, name
    for name, value in WORDS.items():
        assert ModelCard.model_validate({**CARD, name: value}).fingerprint == card.fingerprint, name
    renamed = {**CARD["file"], "name": "other.onnx", "url": "https://example.org/other.onnx"}
    assert ModelCard.model_validate({**CARD, "file": renamed}).fingerprint == card.fingerprint


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"id": "Wheat heads"}, "String should match pattern"),
        ({"task": "segment"}, 'the layout "boxes" doesn\'t belong to the task "segment"'),
        ({"output": {"layout": "boxes", "boxes": "boxes"}}, "needs the name of the output with the scores"),
        ({"classes": ["", ""]}, "at least one class needs a name"),
        ({"classes": ["head", "", "head"]}, "every class needs a name of its own"),
        ({"input": {"width": 640, "height": 640, "mean": [0.5]}}, "mean needs one number for each channel"),
        ({"input": {"width": 640, "height": 640, "sd": [1, 0, 1]}}, "sd can't be 0"),
        ({"file": {"name": "../model.onnx", "sha256": "0" * 64, "bytes": 1}}, "String should match pattern"),
        ({"file": {"name": "model.pt", "sha256": "0" * 64, "bytes": 1}}, "String should match pattern"),
        ({"file": {"sha256": "0" * 64, "bytes": 1, "url": "http://example.org/m.onnx"}}, "String should match pattern"),
        ({"page": "javascript:alert(1)"}, "String should match pattern"),
        ({"pixel_size": 0}, "greater than 0"),
        ({"coarsest": 0.0009}, "coarsest needs a pixel_size that isn't larger"),
        ({"pixel_size": None, "coarsest": 0.1}, "coarsest needs a pixel_size that isn't larger"),
        ({"pixels": 0.1}, "Extra inputs are not permitted"),
    ],
)
def test_says_what_is_wrong(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError) as error:
        ModelCard.model_validate({**CARD, **change})
    assert message in str(error.value)


def test_is_written_without_what_has_its_default() -> None:
    card = ModelCard.model_validate(CARD)
    text = card.model_dump_json(exclude_defaults=True)
    assert ModelCard.model_validate_json(text) == card
    assert "licence" not in json.loads(text) and "looks_at" not in json.loads(text)
