"""The cards of the models that we export ourselves. The export needs PyTorch and a network, so it checks itself."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

from nodoscope.contracts import ModelCard
from nodoscope.engine.models import CARDS

FOLDER = Path(__file__).parents[1] / "training" / "cards"
OURS = sorted(path.stem for path in FOLDER.glob("*.txt") if path.stem != "Apache-2.0")
PUBLISHED = sorted(path.stem for path in FOLDER.glob("*.md"))


@pytest.fixture(scope="module")
def hub() -> ModuleType:
    """The script that puts together what is published."""
    about = importlib.util.spec_from_file_location("hub", FOLDER.parent / "hub.py")
    assert about and about.loader
    module = importlib.util.module_from_spec(about)
    about.loader.exec_module(module)
    return module


def read(path: Path) -> ModelCard:
    return ModelCard.model_validate_json(path.read_bytes())


@pytest.mark.parametrize("name", OURS)
def test_every_card_is_complete_and_says_who_may_use_the_model(hub: ModuleType, name: str) -> None:
    """One that everybody can download is part of the package, with an address that always means the same file."""
    path = hub.card_of(name)
    card = read(path)
    assert (card.id, card.file.name) == (name, f"{name}.onnx")
    assert (path.parent == CARDS) == (name in PUBLISHED) and not (FOLDER / path.name).is_file() == (name in PUBLISHED)
    published = rf"https://huggingface\.co/nodoscope/{name}(-onnx)?/resolve/[0-9a-f]{{40}}/{name}\.onnx"
    assert re.fullmatch(published, card.file.url or "") if name in PUBLISHED else card.file.url is None
    assert card.about and card.licence and card.trained_on and card.accuracy and card.cite and card.page
    assert card.memory_mb and card.seconds
    assert (card.output.layout, card.output.finish, card.output.unit) == ("boxes", "none", "share")


def test_whoever_gets_a_file_gets_its_licence_too(hub: ModuleType) -> None:
    """The licences want that. For Apache's, scripts/kit.py adds the text."""
    assert "Apache License" in (FOLDER / "Apache-2.0.txt").read_text(encoding="utf-8")[:200]
    for name in OURS:
        card, text = read(hub.card_of(name)), (FOLDER / f"{name}.txt").read_text(encoding="utf-8")
        assert text.startswith(f"{card.name}\n") and "Copyright" in text
        assert ("Permission is hereby granted" if card.licence == "MIT" else "Apache License, Version 2.0") in text


@pytest.mark.parametrize("name", PUBLISHED)
def test_what_lies_next_to_a_published_file(hub: ModuleType, name: str) -> None:
    """Its page says the same as its card, and its licence comes along."""
    texts, card = hub.texts(name), read(hub.card_of(name))
    page = texts["README.md"]
    assert f"\nlicense: {card.licence.lower()}\n" in page.split("---")[1]
    assert f'InferenceSession("{card.file.name}")' in page
    assert re.search(rf"(>= |score_threshold=){card.score}\b", page)
    assert f"resize(({card.input.width}, {card.input.height}))" in page and f"`{name}.json`" in page
    assert all(f"https://doi.org/{each}" in page for each in card.cite)
    brought = ModelCard.model_validate_json(texts[f"{name}.json"])
    assert brought.fingerprint == card.fingerprint and brought.file.sha256 == card.file.sha256
    assert brought.file.url is None and brought.page == card.page
    assert "Copyright" in texts["LICENSE"] and ("NOTICE" in texts) == (card.licence == "Apache-2.0")
    assert "Apache-2.0.txt" not in "".join(texts.values())  # it has another name there


def test_both_sizes_of_dfine_know_the_same_things(hub: ModuleType) -> None:
    assert read(hub.card_of("dfine-n")).classes == read(hub.card_of("dfine-s")).classes
