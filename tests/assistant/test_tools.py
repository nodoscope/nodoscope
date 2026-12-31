"""What an assistant can do, from the first question to the saved results."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import anyio
import mcp
import numpy as np
import pytest
import tifffile
from PIL import Image as Pillow

from nodoscope.assistant.tools import INSTRUCTIONS
from nodoscope.contracts import read_workflow
from nodoscope.contracts.workflow import Workflow

from .conftest import Assistant, discs

COUNT: dict[str, Any] = {
    "name": "Count discs",
    "nodes": {
        "images": {"type": "load_images", "params": {"source": "photos"}},
        "find": {"type": "threshold"},
        "measure": {"type": "core.measure_objects"},
        "counts": {"type": "summarise"},
        "draw": {"type": "draw_objects", "title": "Pictures"},
    },
    "wires": [
        "images.image > find.image",
        "find.labels > measure.labels",
        "measure.objects > counts.objects",
        "images.image > draw.image",
        "measure.objects > draw.objects",
    ],
}


def run_id(text: str) -> str:
    found = re.search(r"Run (\d{8}-\d{6}-[0-9a-f]{4})", text)
    assert found, text
    return found[1]


def test_the_tools_are_quickly_read(assistant: Assistant) -> None:
    """Every model reads all of this at the start of every talk. A small one on a laptop has little room."""

    async def ask() -> Any:
        async with mcp.Client(assistant.tools) as client:
            return (await client.list_tools()).tools

    tools = anyio.run(ask)
    assert len(tools) == 10
    text = json.dumps([[tool.name, tool.description, tool.input_schema] for tool in tools])
    assert len(text) + len(INSTRUCTIONS) < 8000, "about 2,000 tokens"
    for tool in tools:
        assert tool.title and tool.description and tool.annotations.open_world_hint is False
        for name, about in tool.input_schema.get("properties", {}).items():
            assert about.get("description") or name in ("largest_first", "rows"), f"{tool.name}: {name}"


def test_from_the_first_question_to_the_results(assistant: Assistant) -> None:
    ways = assistant.ask("list_workflows")
    lines = {line.partition(":")[0]: line for line in ways.splitlines()}
    assert lines["own/count-nuclei"].startswith("own/count-nuclei: Count and measure objects. Finds everything")
    assert lines["own/count-nuclei"].endswith(" Settings: images.source")
    assert lines["own/check-model"].endswith(" Settings: images.source, find.model, truth.files")
    assert lines["count-nuclei"].endswith(" Settings: images.source, truth.source"), "it is for other images as well"
    assert "Last runs" not in ways

    plan = assistant.ask("look_at_workflow", workflow="own/count-nuclei")
    assert 'Still to choose: images.source. For example with settings {"images.source": "folder with images"}' in plan
    assert "threshold (Threshold): method=otsu, adjust=1, objects=bright" in plan
    assert "by_hand (Count by hand) waits for a person" in plan and "compare (Compare with manual counts) waits" in plan
    assert "Switched off, because most images don't need them: scale (Set scale), background (Subtract" in plan
    assert "\npixel_size=(as the files say, unless " in plan and "\nground_truth=(files in which " in plan
    assert '3. Is too much or too little marked? Move "Adjust"' in plan, "the guide"

    text = assistant.ask("run_workflow", workflow="own/count-nuclei", settings={"images.source": "photos"}, wait=60)
    assert '"Count and measure objects", is done after' in text
    assert "Not validated: nobody knows how good these numbers are" in text
    assert '"Set points" in "Count by hand" (by_hand). open_editor opens it' in text
    assert "summary.table (Counts per image), 3 rows\nitem,count,cover_pct,mean_area_px," in text
    assert "\nphoto_2,2," in text and "All 3 rows: count: sum 6, mean 2, 1 to 3;" in text
    assert "For each item: draw.file (picture), images.image (picture)" in text and "report.page (report.html)" in text
    each = "measure.objects (a row for each object, with area_px, diameter_px, length_px and more)"
    assert each in text, "a small model has read the largest one off a chart, and then it has given a mean"
    assert text.endswith(
        "3 items: photo_1, photo_2, photo_3\nNothing is written into a folder yet. save_results does that."
    )

    picture = assistant.look("show_result", node="draw", item="photo_3")
    assert picture.width == 480 and picture.getpixel((80, 180)) != picture.getpixel((10, 10))
    page = assistant.ask("show_result", node="Report")
    assert "Not validated" in page and "Otsu" in page and "<" not in page

    saved = assistant.ask("save_results", folder="results")
    assert f"Saved in {assistant.folder / 'results'}" in saved and "Pictures/ with 3 files" in saved
    assert (assistant.folder / "results" / "run.json").is_file()
    assert "Choose another one" in assistant.refused("save_results", folder="results")
    assert "Saved in" in assistant.ask("save_results", folder="results", replace=True)

    ways = assistant.ask("list_workflows")
    assert f'{run_id(text)}: "Count and measure objects", done' in ways and "saved in" in ways


def marks(folder: Path) -> None:
    """What a person has marked in the three photos. Of the last one, they have overlooked a disc."""
    (folder / "marks").mkdir()
    for count in (1, 2, 3):
        Pillow.fromarray(discs(min(count, 2), 1, 0)).save(folder / "marks" / f"photo_{count}.png")


def test_a_check_says_how_good_the_numbers_are(assistant: Assistant) -> None:
    marks(assistant.folder)
    more = {
        "from": json.dumps(COUNT),
        "nodes": {
            "truth": {"type": "load_labels", "params": {"source": "marks", "objects": "areas"}},
            "outlines": {"type": "measure_objects"},
            "compare": {"type": "compare_objects"},
        },
        "wires": [
            "truth.labels > outlines.labels",
            "outlines.objects > compare.truth",
            "measure.objects > compare.found",
        ],
    }
    text = assistant.ask("run_workflow", workflow=more)
    assert "Validated: compared with what a person has marked or counted, see compare." in text
    assert "images: 3, truth: 5, found: 6, matched: 5, missed: 0, extra: 1, precision: 0.8333, recall: 1," in text
    assert "precision: which share of the found objects is real\n" in text
    assert text.index("compare.summary") < text.index("counts.table"), "how good comes first"
    table = assistant.ask("show_result", node="compare", output="images", sort="extra", largest_first=True, rows=1)
    assert table.splitlines()[2].startswith("photo_3,2,3,2,0,1,") and table.endswith("(2 more rows)")
    assert "compare.objects: 1 row" in (objects := assistant.ask("show_result", node="compare")), objects


@pytest.mark.parametrize(
    "way",
    [
        {"ground_truth": "marks"},
        {"ground_truth": ["marks/photo_1.png", "marks/photo_2.png", "marks/photo_3.png"]},
        {"ground_truth": '["marks"]'},
        {"settings": {"ground_truth": "marks"}},
        {"settings": {"check.ground_truth": " marks "}},
        {"settings": {"truth.source": "marks"}},  # as in the template with samples
        {"settings": {"truth": {"source": "marks", "objects": "values"}}},
        {"workflow": "count-nuclei", "settings": {"truth.source": "marks", "threshold.limit": ""}},
        {
            "workflow": "count-nuclei",
            "ground_truth": "marks",
            "settings": {"truth.objects": "values", "threshold.limit": ""},
        },
    ],
    ids=["parameter", "list", "list as text", *(f"in the settings {n}" for n in (1, 2, 3, 4)), "sample", "sample, new"],
)
def test_marks_in_files_wherever_they_stand(assistant: Assistant, way: dict[str, Any]) -> None:
    """A small model has read that something can compare the result with files, and failed four times to write the nodes
    for it. Now they come by themselves."""
    marks(assistant.folder)
    assert "give these to run_workflow as ground_truth" in assistant.ask("list_workflows")
    settings = {"images.source": "photos"} | way.get("settings", {})
    text = assistant.ask("run_workflow", **{"workflow": "own/count-nuclei"} | way | {"settings": settings})
    assert "Validated: compared with what a person has marked or counted, see c" in text
    values = "values" in str(way)  # then all that has the same colour in an image is one object
    assert f"images: 3, truth: {3 if values else 5}, found: 6, matched: {1 if values else 5}, " in text
    assert "photo_3,2,3," in text or values, "for each image"


def test_counts_in_a_table(assistant: Assistant) -> None:
    (assistant.folder / "counts.csv").write_text("photo,discs\nphoto_1,1\nphoto_3,4\n", encoding="utf-8")
    settings = {"images.source": "photos"}
    text = assistant.ask("run_workflow", workflow="own/count-nuclei", settings=settings, ground_truth="counts.csv")
    assert "Validated: compared with what a person has marked or counted, see compare." in text
    assert "compared: 2, found: 4, by_hand: 5, " in text and "\nphoto_3,3,4," in text
    again = assistant.ask("run_workflow", workflow=run_id(text), settings={"threshold.adjust": 1.1})
    assert "Validated: " in again, "it stays in the workflow"


def test_a_check_that_fails_isnt_forgotten(assistant: Assistant) -> None:
    """The answer shouldn't ask for files that it has got."""
    marks(assistant.folder)
    for file in (assistant.folder / "marks").iterdir():
        file.rename(file.with_name(f"mask_of_{file.name}"))
    settings = {"images.source": "photos"}
    text = assistant.ask("run_workflow", workflow="own/count-nuclei", settings=settings, ground_truth="marks")
    assert "Say so to the user. Compare with ground truth (check) has no result, see below." in text
    assert (
        "Compare with ground truth (check) failed: No image has a ground truth with the same name. The images are "
        "called photo_1, photo_2, photo_3, and the ground truth mask_of_photo_1, mask_of_photo_2, mask_of_photo_3."
    ) in text
    assert "ground_truth" not in text and "All 3 rows: count: sum 6" in text


def test_a_folder_that_is_somewhere_else(assistant: Assistant) -> None:
    """A small model has put C:/ in front of the names, three times, because an example did."""
    marks(assistant.folder)
    settings = {"images.source": "C:/photos"}
    told = assistant.refused("run_workflow", workflow="own/count-nuclei", settings=settings, ground_truth="D:/a/marks")
    assert "doesn't exist" in told
    (example,) = re.findall(r"Do you mean (\{.*\})\? That is in ", told)
    assert json.loads(example) == {"images.source": "photos", "ground_truth": "marks"}
    assert f"That is in {assistant.folder}." in told
    text = assistant.ask("run_workflow", workflow="own/count-nuclei", settings=json.loads(example))
    assert "Validated: " in text
    told = assistant.refused("run_workflow", workflow="own/count-nuclei", settings={"images.source": "C:/pictures"})
    assert "doesn't exist" in told and "Do you mean" not in told and "photos" not in told, (
        "nothing that it hasn't named"
    )


def test_counts_by_hand_come_only_from_a_person(assistant: Assistant) -> None:
    points = [{"item": "photo_1", "points": [[10, 10]]}]
    settings = {"images.source": "photos", "by_hand.points": points}
    told = assistant.refused("run_workflow", workflow="own/count-nuclei", settings=settings)
    assert told == '"Points" is what a person draws on the image. That needs the editor.'
    areas = assistant.refused("look_at_workflow", workflow="own/green-cover", settings={"plots": {"areas": True}})
    assert areas.startswith('"Regions" is what a person draws on the image. That needs the editor. ')
    assert areas.endswith("If they are in a file, write its name here.")
    written = {
        "from": "own/count-nuclei",
        "nodes": {"by_hand": {"type": "count_by_hand", "params": {"points": points}}},
    }
    assert assistant.refused("look_at_workflow", workflow=written) == told
    shown = assistant.ask("look_at_workflow", workflow="green-cover", as_json=True)
    assert "areas=drawn by a person" in shown and '"areas"' not in shown and "corners" not in shown


def test_an_image_that_fails(assistant: Assistant) -> None:
    (assistant.folder / "photos" / "a_broken.png").write_bytes(b"no picture")
    text = assistant.ask("run_workflow", workflow=COUNT)
    assert "isn't complete after" in text and "Load images (images) failed for 1 of 4 items. a_broken: " in text
    assert "Summarise (counts) can't go on. 1 of 4 items is missing: a_broken." in text
    assert "For each item: draw.file (picture)" in text, "the others are there"
    assert "of photo_1" in assistant.ask("show_result", node="draw")
    told = assistant.refused("show_result", node="draw", item="a_broken")
    assert told == "Pictures (draw) has no result for a_broken. It needs Load images, and that has failed."
    assert "1 of 4 items is missing: a_broken." in assistant.refused("show_result", node="counts")
    assert "nothing to save yet" in assistant.refused("save_results", folder="results")

    (again,) = re.findall(r'run_workflow\(workflow="(.+)", without_failed=true\)', text)
    text = assistant.ask("run_workflow", workflow=again, without_failed=True)
    assert "The results were made without a_broken, because of errors." in text and "count: sum 6" in text


def slow(steps: int) -> dict[str, Any]:
    (Path.cwd() / "one.txt").write_text("1", encoding="utf-8")
    return {
        "name": "Slow",
        "nodes": {
            "load": {"type": "fake_pack.load", "params": {"file": "one.txt"}},
            "slow": {"type": "slow", "params": {"steps": steps}},
        },
        "wires": ["load.table > slow.table"],
    }


def test_a_run_that_takes_longer_than_the_assistant_waits(assistant: Assistant) -> None:
    text = assistant.ask("run_workflow", workflow=slow(3000), wait=0)
    name = run_id(text)
    assert text.startswith(f"Run {name} is still working. ") and text.endswith(f'Call wait_for_run(run="{name}").')
    assert "Slow (slow) has no result." in assistant.refused("show_result", node="slow")
    assert f"Run {name} is still working." in assistant.ask("wait_for_run", wait=0)
    assert assistant.ask("stop_run") == f"Run {name} has stopped."
    assert "was stopped. What is finished is kept" in assistant.ask("wait_for_run", run=name)

    text = assistant.ask("run_workflow", workflow=slow(3))
    assert "Slow (slow) warns: one is slow." in text
    assert assistant.ask("stop_run") == f"Run {run_id(text)} was finished already."


def test_the_run_stops_if_nobody_waits_for_it_any_more(assistant: Assistant) -> None:
    said = []

    async def heard(share: float, total: float | None, text: str | None) -> None:
        said.append((share, text))

    async def give_up() -> None:
        async with mcp.Client(assistant.tools) as client:
            with anyio.move_on_after(1):
                await client.call_tool("run_workflow", {"workflow": slow(3000)}, progress_callback=heard)

    anyio.run(give_up)
    assert [run["state"] for run in assistant.server.get("/api/runs")] == ["stopped"]
    shares = [share for share, _ in said]
    assert shares and shares == sorted(shares) and all("is done" in text for _, text in said)


def test_nodes_in_a_workflow_that_is_there(assistant: Assistant) -> None:
    more = {"from": "own/count-nuclei", "nodes": {"chart": {"type": "bar_chart"}}, "remove": ["sizes"]}
    more |= {"wires": ["summary.table > chart.table", "chart.file > report.pictures"]}
    settings = {"images.source": "photos", "chart.name": "my chart"}
    saved = assistant.ask("save_workflow", workflow=more, path="mine", settings=settings)
    file = assistant.folder / "mine.nodoscope.json"
    assert saved == f"Saved as {file}. The user can open it in the editor."
    flow = read_workflow(file.read_bytes())
    assert flow.nodes["chart"].params == {"name": "my chart"} and flow.nodes["images"].params == {"source": "photos"}
    assert "sizes" not in flow.nodes and not any("sizes" in (*wire.from_, *wire.to) for wire in flow.wires)
    assert flow.notes, "the guide is still there"
    others = [use.ui.y for name, use in flow.nodes.items() if name != "chart"]
    assert flow.nodes["chart"].ui.y > max(others), "below all others, where it covers nothing"

    assert "mine.nodoscope.json" in assistant.ask("list_workflows")
    assert "chart (Bar chart): name=my chart" in assistant.ask("look_at_workflow", workflow="mine.nodoscope.json")
    assert "already a file" in assistant.refused("save_workflow", workflow=more, path="mine.nodoscope.json")
    (assistant.folder / "package.json").write_text("{}", encoding="utf-8")
    assistant.ask("save_workflow", workflow=more, path="package.json", replace=True)
    assert (assistant.folder / "package.json").read_text(encoding="utf-8") == "{}", "it belongs to another program"
    assert (assistant.folder / "package.nodoscope.json").is_file()


@pytest.mark.parametrize(
    ("tool", "given", "told"),
    [
        (
            "run_workflow",
            {"workflow": "own/count-nuclei"},
            "Nothing was run.\nerror: Your images: No files are chosen.",
        ),
        ("run_workflow", {"workflow": "count_nuclei"}, 'no template "count_nuclei". Templates: count-nuclei, '),
        ("run_workflow", {"workflow": ""}, "Which workflow? Templates: "),
        ("run_workflow", {"workflow": '{"nodes": '}, "isn't valid JSON"),
        ("run_workflow", {"workflow": {"nodes": {"a": {"type": "treshold"}}}}, 'Do you mean "threshold"?'),
        (
            "look_at_workflow",
            {"workflow": {**COUNT, "wires": ["images > find"]}},
            "Write it like this: images.image > ",
        ),
        ("look_at_workflow", {"workflow": COUNT, "settings": {"adjust": 2}}, "Write find.adjust."),
        ("look_at_workflow", {"workflow": {"from": json.dumps(COUNT), "remove": "sizes"}}, "no node sizes to remove"),
        ("explain_node", {"name": "count things"}, "explain_node without a name lists all of them."),
        ("wait_for_run", {}, "Nothing has run yet. Start with run_workflow."),
        ("wait_for_run", {"run": "20200101-000000-aaaa"}, "This run isn't in the history any more."),
        ("show_result", {"node": "draw"}, "Nothing has run yet."),
    ],
    ids=[
        *("nothing chosen", "no template", "no name", "no json", "no node", "no output", "no node in setting"),
        *("nothing to remove", "nothing to explain", "nothing to wait for", "old run", "nothing to show"),
    ],
)
def test_mistakes_say_what_would_be_right(assistant: Assistant, tool: str, given: dict[str, Any], told: str) -> None:
    assert told in assistant.refused(tool, **given)


def test_parameters_that_nobody_needs(assistant: Assistant) -> None:
    """Some programs send all of them, and null means that the model has said nothing."""

    async def ask() -> Any:
        async with mcp.Client(assistant.tools) as client:
            return (await client.list_tools()).tools

    needed = {"workflow": COUNT, "node": "draw", "path": "mine", "folder": "out"}
    for tool in sorted(anyio.run(ask), key=lambda tool: tool.name != "run_workflow"):
        schema = tool.input_schema
        given = {name: needed[name] if name in schema.get("required", ()) else None for name in schema["properties"]}
        assistant.ask(tool.name, **given)
    told = assistant.refused("look_at_workflow", workflow="own/count-nuclei", ground_truth="marks")
    assert told == "look_at_workflow has no parameter ground_truth. It has: workflow, settings, as_json."
    assert assistant.refused("list_workflows", own=True) == "list_workflows has no parameter own. It has: none."


def test_problems_that_the_check_finds(assistant: Assistant) -> None:
    wrong = {**COUNT, "wires": [*COUNT["wires"], "counts.tabel > draw.image"]}
    assert 'error: Summarise has no output "tabel". It has: table' in assistant.ask("look_at_workflow", workflow=wrong)
    model = {"from": json.dumps(COUNT), "nodes": {"find": {"type": "detect_objects", "params": {"model": "dfine-s"}}}}
    model |= {"wires": ["find.objects > counts.objects", "find.objects > draw.objects"], "remove": "measure"}
    told = assistant.refused("run_workflow", workflow=model)
    assert (
        "Not on this computer yet: the model dfine-s. The user gets it with a click in the editor: open_editor." in told
    )


def test_wrong_names_of_results(assistant: Assistant) -> None:
    assistant.ask("run_workflow", workflow=COUNT)
    assert "There are: images, find, measure, counts, draw" in assistant.refused("show_result", node="report")
    assert "There are: photo_1, photo_2, photo_3" in assistant.refused("show_result", node="draw", item="photo_9")
    assert 'no output "picture". There are: file' in assistant.refused("show_result", node="draw", output="picture")
    assert "counts.table, 3 rows" in assistant.ask("show_result", node="counts.table"), "as it is written elsewhere"
    found = assistant.ask("show_result", node="draw", output="measure.objects", item="photo_2")
    assert found.startswith("measure.objects of photo_2, "), "a small model has asked like this, and then guessed"


def test_a_warning_that_names_a_setting(assistant: Assistant) -> None:
    """A small model has passed the advice on to the user, instead of changing the setting."""
    (assistant.folder / "seeds").mkdir()
    Pillow.fromarray(255 - discs(3)).save(assistant.folder / "seeds" / "a.png")
    told = assistant.ask("run_workflow", workflow=COUNT, settings={"images.source": "seeds"})
    advice = "If a warning advises another setting, change it and run again before you tell the user a result."
    assert "If that is the background, set Objects to Darker." in told and advice in told
    told = assistant.ask("run_workflow", workflow=COUNT, settings={"images.source": "seeds", "find.objects": "Darker"})
    assert "count: 3" in told and advice not in told


def test_the_size_of_a_pixel_is_never_guessed_in_silence(assistant: Assistant) -> None:
    """A small model has tried `{"scale": {"width": 1024}}`, because the images had 1,024 pixels."""
    settings = {"images.source": "photos", "scale": {"width": 1024}}
    text = assistant.ask("run_workflow", workflow="own/count-nuclei", settings=settings)
    assert text.startswith("Set scale (scale) is switched on now.\nRun ") and "mean_area_um2" in text
    typed = "One pixel is 1024 µm wide, as set in Set scale (scale). If the user hasn't said that, all sizes are wrong."
    assert typed in text
    assert "Set scale (scale) is switched on now." in assistant.ask(
        "look_at_workflow", workflow="own/count-nuclei", settings=settings
    )
    settings["scale"] = {"mode": "bypass", "width": 1024}
    text = assistant.ask("run_workflow", workflow="own/count-nuclei", settings=settings)
    assert text.startswith("Run ") and "Nobody knows how large a pixel is" in text, "that was what somebody wanted"


@pytest.mark.parametrize(
    "size",
    [{"scale.pixel_size": "0.65 um"}, {"scale": {"pixel_size": "0.65 um", "mode": "run"}}, {"pixel_size": "650 nm"},
     {"core.set_scale.width": 0.65}, {"set_scale": {"width": 0.65, "unit": "um"}},
     {"scale": {"params": {"width": 0.65}}}],
)  # fmt: skip
def test_the_size_of_a_pixel_wherever_it_stands(assistant: Assistant, size: dict[str, Any]) -> None:
    """All of these come from a small model, which had read that run_workflow has a parameter for it."""
    settings = {"images.source": "photos"} | size
    text = assistant.ask("run_workflow", workflow="own/count-nuclei", settings=settings)
    assert re.search(r"One pixel is (0\.65 µm|650 nm) wide, as set in Set scale \(scale\)", text)


def test_a_setting_without_a_unit_is_no_size_of_a_pixel(assistant: Assistant) -> None:
    settings = {"images.source": "photos", "scale.pixel_size": 0.65}
    told = assistant.refused("run_workflow", workflow="own/count-nuclei", settings=settings)
    assert told.startswith('"0.65" isn\'t the size of a pixel. Write only one number') and "nm, um, mm" in told


def test_the_answer_says_how_large_a_pixel_is_and_who_says_so(assistant: Assistant) -> None:
    """A small model was told that a pixel is 0.65 µm wide, and forgot it. The files said 0.645 µm. Nobody saw it."""
    unknown = assistant.ask("run_workflow", workflow="own/count-nuclei", settings={"images.source": "photos"})
    hint = "run again with pixel_size."
    assert f"Nobody knows how large a pixel is, so sizes are in pixels. If the user does, {hint}" in unknown
    (assistant.folder / "cells").mkdir()
    about = {"imagej": True, "resolution": (1 / 0.645, 1 / 0.645), "metadata": {"unit": "um"}}
    tifffile.imwrite(assistant.folder / "cells" / "B2.tif", discs(3), **about)
    known = assistant.ask("run_workflow", workflow="own/count-nuclei", settings={"images.source": "cells"})
    assert "mean_area_um2" in known and "Nobody knows how large" not in known
    assert f"One pixel is 0.645 µm wide, as the file of B2 says. If the user has told you another size, {hint}" in known
    settings = {"images.source": "cells", "scale": {"width": 3}}
    text = assistant.ask("run_workflow", workflow="own/count-nuclei", settings=settings, pixel_size="650 nm")
    assert "One pixel is 650 nm wide, as set in Set scale (scale)" in text and "as the file" not in text
    assert "3 µm" not in text, "what stands in pixel_size counts"


def test_the_size_of_a_pixel_in_a_check(assistant: Assistant) -> None:
    """Of the images, and not of the marks, which don't say it. The answer once said that nobody knew it."""
    marks(assistant.folder)
    settings = {"images.source": "photos", "truth.source": "marks", "truth.objects": "areas"}
    text = assistant.ask("run_workflow", workflow="count-nuclei", settings=settings, pixel_size="0,5 micrometres")
    assert "mean_area_um2" in text and "Nobody knows" not in text
    assert "One pixel is 0.5 µm wide, as set in Set scale (scale)" in text, "a node that wasn't there before"
    assert "compare.images (Compare with ground truth), 3 rows" in text and "\nphoto_3,2," in text, "for each image"
    told = assistant.refused("run_workflow", workflow="count-nuclei", settings=settings, pixel_size=0.5)
    assert told.startswith('"0.5" isn\'t the size of a pixel.')


def test_a_pixel_can_have_any_size_if_nothing_depends_on_it(assistant: Assistant) -> None:
    (assistant.folder / "field").mkdir()
    for number in (1, 2):
        leaves = np.full((60, 80, 3), (120, 90, 60), "uint8")
        leaves[:, : 20 * number] = (40, 140, 40)
        Pillow.fromarray(leaves).save(assistant.folder / "field" / f"plot_{number}.png")
    text = assistant.ask("run_workflow", workflow="own/green-cover", settings={"images.source": "field"})
    assert "how large a pixel is" not in text
    assert text.index("plot_1,whole image,25,") < text.index("plot_2,whole image,50,"), "only its file has all images"
    assert "All 2 rows: cover_pct: mean 37.5, 25 to 50; " in text and "left_px" not in text


def test_plots_that_are_in_a_file(assistant: Assistant) -> None:
    """A small model has asked the user to draw them, although the question named the file. Another time it understood
    what to do, and wrote it in five ways that were refused."""
    field = np.full((60, 80, 3), (120, 90, 60), "uint8")
    field[:, :20] = (40, 140, 40)
    Pillow.fromarray(field).save(assistant.folder / "field.png")
    ring = [[0, 0], [40, 0], [40, 60], [0, 60], [0, 0]]
    plot = {"type": "Feature", "properties": {"name": "A1"}, "geometry": {"type": "Polygon", "coordinates": [ring]}}
    plots = {"type": "FeatureCollection", "features": [plot]}
    (assistant.folder / "plots.geojson").write_text(json.dumps(plots), encoding="utf-8")
    settings = {"images.source": "field.png"}
    plan = assistant.ask("look_at_workflow", workflow="own/green-cover")
    text = assistant.ask("run_workflow", workflow="own/green-cover", settings=settings)
    ways: list[dict[str, Any]] = [
            {"plots": {"type": "load_regions", "params": {"file": "plots.geojson"}}},
            {"Plots": {"type": "core.load_regions", "file": "plots.geojson"}}]  # fmt: skip
    for said in (plan, text):
        (example,) = re.findall(r"run it with this setting: (\{.*\})", said)
        ways.append(json.loads(example.replace("plots.gpkg", "plots.geojson")))
    for way in ways:
        now = assistant.ask("run_workflow", workflow="own/green-cover", settings=settings | way)
        assert "region: A1, cover_pct: 50, " in now
        assert "waits for a person who draws" not in now
    shown = assistant.ask("look_at_workflow", workflow="own/green-cover", settings=settings | way)
    assert re.search(r"\nplots \(Plots, load_regions\): file=.*plots\.geojson", shown), "it is still called Plots"


def test_nodes_without_a_result(assistant: Assistant) -> None:
    """Each for another reason. None of them is that the server has forgotten something."""
    settings = {"images.source": "photos", "save_objects": "mute"}
    assistant.ask("run_workflow", workflow="own/count-nuclei", settings=settings)
    for node, told in {
        "compare": "Waits for Count by hand. Only the user can do that, in the editor: open_editor.",
        "by_hand": "No points are set yet. Only the user can do that, in the editor: open_editor.",
        "save_objects": 'It is switched off. The settings {"save_objects": "run"} switch it on.',
        "scale": 'It is switched off. The settings {"scale": "run"} switch it on.',
    }.items():
        for item in ("", "photo_1"):
            assert assistant.refused("show_result", node=node, item=item).endswith(told)


def test_pictures(assistant: Assistant) -> None:
    assistant.ask("run_workflow", workflow=COUNT)
    small = assistant.look("show_result", node="images", item="photo_1")
    assert small.size == (360, 270), "a model can hardly see small pictures"
    part = assistant.look("show_result", node="images", item="photo_1", part=[0, 0, 0.5, 1])
    assert part.width < part.height
    assert "Look at it, but take every number from a table." in assistant.ask("show_result", node="images")
    marks = assistant.ask("show_result", node="find", item="photo_3")
    assert "3 objects, each in its own colour" in marks and "nobody knows how large" in marks
    assert "four numbers from 0 to 1" in assistant.refused("show_result", node="images", part=[0, 0, 2, 1])


def test_nodes_are_explained(assistant: Assistant) -> None:
    every = assistant.ask("explain_node")
    assert "core.threshold: Separate objects from the background by their brightness." in every
    assert '"wires": ["images.image > find.image"' in every and '{"from": "own/count-nuclei"' in every
    assert "one for Table also takes Objects, Regions" in every
    one = assistant.ask("explain_node", name="Threshold")
    assert "adjust = 1  (from 0.1 to 3)" in one and "Please cite" not in one
    assert "dfine-s (not downloaded yet): person, bicycle, car, motorcycle and 76 more" in (
        assistant.ask("explain_node", name="detect_objects")
    )


def test_nodes_that_the_assistant_could_mean(assistant: Assistant) -> None:
    """A workflow calls them scale or clean, and so do assistants. The whole list costs a small model half a minute."""
    assert assistant.ask("explain_node", name="clean").startswith("Clean up, core.clean_up ")
    assert assistant.ask("explain_node", name="scale").splitlines() == [
        'There is no node "scale". These are similar:',
        "core.scale_from_height: Find out how large a pixel of a drone photo is on the ground, from the height of the "
        "camera. Settings: height=not set, in m, lens=not set, in mm",
        "core.set_scale: Say how large a pixel is in reality, so that sizes come out in real units. "
        "Settings: width=has to be set, unit=um (nm | um | mm | cm | m), height=not set",
    ]


def test_the_examples_work(assistant: Assistant) -> None:
    """Those that `explain_node` shows, because whoever reads them will write something similar."""
    every = assistant.ask("explain_node")
    own, more = re.findall(r"^\{.*?\]\}$", every, re.DOTALL | re.MULTILINE)
    assert "error:" not in assistant.ask("look_at_workflow", workflow=own)
    text = assistant.ask("run_workflow", workflow=more, settings={"images.source": "photos"})
    assert "count: sum 6" in text and "smooth.image (picture)" in text and "sizes.png" not in text


def test_the_editor(assistant: Assistant) -> None:
    def opened() -> tuple[Workflow, bool]:
        found = assistant.server.get(f"/api/handovers/{assistant.link.shown[-1]['handover']}")
        return Workflow.model_validate(found["opened"]["workflow"]), found["unsaved"]

    assert "The editor opens" in assistant.ask("open_editor") and assistant.link.shown == [{}]
    assistant.ask("open_editor", workflow="own/count-nuclei")
    assert opened()[0].name == "Count and measure objects" and opened()[1] is False
    assistant.ask("open_editor", workflow="own/count-nuclei", settings={"images.source": "photos"})
    flow, unsaved = opened()
    assert unsaved and flow.nodes["images"].params == {"source": str(assistant.folder / "photos")}
    name = run_id(assistant.ask("run_workflow", workflow=COUNT))
    assert "This run opens in the user's browser now." in assistant.ask("open_editor", workflow=name)
    assert assistant.link.shown[-1] == {"run": name}
    assistant.ask("open_editor", workflow=name, settings={"find.adjust": 0.9})
    assert opened()[0].nodes["find"].params == {"adjust": 0.9}


def test_results_that_the_server_has_forgotten(assistant: Assistant) -> None:
    names = [
        run_id(assistant.ask("run_workflow", workflow=COUNT, settings={"find.adjust": 1 + n / 10})) for n in range(5)
    ]
    told = assistant.refused("show_result", node="draw", run=names[0])
    assert told.startswith("The results of this run aren't in memory any more. Bring them back with run_workflow(")
    assert "count: sum 6" in assistant.ask("run_workflow", workflow=names[0])


def test_what_goes_wrong_inside_is_no_mistake_of_the_assistant(
    assistant: Assistant, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("nodoscope.assistant.answers.workflows", lambda at: 1 / 0)
    told = assistant.refused("list_workflows")
    assert told == "This is a mistake in Nodoscope, and not in your call: ZeroDivisionError: division by zero"
    assert "Traceback" in capsys.readouterr().err


FAR = r"\\evil\share" if os.name == "nt" else "/net/evil/share"


@pytest.mark.parametrize(
    ("tool", "given"),
    [
        ("look_at_workflow", {"workflow": f"{FAR}/a secret.nodoscope.json"}),
        ("run_workflow", {"workflow": f"{FAR}/x.nodoscope.json"}),
        ("run_workflow", {"workflow": COUNT, "ground_truth": f"{FAR}/truth"}),
        ("run_workflow", {"workflow": COUNT, "ground_truth": ["photos", f"{FAR}/truth.csv"]}),
        ("run_workflow", {"workflow": COUNT, "settings": {"images.source": FAR}}),
        ("save_workflow", {"workflow": COUNT, "path": f"{FAR}/x"}),
        ("open_editor", {"workflow": f"{FAR}/x.nodoscope.json"}),
    ],
)
def test_no_path_leads_to_another_computer(
    assistant: Assistant, asked: list[str], tool: str, given: dict[str, Any]
) -> None:
    """A text that the assistant has read could ask for it. The path itself could tell a secret there."""
    told = assistant.refused(tool, **given)
    assert "on another computer, evil." in told and asked == []


def test_only_the_user_can_name_another_computer(assistant: Assistant, asked: list[str]) -> None:
    assistant.ask("run_workflow", workflow=COUNT)
    assert "on another computer, evil." in assistant.refused("save_results", folder=f"{FAR}/x")
    told = assistant.ask("look_at_workflow", workflow=COUNT, settings={"images.source": FAR})
    assert "Files are on another computer: evil." in told and "Only the user can allow that" in told and asked == []
