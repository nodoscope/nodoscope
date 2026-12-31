"""The commands, with small images. The nodes run inside the test process, so a run takes a fraction of a second."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from pypdf import PdfReader
from pypdf.generic import StreamObject
from skimage.draw import disk
from typer.testing import CliRunner

from nodoscope import cli, terminal
from nodoscope.contracts import Event, NodeChanged, RunRecord, write_workflow
from nodoscope.contracts.run import TaskProgress
from nodoscope.core_nodes import stitch_photos
from nodoscope.engine import Engine
from nodoscope.engine.carry import open_workflow
from nodoscope.engine.packs import core_pack
from nodoscope.engine.workers import Pool
from nodoscope_sdk.tiff import TiffWriter

from . import nodeodm
from .engine.tools import LocalWorker, card, flow
from .odm import Windows

WORKFLOW = flow(
    {
        "images": ("load_images", {"source": "photos"}),
        "find": ("threshold", {"adjust": 0.8}),
        "measure": "measure_objects",
        "summary": "summarise",
        "save": ("export_table", {"name": "counts", "kind": "csv"}),
        "draw": ("draw_objects", {}, {"title": "Pictures"}),
    },
    "images.image > find.image", "find.labels > measure.labels", "measure.objects > summary.objects",
    "summary.table > save.table", "images.image > draw.image", "measure.objects > draw.objects",
    pack="core",
).model_copy(update={"name": "Count discs"})  # fmt: skip


@pytest.fixture(autouse=True)
def place(tmp_path: Path, monkeypatch) -> Path:
    """Three images with 1, 2 and 3 discs, a workflow for them, and an engine without processes."""
    monkeypatch.setenv("NODOSCOPE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "200")
    pool = lambda: Pool(tmp_path / "home/logs", 2, make=LocalWorker)  # noqa: E731
    monkeypatch.setattr(cli, "_engine", lambda workers: Engine(tmp_path / "home", [core_pack()], pool=pool()))
    here = tmp_path / "Client X"
    (here / "photos").mkdir(parents=True)
    for count in (1, 2, 3):
        pixels = np.full((90, 120), 20, "uint8")
        for number in range(count):
            pixels[disk((45, 20 + 35 * number), 12)] = 200
        writer = TiffWriter(here / "photos" / f"photo_{count}.tif", 120, 90)
        writer.write(0, 0, pixels)
        writer.close()
    (here / "discs.nodoscope.json").write_text(write_workflow(WORKFLOW), encoding="utf-8")
    monkeypatch.chdir(here)
    return here


def call(*args: object, code: int = 0, answer: str | None = None) -> str:
    done = CliRunner().invoke(cli.app, [str(arg) for arg in args], input=answer)
    if done.exception and not isinstance(done.exception, SystemExit):
        raise done.exception
    assert done.exit_code == code, done.output
    return done.output


def record(folder: str) -> RunRecord:
    return RunRecord.model_validate_json(Path(folder, "run.json").read_bytes())


def counts(folder: str) -> list[int]:
    lines = Path(folder, "counts.csv").read_text().splitlines()[1:]
    return [int(line.split(",")[1]) for line in lines]


# --- run ---


def test_run_and_run_again() -> None:
    text = call("run", "discs.nodoscope.json")
    assert text.startswith("Count discs\n") and "Results in discs-results" in text
    assert re.search(r"Threshold +3 of 3  done", text) and re.search(r"Pictures/ +3 files", text)
    assert counts("discs-results") == [1, 2, 3] and Path("discs-results/Pictures/photo_3.png").is_file()
    assert "3 of 3  from the cache" in call("run", "discs.nodoscope.json")
    again = record("discs-results-2")
    assert {node.state for node in again.nodes.values()} == {"cached"}
    assert [file.sha256 for file in again.outputs] == [file.sha256 for file in record("discs-results").outputs]


def test_a_long_step_says_what_it_does_and_how_long_it_will_need(capsys) -> None:
    single = NodeChanged(node="map", state="running", total=1, share=0.3, left=482)
    many = NodeChanged(node="trees", state="running", done=3, total=9, share=0.4, left=40)
    with terminal.Board({"map": "Stitch photos", "trees": "Find trees"}) as board:
        for number, event in enumerate([single, many, *(
            TaskProgress(node=node, key="a", done=3, total=9, text="Straightening the photos")
            for node in ("map", "trees", "muted")
        )]):  # fmt: skip
            board.hear(Event(run="r", n=number + 1, at="", event=event))
    text = capsys.readouterr().out
    assert re.search(r"Stitch photos +0 of 1 +Straightening the photos, about 8 min left", text)
    assert re.search(r"Find trees +3 of 9 +running, less than a minute left", text), "each image does something else"


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (59, "less than a minute left"),
        (61, "about 1 min left"),
        (3560, "about 59 min left"),
        (3599, "about 1 h left"),
        (13_500, "about 3 h 45 min left"),
    ],
)
def test_the_remaining_time_is_rounded(seconds: float, text: str) -> None:
    assert terminal.time_left(seconds) == text


def test_a_file_gets_plain_text(monkeypatch) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert "\x1b" not in call("run", "discs.nodoscope.json")


def test_changes_for_one_run() -> None:
    call("run", "discs.nodoscope.json", "--set", "Threshold.method=fixed", "--set", "find.value=250", "--mute", "draw",
         "--set", "save.name=2024", "--out", "x/y")  # fmt: skip
    made = record("x/y")
    assert made.workflow.nodes["find"].params == {"adjust": 0.8, "method": "fixed", "value": 250}
    assert [file.name for file in made.outputs] == ["2024.csv"] and made.nodes["draw"].state == "muted"
    call("run", "discs.nodoscope.json", "--set", "find.adjust=", "--mute", "draw", "--out", "z")
    assert record("z").workflow.nodes["find"].params == {}


def test_only_some_images(place: Path) -> None:
    text = call("run", "discs.nodoscope.json", "--only", "photo_2", "--out", "one")
    assert counts("one") == [2] and record("one").only == ["photo_2"]
    assert re.search(r"counts\n  item +photo_2\n  count +2\n", text)  # one row, so it is shown
    assert "not known" not in text and re.search(r"Pictures/ +1 file\n", text)
    assert "no item called photo_9" in call("run", "discs.nodoscope.json", "--only", "photo_9", code=2)


def test_files_on_the_command_line_start_where_the_user_is(place: Path, monkeypatch) -> None:
    """Those in the workflow start at the workflow."""
    (place / "elsewhere").mkdir()
    shutil.copy(place / "photos/photo_3.tif", place / "elsewhere/new.tif")
    monkeypatch.chdir(place / "elsewhere")
    call("run", "../discs.nodoscope.json", "--set", "images.source=new.tif", "--out", "out")
    assert counts("out") == [3] and [file.name for file in record("out").inputs] == ["new.tif"]
    call("run", "../discs.nodoscope.json", "--out", "other")
    assert counts("other") == [1, 2, 3]


def test_a_picture_is_enough_to_repeat_it(place: Path) -> None:
    call("run", "discs.nodoscope.json", "--set", "find.adjust=0.7", "--out", "first")
    text = call("run", "first/Pictures/photo_1.png", code=2)
    assert '"photos" doesn\'t exist' in text  # the picture doesn't say where they were
    call("run", "first/Pictures/photo_1.png", "--set", "images.source=photos", "--out", "second")
    first, second = record("first"), record("second")
    assert second.nodes["find"].params["adjust"] == 0.7
    assert [file.sha256 for file in first.outputs] == [file.sha256 for file in second.outputs]


# --- when something goes wrong ---


@pytest.fixture
def damaged(place: Path) -> None:
    (place / "photos/photo_2.tif").write_bytes(b"II*\0 not an image")


def test_nothing_is_summarised_without_the_users_word(damaged) -> None:
    text = call("run", "discs.nodoscope.json", code=1)
    assert "Load images, 1 failed" in text and "photo_2" in text
    assert "1 of 3 items is missing: photo_2." in text and "add --continue-without-failed" in text
    assert not Path("discs-results").exists()
    text = call("run", "discs.nodoscope.json", "--continue-without-failed")
    assert counts("discs-results") == [1, 3] and "Load images, 1 failed" in text and "Made without photo_2." in text
    made = record("discs-results")
    assert made.continued_without == {"summary": ["photo_2"]} and list(made.nodes["images"].failed) == ["photo_2"]


def test_a_failure_says_what_to_do_about_it(damaged, place: Path) -> None:
    """As the editor does. What helps with several images stands there once, below them."""
    shutil.copy(place / "photos/photo_2.tif", place / "photos/photo_1.tif")
    text = call("run", "discs.nodoscope.json", code=1)
    hint = "It may be damaged, or still being copied. Try to open it in another program."
    assert "Load images, 2 failed" in text and text.count(hint) == 1
    assert text.index("photo_1.tif") < text.index("photo_2.tif") < text.index(hint)


@pytest.mark.parametrize(("answer", "code"), [("y\n", 0), ("n\n", 1)])
def test_a_person_is_asked(damaged, monkeypatch, answer: str, code: int) -> None:
    monkeypatch.setattr(terminal, "interactive", lambda: True)
    text = call("run", "discs.nodoscope.json", answer=answer, code=code)
    assert "Finish without them?" in text and Path("discs-results").exists() == (code == 0)


def test_failures_that_nothing_waits_for(damaged) -> None:
    call("run", "discs.nodoscope.json", "--mute", "summary", code=1)
    assert record("discs-results").state == "failed"
    assert [file.name for file in record("discs-results").outputs] == ["Pictures/photo_1.png", "Pictures/photo_3.png"]


def test_the_folder_is_checked_before_the_run(place: Path) -> None:
    text = call("run", "discs.nodoscope.json", "--out", "photos", code=2)
    assert "isn't empty" in text and "add --overwrite" in text and "Threshold" not in text
    text = call("run", "discs.nodoscope.json", "--out", "photos", "--overwrite", code=2)
    assert "no results that can be replaced" in text and len(list(Path("photos").iterdir())) == 3
    call("run", "discs.nodoscope.json", "--out", "out")
    call("run", "discs.nodoscope.json", "--out", "out", "--overwrite", "--only", "photo_1")
    assert counts("out") == [1] and [path.name for path in Path("out/Pictures").iterdir()] == ["photo_1.png"]


def test_stop(monkeypatch) -> None:
    """Ctrl+C arrives in the main thread, while the run works on another one."""
    real, pressed = cli.wait, []

    def wait(*args, **options):
        if not pressed:
            pressed.append(1)
            raise KeyboardInterrupt
        return real(*args, **options)

    monkeypatch.setattr(cli, "wait", wait)
    text = call("run", "discs.nodoscope.json", code=130)
    assert "Stopped in" in text and "What is finished is kept" in text and not Path("discs-results").exists()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["nothing"], "Templates: count-nuclei, count-trees-map, green-cover, count-animals, count-trees, own/count-n"),
        (["photos/photo_1.tif"], "photo_1.tif holds no workflow"),
        (["discs.nodoscope.json", "--set", "find.adjust"], "Write it like this"),
        (["discs.nodoscope.json", "--set", "adjust=1"], "Write find.adjust."),
        (["discs.nodoscope.json", "--set", "find=off"], 'it can only be "run", "bypass" or "mute"'),
        (["discs.nodoscope.json", "--set", "fnd.adjust=1"], "The nodes are: images (Load images), find (Threshold)"),
        (["discs.nodoscope.json", "--set", "find.adjust=0,9"], "should be a number, but it is '0,9'"),
        (["discs.nodoscope.json", "--set", "find.level=1"], 'Threshold has no setting "level"'),
        (["discs.nodoscope.json", "--mute", "images"], "nothing to run"),
        (["discs.nodoscope.json", "--set", "images.source=gone"], "doesn't exist"),
    ],
)
def test_mistakes_are_explained(args: list[str], message: str) -> None:
    for command in ("run", "check"):
        assert message in call(command, *args, code=2)


def test_check() -> None:
    assert call("check", "discs.nodoscope.json") == "Ready to run: 6 nodes.\n  Load images: 3 files\n"


def test_a_count_that_somebody_still_has_to_make(place: Path) -> None:
    """Only the editor can do that. The rest is worth having without it."""
    nodes = WORKFLOW.nodes | flow({"by_hand": "count_by_hand"}, pack="core").nodes
    wires = [*WORKFLOW.wires, *flow({}, "images.image > by_hand.image").wires]
    more = WORKFLOW.model_copy(update={"nodes": nodes, "wires": wires})
    (place / "more.nodoscope.json").write_text(write_workflow(more), encoding="utf-8")
    text = call("check", "more.nodoscope.json")
    assert 'warning Count by hand: no points are set yet.\n        Press "Set points" on the node' in text
    assert "Ready to run: 6 nodes." in text
    call("run", "more.nodoscope.json")
    assert counts("more-results") == [1, 2, 3] and record("more-results").nodes["by_hand"].state == "open"


# --- nodes and samples ---


def test_nodes() -> None:
    text = call("nodes")
    assert text.index("Input") < text.index("Segment") < text.index("Output")
    assert "threshold" in text and "Separate objects from the background by their brightness." in text
    for name in ("threshold", "core.threshold", "THRESHOLD"):
        assert "adjust = 1  (from 0.1 to 3)" in call("nodes", name)
    assert "has to be set" in call("nodes", "set_scale")
    assert "There is no node" in call("nodes", "nothing", code=2)


@pytest.mark.parametrize("info", core_pack().catalog.nodes, ids=lambda info: info.id)
def test_every_node_can_be_explained(info) -> None:
    assert info.name in call("nodes", info.id)


def test_whoever_reads_only_the_beginning_gets_no_error() -> None:
    """As with `nodoscope nodes | head`."""
    command = [sys.executable, "-m", "nodoscope", "nodes", "threshold"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        assert process.stdout.readline().startswith(b"Threshold")
        process.stdout.close()
        assert process.stderr.read() == b""


def test_samples(monkeypatch) -> None:
    text = call("sample")
    assert "nuclei: 200 images" in text and "81 MB to download" in text and "Please cite" in text
    assert "Available: nuclei" in call("sample", "nothing", code=2)
    assert "is there already" in call("sample", "nuclei-5")  # part of the package
    flow = ("run", "count-nuclei", "--set", "images.source=sample:nuclei/images")
    assert "Get it with: nodoscope sample nuclei" in call(*flow, code=2)
    asked = []
    monkeypatch.setattr(cli, "_get_sample", asked.append)
    monkeypatch.setattr(terminal, "interactive", lambda: True)
    call(*flow, code=2, answer="n\n")
    assert asked == []
    call(*flow, code=2, answer="\n")
    call("sample", "nuclei")
    assert asked == ["nuclei", "nuclei"]


def test_models(place: Path) -> None:
    text = call("model")
    assert "dfine-s: D-FINE S" in text and "Apache-2.0, commercial use allowed. 42 MB to download." in text
    assert "Available: deepforest-tree, dfine-s, young-crops" in call("model", "nothing", code=2)
    Path("My model.onnx").write_bytes(b"network")
    about = card("wheat", b"network", licence="CC-BY-NC-4.0", commercial="no").model_dump(mode="json")
    del about["file"]  # the command finds out
    Path("wheat.json").write_text(json.dumps(about), encoding="utf-8")
    assert "needs a card" in call("model", "My model.onnx", code=2)
    assert 'Added as "wheat"' in call("model", "My model.onnx", "--card", "wheat.json")
    text = call("model")
    assert "wheat: Wheat" in text and "CC-BY-NC-4.0, not for commercial use. On this computer." in text
    assert "is there already" in call("model", "wheat")
    assert "gone.onnx can't be read" in call("model", "gone.onnx", "--card", "wheat.json", code=2)
    Path("wheat.json").write_text(json.dumps(about | {"classes": []}), encoding="utf-8")
    assert "wheat.json has a mistake at classes" in call("model", "My model.onnx", "--card", "wheat.json", code=2)
    Path("wheat.json").write_text("[]", encoding="utf-8")
    assert "isn't the card of a model" in call("model", "My model.onnx", "--card", "wheat.json", code=2)


def test_a_folder_of_models(place: Path) -> None:
    """The zip file for people without a terminal brings them like this, also with the next version of Nodoscope."""
    folder = Path("some models")
    folder.mkdir()
    assert "some models has no .onnx file" in call("model", "some models", code=2)
    for name in ("barley", "wheat"):
        (folder / f"{name}.onnx").write_bytes(name.encode())
    (folder / "wheat.json").write_text(card("wheat", b"wheat").model_dump_json(), encoding="utf-8")
    text = call("model", "some models", code=2)
    assert "barley.onnx has no card" in text and "barley.json" in text and "wheat:" not in call("model")
    (folder / "barley.json").write_text(card("barley", b"bread").model_dump_json(), encoding="utf-8")
    assert "barley.onnx isn't the file of Barley" in call("model", "some models", code=2)
    assert "wheat:" not in call("model")
    (folder / "barley.json").write_text(card("barley", b"barley").model_dump_json(), encoding="utf-8")
    for _ in range(2):
        text = call("model", "some models")
        assert 'Added as "barley"' in text and 'Added as "wheat"' in text
    (folder / "wheat.onnx").write_bytes(b"better wheat")
    (folder / "wheat.json").write_text(card("wheat", b"better wheat").model_dump_json(), encoding="utf-8")
    text = call("model", "some models")
    assert 'wheat.onnx was left out. There is already another model called "wheat"' in text
    assert 'Added as "barley"' in text
    assert "On this computer." in call("model") and "is there already" in call("model", "wheat")


def test_a_program_is_installed(tmp_path: Path, monkeypatch) -> None:
    windows = Windows(tmp_path / "ODM", monkeypatch)
    text = call("program")
    assert "opendronemap: OpenDroneMap, not installed yet" in text and "The first time, 245 MB are downloaded." in text
    assert "Available: opendronemap" in call("program", "calculator", code=2) and not windows.did
    text = call("program", "opendronemap")
    assert text.index("Installing it") < text.index("OpenDroneMap is ready.")
    assert windows.did == ["download", "install"] and "is ready already" in call("program", "opendronemap")
    windows.runtime = ""
    assert "Microsoft Visual C++" in call("program", "opendronemap", code=2)


def test_a_program_that_runs_in_docker() -> None:
    text = call("program")
    assert "OpenDroneMap, not running" in text and "It runs in Docker. The first time," in text
    assert "Docker" in call("program", "opendronemap", code=2)  # nobody answers at the address in DOCKER_HOST


def test_photos_become_a_map_without_docker(place: Path, tmp_path: Path, monkeypatch) -> None:
    """The whole way: the engine knows where the program is, and the node starts it."""
    monkeypatch.setattr(stitch_photos, "PAUSE", 0.01)
    windows = Windows(tmp_path / "ODM", monkeypatch)
    nodeodm.flight(place / "flight")
    nodes = {"photos": ("load_images", {"source": "flight"}), "map": "stitch_photos", "save": "export_image"}
    workflow = flow(nodes, "photos.image > map.photos", "map.image > save.image", pack="core")
    Path("map.nodoscope.json").write_text(write_workflow(workflow), encoding="utf-8")
    text = call("run", "map.nodoscope.json", "--out", "none", code=1)
    assert "OpenDroneMap isn't on this computer yet. It makes the map." in text
    odm = windows.install()
    call("run", "map.nodoscope.json", "--out", "out")
    assert [file.name for file in record("out").outputs] == ["Export image.tif"] and len(odm.calls) == 1
    assert Path(odm.calls[0]["folder"]).parent == tmp_path / "home" / "stitching"


@pytest.mark.parametrize("own", [False, True])
def test_every_template_is_complete(own: bool, tmp_path: Path, place: Path) -> None:
    """Its nodes exist in these versions. Its sample data and models are here, or somebody can download them."""
    from nodoscope.engine.samples import SAMPLES, is_there, needed
    from nodoscope.templates import ENDING, templates

    known = templates(own)
    assert {*known.values()} == {*known["count-nuclei"].parent.glob(f"*{ENDING}")}
    may_lack = {"missing_sample", "missing_model", "nothing_drawn"} | ({"files", "no_model"} if own else set())
    for name, path in known.items():
        workflow = open_workflow(path)
        assert all(sample in SAMPLES or is_there(sample, place) for sample in needed(workflow)), name
        assert workflow.name and re.fullmatch(r"[a-z0-9-]+", name)
        with cli._engine(1) as engine:
            assert {problem.code for problem in engine.check(workflow, place).problems} <= may_lack, name
            for model, about in workflow.requires.models.items():
                assert about == engine.models.known[model] and about.file.url, name


def test_a_template_for_own_images(place: Path) -> None:
    """Somebody has a folder and no editor."""
    call("run", "own/count-nuclei", "--set", "images.source=photos", "--set", "threshold.method=li")
    found = record("count-nuclei-results")
    assert {file.name for file in found.outputs} >= {"counts per image.xlsx", "report.pdf"}
    assert not any("by_hand" in file.name for file in found.outputs)


def test_the_record_is_plain_json(place: Path) -> None:
    call("run", "discs.nodoscope.json")
    text = Path("discs-results/run.json").read_text(encoding="utf-8")
    assert json.loads(text)["workflow"]["nodes"]["images"]["params"] == {"source": "photos"}
    assert "Client X" not in text


def test_a_report_says_nothing_about_the_computer_and_opens_its_workflow(damaged, place: Path) -> None:
    flow = json.loads(write_workflow(WORKFLOW))
    flow["nodes"]["images"]["params"]["source"] = str(place / "photos")
    flow["nodes"]["report"] = {"type": "core.report", "version": "1.0.0", "params": {}}
    for start, end in (("summary.table", "tables"), ("measure.objects", "tables"), ("draw.file", "pictures")):
        flow["wires"].append({"from": start.split("."), "to": ["report", end]})
    Path("told.nodoscope.json").write_text(json.dumps(flow), encoding="utf-8")
    call("run", "told.nodoscope.json", "--continue-without-failed", "--out", "out")

    page, pdf = Path("out/report.html"), PdfReader("out/report.pdf")
    said = " ".join(" ".join(sheet.extract_text() for sheet in pdf.pages).split())
    for text in (page.read_text(encoding="utf-8"), said):
        assert "1 of 3 failed: photo_2" in text and "Made without photo_2." in text and "photo_3.tif" in text
    parts = [pdf.get_object(number) for number in range(1, pdf.trailer["/Size"])]
    streams = b"".join(part.get_data() for part in parts if isinstance(part, StreamObject))
    everything = [page.read_bytes(), said.encode(), str(parts).encode(), streams]
    for secret in ("Client X", Path.home().name, place.parent.name):
        assert not [part for part in everything if secret.encode() in part], secret
    assert open_workflow(page) == open_workflow(Path("out/report.pdf")) == record("out").workflow


FAR = r"\\evil\share" if sys.platform == "win32" else "/net/evil/share"


def far(place: Path) -> None:
    """The workflow of a stranger, which names a computer."""
    images = WORKFLOW.nodes["images"].model_copy(update={"params": {"source": f"{FAR}/*.tif"}})
    wanted = WORKFLOW.model_copy(update={"nodes": {**WORKFLOW.nodes, "images": images}})
    (place / "far.nodoscope.json").write_text(write_workflow(wanted), encoding="utf-8")


def test_files_on_another_computer(place: Path, monkeypatch, asked: list[str]) -> None:
    """Nobody asks it for anything before the user has agreed. Without a person at the terminal, nobody can agree."""
    far(place)
    text = call("check", "far.nodoscope.json", code=2)
    assert "is on another computer, evil." in text and "Use the files on it?" not in text and asked == []
    monkeypatch.setattr(terminal, "interactive", lambda: True)
    for answer in ("\n", "n\n"):
        assert "from another computer: evil" in call("check", "far.nodoscope.json", code=2, answer=answer)
    assert asked == []
    text = call("check", "far.nodoscope.json", code=2, answer="y\n")
    assert "has no files" in text and asked
    assert "Use the files on it?" not in call("check", "far.nodoscope.json", code=2)


@pytest.mark.parametrize("words", [["check", "{}"], ["check", "discs.nodoscope.json", "--set", "images.source={}"]])
def test_whoever_types_a_path_names_the_computer(place: Path, asked: list[str], words: list[str]) -> None:
    assert "another computer" not in call(*(word.format(f"{FAR}/a.tif") for word in words), code=2) and asked


def test_a_workflow_cannot_write_over_the_terminal(place: Path) -> None:
    title = "Pictures\x1b[2K\x1b[1A\x07\x9b2J [red]x[/red]"
    draw = WORKFLOW.nodes["draw"].model_copy(update={"title": title})
    wanted = WORKFLOW.model_copy(update={"nodes": {**WORKFLOW.nodes, "draw": draw}, "name": "Count\x1b]52;c;eA==\x07"})
    (place / "discs.nodoscope.json").write_text(write_workflow(wanted), encoding="utf-8")
    text = call("run", "discs.nodoscope.json") + call(
        "check", "discs.nodoscope.json", "--set", "draw.colour=nothing", code=2
    )
    assert not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text) and "[red]x[/red]" in text
