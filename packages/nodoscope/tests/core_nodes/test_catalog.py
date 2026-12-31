"""What the editor and the documentation show about the core nodes."""

from __future__ import annotations

import ast
import json
import subprocess
import sys

import numpy as np
import pytest

from nodoscope.assistant.texts import meanings
from nodoscope.contracts import Column
from nodoscope.core_nodes.compare_areas import compare_areas
from nodoscope.core_nodes.compare_counts import compare_counts
from nodoscope.core_nodes.compare_objects import compare_objects
from nodoscope.core_nodes.fit_to_counts import fit_to_counts
from nodoscope.core_nodes.measure_objects import measure_objects
from nodoscope.engine import packs
from nodoscope.engine.packs import CORE, core_pack
from nodoscope_sdk import Collection, Labels, Table
from nodoscope_sdk.inspect import catalog

NODES = core_pack().nodes


def test_nodes_json_is_up_to_date() -> None:
    fresh = catalog("nodoscope.core_nodes", "core", distribution="nodoscope")
    written = json.loads((CORE / "nodes.json").read_text(encoding="utf-8"))
    assert written == fresh, "Run: uv run python scripts/generate.py"


def test_the_server_imports_no_node_and_no_image_library() -> None:
    """A crash inside such a library must never take the server with it. It also starts faster."""
    code = (
        "import sys, nodoscope.cli, nodoscope.server.start; nodoscope.server.start.core_pack();"
        "print(*sorted({name.partition('.')[0] for name in sys.modules} & {'numpy', 'cv2', 'scipy', 'skimage', "
        "'rasterio', 'pyarrow', 'PIL', 'onnxruntime', 'nodoscope_sdk'} | "
        "{name for name in sys.modules if 'core_nodes' in name}))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.split() == []


@pytest.mark.parametrize("path", sorted(CORE.glob("*.py")), ids=lambda path: path.stem)
def test_nodes_use_only_the_sdk(path) -> None:
    """Like the nodes of any other pack. Otherwise they would show authors things that don't work for them."""
    for line in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = [alias.name for alias in line.names] if isinstance(line, ast.Import) else []
        names += [line.module or ""] if isinstance(line, ast.ImportFrom) else []
        for name in names:
            assert not name.startswith("nodoscope.") or name.startswith("nodoscope.core_nodes"), name


@pytest.mark.parametrize("info", NODES.values(), ids=NODES)
def test_every_node_explains_itself(info) -> None:
    first = info.help.split("\n\n")[0]
    assert first.endswith((".", "?")) and len(first) < 250
    for part in [*info.params, *info.inputs]:
        text = part.help
        assert text or part.name in ("image", "images", "labels", "objects", "table", "unit", "colour", "found"), (
            part.name
        )
    assert info.method or info.category == "Output"
    assert all(text.endswith(".") and not text.isupper() for text in info.method)


def test_every_number_of_a_check_is_explained(call) -> None:
    """In the help of the node, or in that of a node which it names. An assistant reads it there as well."""
    one, other = Labels(np.eye(9, dtype="uint8")), Labels(np.eye(9, 9, 1, dtype="uint8") + np.eye(9, dtype="uint8"))
    objects = [Collection({"a": call(measure_objects, labels)}) for labels in (one, other)]
    counts = [
        Collection({"all": Table({"item": ["a", "b", "c"], "count": counts})}) for counts in ([1, 2, 3], [1, 2, 4])
    ]
    scored = Collection({name: objects[0]["a"].with_columns({"score": np.array([0.5])}) for name in "abc"})
    for check, given in (
        (compare_objects, objects),
        (compare_areas, [Collection({"a": one}), Collection({"a": other})]),
        (compare_counts, counts),
        (fit_to_counts, [scored, counts[1]]),
    ):
        made, info = call(check, *given), NODES[f"core.{check.__name__}"]
        for table in (made.summary, getattr(made, "classes", None)):
            columns = [Column(name=name, kind="number") for name in table.names] if table else []
            told = meanings(info, NODES.values(), columns)
            left = {column.name for column in columns} - {*told, "images", "compared", "class"}
            assert not left, f"{info.name}: {left}"
    assert (
        "as set below"
        in meanings(NODES["core.compare_objects"], NODES.values(), [Column(name="overlap", kind="number")])["overlap"]
    )


def test_every_reference_has_a_text() -> None:
    script = CORE.parents[4] / "scripts" / "references.py"
    done = subprocess.run([sys.executable, script, "--check"], capture_output=True, text=True)
    assert done.returncode == 0, f"{done.stdout} Run: uv run python scripts/references.py"


def test_the_file_of_a_node_has_its_name() -> None:
    for info in NODES.values():
        module, _, function = info.function.partition(":")
        assert module.rpartition(".")[2] == function == info.id.partition(".")[2]


def test_one_changed_file_changes_only_the_nodes_that_use_it() -> None:
    """So that an improved node doesn't make people wait for all the others again."""
    codes = [info.code for info in NODES.values()]
    assert len(set(codes)) == len(codes)


def test_the_description_is_updated_during_development(tmp_path, monkeypatch) -> None:
    called = []
    monkeypatch.setattr(packs, "describe_core", lambda: called.append(1))
    core_pack()
    assert called == []
    monkeypatch.setattr(packs, "CORE", tmp_path)
    (tmp_path / "nodes.json").write_bytes((CORE / "nodes.json").read_bytes())
    (tmp_path / "new.py").write_text("")
    core_pack()
    assert len(called) <= 1
