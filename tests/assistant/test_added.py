"""The nodes that come with the size of a pixel, and with files in which a person has marked or counted something."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nodoscope.assistant.added import PLACES, with_ground_truth, with_pixel_size
from nodoscope.assistant.written import join
from nodoscope.contracts import Workflow, read_workflow
from nodoscope.core_nodes._marked import COLUMNS
from nodoscope.errors import Trouble
from nodoscope.settings import change
from nodoscope.templates import templates

from .test_written import NODES, OLD, wires, written

# --- the size of a pixel ---


@pytest.mark.parametrize(
    ("said", "width", "unit"),
    [
        ("0.65 um", 0.65, "um"),
        ("0,65 \N{MICRO SIGN}m per pixel", 0.65, "um"),
        ("One pixel is about 0.650 \N{GREEK SMALL LETTER MU}m wide", 0.65, "um"),
        ("2 microns", 2, "um"),
        ("1 px = 65 nanometres", 65, "nm"),
        ("1px=65nm", 65, "nm"),
        ("1.2e-6 m", 1.2e-6, "m"),
        ("0.02 meters", 0.02, "m"),
        ("1 Pixel = 1 Centimetre", 1, "cm"),
        ("1.234 mm", 1.234, "mm"),
    ],
)
def test_the_size_of_a_pixel_as_people_say_it(said: str, width: float, unit: str) -> None:
    """It comes between the images and all that needs them."""
    flow = with_pixel_size(OLD, said, NODES.get)
    assert flow.nodes["scale"].params == {"width": width, "unit": unit}
    assert [*wires(flow)[-3:]] == [
        "images.image > scale.image",
        "scale.image > find.image",
        "scale.image > draw.image",
    ]
    assert not [wire for wire in wires(flow) if wire.startswith("images.") and wire != "images.image > scale.image"]


@pytest.mark.parametrize(
    "said",
    [
        *("", "0.65", "um", "1 px", "large", "3 inches"),
        "1,200 nm",  # 1.2, or a thousand times that
        "1,234.5 nm",
        *("0.65 x 0.7 um", "0.65 um x 0.7 um", "2 cm at a height of 30 m"),  # which one?
        *("1.2 x 10^-6 m", "-2 cm"),
    ],
)
def test_what_can_mean_another_size_is_refused(said: str) -> None:
    with pytest.raises(Trouble, match="isn't the size of a pixel") as problem:
        with_pixel_size(OLD, said, NODES.get)
    assert problem.value.hint == "Write only one number, without a comma, and one of these units: nm, um, mm, cm, m."


def test_the_size_of_a_pixel_where_there_is_a_node_for_it() -> None:
    """It may be switched off, and it may know a height that isn't true any more."""
    old = {"width": 3, "height": 4, "unit": "cm"}
    flow = join(OLD, written(nodes={"scale": {"type": "set_scale", "mode": "bypass"}}), NODES.get)
    flow.nodes["scale"].params.update(old)
    new = with_pixel_size(flow, "0.65 um", NODES.get)
    assert (new.nodes["scale"].mode, new.nodes["scale"].params) == ("run", {"width": 0.65, "unit": "um"})
    assert wires(new) == wires(flow) and flow.nodes["scale"].params == old, "the old one stays as it was"


def test_the_size_of_a_pixel_for_several_kinds_of_images() -> None:
    """A node is called "scale" already, and does something else."""
    more = {"plates": {"type": "load_images"}, "scale": {"type": "smooth"}}
    flow = join(OLD, written(nodes=more, wires=["plates.image > scale.image"]), NODES.get)
    new = with_pixel_size(flow, "0.65 um", NODES.get)
    assert [name for name, use in new.nodes.items() if use.type == "core.set_scale"] == ["scale_2", "scale_3"]
    assert {"images.image > scale_2.image", "scale_2.image > find.image", "plates.image > scale_3.image",
            "scale_3.image > scale.image"} <= {*wires(new)}  # fmt: skip


def test_without_images_there_are_no_pixels() -> None:
    flow = join(Workflow(), written(nodes={"table": {"type": "load_table"}}), NODES.get)
    with pytest.raises(Trouble, match="opens no images"):
        with_pixel_size(flow, "0.65 um", NODES.get)


# --- what a person has marked or counted ---


@pytest.fixture
def here(tmp_path: Path) -> Path:
    """A folder with every kind of files that say what a person has marked or counted."""
    for name in ("marks/photo_1.png", "marks/photo_2.png", "marks/readme.txt.bak", "photos/photo_1.png",
                 "photos/photo_2.png", "photos/my counts.xlsx", "yolo/photo_1.txt", "yolo/classes.txt",
                 "labelme/photo_1.jpg", "labelme/photo_1.json", "texts/notes.docx", "coco.json",
                 "trees.gpkg", "counts.xlsx"):  # fmt: skip
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).touch()
    (tmp_path / "counts.csv").write_text("photo;count\nphoto_1;3\n", encoding="utf-8-sig")
    (tmp_path / "plots.csv").write_text("plot,x,y,plants counted\nA1,3,4,17\n", encoding="utf-8")
    (tmp_path / "boxes.csv").write_text("image_path,xmin,ymin,xmax,ymax,label\na.png,1,2,3,4,Tree\n", encoding="utf-8")
    (tmp_path / "points.csv").write_text(" ,Label,X,Y\n1,a.png,3,4\n", encoding="utf-8")
    return tmp_path


def template(name: str, **settings: Any) -> Workflow:
    file = templates(name.startswith("own/"))[name.removeprefix("own/")]
    return change(read_workflow(file.read_bytes()), NODES.get, settings, Path())


def checked(flow: Workflow, files: Any, here: Path) -> tuple[Workflow, set[str], set[str]]:
    """The workflow with a check, and what is new and what is gone: nodes and wires."""
    new = with_ground_truth(flow, files, here, NODES.get)
    old_parts, parts = {*flow.nodes, *wires(flow)}, {*new.nodes, *wires(new)}
    return new, parts - old_parts, old_parts - parts


def test_label_images(here: Path) -> None:
    flow, new, gone = checked(template("own/count-nuclei"), "marks", here)
    assert new == {
        *("truth", "outlines", "check"),
        "truth.labels > outlines.labels",
        "outlines.objects > check.truth",
        "measure.objects > check.found",
        "check.summary > report.tables",
        "check.images > report.tables",
        "check.objects > draw.objects",  # so the pictures show what is missing
    }
    assert gone == {"measure.objects > draw.objects"}, "somebody can still count by hand"
    assert flow.nodes["truth"].params == {"source": str(here / "marks")} and flow.nodes["truth"].title


@pytest.mark.parametrize("files", ["coco.json", "yolo", "labelme", "trees.gpkg", "boxes.csv", "points.csv"])
def test_files_of_programs_for_marking(here: Path, files: str) -> None:
    flow, new, gone = checked(template("own/count-nuclei"), files, here)
    assert flow.nodes["truth"].type == "core.load_objects" and flow.nodes["truth"].params == {
        "files": str(here / files)
    }
    assert {"scale.image > truth.images", "truth.objects > check.truth"} <= new and "outlines" not in new
    assert gone == {"measure.objects > draw.objects"}


@pytest.mark.parametrize("files", ["counts.csv", "counts.xlsx", "plots.csv"])
def test_counts_take_the_place_of_a_person_who_counts(here: Path, files: str) -> None:
    flow, new, gone = checked(template("own/count-nuclei"), files, here)
    assert new == {"truth", "truth.table > compare.manual"}
    assert gone == {"by_hand", "scale.image > by_hand.image", "by_hand.counts > compare.manual"}
    assert flow.nodes["truth"].type == "core.load_table"


@pytest.mark.parametrize("name", ["own/count-animals", "own/count-plants", "own/count-crowns"])
def test_counts_also_teach_which_score_is_right(here: Path, name: str) -> None:
    _, new, gone = checked(template(name), "counts.csv", here)
    assert new == {"truth", "truth.table > fit.manual"} and {"by_hand", "by_hand.counts > fit.manual"} <= gone
    assert all(name.startswith("by_hand") or " > by_hand." in name for name in gone)
    _, new, gone = checked(template(name), "coco.json", here)
    assert {"fit.objects > check.found", "check.objects > draw.objects", "truth.objects > check.truth"} <= new
    assert gone == {"fit.objects > draw.objects"}


def test_counts_on_maps(here: Path) -> None:
    """For each block if there are blocks, and otherwise for each map, or nobody would ever see a comparison."""
    _, new, gone = checked(template("own/count-trees"), "counts.csv", here)
    assert {"whole.table > compare.found", "truth.table > compare.manual"} <= new
    assert "count.regions > compare.found" in gone and "count" not in gone
    _, new, _ = checked(template("own/count-trees", **{"blocks.areas": "blocks.gpkg"}), "counts.csv", here)
    assert new == {"truth", "truth.table > compare.manual"}


def test_the_marks_of_a_sample_give_way(here: Path) -> None:
    flow, new, gone = checked(template("count-nuclei"), "marks", here)
    assert new == {"outlines", "truth.labels > outlines.labels", "outlines.objects > compare.truth"}
    assert gone == {"measure_truth", "truth.labels > measure_truth.labels", "measure_truth.objects > compare.truth"}
    assert flow.nodes["truth"].params == {"source": str(here / "marks")}
    flow, new, gone = checked(template("count-animals"), "yolo", here)
    assert not new and not gone and flow.nodes["truth"].params == {"files": str(here / "yolo")}
    flow, new, gone = checked(template("own/check-model"), "marks", here)
    assert "outlines.objects > compare.truth" in new and gone == {
        "images.image > truth.images",
        "truth.objects > compare.truth",
    }


def test_the_cover_of_plants_is_compared_as_an_area(here: Path) -> None:
    _, new, gone = checked(template("own/green-cover"), "marks", here)
    assert new == {
        *("truth", "check", "truth.labels > check.truth", "plants.labels > check.found"),
        *("check.summary > report.tables", "check.images > report.tables"),
    } and not gone  # fmt: skip
    for files in ("coco.json", "counts.csv"):
        with pytest.raises(Trouble, match="Nothing in this workflow can be compared") as problem:
            checked(template("own/green-cover"), files, here)
        assert problem.value.hint == "It measures an area, so it needs images in which a person has marked this area."


def test_a_workflow_that_an_assistant_has_written(here: Path) -> None:
    """It has no table and no report. The objects of the last node count, and not what a filter has left out."""
    more = {"large": {"type": "filter_objects"}, "check": {"type": "smooth"}}
    wires = ["measure.objects > large.objects", "large.kept > draw.objects"]
    flow = join(OLD, written(nodes=more, wires=wires), NODES.get)
    _, new, gone = checked(flow, "marks", here)
    assert {"large.kept > check_2.found", "outlines.objects > check_2.truth", "check_2.objects > draw.objects"} <= new
    assert gone == {"large.kept > draw.objects"}
    _, new, _ = checked(flow, "counts.csv", here)
    assert {"large.kept > check_2.found", "truth.table > check_2.manual", "check_2.chart > report.pictures"} <= new


def test_wires_that_end_nowhere_are_left_to_the_check(here: Path) -> None:
    flow = join(OLD, written(nodes={"sum": {"type": "summarise"}},
                             wires=["measure.objects > sum.objects", "measure.objects > gone.objects",
                                    "lost.image > measure.image"]), NODES.get)  # fmt: skip
    for files in ("marks", "coco.json", "counts.csv"):
        assert "check" in checked(flow, files, here)[1]


def test_nothing_to_compare(here: Path) -> None:
    flow = join(Workflow(), written(nodes={"images": {"type": "load_images"}}), NODES.get)
    with pytest.raises(Trouble, match="Nothing in this workflow can be compared") as problem:
        checked(flow, "marks", here)
    assert problem.value.hint == "Leave ground_truth out."
    with pytest.raises(Trouble, match='Nothing in "texts" says what a person has marked') as problem:
        checked(template("own/count-nuclei"), "texts", here)
    assert "COCO" in problem.value.hint


def test_files_that_arent_there(here: Path) -> None:
    """The check of the workflow says so, and names the path."""
    flow, _, _ = checked(template("own/count-nuclei"), "nowhere/marks.json", here)
    assert flow.nodes["truth"].params == {"files": str(here / "nowhere" / "marks.json")}
    flow, _, _ = checked(template("own/count-nuclei"), "nowhere", here)
    assert flow.nodes["truth"].params == {"source": str(here / "nowhere")}


def test_several_files(here: Path) -> None:
    flow, _, _ = checked(template("own/count-nuclei"), ["marks/photo_1.png", " marks/photo_2.png "], here)
    assert flow.nodes["truth"].params["source"] == [str(here / "marks" / f"photo_{number}.png") for number in (1, 2)]


def test_the_images_themselves_are_no_ground_truth(here: Path) -> None:
    """Else each bright spot of a photo would be an object that somebody has marked."""
    photos = {"images.source": str(here / "photos")}
    flow, _, _ = checked(template("own/count-nuclei", **photos), "photos", here)
    assert flow.nodes["truth"].type == "core.load_table", "the counts are in the same folder"
    (here / "photos" / "my counts.xlsx").unlink()
    with pytest.raises(Trouble, match="These are the images themselves"):
        checked(template("own/count-nuclei", **photos), "photos", here)
    photos = {"images.source": str(here / "labelme")}
    flow, _, _ = checked(template("own/count-nuclei", **photos), "labelme", here)
    assert flow.nodes["truth"].type == "core.load_objects", "programs for marking write beside the images"


def test_the_columns_that_say_where_an_object_is() -> None:
    assert {name for what in ("left", "x", "middle x", "box") for name in COLUMNS[what]} == PLACES
