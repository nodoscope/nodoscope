"""The cards of the models that we export ourselves. The export needs PyTorch and a network, so it checks itself."""

from __future__ import annotations

from pathlib import Path

from nodoscope.contracts import ModelCard
from nodoscope.engine.models import CARDS

FOLDER = Path(__file__).parents[1] / "training" / "cards"


def cards(folder: Path) -> dict[str, ModelCard]:
    return {path.stem: ModelCard.model_validate_json(path.read_bytes()) for path in folder.glob("*.json")}


def test_every_card_is_complete_and_says_who_may_use_the_model() -> None:
    ours = cards(FOLDER)
    assert ours and not set(ours) & set(cards(CARDS))
    for name, card in ours.items():
        assert (card.id, card.file.name) == (name, f"{name}.onnx")
        assert card.file.url is None  # they aren't published yet
        assert card.about and card.licence and card.trained_on and card.accuracy and card.cite
        assert card.page or name == "young-crops"  # that one is ours, so its page comes with its address
        assert card.memory_mb and card.seconds
        assert (card.output.layout, card.output.finish, card.output.unit) == ("boxes", "none", "share")


def test_whoever_gets_a_file_gets_its_licence_too() -> None:
    """The licences want that. For Apache's, scripts/kit.py adds the text."""
    assert "Apache License" in (FOLDER / "Apache-2.0.txt").read_text(encoding="utf-8")[:200]
    for name, card in cards(FOLDER).items():
        text = (FOLDER / f"{name}.txt").read_text(encoding="utf-8")
        assert text.startswith(f"{card.name}\n") and "Copyright" in text
        assert ("Permission is hereby granted" if card.licence == "MIT" else "Apache License, Version 2.0") in text


def test_both_sizes_of_dfine_know_the_same_things() -> None:
    assert cards(FOLDER)["dfine-n"].classes == cards(CARDS)["dfine-s"].classes
