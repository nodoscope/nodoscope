"""Models: where they are kept, which one a workflow means, and that nobody gets results from another one."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import pytest

from nodoscope.contracts import ModelCard, Requires, Workflow, read_workflow, write_workflow
from nodoscope.engine import Engine
from nodoscope.engine.models import CARD, Models, SameName, used
from nodoscope.engine.results import save
from nodoscope.errors import Trouble

from .tools import card, execute, flow, local_engine, numbers, states, values

WHEAT = card()


def write(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


@pytest.fixture
def models(tmp_path: Path) -> Models:
    return Models(tmp_path / "models", known={"known": card("known", b"7", file=linked("known", b"7"))})


def linked(name: str, content: bytes) -> dict[str, Any]:
    """A file that can be downloaded."""
    return card(name, content).file.model_dump() | {"url": f"https://example.org/{name}.onnx"}


def add(models: Models, tmp_path: Path, name: str = "wheat", content: bytes = b"100", **more: Any) -> ModelCard:
    new = card(name, content, **more)
    models.add(new, write(tmp_path / "given" / "x.onnx", content))
    return new


# --- keeping them ---


def test_the_cards_that_come_with_nodoscope(tmp_path: Path) -> None:
    models = Models(tmp_path)
    assert "dfine-s" in models.known
    for name, each in models.known.items():
        assert each.id == name and each.file.url and each.licence and each.page and each.about, name
        assert each.commercial != "unclear" or each.licence_note, name
        assert not models.is_here(each), name


def test_a_model_of_the_user_is_copied(models: Models, tmp_path: Path) -> None:
    seen: list[int] = []
    given = write(tmp_path / "given" / "x.onnx", b"100")
    path = models.add(WHEAT, given, seen.append)
    assert path.read_bytes() == b"100" and seen == [3] and list(models.all()) == ["known", "wheat"]
    given.unlink()
    again = Models(models.folder, known={})  # as after the next start
    assert again.own() == {"wheat": WHEAT} and again.is_here(WHEAT)
    assert sorted(file.name for file in path.parent.iterdir()) == [CARD, "wheat.onnx"]  # nothing is left over


def test_another_file_isnt_accepted(models: Models, tmp_path: Path) -> None:
    with pytest.raises(Trouble, match=r"x.onnx isn't the file of Wheat\."):
        models.add(WHEAT, write(tmp_path / "x.onnx", b"101"))
    assert models.own() == {} and not list(models.folder.rglob("*.*"))
    with pytest.raises(Trouble, match="couldn't be copied"):
        models.add(WHEAT, tmp_path / "gone.onnx")


def test_a_name_means_one_file(models: Models, tmp_path: Path) -> None:
    add(models, tmp_path)
    for name in ("wheat", "known"):
        with pytest.raises(SameName, match=f'already another model called "{name}"'):
            add(models, tmp_path, name, b"5")
    changed = card(score=0.2)
    models.change(changed)
    assert models.own()["wheat"].score == 0.2
    with pytest.raises(Trouble, match="Another file is another model"):
        models.change(card(content=b"5"))
    with pytest.raises(Trouble, match='added no model "known"'):
        models.change(models.known["known"])


def test_a_damaged_card_is_left_out(models: Models, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    add(models, tmp_path)
    add(models, tmp_path, "moved", b"1")
    folder = models.folder / "own"
    write(folder / "broken" / CARD, b"{")
    shutil.move(folder / "moved", folder / "elsewhere")
    assert list(models.own()) == ["wheat"] and list(models.own()) == ["wheat"]
    assert len(caplog.records) == 2 and 'This is the card of "moved".' in caplog.text  # each of them once


def test_somebody_else_asks_while_a_card_is_read(
    models: Models, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server answers several questions at the same time, and none of them may miss a model."""
    add(models, tmp_path)
    fresh, read, others = Models(models.folder, known={}), ModelCard.model_validate_json, []

    def slowly(content: bytes) -> ModelCard:
        monkeypatch.setattr(ModelCard, "model_validate_json", read)
        others.append(list(fresh.own()))
        return read(content)

    monkeypatch.setattr(ModelCard, "model_validate_json", slowly)
    assert list(fresh.own()) == ["wheat"] and others == [["wheat"]]


def test_download(models: Models, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    def fetch(url: str, path: Path, sha256: str, size: int, progress: Any) -> Path:
        asked.append((url, sha256, size))
        return write(path, b"7")

    monkeypatch.setattr("nodoscope.engine.models.fetch", fetch)
    known = models.known["known"]
    models.get(known)
    assert asked == [("https://example.org/known.onnx", known.file.sha256, 1)] and models.is_here(known)
    assert models.own() == {}  # its card is part of the package
    stranger = card("oats", b"7", file=linked("oats", b"7"))  # comes with somebody's workflow
    models.get(stranger)
    assert models.own() == {"oats": stranger}
    with pytest.raises(Trouble, match=r"Wheat can't be downloaded\."):
        models.get(WHEAT)


def test_removing_leaves_everything_else(models: Models, tmp_path: Path) -> None:
    add(models, tmp_path)
    folder = models.folder / "own" / "wheat"
    write(folder / "notes.txt", b"mine")
    models.remove("wheat")
    assert [file.name for file in folder.iterdir()] == ["notes.txt"] and models.own() == {}
    add(models, tmp_path, "oats", b"5")
    models.remove("oats")
    assert not (models.folder / "own" / "oats").exists()
    with pytest.raises(Trouble, match='no model "oats"'):
        models.remove("oats")
    write(models.path_of(models.known["known"]), b"7")
    models.remove("known")
    assert "known" in models.all() and not models.is_here(models.known["known"])


# --- which one a workflow means ---


def test_which_model_is_meant(models: Models, tmp_path: Path) -> None:
    assert models.look_up("wheat") is None
    assert models.look_up("wheat", WHEAT) == (WHEAT, None, False)  # known only from the workflow
    add(models, tmp_path)
    place = models.path_of(WHEAT)
    assert models.look_up("wheat") == models.look_up("wheat", WHEAT) == (WHEAT, place, False)
    assert models.look_up("wheat", card(score=0.2)) == (WHEAT, place, True)  # the one that is here counts
    assert models.look_up("wheat", card(about="Older words.")) == (WHEAT, place, False)
    theirs = card("grain", score=0.2)
    assert models.look_up("grain", theirs) == (theirs, place, False)  # the same file under another name
    other = card(content=b"5")
    assert models.look_up("wheat", other) == (other, None, False)  # the same name for another file


def test_a_name_that_nodoscope_uses_later(tmp_path: Path) -> None:
    """The user's own file stays where it is, and old workflows still find it."""
    before = Models(tmp_path / "models", known={})
    mine = add(before, tmp_path)
    after = Models(before.folder, known={"wheat": card(content=b"5")})
    assert after.own() == {} and after.path_of(after.known["wheat"]) != before.path_of(mine)
    assert after.look_up("wheat", mine) == (mine, before.path_of(mine), False)


# --- in a workflow ---


@pytest.fixture
def engine(tmp_path: Path, models: Models) -> Any:
    numbers(tmp_path / "in", a=1, b=2)
    with local_engine(tmp_path / "home") as engine:
        engine.models = models
        yield engine


def using(name: str | None = "wheat", *saved: ModelCard, **settings: Any) -> Workflow:
    chosen = {"model": name} if name else {}
    workflow = flow({"load": ("load", {"file": "in"}), "find": ("recognise", chosen | settings)},
                    "load.table > find.table")  # fmt: skip
    return workflow.model_copy(update={"requires": Requires(models={each.id: each for each in saved})})


def problems(engine: Engine, workflow: Workflow, folder: Path) -> list[tuple[str, str, str]]:
    return [(each.code, each.message, each.hint) for each in engine.check(workflow, folder).problems]


def test_a_node_gets_the_model(engine: Engine, tmp_path: Path) -> None:
    add(engine.models, tmp_path)
    assert values(execute(engine, using(), tmp_path), "find") == {"a": 103, "b": 203}
    assert values(execute(engine, using(kinds=["leaf"]), tmp_path), "find") == {"a": 101, "b": 201}
    assert set(states(execute(engine, using(), tmp_path)).values()) == {"cached"}


def test_only_what_matters_repeats_the_work(engine: Engine, tmp_path: Path) -> None:
    add(engine.models, tmp_path)
    execute(engine, using(), tmp_path)
    engine.models.change(card(about="New words.", licence="MIT"))
    assert set(states(execute(engine, using(), tmp_path)).values()) == {"cached"}
    engine.models.change(card(score=0.2))
    assert states(execute(engine, using(), tmp_path)) == {"load": "cached", "find": "done"}


@pytest.mark.parametrize(
    ("workflow", "found"),
    [
        (using(None), ("no_model", "Recognise: no model is chosen.", "Choose one on the node.")),
        (
            using("oats"),
            (
                "unknown_model",
                'Recognise: there is no model "oats" on this computer.',
                "Choose another one on the node.",
            ),
        ),
        (
            using("known"),
            (
                "missing_model",
                "Recognise: the model Known isn't on this computer yet.",
                "Get it with: nodoscope model known",
            ),
        ),
        (
            using("wheat", WHEAT),
            (
                "missing_model",
                "Recognise: the model Wheat isn't on this computer yet.",
                "Ask whoever gave you this workflow for wheat.onnx, and add it.",
            ),
        ),
    ],
)
def test_problems(engine: Engine, tmp_path: Path, workflow: Workflow, found: tuple[str, str, str]) -> None:
    assert problems(engine, workflow, tmp_path) == [found]


def test_more_problems(engine: Engine, tmp_path: Path) -> None:
    add(engine.models, tmp_path)
    pixels = {"task": "segment", "output": {"layout": "pixels", "scores": "scores"}}
    add(engine.models, tmp_path, "cover", b"3", **pixels)
    ((code, message, hint),) = problems(engine, using("cover"), tmp_path)
    assert code == "wrong_model" and "Recognise can't use Cover, because this model says of every pixel" in message
    assert hint == "Choose a model that finds objects."
    ((code, message, hint),) = problems(engine, using(kinds=["leaf", "root"]), tmp_path)
    assert code == "bad_setting" and message == 'Recognise: Wheat doesn\'t know "root".'
    assert hint == "It knows head, leaf."
    ((code, message, _),) = problems(engine, using("wheat", card(score=0.2)), tmp_path)
    assert code == "other_model" and "The description of the model Wheat has changed" in message
    assert values(execute(engine, using("wheat", card(score=0.2)), tmp_path), "find") == {"a": 103, "b": 203}


def test_a_damaged_file_isnt_used(engine: Engine, tmp_path: Path) -> None:
    add(engine.models, tmp_path)
    engine.models.path_of(WHEAT).write_bytes(b"999")  # of the same size
    run = execute(engine, using(), tmp_path)
    assert run.state == "failed"
    task = run.nodes["find"].tasks["a"]
    assert task.message == "The file of the model Wheat is damaged, so it isn't used."
    assert task.hint == "Remove the model, and get it again."


def test_the_workflow_takes_the_card_along(engine: Engine, tmp_path: Path) -> None:
    """Somebody else needs only the file."""
    home = str(Path.home() / "secret")
    add(engine.models, tmp_path, about=f"Trained with {home}/photos.csv")
    run = execute(engine, using(), tmp_path)
    record = save(run, tmp_path / "out")
    assert [file.node for file in record.inputs] == ["load", "load"]
    shared = record.workflow.requires.models["wheat"]
    assert shared.about == "Trained with photos.csv" and shared.fingerprint == WHEAT.fingerprint
    assert "secret" not in (tmp_path / "out" / "run.json").read_text(encoding="utf-8")

    theirs = read_workflow(write_workflow(record.workflow))
    theirs = theirs.model_copy(update={"nodes": theirs.nodes | {"load": using().nodes["load"]}})
    with local_engine(tmp_path / "their home") as other:
        checked = other.check(theirs, tmp_path)
        assert checked.missing_models == ["wheat"] and checked.models == {"wheat": shared}
        other.models.add(checked.models["wheat"], write(tmp_path / "mail" / "attachment.onnx", b"100"))
        assert values(execute(other, theirs, tmp_path), "find") == {"a": 103, "b": 203}


def test_cards_are_kept_for_nodes_that_dont_run(engine: Engine, tmp_path: Path) -> None:
    oats = card("oats", b"5")
    muted = using("oats", oats, WHEAT)
    nodes = muted.nodes | {"find": muted.nodes["find"].model_copy(update={"mode": "mute"})}
    muted = muted.model_copy(update={"nodes": nodes})
    assert used(muted, engine.packs, engine.models) == {"oats": oats}  # nobody uses the other one any more
    assert engine.check(muted, tmp_path).missing_models == []
    text = write_workflow(muted).replace("fake_pack.recognise", "other.recognise")
    assert used(read_workflow(text), engine.packs, engine.models) == {"oats": oats}


def test_the_content_decides(models: Models, tmp_path: Path) -> None:
    assert WHEAT.file.sha256 == hashlib.sha256(b"100").hexdigest()
    add(models, tmp_path)
    models.path_of(WHEAT).write_bytes(b"1000")
    assert not models.is_here(WHEAT) and models.look_up("wheat") == (WHEAT, None, False)
