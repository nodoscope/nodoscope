"""From a Python function to the description that the editor shows."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Literal, NamedTuple

import pytest

from nodoscope_sdk import (
    Advanced,
    Choices,
    Classes,
    Collection,
    Column,
    Context,
    Draw,
    Expand,
    File,
    Image,
    Label,
    Labels,
    Model,
    Models,
    Number,
    Objects,
    OnCard,
    Picker,
    Several,
    Slider,
    Story,
    Table,
    Text,
    node,
)
from nodoscope_sdk.inspect import BadNode, catalog, describe


def make(function, **changes):
    return node(**{"id": "test.a", "version": "1.0.0", "name": "A", "category": "Test", **changes})(function)


class Split(NamedTuple):
    good: Objects
    bad: Annotated[Objects, Label("Left out")]


def test_everything_a_node_can_say() -> None:
    def full(
        ctx: Context,
        objects: Objects,
        images: Collection[Image],
        files: Annotated[File, Picker(".TIF", many=True)],
        labels: Labels | None = None,
        sigma: Annotated[float, Slider(0, 20, 0.1, unit="px"), Label("Smoothing")] = 1,
        most: Annotated[int | None, Number(min=0), Advanced] = None,
        method: Annotated[Literal["otsu", "li"], Choices(li="Li")] = "otsu",
        column: Annotated[str, Column("objects")] = "area_px",
        columns: Annotated[list[str], Column("objects", numbers=True)] = (),
        note: Annotated[str, Text(lines=4)] = "",
        strict: bool = True,
    ) -> Split:
        """Sort objects.

        A second paragraph.

        Args:
            objects: What to sort.
            sigma: How much to smooth. Zero
                switches it off.
        """

    found = describe(make(full, device="gpu", saves=True, cite=("10.1/x",)))
    assert found["help"] == "Sort objects.\n\nA second paragraph."
    assert (found["device"], found["saves"], found["cite"]) == ("gpu", True, ["10.1/x"])
    inputs = {i["name"]: i for i in found["inputs"]}
    assert list(inputs) == ["objects", "images", "files", "labels"]
    assert inputs["objects"]["help"] == "What to sort."
    assert (inputs["images"]["all"], inputs["objects"]["all"]) == (True, False)
    assert inputs["files"]["picker"] == {"endings": [".tif"], "many": True}
    assert (inputs["labels"]["optional"], inputs["objects"]["optional"]) == (True, False)
    params = {p["name"]: p for p in found["params"]}
    assert params["sigma"]["label"] == "Smoothing" and params["sigma"]["default"] == 1.0
    assert (params["sigma"]["max"], params["sigma"]["unit"], params["sigma"]["slider"]) == (20, "px", True)
    assert params["sigma"]["help"] == "How much to smooth. Zero switches it off."
    assert params["most"]["optional"] and params["most"]["advanced"] and params["most"]["kind"] == "whole"
    assert params["method"]["choices"] == [{"value": "otsu", "label": "Otsu"}, {"value": "li", "label": "Li"}]
    assert [params[name]["kind"] for name in ("column", "columns")] == ["column", "columns"]
    assert [params[name]["of"] for name in ("column", "columns")] == ["objects", "objects"]
    assert [params[name]["numbers"] for name in ("column", "columns")] == [False, True]
    assert (params["note"]["kind"], params["note"]["lines"], params["strict"]["kind"]) == ("text", 4, "switch")
    assert [(o["name"], o["label"], o["type"]) for o in found["outputs"]] == [
        ("good", "Good", "Objects"),
        ("bad", "Left out", "Objects"),
    ]


def test_a_setting_without_a_default_has_to_be_set_by_the_user() -> None:
    def scale(ctx: Context, image: Image, width: float, unit: Literal["um", "cm"], half: float | None = None) -> Image:
        """Help."""

    params = describe(make(scale))["params"]
    assert [(param["default"], param["optional"]) for param in params] == [(None, False), (None, False), (None, True)]


def test_what_the_user_draws() -> None:
    def cut(ctx: Context, image: Image, areas: Annotated[list, Draw("areas", on="image")]) -> Image:
        """Help."""

    (setting,) = describe(make(cut))["params"]
    assert (setting["kind"], setting["of"], setting["default"]) == ("areas", "image", None)


def test_a_model_and_what_it_can_find() -> None:
    def find(
        ctx: Context,
        image: Image,
        model: Annotated[Model, Models("detect")],
        kinds: Annotated[list[str], Classes("model")] = (),
        score: Annotated[float | None, OnCard("model", "score")] = None,
        other: Model | None = None,
    ) -> Objects:
        """Help."""

    found = describe(make(find))
    assert [port["models"] for port in found["inputs"]] == [[], ["detect"], []]
    assert [port["picker"] for port in found["inputs"]] == [None, None, None]
    kinds, score = found["params"]
    assert (kinds["kind"], kinds["of"], kinds["default"]) == ("classes", "model", [])
    assert (score["kind"], score["of"], score["usual"], score["default"]) == ("number", "model", "score", None)


def test_several_wires_the_story_and_the_methods() -> None:
    def report(
        ctx: Context,
        how: Story,
        tables: Several[Table],
        pictures: Annotated[Several[File], Label("Charts")] | None = None,
        model: Annotated[Model, Models("detect")] | None = None,
        method: Literal["a", "b"] = "a",
        size: float | None = None,
    ) -> File:
        """All of it on one page."""

    texts = ("[method=a] [!pictures] It was {method}.", "{count} times with {model} of {size}.")
    found = describe(make(report, method=texts, cite=("[method!=b] 10.1/x",)))
    assert found["story"] is True and found["method"] == list(texts) and found["cite"] == ["[method!=b] 10.1/x"]
    assert [param["name"] for param in found["params"]] == ["method", "size"]
    tables, pictures, _ = found["inputs"]
    assert (tables["several"], tables["all"], tables["optional"], tables["type"]) == (True, True, False, "Table")
    assert (pictures["several"], pictures["optional"], pictures["label"]) == (True, True, "Charts")
    assert describe(make(simple))["story"] is False

    for text, message in (
        ("[size=1] [mode=a] Text.", "depends on 'mode', but there is no such setting or input"),
        ("[method=c] Text.", "depends on the choice 'c', which 'method' doesn't have"),
        ("Of {weight}.", "shows 'weight', but there is no such setting"),
        ("Of {tables}.", "shows 'tables', but there is no such setting"),
    ):
        with pytest.raises(BadNode) as error:
            describe(make(report, method=(text,)))
        assert message in str(error.value)


def test_what_depends_on_the_number_of_items() -> None:
    def stitch(ctx: Context, photos: Collection[Image], marks: File | None = None) -> Image:
        """One map."""

    found = describe(make(stitch, method=("The {photos} photos.",), program="[photos!=1] [!marks] opendronemap"))
    assert (found["program"], found["program_when"]) == ("opendronemap", "[photos!=1] [!marks]")
    found = describe(make(stitch, program="opendronemap"))
    assert (found["program"], found["program_when"]) == ("opendronemap", "")
    assert (describe(make(stitch))["program"], describe(make(stitch))["program_when"]) == (None, "")
    with pytest.raises(BadNode, match="shows 'marks', but there is no such setting"):
        describe(make(stitch, method=("With {marks}.",)))
    with pytest.raises(BadNode, match="depends on 'maps', but there is no such setting or input"):
        describe(make(stitch, program="[maps] opendronemap"))
    for wrong in ("[photos=1] calculator", "[photos=1]", "calculator"):
        with pytest.raises(ValueError, match="Nodoscope doesn't know the program"):
            make(stitch, program=wrong)


def test_a_single_output_is_named_after_its_type() -> None:
    def one(ctx: Context, image: Image) -> Labels:
        """Help."""

    def many(ctx: Context, image: Image) -> Expand[Image]:
        """Help."""

    assert describe(make(one))["outputs"] == [{"name": "labels", "label": "Labels", "type": "Labels", "expands": False}]
    assert describe(make(many))["outputs"][0]["expands"] is True


def simple(ctx: Context, image: Image) -> Image:
    """Help."""


def no_docstring(ctx: Context, image: Image) -> Image: ...


def no_context(image: Image) -> Image:
    """Help."""


def odd_type(ctx: Context, image: Image, size: tuple = ()) -> Image:
    """Help."""


def wrong_default(ctx: Context, image: Image, size: int = 1.5) -> Image:
    """Help."""


def wrong_choice(ctx: Context, image: Image, method: Literal["a", "b"] = "c") -> Image:
    """Help."""


def no_result(ctx: Context, image: Image) -> None:
    """Help."""


def odd_result(ctx: Context, image: Image) -> int:
    """Help."""


def wrong_column(ctx: Context, table: Table, column: Annotated[str, Column("rows")] = "a") -> Table:
    """Help."""


def drawn_on_a_table(ctx: Context, table: Table, areas: Annotated[list, Draw("areas", on="table")]) -> Table:
    """Help."""


def picked_model(ctx: Context, model: Annotated[Model, Picker(".onnx")]) -> Objects:
    """Help."""


def model_that_is_none(ctx: Context, file: Annotated[File, Models("detect")]) -> Objects:
    """Help."""


def all_models(ctx: Context, models: Annotated[Collection[Model], Models("detect")]) -> Objects:
    """Help."""


def makes_a_model(ctx: Context, image: Image) -> Model:
    """Help."""


def classes_of_an_image(ctx: Context, image: Image, kinds: Annotated[list[str], Classes("image")] = ()) -> Objects:
    """Help."""


def score_of_an_image(
    ctx: Context, image: Image, score: Annotated[float | None, OnCard("image", "score")] = None
) -> Objects:
    """Help."""


def score_with_a_default(
    ctx: Context, model: Model, score: Annotated[float | None, OnCard("model", "score")] = 0.5
) -> Objects:
    """Help."""


def files_for_several(ctx: Context, files: Annotated[Several[File], Picker(".csv")]) -> Table:
    """Help."""


def column_of_several(ctx: Context, tables: Several[Table], column: Annotated[str, Column("tables")] = "a") -> Table:
    """Help."""


def unknown_argument(ctx: Context, image: Image) -> Image:
    """Help.

    Args:
        picture: A name that changed.
    """


@pytest.mark.parametrize(
    ("function", "message"),
    [
        (no_docstring, "needs a docstring"),
        (no_context, "first argument should be `ctx: Context`"),
        (odd_type, "'size' has the type"),
        (wrong_default, "should be of type int"),
        (wrong_choice, "isn't one of its choices"),
        (no_result, "needs a return type"),
        (odd_result, "'result' has the type"),
        (wrong_column, "refers to the input 'rows'"),
        (drawn_on_a_table, "'areas' is drawn on 'table', so that should be an Image"),
        (picked_model, "'model' is a model, so it needs Models(...) and not Picker(...)"),
        (model_that_is_none, "'file' has Models(...), so it should be one Model"),
        (all_models, "'models' has Models(...), so it should be one Model"),
        (makes_a_model, "Nodes can use models, but not make them yet"),
        (classes_of_an_image, "'kinds' belongs to 'image', so that should be a Model"),
        (score_of_an_image, "'score' belongs to 'image', so that should be a Model"),
        (score_with_a_default, "'score' is on a card, so it should be a number that is empty at the beginning"),
        (files_for_several, "'files' gets several wires, so nobody can choose files for it"),
        (column_of_several, "'column' belongs to 'tables', but that gets several wires"),
        (unknown_argument, "describes picture"),
    ],
)
def test_mistakes_are_explained(function, message: str) -> None:
    with pytest.raises(BadNode, match=r"test\.a: ") as error:
        describe(make(function))
    assert message in str(error.value)


def test_a_node_learns_from_its_inputs() -> None:
    def fit(ctx: Context, objects: Objects, by_hand: Table | None = None, size: int = 1) -> Objects:
        """Help."""
        return objects

    assert describe(make(fit, learns=("by_hand",)))["learns"] == ["by_hand"] and describe(make(fit))["learns"] == []
    for name in ("size", "marks"):  # a setting, and something that isn't there
        with pytest.raises(BadNode, match=f"it learns from '{name}', but there is no such input"):
            describe(make(fit, learns=(name,)))


@pytest.mark.parametrize("change", [{"id": "Threshold"}, {"version": "1"}, {"device": "tpu"}])
def test_bad_basics(change: dict) -> None:
    with pytest.raises(ValueError):
        make(no_docstring, **change)


# --- a whole pack ---

NODE = '''
from nodoscope_sdk import Context, Image, node
from {source} import {name}

@node(id="mypack.{id}", version="1.0.0", name="{id}", category="Test")
def {id}(ctx: Context, image: Image) -> Image:
    """Help."""
    return image
'''


@pytest.fixture
def pack(tmp_path: Path) -> Path:
    folder = tmp_path / "mypack"
    (folder / "deep").mkdir(parents=True)
    files = {
        "__init__.py": "",
        "helpers.py": "import json\nimport PIL\nfrom .constants import ONE\ntwo = ONE + 1\n",
        "constants.py": "ONE = 1\n",
        "alone.py": NODE.format(source="os", name="sep", id="alone"),
        "helped.py": NODE.format(source="mypack.helpers", name="two", id="helped"),
        "deep/__init__.py": "",
        "deep/relative.py": NODE.format(source="..constants", name="ONE", id="relative"),
    }
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return tmp_path


def codes(pack: Path) -> dict[str, str]:
    """In a new process, as the app does it."""
    command = [sys.executable, "-m", "nodoscope_sdk.inspect", "mypack", "--out", "nodes.json"]
    subprocess.run(command, cwd=pack, check=True, capture_output=True)
    found = json.loads((pack / "nodes.json").read_text(encoding="utf-8"))
    assert (found["pack"], found["protocol"], found["uses"]) == ("mypack", 1, ["pillow"])
    return {entry["id"]: entry["code"] for entry in found["nodes"]}


def test_the_code_hash_follows_what_a_node_uses(pack: Path) -> None:
    before = codes(pack)
    assert set(before) == {"mypack.alone", "mypack.helped", "mypack.relative"}
    (pack / "mypack" / "constants.py").write_text("ONE = 1  # changed\n", encoding="utf-8")
    after = codes(pack)
    assert after["mypack.alone"] == before["mypack.alone"]  # doesn't use it, so its results stay valid
    assert after["mypack.helped"] != before["mypack.helped"]  # through helpers.py
    assert after["mypack.relative"] != before["mypack.relative"]


def test_line_endings_dont_matter(pack: Path) -> None:
    before = codes(pack)
    for path in pack.rglob("*.py"):
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert codes(pack) == before


def test_a_bad_pack_is_explained_without_a_traceback(pack: Path) -> None:
    text = NODE.format(source="os", name="sep", id="alone").replace('"""Help."""', "")
    (pack / "mypack" / "alone.py").write_text(text, encoding="utf-8")
    command = [sys.executable, "-m", "nodoscope_sdk.inspect", "mypack"]
    done = subprocess.run(command, cwd=pack, capture_output=True, text=True)
    assert done.returncode == 1 and "mypack.alone: needs a docstring" in done.stderr
    assert "Traceback" not in done.stderr


def test_ids_belong_to_their_pack(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "otherpack.py").write_text(NODE.format(source="os", name="sep", id="alone"), encoding="utf-8")
    monkeypatch.syspath_prepend(tmp_path)
    with pytest.raises(BadNode, match="ids that start with 'otherpack'"):
        catalog("otherpack")
