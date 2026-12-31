"""Reports: every number is that of the table, nothing is left out without a word, and texts are only texts."""

from __future__ import annotations

import base64
import csv
import io
import re
from collections.abc import Iterable
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely
from PIL import Image as Pillow
from pypdf import PdfReader

from nodoscope.core_nodes import _pdf, _regions
from nodoscope.core_nodes._document import Column, Grid
from nodoscope.core_nodes._rows import evenly
from nodoscope.core_nodes.compare_areas import compare_areas
from nodoscope.core_nodes.compare_counts import compare_counts
from nodoscope.core_nodes.compare_objects import compare_objects
from nodoscope.core_nodes.count_per_region import count_per_region
from nodoscope.core_nodes.export_table import export_table
from nodoscope.core_nodes.fit_to_counts import fit_to_counts
from nodoscope.core_nodes.report import Report, report
from nodoscope_sdk import (
    Collection,
    File,
    Labels,
    NodeError,
    Objects,
    PixelSize,
    RasterInfo,
    Regions,
    Several,
    Story,
    Table,
    Wire,
)

INFO = RasterInfo(400, 300, pixel_size=PixelSize(0.02, 0.02, "m"), valid_pixels=400 * 300)
NONE, MINUS = "\N{EN DASH}", "\N{MINUS SIGN}"
NASTY = '<script>alert(1)</script>"><img src=x onerror=alert(2)> #panic("x") $a_1$ @b *c* `d` // e'


def step(node: str, **about: Any) -> dict[str, Any]:
    return {
        "node": node, "type": f"core.{node}", "version": "1.0.0", "title": node.replace("_", " ").capitalize(),
        "category": "Check" if node.startswith("compare") else "Measure", "settings": [["Size", "3 px"]],
        "method": "", "device": "cpu", "items": 1, "failed": {}, "skipped": [], "left_out": [], "warnings": {},
        "notes": [], "model": None, "used_by": None, **about,
    }  # fmt: skip


def story(*steps: dict[str, Any], **about: Any) -> Story:
    system = {
        "app": "0.1.0", "python": "3.12.1", "system": "Test 1", "processor": "One", "memory_gb": 16.0, "gpu": None,
    }  # fmt: skip
    usual = {
        "workflow": "Count plants", "steps": [*steps], "files": [], "method": "The plants were counted [1].",
        "references": [{"text": "Somebody (2026). Plants.", "link": "https://doi.org/10.1/plants"}], "system": system,
        "packs": {"core": {"version": "0.1.0", "sdk": "0.1.0", "libraries": {"numpy": "2.4"}}}, "only": None,
        "waiting": [],
    }  # fmt: skip
    return Story.from_json({**usual, **about})


def wire(items: Any, node: str = "summarise", output: str = "table", label: str = "") -> Wire:
    items = items if isinstance(items, dict) else {"all": items}
    return Wire(items, node, output, step(node)["title"], label)


def one(call, table: Any, node: str = "summarise", output: str = "table", **settings: Any) -> Report:
    """A report about a single table."""
    return call(report, story(step(node)), Several([wire(table, node, output)]), **settings)


class Page(HTMLParser):
    """What somebody sees who opens the page."""

    def __init__(self, file: File) -> None:
        super().__init__()
        self.source = file.path.read_text("utf-8")
        self.tags: list[str] = []
        self.open: list[str] = []
        self.links: list[str] = []
        self.pictures: list[tuple[str, Pillow.Image]] = []
        self.tables: list[list[list[str]]] = []
        self.words: list[str] = []
        self.attributes: set[str] = set()
        self.feed(self.source)
        self.close()
        assert self.open == []

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        about = dict(attributes)
        self.tags.append(tag)
        self.attributes |= {*about}
        if tag not in ("meta", "img", "br"):
            self.open.append(tag)
        if tag == "a":
            self.links.append(about["href"] or "")
        elif tag == "img":
            kind, _, content = (about["src"] or "").partition(";base64,")
            picture = Pillow.open(io.BytesIO(base64.b64decode(content, validate=True)))
            assert kind == f"data:{picture.get_format_mimetype()}"
            self.pictures.append((about["alt"] or "", picture))
        elif tag == "table":
            self.tables.append([])
        elif tag == "tr":
            self.tables[-1].append([])
        elif tag in ("td", "th"):
            self.tables[-1][-1].append("")

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag

    def handle_data(self, data: str) -> None:
        if self.open and self.open[-1] in ("td", "th"):
            self.tables[-1][-1][-1] += data
        if data.strip() and self.open[-1] != "style":
            self.words.append(data.strip())

    @property
    def text(self) -> str:
        return " ".join(self.words)


def words(file: File) -> str:
    """All of a PDF, without the ends of its lines."""
    return " ".join(" ".join(page.extract_text() for page in PdfReader(file.path).pages).split())


def both(made: Report) -> tuple[str, str]:
    return " ".join(Page(made.page).text.split()), words(made.pdf)


def same(shown: str, exact: str) -> bool:
    """Is it the exact number, rounded to the digits that are shown?"""
    if exact == "":
        return shown == NONE
    text = shown.replace(",", "").replace(MINUS, "-")
    number, _, power = text.partition("e")
    off = 0.500001 * 10.0 ** (int(power or 0) - len(number.partition(".")[2]))
    return abs(float(text) - float(exact)) <= off


# --- numbers ---


def test_every_number_is_that_of_the_exported_table(call) -> None:
    rng = np.random.default_rng(1)
    columns = {
        "item": [f"IMG_{number:04d}" for number in range(30)],
        "count": rng.integers(0, 3000, 30),
        "density_per_m2": rng.uniform(0, 12, 30),
        "mean_area_cm2": rng.lognormal(5, 2, 30),
        "change": rng.normal(0, 0.001, 30),
        "year": np.full(30, 2026),
    }
    columns["density_per_m2"][3], columns["change"][4] = np.nan, 0
    table = call(export_table, Collection({"all": Table(columns)}), kind="csv")
    with table.path.open(encoding="utf-8", newline="") as stream:
        exact = [*csv.reader(stream)]
    made = one(call, Table(columns))
    (shown, summary), pdf = Page(made.page).tables, words(made.pdf)
    assert shown[0] == ["Image", "Count", "Density (per m²)", "Mean area (cm²)", "Change", "Year"]
    for row, right in zip(shown[1:], exact[1:], strict=True):
        assert row[0] == right[0] and all(map(same, row[1:], right[1:])), (row, right)
        assert " ".join(row) in pdf
    assert shown[1][5] == "2026"  # a year has no comma
    # The averages of all rows, but only of what has a unit or is a count
    assert [row[0] for row in summary[1:]] == ["Count", "Density (per m²)", "Mean area (cm²)"]
    for row, name in zip(summary[1:], ("count", "density_per_m2", "mean_area_cm2"), strict=True):
        values = columns[name][np.isfinite(columns[name])]
        right = [len(values), values.mean(), values.std(ddof=1), values.min(), np.median(values), values.max()]
        assert all(map(same, row[1:], map(str, right))), (row, right)
        assert " ".join(row) in pdf
    total = f"{columns['count'].sum():,}"
    assert f"Images 30 Count, all together {total}" in Page(made.page).text
    assert "Images" in pdf and f"{total} Count, all together" in pdf


@pytest.mark.parametrize(
    ("values", "written"),
    [
        ([117.6, 45, 300.25], ["118", "45", "300"]),
        ([0.853, 0.9, 1, 0], ["0.853", "0.900", "1.000", "0.000"]),
        ([356.2, 1234.5, 0.5], ["356", "1,234", "0.5"]),  # a much smaller one doesn't become a zero
        ([np.nan, -2.5, 3.25], [NONE, f"{MINUS}2.50", "3.25"]),
        ([1e-9, 1.0], [f"1.00e{MINUS}09", "1.000"]),
        ([0.0, 0.0], ["0", "0"]),
        ([], []),
    ],
)
def test_numbers_of_a_column_are_written_alike(values, written) -> None:
    assert evenly(np.array(values, float)) == written


def test_whole_numbers() -> None:
    assert evenly(np.array([2026, 7])) == ["2,026", "7"]
    assert evenly(np.array([2026, 7]), grouped=False) == ["2026", "7"]


def test_a_single_row_becomes_large_numbers(call) -> None:
    table = Table({"item": ["all"], "count": [1234], "cover_pct": [45.67], "mean_area_m2": [np.nan]})
    made = one(call, table)
    page, pdf = both(made)
    assert "Count 1,234 Cover 45.7 %" in page and "1,234 Count" in pdf and "45.7 % Cover" in pdf
    density = one(call, Table({"density_per_m2": [0.1234]}))
    assert "0.123 per m²" in Page(density.page).text and "0.123 per m² Density" in words(density.pdf)
    # The number that is missing is only in the table, so there has to be one
    assert Page(made.page).tables == [["Image Count Cover (%) Mean area (m²)".split()]] or "Mean area (m²)" in page
    assert NONE in Page(made.page).tables[0][1]
    # But if the large numbers say it all, nobody needs the same thing twice.
    assert Page(one(call, Table({"count": [5], "area_m2": [2.5]})).page).tables == []


def test_long_tables_are_cut_and_say_so(call) -> None:
    made = one(call, Table({"region": [f"Plot {n}" for n in range(1, 13)], "count": range(1, 13)}), rows=5)
    page = Page(made.page)
    assert [row[0] for row in page.tables[0]] == ["Region", *(f"Plot {number}" for number in range(1, 6))]
    note = "The first 5 of 12 rows. Export table writes all of them."
    assert note in page.text and note in words(made.pdf)
    assert "Regions 12 Count, all together 78" in page.text  # of all rows, not only of those in the table


def test_a_table_can_be_wider_than_paper(call) -> None:
    names = [f"mean_of_measurement_{number}_cm2" for number in range(20)]
    made = one(call, Table({"region": ["a", "b"], **{name: [1.5, 2.5] for name in names}}))
    titles = [f"Mean of measurement {number} (cm²)" for number in range(20)]
    page, pdf = Page(made.page), words(made.pdf)
    assert page.tables[0][0] == ["Region", *titles] and "no room" not in page.text
    hidden = re.search(r"There is no room for these columns: (.*?)\.(?= )", pdf)[1].split(", ")
    assert 0 < len(hidden) < 20 and hidden == titles[-len(hidden) :]


def test_tables_of_several_images_say_which_image_it_is(call) -> None:
    plots = {name: Table({"region": ["1", "2"], "count": [3, 4]}) for name in ("north.tif", "south.tif")}
    page = Page(one(call, plots, "count_per_region").page)
    assert [row[:2] for row in page.tables[0][1:]] == [
        ["north.tif", "1"], ["north.tif", "2"], ["south.tif", "1"], ["south.tif", "2"],
    ]  # fmt: skip
    assert "Images 2 Regions 4 Count, all together 14" in page.text


def test_empty_tables(call) -> None:
    page, pdf = both(one(call, Table({"item": [], "count": []})))
    assert "This table is empty." in page and "This table is empty." in pdf
    page, pdf = both(one(call, {"a": squares([]), "b": squares([])}, "detect_objects"))
    assert "Nothing was found." in page and "0 Objects" in pdf


# --- objects and regions ---


def squares(lefts: Iterable[float], size: float = 20, **more: Any) -> Objects:
    shapes = np.array([shapely.box(left, 10, left + size, 10 + size) for left in lefts], object)
    numbers, middle = np.arange(1, len(shapes) + 1), np.array([*lefts], float) + size / 2
    return Objects({"object": numbers, "x": middle, "y": np.full(len(shapes), 10 + size / 2), **more}, INFO, shapes)


def test_objects_are_summarised(call) -> None:
    areas = np.array([1.0, 2.0, 3.0, 4.5])
    trees = {
        "a.jpg": squares([0, 50], area_m2=areas[:2], **{"class": ["oak", "ash"]}),
        "b.jpg": squares([0, 50], area_m2=areas[2:], **{"class": ["oak", "oak"]}),
    }
    made = one(call, trees, "measure_objects")
    page = Page(made.page)
    sizes, kinds = page.tables
    assert sizes[0] == ["Measurement", "Objects", "Mean", "SD", "Smallest", "Median", "Largest"]
    assert len(sizes) == 2 and sizes[1][:2] == ["Area (m²)", "4"]  # nobody needs the mean of the positions
    right = [areas.mean(), areas.std(ddof=1), 1, 2.5, 4.5]
    assert all(map(same, sizes[1][2:], map(str, right)))
    assert kinds == [["Class", "Objects", "Share (%)"], ["oak", "3", "75.0"], ["ash", "1", "25.0"]]
    assert "Images 2 Objects 4" in page.text
    pdf = words(made.pdf)
    assert all(" ".join(row) in pdf for table in (sizes, kinds) for row in table)


def test_objects_without_measurements(call) -> None:
    assert "2 objects, without any measurement." in Page(one(call, squares([0, 50]), "detect_objects").page).text


def test_only_the_most_frequent_classes(call) -> None:
    names = [f"kind {number:02d}" for number in range(15) for _ in range(20 - number)]
    page = Page(one(call, squares(range(len(names)), **{"class": names}), "detect_objects").page)
    assert [row[0] for row in page.tables[0][1:]] == [f"kind {number:02d}" for number in range(12)]
    assert "The 12 most frequent of 15." in page.text


def test_regions_without_their_position(call) -> None:
    shapes = np.array([shapely.box(0, 0, 100, 100), shapely.box(200, 0, 300, 100)], object)
    plots = Regions(_regions.described(INFO, ["1", "2"], shapes, np.ones(2), {}), INFO, shapes)
    found, _ = call(count_per_region, squares([0, 40, 220]), plots)
    page = Page(one(call, found, "count_per_region").page)
    assert page.tables[0] == [
        ["Region", "Count", "Density (per m²)", "Density (per ha)", "Area (m²)", "Data (%)"],
        ["1", "2", "0.500", "5,000", "4.00", "100"],
        ["2", "1", "0.250", "2,500", "4.00", "100"],
    ]
    assert "Regions 2 Count, all together 3 Density, on average 3,750 per ha" in page.text


def test_how_dense_the_objects_are_on_average(call) -> None:
    """For the plants in photos of a field, that is the number that everybody wants to know."""
    table = {"item": ["a", "b", "c"], "count": [12, 0, 18]}
    page, pdf = both(one(call, Table({**table, "density_per_mm2": [1200.0, 0.0, 1800.0]})))
    assert "Images 3 Count, all together 30 Density, on average 1,000 per mm²" in page
    assert "1,000 per mm² Density, on average" in pdf
    page, _ = both(one(call, Table({**table, "density_per_mm2": [1200.0, 0.0, None]})))  # one has no scale
    assert "Count, all together 30" in page and "on average" not in page


# --- can one rely on it? ---


def objects_compared(call) -> dict[str, Wire]:
    truth = {"a": squares(range(0, 300, 50)), "b": squares(range(0, 200, 50))}
    found = {"a": squares(range(0, 250, 50)), "b": squares([0, 50, 100, 330])}
    results = call(compare_objects, Collection(found), Collection(truth))
    return {name: wire(table, "compare_objects", name) for name, table in results._asdict().items()}


def counts_compared(call, *by_hand: int) -> dict[str, Wire]:
    names = [*"abcde"[: len(by_hand)]]
    found = Collection({"all": Table({"item": names, "count": [5, 4, 5, 4, 5][: len(names)]})})
    manual = Collection({"counts.csv": Table({"image": names, "count": [*by_hand]})})
    results = call(compare_counts, found, manual)
    return {name: wire(each, "compare_counts", name) for name, each in results._asdict().items()}


def areas_compared(call) -> dict[str, Wire]:
    truth, found = np.zeros((2, 10, 10), "uint8")
    truth[:4], found[1:4] = 1, 1  # 40 % and 30 %, and the 30 are among the 40
    results = call(compare_areas, Collection({"a": Labels(found)}), Collection({"a": Labels(truth)}))
    return {name: wire(each, "compare_areas", name) for name, each in results._asdict().items()}


def test_what_was_compared_with_marked_objects(call) -> None:
    compared = objects_compared(call)
    made = call(report, story(step("compare_objects")), Several([compared["summary"], compared["images"]]))
    page, pdf = both(made)
    said = (
        "Checked against objects that a person had marked In 2 images, a person had marked 10 objects. 8 of them were "
        "found (recall 0.80). 8 of the 9 objects that were found are real (precision 0.89). Together, that is an F1 "
        "score of 0.84. The count of an image is off by 0.5 on average, which is 10.0 % of the mean count."
    )
    assert said in page and said in pdf and "Not validated" not in page + pdf
    assert page.count("In 2 images, a person") == 1  # although two tables come from that node
    assert "How good is the result? Compare objects F1 score 0.842 Precision 0.889 Recall 0.8" in page
    assert (
        "Precision is the share of the found objects that are real" in page and "Results" not in Page(made.page).words
    )
    upright, images = Page(made.page).tables
    assert upright[0] == ["Measure", "Value"] and ["Right", "8"] in upright and ["Not real", "1"] in upright
    assert [row[0] for row in images] == ["Image", "a", "b"]


def test_what_was_compared_with_counts(call) -> None:
    compared = counts_compared(call, 6, 4)
    page, pdf = both(call(report, story(step("compare_counts")), Several([compared["summary"]])))
    said = (
        "Checked against counts that a person had made 2 counts: 9 found, 10 by hand (10.0 % too few). A single count "
        "is off by 0.5 on average (10.0 %). With only 2 counts, the others can be off by more than twice as much."
    )
    assert said in page and said in pdf


@pytest.mark.parametrize(("count", "doubt"), [(1, "only one count,"), (4, "only 4 counts, the others can"), (5, "")])
def test_a_few_counts_can_be_right_by_chance(call, count: int, doubt: str) -> None:
    page, _ = both(
        call(report, story(step("compare_counts")), Several([counts_compared(call, *[7] * count)["summary"]]))
    )
    assert (f"With {doubt}" in page) if doubt else "With only" not in page


def test_what_was_fitted_to_counts(call) -> None:
    """The objects of that node are the result, and its summary says how good they are."""
    scores = np.linspace(0.4, 0.9, 101)
    objects = {
        name: Objects(
            {"object": np.arange(count), "top": np.arange(count), "left": np.arange(count), "score": own}, INFO
        )
        for name, own in (("sure", scores[41:]), ("unsure", scores[:41]))
        for count in [len(own)]
    }
    sure, unsure = (Collection({"a": objects[name], "b": objects[name]}) for name in ("sure", "unsure"))
    manual = Collection({name: Table({"count": [100]}) for name in "ab"})
    results = call(fit_to_counts, sure, manual, unsure)
    summary = wire(results.summary, "fit_to_counts", "summary")
    kept, fitted = wire(results.objects, "fit_to_counts", "objects"), step("fit_to_counts", category="Check")
    page, pdf = both(call(report, story(fitted), Several([summary, kept])))
    said = (
        "Checked against counts that a person had made 2 counts: 190 found, 200 by hand (5.0 % too few). A single "
        "count is off by 5 on average (5.0 %). Before, it was off by 40 (40.0 %). The lowest score is 0.415 now. Each "
        "count was compared with a score that fits only the others. With only 2 counts, the others can be off by more "
        "than twice as much."
    )
    assert said in page and said in pdf
    assert f"Compared 2 Lowest score 0.415 Error 5 % Error before 40 % Bias {MINUS}5 %" in page
    assert "Results Images 2 Objects 196" in page
    page, _ = both(call(report, story(fitted), Several([kept])))
    assert "Not validated Nobody has compared" in page and "How good" not in page


def test_a_check_that_can_only_come_out_well(call) -> None:
    """Its counts have made the result. So a comparison with them says nothing, however good it looks."""
    summary = counts_compared(call, 6, 4)["summary"]
    twice = step("compare_counts", used_by="fit")
    fit = step("fit", title="Fit", type="core.fit_to_counts", category="Check")
    page, pdf = both(call(report, story(fit, twice), Several([summary])))
    doubt = "Compare counts uses the data from which Fit has learned, so the results look better than they are."
    said = f"Not validated {doubt} So nobody knows how good they are. Connect the summary of Fit, which says it."
    assert said in page and said in pdf and "Checked" not in page + pdf
    assert f"How good is the result? Too good {doubt} Compare counts Compared 2" in page

    own = summary["all"].with_columns({"lowest_score": [0.4], "error_before": [2.0], "error_before_pct": [40.0]})
    fair = Wire({"all": own}, "fit", "summary", "Fit", "Summary")
    page, _ = both(call(report, story(fit, twice), Several([summary, fair])))
    assert "Checked against counts that a person had made 2 counts: 9 found, 10 by hand" in page
    assert f"Too good {doubt}" in page and "Not validated" not in page
    assert page.count("Each count was compared with a score that fits only the others.") == 1

    other = step("fit", title="Learner", category="Segment")  # it doesn't check itself
    page, _ = both(call(report, story(other, twice), Several([summary])))
    assert "so the results look better than they are. So nobody knows how good they are. How good" in page


def test_what_was_compared_with_areas(call) -> None:
    page, pdf = both(call(report, story(step("compare_areas")), Several([areas_compared(call)["summary"]])))
    said = (
        "Checked against areas that a person had marked In 1 image, 30.0 % of the area was found on average, and a "
        "person had marked 40.0 %. The cover of an image is off by 10.0 percentage points on average. Both agree in "
        "75 % of what at least one of them has marked. With only one image, nobody knows how good the others are."
    )
    assert said in page and said in pdf


def test_two_checks(call) -> None:
    wires = [objects_compared(call)["summary"], areas_compared(call)["summary"]]
    page, _ = both(call(report, story(step("compare_objects"), step("compare_areas")), Several(wires)))
    assert "Checked against objects that a person had marked and against areas that a person had marked In 2" in page


def test_other_outputs_of_a_check_say_that_it_was_checked(call) -> None:
    page, _ = both(call(report, story(step("compare_objects")), Several([objects_compared(call)["images"]])))
    assert 'had marked The numbers are under "How good is the result?".' in page


def test_nobody_has_checked_it(call) -> None:
    table = wire(Table({"count": [5]}))
    page, pdf = both(call(report, story(step("summarise")), Several([table])))
    said = "Not validated Nobody has compared these results with what a person has counted or marked"
    assert said in page and said in pdf and "How good is the result?" not in page
    by_hand = wire(Table({"item": ["a"], "count": [5]}), "count_by_hand", "counts")
    page, _ = both(call(report, story(step("count_by_hand", category="Check")), Several([by_hand])))
    assert said in page and "How good" not in page  # counting alone compares nothing


def test_somebody_could_check_it(call) -> None:
    """A check that is connected already waits only for a few clicks."""
    fit = {"title": "Fit to counts by hand", "first": [("Set points", "Count by hand")]}
    page, pdf = both(call(report, story(step("summarise"), waiting=[fit]), Several([wire(Table({"count": [5]}))])))
    said = (
        "Not validated Nobody has compared these results with what a person has counted or marked, so nobody knows how "
        'good they are. To find out, press "Set points" in Count by hand, and run again. Then Fit to counts by hand '
        "says it."
    )
    assert said in page and said in pdf and "The nodes Compare" not in page
    plots = {"title": "Compare counts", "first": [("Draw", "Plots"), ("Set points", "Count by hand")]}
    page, _ = both(call(report, story(step("summarise"), waiting=[plots]), Several([wire(Table({"count": [5]}))])))
    assert (
        'press "Draw" in Plots and "Set points" in Count by hand, and run again. Then Compare counts says it.' in page
    )


def test_there_was_nothing_to_compare(call) -> None:
    result = call(compare_objects, Collection({"a": squares([0, 50])}))  # the ground truth is muted
    summary = wire(result.summary, "compare_objects", "summary")
    page, pdf = both(call(report, story(step("compare_objects")), Several([summary])))
    said = "Not validated There was nothing to compare these results with, so nobody knows how good they are."
    assert said in page and said in pdf and "Checked" not in page + pdf and "How good" not in page


def test_a_chart_alone_has_no_numbers(call) -> None:
    chart = Several([counts_compared(call, 6, 4)["chart"]])
    page, _ = both(call(report, story(step("compare_counts")), pictures=chart))
    assert "Not validated The report has a picture from Compare counts, but not the numbers. Connect the" in page
    assert "How good is the result? Compare counts" in page


def test_what_is_missing_comes_first(call) -> None:
    about = story(
        step("load_images", items=3, failed={"b.jpg": "This file is damaged."}, title="Photos"),
        step("summarise", left_out=["b.jpg"], warnings={"a.jpg": ["Too dark."], "c.jpg": ["Too dark.", "Blurred."]},
             items=3),
        step("quiet"),
        only=["a.jpg", "b.jpg", "c.jpg"],
    )  # fmt: skip
    page, pdf = both(call(report, about, Several([wire(Table({"count": [5]}))])))
    for said in (
        "Only a part This run was limited to a.jpg, b.jpg, c.jpg. The rest isn't in this report.",
        "Something is missing The results were made without b.jpg, because of errors.",
        "Errors and warnings Photos 1 of 3 failed: b.jpg (This file is damaged.) Summarise Made without b.jpg. "
        "Too dark. (2 of 3) Blurred. (c.jpg) How the results were made",
    ):
        assert said in page and said in pdf
    assert page.index("Only a part") < page.index("Something is missing") < page.index("Not validated")


def test_many_warnings(call) -> None:
    about = story(step("summarise", warnings={"all": [f"Warning {number}." for number in range(20)]}))
    page, _ = both(call(report, about, Several([wire(Table({"count": [5]}))])))
    assert "Warning 7. And 12 more. The record of the run (run.json) has all of them." in page


# --- pictures ---


def picture(folder: Path, name: str, size: tuple[int, int], mode: str = "RGB", **settings: Any) -> File:
    pixels = np.random.default_rng(len(name)).integers(0, 255, (*size[::-1], len(mode)), "uint8").squeeze()
    Pillow.fromarray(pixels, mode).save(folder / name, **settings)
    return File(folder / name)


def test_pictures_have_the_size_that_a_report_needs(call, tmp_path) -> None:
    large, second = (picture(tmp_path, name, (3000, 1500)) for name in ("large.jpg", "second.jpg"))
    chart = picture(tmp_path, "chart.png", (600, 300), dpi=(300, 300))
    tall = picture(tmp_path, "tall.png", (100, 1000))
    steps = [step(name, category="Output") for name in ("draw_objects", "histogram", "other")]
    wires = [wire({"photo 1": large, "photo 2": second}, "draw_objects"), wire(chart, "histogram"), wire(tall, "other")]
    made = call(report, story(*steps), pictures=Several(wires))
    page = Page(made.page)
    assert [(about, shown.size) for about, shown in page.pictures] == [
        ("Picture from Draw objects: photo 1", (2000, 1000)),
        ("Picture from Draw objects: photo 2", (2000, 1000)),
        ("Picture from Histogram", (600, 300)),
        ("Picture from Other", (100, 1000)),
    ]
    assert re.findall(r"max-width: (\d+)mm", page.source) == ["170", "170", "51", "15"]
    assert "Draw objects photo 1 photo 2 Histogram Other" in page.text
    assert sum(len(sheet.images) for sheet in PdfReader(made.pdf.path).pages) == 4
    assert not call.warnings and not (tmp_path / "task 1" / "pictures").exists()


def test_only_some_pictures_of_many(call, tmp_path) -> None:
    file = picture(tmp_path, "a.png", (60, 40))
    many = wire({f"photo {number}": file for number in range(9)}, "draw_objects")
    page = Page(call(report, story(step("draw_objects")), pictures=Several([many]), most=2).page)
    assert len(page.pictures) == 2 and "photo 0 photo 1 2 of 9 pictures" in page.text


@pytest.mark.parametrize("mode", ["RGBA", "LA", "L", "CMYK", "I;16", "1"])
def test_pictures_of_all_kinds(mode: str, call, tmp_path) -> None:
    grey = Pillow.new("L", (40, 30), 128)
    if mode == "I;16":
        grey = Pillow.fromarray(np.full((30, 40), 128 * 257, "uint16"))
    elif mode == "1":
        grey = Pillow.new("1", (40, 30), 1)
    else:
        grey = grey.convert(mode)
    if mode in ("RGBA", "LA"):
        grey.putalpha(0)  # nothing is there, so one sees the paper
    grey.save(path := tmp_path / ("a.jpg" if mode == "CMYK" else "a.png"))
    ((_, shown),) = Page(call(report, story(step("draw")), pictures=Several([wire(File(path), "draw")])).page).pictures
    assert shown.mode == "RGB"
    np.testing.assert_allclose(shown.getpixel((20, 15)), 255 if mode in ("RGBA", "LA", "1") else 128, atol=2)


def test_photos_that_were_taken_upright(call, tmp_path) -> None:
    upright = Pillow.new("RGB", (60, 40), "red")
    upright.paste("blue", (0, 0, 30, 40))
    about = Pillow.Exif()
    about[0x0112] = 6  # turn it to the right
    upright.save(tmp_path / "a.jpg", exif=about, quality=95)
    made = call(report, story(step("draw")), pictures=Several([wire(File(tmp_path / "a.jpg"), "draw")]))
    ((_, shown),) = Page(made.page).pictures
    assert shown.size == (40, 60) and shown.getpixel((20, 5))[2] > 200 and shown.getpixel((20, 55))[0] > 200
    assert re.findall(r"max-width: (\d+)mm", Page(made.page).source) == ["100"]  # 150 mm high


@pytest.mark.parametrize("content", [b"", b"\x89PNG\r\n\x1a\n", b"GIF89a", b"id,count\n1,2\n"])
def test_other_files_are_no_pictures(content: bytes, call, tmp_path) -> None:
    (tmp_path / "a.png").write_bytes(content)
    files = wire({"one": File(tmp_path / "a.png"), "two": picture(tmp_path, "b.png", (50, 50))}, "draw")
    page = Page(call(report, story(step("draw")), pictures=Several([files])).page)
    assert len(page.pictures) == 1
    assert call.warnings == [
        "a.png from Draw can't be shown. A report can only have PNG and JPEG files with up to 400 million pixels."
    ]


# --- texts ---


def test_texts_are_only_texts(call) -> None:
    about = story(
        step("summarise", title=NASTY, settings=[[NASTY, NASTY]], notes=[NASTY], warnings={NASTY: [NASTY]}, items=2),
        workflow=NASTY, method=NASTY, files=[{"name": NASTY, "bytes": 1, "sha256": "0" * 64}],
        references=[
            {"text": NASTY, "link": "javascript:alert(3)"},
            {"text": "Fine", "link": "https://a.org/?a=1&b=2"},
            {"text": 'Lin (2014), "https://doi.org/10.1/a_(1)48". Data:', "link": "https://coco.org"},
            {"text": "Only http://b.org and <https://c.org/>", "link": ""},
        ],
    )  # fmt: skip
    table = Table({"region": [NASTY], "count": [5], NASTY: ["a"]})
    made = call(report, about, Several([Wire({"all": table}, "summarise", "table", NASTY)]), text=NASTY)
    page = Page(made.page)
    assert {"script", "img", "iframe", "link"}.isdisjoint(page.tags)
    addresses = ["https://a.org/?a=1&b=2", "https://doi.org/10.1/a_(1)48", "https://coco.org", "https://c.org/"]
    assert page.links == addresses
    shown = unescape(re.sub(r"</?a\b[^>]*>", "", page.source))
    assert 'Lin (2014), "https://doi.org/10.1/a_(1)48". Data: https://coco.org' in shown
    assert page.attributes <= {
        "lang", "charset", "http-equiv", "content", "name", "class", "href", "target", "rel", "role", "aria-label",
        "tabindex", "scope",
    }  # fmt: skip
    assert "Content-Security-Policy" in page.source and "default-src 'none'" in page.source
    assert page.text.count(NASTY) >= 10
    pdf = PdfReader(made.pdf.path)
    assert words(made.pdf).count(NASTY) >= 8  # long names in tables may have the end of a line in them
    links = [note.get_object()["/A"]["/URI"] for sheet in pdf.pages for note in sheet.get("/Annots", [])]
    assert links == addresses


def test_own_words(call) -> None:
    text = "  Photos of 12 May,\n30 m above the ground.\n\n\nSecond paragraph.  "
    made = one(call, Table({"count": [5]}), title="  Maize  ", text=text, name="maize.pdf", paper="letter")
    assert (made.page.name, made.pdf.name) == ("maize.html", "maize.pdf")
    page, pdf = both(made)
    assert page.startswith("Maize Maize ") and "Workflow: Count plants" in page
    assert "Photos of 12 May, 30 m above the ground. Second paragraph." in page
    assert "Photos of 12 May, 30 m above the ground. Second paragraph." in pdf
    assert "<p>Photos of 12 May,<br>30 m above the ground.</p>" in Page(made.page).source
    reader = PdfReader(made.pdf.path)
    assert reader.metadata.title == "Maize" and [round(each) for each in reader.pages[0].mediabox[2:]] == [612, 792]


def test_for_archives_and_for_programs_that_read_aloud(call) -> None:
    made = one(call, Table({"region": ["Größe µ ² Ελλάδα Ґанок łódź"], "count": [5]}), title="Ёлка")
    reader = PdfReader(made.pdf.path)
    about = reader.trailer["/Root"]["/Metadata"].get_data().decode()
    assert "<pdfaid:part>3</pdfaid:part>" in about and "<pdfaid:conformance>A</pdfaid:conformance>" in about
    assert "<pdfuaid:part>1</pdfuaid:part>" in about
    assert "Größe µ ² Ελλάδα Ґанок łódź" in words(made.pdf) and reader.metadata.title == "Ёлка"
    assert call.said == []


def test_letters_that_no_font_has(call, monkeypatch) -> None:
    """Computers differ in their fonts. A report without some letters is better than none."""
    compile_ = _pdf.typst.compile
    monkeypatch.setattr(_pdf.typst, "compile", lambda *a, **more: compile_(*a, **{**more, "ignore_system_fonts": True}))
    made = one(call, Table({"region": ["日本"], "count": [5]}))
    assert "日本" in Page(made.page).text and "Count plants" in words(made.pdf)
    assert call.said == [
        ("info", "The PDF isn't made for archives (PDF/A), because no font has all of its letters."),
    ]


def test_details(call) -> None:
    card = {
        "name": "Young crops", "about": "Finds plants.", "licence": "Apache-2.0", "commercial": "yes",
        "licence_note": "", "trained_on": "Photos", "accuracy": "F1 0.9 on Photos",
        "pixel_size": 0.0025, "coarsest": 0.004, "unit": "mm",
        "file": {"name": "crops.onnx", "sha256": "ab" * 32, "bytes": 5}, "page": "https://example.org",
    }  # fmt: skip
    files = [{"name": f"IMG_{number}.jpg", "bytes": 1_234_567, "sha256": f"{number:064x}"} for number in range(60)]
    about = story(
        step("detect", items=60, device="gpu", model=card, notes=["Ran fast."]), step("summarise"), files=files
    )
    page, pdf = both(call(report, about, Several([wire(Table({"count": [5]}))])))
    for said in (
        "1. Detect core.detect 1.0.0, 60 items, on the graphics card Size: 3 px Ran fast. 2. Summarise",
        "Young crops Finds plants. Trained on Photos Accuracy: F1 0.9 on Photos It was trained with pixels of 2.5 mm "
        "to 4 mm Licence: Apache-2.0. Commercial use is allowed crops.onnx, SHA-256",
        "The first 50 of 60. The record of the run (run.json) has all of them.",
        "Computer Test 1 One, 16 GB of memory",
        "Nodes: core 0.1.0. numpy 2.4",
        "How the results were made The plants were counted [1]. You may use this text",
    ):
        assert said in page and said in pdf, said
    assert f"IMG_49.jpg 1,235 {49:064x}" in page and "IMG_50.jpg" not in page
    assert "https://example.org" in pdf and "[1] Somebody (2026). Plants. https://doi.org/10.1/plants" in pdf


def test_nothing_is_connected(call) -> None:
    with pytest.raises(NodeError, match="There is nothing to report"):
        call(report, story())


# --- what fits on paper ---


def test_columns_fit_on_paper() -> None:
    rng = np.random.default_rng(7)
    letters = [*"abcdefghijklmnopqrstuvwxyz0123456789"]
    maker = _pdf._Maker(Path(), room := _pdf.WIDTHS["a4"] / _pdf.POINT)

    def text(longest: int) -> str:
        ends = rng.choice([" ", "_", "/", ""], 12)
        return "".join(
            "".join(rng.choice(letters, rng.integers(1, longest))) + end for end in ends[: rng.integers(1, 12)]
        ).strip()

    for _ in range(60):
        columns, rows = [], rng.integers(1, 6)
        for _ in range(rng.integers(1, 15)):
            number = bool(rng.random() < 0.6)
            cells = [f"{rng.lognormal(3, 3):,.2f}" if number else text(rng.integers(2, 60)) for _ in range(rows)]
            columns.append(Column(text(9), cells, number))
        made = maker.block(Grid(columns, "about"))
        assert made["size"] in (_pdf.SIZE, _pdf.SMALL) and sum(made["widths"]) <= room + 0.01
        assert len(made["widths"]) >= 1 and (len(made["widths"]) == len(columns)) == ("no room" not in made["note"])
        for at, wide in enumerate(made["widths"]):
            shown = [row[at] for row in made["rows"]]
            pieces = (
                [cell for cell in shown] if columns[at].number else [part for cell in shown for part in cell.split()]
            )
            assert all(_pdf._measured(piece, made["size"]) <= wide - _pdf.PAD + 0.01 for piece in pieces)
            if not columns[at].number:  # only ends of lines were added
                assert [cell.replace("\n", "") for cell in shown] == [
                    cell.replace("\n", "") for cell in columns[at].cells
                ]
