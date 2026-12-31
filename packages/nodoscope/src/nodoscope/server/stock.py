"""Sample data, models and programs: what a workflow may need, whether it is there, and how it gets here."""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
from asyncio import to_thread
from collections.abc import Callable
from pathlib import Path

import psutil

from nodoscope import programs
from nodoscope.contracts import Artifact, ModelCard
from nodoscope.contracts.api import (
    AddModel,
    LookAtModel,
    ModelDraft,
    ModelGone,
    ModelInfo,
    ModelNews,
    ModelTrial,
    ProgramInfo,
    ProgramNews,
    SampleInfo,
    SampleNews,
    TryModel,
)
from nodoscope.contracts.base import ProgramName
from nodoscope.engine import Engine
from nodoscope.engine.awake import awake
from nodoscope.engine.samples import SAMPLES, get, is_there
from nodoscope.errors import Trouble
from nodoscope.server.errors import Gone
from nodoscope.server.folders import whole_path
from nodoscope.server.hub import Hub
from nodoscope.view.client import Stopped, View

TELL_EVERY = 0.2  # seconds between two messages about a download
SPARE = 1.2  # how much more memory should be free than a model needs

log = logging.getLogger("nodoscope.server")


class Loads[Info: (SampleInfo, ModelInfo, ProgramInfo)]:
    """What is on its way to this computer. Each of them has a thread of its own."""

    def __init__(self, tell: Callable[[Info], None]) -> None:
        self._tell, self._lock = tell, threading.RLock()
        self._infos: dict[str, Info] = {}

    def get(self, name: str) -> Info | None:
        """While it is loading, and after it has failed."""
        return self.all().get(name)

    def all(self) -> dict[str, Info]:
        with self._lock:
            return dict(self._infos)

    @property
    def busy(self) -> bool:
        return any(info.state == "loading" for info in self.all().values())

    def start(self, name: str, now: Callable[[], Info], work: Callable[[Callable[..., None]], object]) -> Info:
        """`now` says how it is without a download. `work` gets it, and says how many bytes are there, or more."""
        with self._lock:
            info = self._infos.get(name) or now()
            if info.state in ("here", "loading"):  # a second click changes nothing
                return info
            info = self._infos[name] = info.model_copy(update={"state": "loading", "message": ""})
        self._tell(info)  # before the thread can say that it has finished
        threading.Thread(target=self._work, args=(name, now, work), name=f"load-{name}", daemon=True).start()
        return info

    def forget(self, name: str) -> None:
        """A failure that nobody needs any more."""
        with self._lock:
            if name in self._infos and self._infos[name].state == "failed":
                del self._infos[name]

    def _work(self, name: str, now: Callable[[], Info], work: Callable[[Callable[..., None]], object]) -> None:
        told = 0.0

        def change(**changes: object) -> None:
            with self._lock:
                info = self._infos[name] = self._infos[name].model_copy(update=changes)
            self._tell(info)

        def progress(done: int | None = None, **more: object) -> None:
            nonlocal told
            if more or time.monotonic() - told > TELL_EVERY:
                told = time.monotonic()
                change(**({} if done is None else {"done": done}), **more)

        try:
            with awake():
                work(progress)
        except Trouble as problem:
            change(state="failed", message=" ".join(filter(None, (problem.message, problem.hint))))
        except Exception as problem:
            log.exception("%s couldn't be loaded", name)
            change(state="failed", message=f"It couldn't be loaded: {type(problem).__name__}: {problem}")
        else:
            with self._lock:
                del self._infos[name]
            self._tell(now())


class Stock:
    def __init__(self, engine: Engine, hub: Hub, view: View, incoming: Path) -> None:
        self._engine, self._hub, self._view, self._incoming = engine, hub, view, incoming
        self._samples: Loads[SampleInfo] = Loads(lambda info: hub.tell(SampleNews(sample=info)))
        self._models: Loads[ModelInfo] = Loads(lambda info: hub.tell(ModelNews(model=info)))
        self._programs: Loads[ProgramInfo] = Loads(lambda info: hub.tell(ProgramNews(program=info)))

    @property
    def busy(self) -> bool:
        """Is something on its way to this computer?"""
        return self._samples.busy or self._models.busy or self._programs.busy

    # --- sample data ---

    def samples(self) -> list[SampleInfo]:
        return [self.sample(name) for name in SAMPLES]

    def sample(self, name: str) -> SampleInfo:
        if name not in SAMPLES:
            raise Gone(f'There is no sample data "{name}".')
        return self._samples.get(name) or self._sample(name)

    def _sample(self, name: str) -> SampleInfo:
        about, here = SAMPLES[name], is_there(name, self._engine.samples)
        return SampleInfo(
            id=name, title=about.title, about=about.about, page=about.page, licence=about.licence, cite=about.cite,
            bytes=about.size, state="here" if here else "missing", done=about.size if here else 0,
        )  # fmt: skip

    def get_sample(self, name: str) -> SampleInfo:
        """Start a download, or say how far it is."""
        self.sample(name)
        folder = self._engine.samples
        return self._samples.start(
            name, lambda: self._sample(name), lambda say: get(name, folder, lambda done, total: say(done))
        )

    # --- programs ---

    def program(self, name: ProgramName) -> ProgramInfo:
        """Whether it is running now. It can start or stop at any time without Nodoscope."""
        last = self._programs.get(name)
        if last and last.state == "loading":
            return last
        now = programs.look()
        if last and now.state == "missing":  # why it couldn't be started
            return last
        self._programs.forget(name)
        return now

    def start_program(self, name: ProgramName) -> ProgramInfo:
        return self._programs.start(name, programs.look, programs.start)

    # --- models ---

    def models(self) -> list[ModelInfo]:
        """Also those of somebody's workflow that are on their way."""
        coming = self._models.all()  # first, because one that arrives in the meantime would be missing otherwise
        here = {name: self._model(card) for name, card in self._engine.models.all().items()}
        return list((here | coming).values())

    def _model(self, card: ModelCard) -> ModelInfo:
        models = self._engine.models
        here = models.is_here(card)
        fits = None if card.memory_mb is None else psutil.virtual_memory().available > SPARE * card.memory_mb * 1e6
        return ModelInfo(
            card=card, own=card.id not in models.known, state="here" if here else "missing",
            done=card.file.bytes if here else 0, fits=fits,
        )  # fmt: skip

    def _card(self, name: str) -> ModelCard:
        card = self._engine.models.all().get(name)
        if card is None:
            raise Gone(f'There is no model "{name}".')
        return card

    def get_model(self, card: ModelCard | str) -> ModelInfo:
        """Start a download, or say how far it is."""
        if isinstance(card, str):
            card = self._card(card)
        models = self._engine.models
        models.refuse_same_name(card)
        return self._models.start(card.id, lambda: self._model(card), lambda say: models.get(card, say))

    def add_model(self, request: AddModel) -> ModelInfo:
        """From a file of the user, or from where its card says."""
        if request.path is None:
            return self.get_model(request.card)
        file = self._whole_path(request.path)
        self._engine.models.add(request.card, file)
        if file.is_relative_to(self._incoming):  # it came through the page, or it was joined from two files
            folder = self._incoming / file.relative_to(self._incoming).parts[0]
            shutil.rmtree(folder, ignore_errors=True)
        return self._changed(request.card)

    def change_model(self, name: str, card: ModelCard) -> ModelInfo:
        if card.id != name:
            raise Trouble("A model keeps its name.", "Add it again with another one.")
        self._engine.models.change(card)
        return self._changed(card)

    def _changed(self, card: ModelCard) -> ModelInfo:
        self._models.forget(card.id)
        info = self._model(self._card(card.id))
        self._hub.tell(ModelNews(model=info))
        return info

    # --- a network that somebody brings ---

    async def look_at_model(self, request: LookAtModel) -> ModelDraft:
        """What the file says about itself, and guesses about the rest, unless somebody has described it before."""
        path = self._whole_path(request.path)
        if not await to_thread(path.is_file):
            raise Gone(f"{path} doesn't exist.")
        cards = [*(await to_thread(self._engine.models.all)).values(), *request.cards]
        about = {"cards": [card.model_dump(mode="json") for card in cards]}
        draft = ModelDraft.model_validate_json(
            await self._ask("look_at_model", path=str(path), folder=str(self._incoming / secrets.token_hex(8)), **about)
        )
        if draft.known:
            return draft
        name = await to_thread(self._engine.models.free_name, draft.card.id)
        return draft.model_copy(update={"card": draft.card.model_copy(update={"id": name})})

    async def try_model(self, request: TryModel, image: str | Artifact) -> ModelTrial:
        """What it finds in an image."""
        path = self._whole_path(request.path) if request.path else self._engine.models.path_of(request.card)
        about = {"card": request.card.model_dump(mode="json"), "search": request.search}
        about |= {"part": request.part, "place": request.place, "map_in_parts": request.map_in_parts}
        about["image"] = image if isinstance(image, str) else image.model_dump(mode="json")
        return ModelTrial.model_validate_json(await self._ask("try_model", path=str(path), **about))

    async def _ask(self, do: str, /, **about: object) -> bytes:
        """In the view process, because a damaged network can end the program that opens it."""
        try:
            return (await self._view.ask(do, **about))[1]
        except Stopped:
            raise Trouble(
                "The program that opens networks ended while it worked with this one.",
                "The file may be damaged, or the network needs more memory than there is.",
            ) from None

    def remove_model(self, name: str) -> None:
        card = self._card(name)
        self._engine.models.remove(name)
        self._models.forget(name)
        known = name in self._engine.models.known
        self._hub.tell(ModelNews(model=self._model(card)) if known else ModelGone(id=name))

    def _whole_path(self, path: str) -> Path:
        file = whole_path(path)
        self._engine.computers.check(file)
        return file
