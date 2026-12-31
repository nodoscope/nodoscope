"""Models: trained networks, each with a card that says what it needs and what it finds.

See documentation/spec/models.md. The cards of some are part of the package, and their files are downloaded when
somebody asks for them. The others were added by the user. A file is never opened here: that happens where the nodes
run.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple

from nodoscope.contracts import ModelCard, Workflow
from nodoscope.engine.download import fetch
from nodoscope.engine.packs import Packs
from nodoscope.errors import Trouble

CARDS = Path(__file__).parents[1] / "models"  # of the models that come with Nodoscope
CARD = "card.json"  # of a model that the user added. Written last, so a folder without it isn't complete
CHUNK = 2**22

log = logging.getLogger("nodoscope.engine")


class SameName(Trouble):
    """There is another model with this id."""


class Found(NamedTuple):
    """What a workflow means when it names a model."""

    card: ModelCard
    path: Path | None  # None: its file isn't on this computer
    changed: bool  # its card says something else than in the workflow, and that can change results


class Models:
    """The models on this computer, and those that it could get."""

    def __init__(self, folder: Path, known: Mapping[str, ModelCard] | None = None) -> None:
        self.folder = folder
        if known is None:
            cards = [ModelCard.model_validate_json(path.read_bytes()) for path in sorted(CARDS.glob("*.json"))]
            known = {card.id: card for card in cards}
        self.known = known
        self._read: dict[Path, tuple[tuple[int, int], ModelCard | None]] = {}

    # --- which there are ---

    def all(self) -> dict[str, ModelCard]:
        """By id: those that come with Nodoscope, then those of the user."""
        return {**self.known, **self.own()}

    def own(self) -> dict[str, ModelCard]:
        return {card.id: card for card in self._cards() if card.id not in self.known}

    def _cards(self) -> list[ModelCard]:
        """That the user has added. Read every time, because another program may have added one a moment ago."""
        return [card for path in sorted((self.folder / "own").glob(f"*/{CARD}")) if (card := self._card(path))]

    def _card(self, path: Path) -> ModelCard | None:
        try:
            about = path.stat()
            state = (about.st_mtime_ns, about.st_size)
            if (known := self._read.get(path)) and known[0] == state:
                return known[1]
            content = path.read_bytes()
        except OSError as problem:
            log.warning("The model in %s is left out for now. %s", path.parent, problem)
            return None
        try:
            card = ModelCard.model_validate_json(content)
            if card.id != path.parent.name:
                raise ValueError(f'This is the card of "{card.id}".')
        except ValueError as problem:
            log.warning("The model in %s is left out. %s", path.parent, problem)
            card = None
        self._read[path] = state, card  # also one that is wrong, so that the log hears of it only once
        return card

    def path_of(self, card: ModelCard) -> Path:
        known = self.known.get(card.id)
        place = self.folder if known and known.file.sha256 == card.file.sha256 else self.folder / "own"
        return place / card.id / card.file.name

    def is_here(self, card: ModelCard) -> bool:
        """Its content is checked when a run uses it."""
        try:
            return self.path_of(card).stat().st_size == card.file.bytes
        except OSError:
            return False

    def look_up(self, name: str, saved: ModelCard | None = None) -> Found | None:
        """`saved` is the card that the workflow brings along. None: nobody knows this model."""
        cards = [*self.known.values(), *self._cards()]
        card = next((card for card in cards if card.id == name), None)
        if saved and (card is None or card.file.sha256 != saved.file.sha256):  # here, the name means something else
            card = saved
        if card is None:
            return None
        same = [each for each in (card, *cards) if each.file.sha256 == card.file.sha256]
        path = next((self.path_of(each) for each in same if self.is_here(each)), None)
        return Found(card, path, saved is not None and saved.fingerprint != card.fingerprint)

    # --- changes ---

    def get(self, card: ModelCard, progress: Callable[[int], None] = lambda done: None) -> Path:
        """Download its file. `progress` gets the number of bytes that are there."""
        self.refuse_same_name(card)
        if not card.file.url:
            raise Trouble(f"{card.name} can't be downloaded.", f"Ask whoever gave it to you for {card.file.name}.")
        path = fetch(card.file.url, self.path_of(card), card.file.sha256, card.file.bytes, progress)
        self._keep(card)
        return path

    def add(self, card: ModelCard, file: Path, progress: Callable[[int], None] = lambda done: None) -> Path:
        """Copy a file of the user, so that the model stays what it is, whatever happens to that file."""
        self.refuse_same_name(card)
        path = self.path_of(card)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{path.name}.{secrets.token_hex(3)}.part")
        content, done = hashlib.sha256(), 0
        try:
            with file.open("rb") as old, part.open("xb") as new:
                while chunk := old.read(CHUNK):
                    content.update(chunk)
                    new.write(chunk)
                    done += len(chunk)
                    progress(done)
            if content.hexdigest() != card.file.sha256:
                raise Trouble(f"{file.name} isn't the file of {card.name}.", "Its content is different.")
            part.replace(path)
        except OSError as problem:
            raise Trouble(f"{file.name} couldn't be copied: {problem.strerror or problem}.") from problem
        finally:
            part.unlink(missing_ok=True)
        self._keep(card)
        return path

    def change(self, card: ModelCard) -> None:
        """Another description of the same file."""
        old = self.own().get(card.id)
        if old is None:
            raise Trouble(f'You have added no model "{card.id}".')
        if old.file != card.file:
            raise Trouble("Another file is another model.", "Add it with a name of its own.")
        self._keep(card)

    def remove(self, name: str) -> None:
        """Delete its file, and its card if the user has added it. Nothing else in the folder."""
        card = self.all().get(name)
        if card is None:
            raise Trouble(f'There is no model "{name}".')
        path = self.path_of(card)
        try:
            path.unlink(missing_ok=True)  # first, because it fails on Windows while a run uses the model
            path.with_name(CARD).unlink(missing_ok=True)
        except OSError as problem:
            raise Trouble(
                f"{card.name} couldn't be removed: {problem.strerror or problem}.",
                "A node may be using it. Try again in a minute.",
            ) from problem
        if path.parent.is_dir() and not any(path.parent.iterdir()):
            path.parent.rmdir()

    def free_name(self, name: str) -> str:
        """This id, or with a number if another model has it."""
        used, new, number = self.all(), name, 2
        while new in used:
            new, number = f"{name[:56]}-{number}", number + 1
        return new

    def refuse_same_name(self, card: ModelCard) -> None:
        old = self.all().get(card.id)
        if old and old.file.sha256 != card.file.sha256:
            raise SameName(f'There is already another model called "{card.id}".', "Choose another name.")

    def _keep(self, card: ModelCard) -> None:
        if card.id in self.known:  # its card is part of the package
            return
        path = self.path_of(card).with_name(CARD)
        part = path.with_name(f"{CARD}.part")
        part.write_text(card.model_dump_json(indent=2, exclude_defaults=True) + "\n", encoding="utf-8", newline="\n")
        part.replace(path)


def used(workflow: Workflow, packs: Packs, models: Models) -> dict[str, ModelCard]:
    """The card of every model that a node of this workflow names, also if the node doesn't run."""
    saved, cards = workflow.requires.models, {}
    for use in workflow.nodes.values():
        found = packs.find(use.type)
        if found is None:  # its pack isn't installed, so nobody knows which settings are models
            names = [value for value in use.params.values() if isinstance(value, str) and value in saved]
        else:
            chosen = [use.params.get(port.name) for port in found[1].inputs if port.models]
            names = [value for value in chosen if isinstance(value, str)]
        for name in names:
            if name not in cards and (model := models.look_up(name, saved.get(name))):
                cards[name] = model.card
    return cards
