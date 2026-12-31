from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple

import numpy as np
from PIL import Image as Pillow
from PIL import ImageOps, UnidentifiedImageError

from nodoscope.core_nodes._counts import in_words as counts_in_words
from nodoscope.core_nodes._document import (
    Block,
    Box,
    Column,
    Details,
    Document,
    Grid,
    Heading,
    Listing,
    Numbers,
    Picture,
    Pictures,
    References,
)
from nodoscope.core_nodes._document import Text as Words
from nodoscope.core_nodes._page import write_page
from nodoscope.core_nodes._pdf import WIDTHS, write_pdf
from nodoscope.core_nodes._regions import listed
from nodoscope.core_nodes._rows import ITEM, NOTHING, Rows, Values, evenly, short, titled
from nodoscope_sdk import (
    Advanced,
    Choices,
    Context,
    File,
    Label,
    NodeError,
    Number,
    PixelSize,
    Regions,
    Several,
    Step,
    Story,
    Table,
    Text,
    Wire,
    node,
)
from nodoscope_sdk.rows import POSITION
from nodoscope_sdk.units import unit_of

TALLEST, TALL = 150.0, 112.0  # millimetres: a picture alone, and one of several, of which two fit on a page
SHARP = 2000  # pixels, the longest side of a picture in the report
PRINTED = 150  # a picture that says that it has so many pixels per inch knows how large it wants to be
LARGE = 500_000  # bytes, from which on a picture is saved like a photo
MOST_PIXELS = 400e6
ORIENTATION = 0x0112  # how the camera was held
TILES = 8  # large numbers from one table
FEW = 4  # rows, of which nobody needs an average
ENOUGH = 5  # counts by hand, from which on their mean error says something about the others
KINDS = 12  # classes with a row of their own
MESSAGES = 8  # from one node
FILES = 50  # that are listed
WITHOUT = "\N{MIDDLE DOT}"
#: What a number is called on its own, if the name of its column doesn't say enough
CALLED = {
    ITEM: "Image", "f1": "F1 score", "average_f1": "Average F1 score", "r2": "R²", "rmse": "RMSE",
    "truth": "Marked by hand", "matched": "Right", "extra": "Not real",
}  # fmt: skip
#: Outputs of nodes for checks that don't say how good something is
NO_CHECKS = {"core.count_by_hand": ("objects", "counts"), "core.fit_to_counts": ("objects",)}


class Report(NamedTuple):
    page: Annotated[File, Label("Web page")]
    pdf: Annotated[File, Label("PDF")]


@node(id="core.report", version="1.0.0", name="Report", category="Output", saves=True)
def report(
    ctx: Context,
    story: Story,
    tables: Several[Table] | None = None,
    pictures: Annotated[Several[File] | None, Label("Pictures and charts")] = None,
    title: str | None = None,
    text: Annotated[str, Text(lines=5)] = "",
    name: Annotated[str, Label("File name")] = "report",
    most: Annotated[int, Label("Pictures from each node"), Number(min=1, max=100), Advanced] = 3,
    rows: Annotated[int, Label("Rows of a table"), Number(min=1, max=1000), Advanced] = 40,
    paper: Annotated[Literal["a4", "letter"], Choices(a4="A4", letter="US Letter"), Advanced] = "a4",
) -> Report:
    """The results on a web page and in a PDF file, with how good they are and how they were made.

    Connect as many tables, pictures and charts as you like. Each has the name of its node as the heading, so give the
    nodes good names. They come in the order in which you connected them.

    - **Is it right?** Connect the summary of Compare with ground truth, Compare with manual counts or Compare areas.
      Without one of them, the report says "Not validated".
    - A table with a single row becomes large numbers. Of objects, you see the averages, because nobody reads thousands
      of rows. Export table writes all of them.
    - The report says what went wrong, which images are missing, and what the nodes have warned about.
    - It has a text for the methods section of a paper, with the settings that were used and with references. At the end
      are all settings, models, versions and the files that went in.

    Both files hold their workflow. Drop one of them on the canvas to open it.

    Args:
        tables: From Summarise, Count per region, or any other node with a table, objects or regions
        pictures: From Draw objects and the charts. PNG and JPEG files
        title: Empty means the name of the workflow
        text: Your own words at the beginning, for example what was photographed, where and when
        name: Without an ending
        most: The first ones, if a node has more
        rows: Longer tables are cut, and the report says so
        paper: Of the PDF file
    """
    if not tables and not pictures:
        raise NodeError(
            "There is nothing to report.", hint="Connect the tables, pictures and charts that the report should show."
        )
    given = [_Sheet(wire, story.step(wire.node), Rows(ctx, wire)) for wire in tables or []]
    folder = ctx.folder / "pictures"
    folder.mkdir()
    shown = [
        _Album(wire, story.step(wire.node), _pictures(ctx, wire, folder, most, WIDTHS[paper]))
        for wire in pictures or []
    ]
    made, called = time.time(), (title or "").strip() or story.workflow.strip() or "Report"
    day = datetime.fromtimestamp(made)
    about = [f"{day.day} {day:%B} {day.year}", f"Nodoscope {story.system['app']}"]
    if story.workflow.strip() not in ("", called):
        about.append(f"Workflow: {story.workflow.strip()}")
    blocks = [
        *_first(story, given, shown),
        *([Words(text)] if text.strip() else []),
        *_results([sheet for sheet in given if not sheet.checks], [album for album in shown if not album.checks], rows),
        *_checks(story, [sheet for sheet in given if sheet.checks], [album for album in shown if album.checks], rows),
        *_remarks(story),
        *_method(story),
        *_details(story),
        Words("Drop this file on the canvas of Nodoscope, and the workflow opens that made it.", soft=True),
    ]
    document = Document(called, f" {WITHOUT} ".join(about), blocks, made)
    name = name.strip().removesuffix(".pdf").removesuffix(".html")
    page, pdf = File.new(f"{name}.html"), File.new(f"{name}.pdf")
    ctx.progress(0, 1, "Writing")
    write_page(document, page.path)
    write_pdf(ctx, document, pdf.path, paper)
    for each in folder.iterdir():
        each.unlink()
    folder.rmdir()
    return Report(page, pdf)


# --- what came in ---


class _Wired:
    """What one wire has brought, and from where."""

    def __init__(self, wire: Wire, step: Step) -> None:
        self.wire, self.step = wire, step
        self.name = f"{wire.title}: {wire.label}" if wire.label else wire.title
        self.checks = step.category == "Check" and wire.output not in NO_CHECKS.get(step.type, ())


class _Sheet(_Wired):
    def __init__(self, wire: Wire[Table], step: Step, rows: Rows) -> None:
        super().__init__(wire, step)
        self.rows, self.first = rows, rows.first
        self.regions = isinstance(self.first, Regions)
        self.what = rows.what.capitalize()

    @property
    def only(self) -> dict[str, Any]:
        """The values of the only row, or nothing."""
        return self.first.table.to_pylist()[0] if len(self.rows) == 1 else {}

    @property
    def has_checked(self) -> bool:
        """If there was nothing to compare, the node only says so, and the workflow goes on."""
        counted = [self.only[name] for name in ("images", "compared") if name in self.only]
        return self.checks and (counted[0] > 0 if counted else len(self.rows) > 0)


class _Album(_Wired):
    def __init__(self, wire: Wire[File], step: Step, pictures: Pictures | None) -> None:
        super().__init__(wire, step)
        self.pictures = pictures


# --- at the beginning: can one rely on it? ---


def _first(story: Story, sheets: list[_Sheet], albums: list[_Album]) -> list[Block]:
    found = []
    if story.only:
        found.append(
            Box(
                "Only a part",
                f"This run was limited to {listed(story.only)}. The rest isn't in this report.",
                warns=True,
            )
        )
    if lost := dict.fromkeys(item for step in story.steps for item in step.left_out):
        found.append(
            Box(
                "Something is missing",
                f"The results were made without {listed([*lost])}, because of errors.",
                warns=True,
            )
        )
    checks = [sheet for sheet in sheets if sheet.has_checked]
    fair = [sheet for sheet in checks if not sheet.step.used_by]
    if fair:
        said = {sheet.step.node: sentence for sheet in fair if (sentence := _in_words(sheet))}
        kinds = dict.fromkeys(AGAINST.get(sheet.step.type, f"with {sheet.wire.title}") for sheet in fair)
        text = "\n\n".join(said.values()) or 'The numbers are under "How good is the result?".'
        return [*found, Box(f"Checked {' and '.join(kinds)}", text, warns=False)]
    text = (
        "Nobody has compared these results with what a person has counted or marked, so nobody knows how good they are."
    )
    if checks:
        text = f"{_too_good(story, checks[0].step)} So nobody knows how good they are."
        if story.step(checks[0].step.used_by).category == "Check":
            text += f" Connect the summary of {story.step(checks[0].step.used_by).title}, which says it."
    elif any(sheet.checks for sheet in sheets):
        text = "There was nothing to compare these results with, so nobody knows how good they are."
    elif names := [album.wire.title for album in albums if album.checks]:
        text = f"The report has a picture from {listed(names)}, but not the numbers. Connect the summary as well."
    elif story.waiting:
        check = story.waiting[0]
        press = " and ".join(f'"{button}" in {node}' for button, node in check["first"])
        text += f" To find out, press {press}, and run again. Then {check['title']} says it."
    else:
        text += " The nodes Compare with ground truth, Compare with manual counts and Compare areas do that."
    return [*found, Box("Not validated", text, warns=True)]


def _too_good(story: Story, step: Step) -> str:
    """About a check that has nothing new to compare with."""
    other = story.step(step.used_by).title
    return f"{step.title} uses the data from which {other} has learned, so the results look better than they are."


AGAINST = {
    "core.compare_objects": "against objects that a person had marked",
    "core.compare_counts": "against counts that a person had made",
    "core.fit_to_counts": "against counts that a person had made",
    "core.compare_areas": "against areas that a person had marked",
}


def _in_words(sheet: _Sheet) -> str:
    """What the summary of a check says, for people who don't know the names of the numbers."""
    words = {
        "core.compare_objects": _objects,
        "core.compare_counts": _counts,
        "core.fit_to_counts": _counts,
        "core.compare_areas": _areas,
    }
    found = sheet.only
    return (
        words[sheet.step.type](found) if sheet.step.type in words and sheet.wire.output == "summary" and found else ""
    )


def _objects(found: dict[str, Any]) -> str:
    text = [f"In {_several(found['images'], 'image')}, a person had marked {_several(found['truth'], 'object')}."]
    if found["recall"] is not None:
        text.append(f"{found['matched']:,} of them were found (recall {found['recall']:.2f}).")
    if found["precision"] is not None:
        text.append(
            f"{found['matched']:,} of the {_several(found['found'], 'object')} that were found are real "
            f"(precision {found['precision']:.2f})."
        )
    if found["f1"] is not None:
        text.append(f"Together, that is an F1 score of {found['f1']:.2f}.")
    if found["count_error"] is not None:
        share = found["count_error_pct"]
        text.append(
            f"The count of an image is off by {short(found['count_error'])} on average"
            + (f", which is {share:.1f} % of the mean count." if share is not None else ".")
        )
    return " ".join(text)


def _counts(found: dict[str, Any]) -> str:
    text = f"{counts_in_words(found, 'count' if found['compared'] == 1 else 'counts')}."
    if found.get("lowest_score") is not None:
        text += " Each count was compared with a score that fits only the others."
    return text + _how_sure(found["compared"], "count")


def _areas(found: dict[str, Any]) -> str:
    return (
        f"In {_several(found['images'], 'image')}, {found['found_pct']:.1f} % of the area was found on average, and a "
        f"person had marked {found['truth_pct']:.1f} %. The cover of an image is off by {found['cover_error_pct']:.1f} "
        f"percentage points on average. Both agree in {100 * found['mean_overlap']:.0f} % of what at least one of them "
        f"has marked.{_how_sure(found['images'], 'image')}"
    )


def _how_sure(count: int, one: str) -> str:
    """Two counts can be right by chance."""
    if count == 1:
        return f" With only one {one}, nobody knows how good the others are."
    return f" With only {count} {one}s, the others can be off by more than twice as much." if count < ENOUGH else ""


def _several(count: int, one: str) -> str:
    return f"{count:,} {one}{'' if count == 1 else 's'}"


# --- results ---


def _results(sheets: list[_Sheet], albums: list[_Album], most: int) -> list[Block]:
    """The most important numbers first, then what one can see, and then the tables."""
    numbers = [(sheet, entries) for sheet in sheets if (entries := _numbers(sheet))]
    found: list[Block] = [Numbers(each, sheet.name if len(numbers) > 1 else "") for sheet, each in numbers]
    found += _albums(albums)
    for sheet in sheets:
        if tables := _tables(sheet, most):
            found += [Heading(sheet.name, 2), *tables]
    return [Heading("Results"), *found] if found else []


def _albums(albums: list[_Album]) -> list[Block]:
    return [block for album in albums if album.pictures for block in (Heading(album.name, 2), album.pictures)]


def _numbers(sheet: _Sheet) -> list[tuple[str, str]]:
    rows, first = sheet.rows, sheet.first
    images = [("Images", f"{len(rows.all):,}")] if len(rows.all) > 1 else []
    if rows.objects and not sheet.regions:
        return [*images, ("Objects", f"{len(rows):,}")]
    if len(rows) == 1:
        return [
            (_title(column.column), column.text(column.values[0]))
            for column in _measured(sheet)
            if np.isfinite(column.values[0])
        ][:TILES]
    if "count" not in first or not len(rows):
        return []
    found = [
        *(images if sheet.what == "Regions" else []),
        (sheet.what, f"{len(rows):,}"),
        ("Count, all together", short(np.nansum(rows.numbers("count").values))),
    ]
    for name in [name for name in first.names if name.startswith("density_per_")][-1:]:  # maps also have it per hectare
        density = rows.numbers(name)
        if np.isfinite(density.values).all():
            found.append((f"{_title(name)}, on average", density.text(density.values.mean())))
    return found


def _measured(sheet: _Sheet) -> list[Values]:
    """The columns with numbers, but not those that say which object it is, or where."""
    kinds = {column["name"]: column["kind"] for column in sheet.first.describe()["columns"]}
    hidden = {*POSITION, "object", "truth"} if sheet.rows.objects else ()
    return [
        sheet.rows.numbers(name) for name, kind in kinds.items() if kind in ("whole", "number") and name not in hidden
    ]


def _tables(sheet: _Sheet, most: int) -> list[Block]:
    if sheet.rows.objects and not sheet.regions:
        return _of_objects(sheet)
    if not len(sheet.rows):
        return [Words("This table is empty.", soft=True)]
    if len(sheet.rows) == 1 and len(_numbers(sheet)) == len(sheet.first.names) - (ITEM in sheet.first):
        return []  # the large numbers say it all
    found: list[Block] = [_rows(sheet, most)]
    if len(sheet.rows) > FEW and not sheet.checks:  # a check has its own summary
        found += _summary(sheet, [each for each in _measured(sheet) if _has_mean(each)])
    return found


def _rows(sheet: _Sheet, most: int) -> Grid:
    """The first rows, with the image in front if there are several."""
    rows, first, columns = sheet.rows, sheet.first, []
    if ITEM not in first and len(rows.all) > 1:
        columns.append(Column("Image", [name for name, table in rows.tables.items() for _ in range(len(table))][:most]))
    for column in first.describe()["columns"]:
        name, kind = column["name"], column["kind"]
        if kind == "shape" or (sheet.rows.objects and name in POSITION):
            continue
        if kind in ("whole", "number"):
            values = rows.numbers(name)
            grouped = values.unit is not None or name.startswith("count")
            numbers = values.values[:most]
            columns.append(Column(_title(name, values.unit), _written(numbers, values.whole, grouped), number=True))
        else:
            columns.append(Column(_title(name), [_word(value) for value in _values(rows, name, most)]))
    note = "" if len(rows) <= most else f"The first {most:,} of {len(rows):,} rows. Export table writes all of them."
    return Grid(columns, sheet.name, note)


def _values(rows: Rows, name: str, most: int) -> list[Any]:
    found: list[Any] = []
    for table in rows.all:
        if len(found) < most:
            found += table[name].tolist() if name in table else [None] * len(table)
    return found[:most]


def _written(values: np.ndarray, whole: bool, grouped: bool) -> list[str]:
    if whole:  # some may be missing, so these are no whole numbers for numpy
        return [NOTHING if np.isnan(each) else evenly(np.array([int(each)]), grouped)[0] for each in values]
    return evenly(values, grouped)


def _word(value: Any) -> str:
    if value is None or value == "":
        return NOTHING
    return {True: "yes", False: "no"}[value] if isinstance(value, bool) else str(value)


def _title(column: str, unit: str | None = None) -> str:
    """Without the unit, if it stands behind the number."""
    if column in CALLED:
        return CALLED[column]
    text = titled(column, unit) if unit else titled(column.removesuffix(f"_{unit_of(column)}"), None)
    return f"SD {text[3:]}" if text.startswith("Sd ") else text


def _has_mean(values: Values) -> bool:
    """The mean of years or numbers of plots says nothing, and neither does the mean of deviations."""
    return (values.unit is not None or values.column.startswith("count")) and not values.column.startswith("sd_")


def _of_objects(sheet: _Sheet) -> list[Block]:
    if not len(sheet.rows):
        return [Words("Nothing was found.", soft=True)]
    found = [*_summary(sheet, _measured(sheet)), *_kinds(sheet, "class"), *_kinds(sheet, "result")]
    return found or [Words(f"{_several(len(sheet.rows), 'object')}, without any measurement.", soft=True)]


def _summary(sheet: _Sheet, columns: list[Values]) -> list[Block]:
    """One row for each measurement."""
    columns = [each for each in columns if np.isfinite(each.values).any()]
    if not columns:
        return []
    steps: list[tuple[str, Callable[[np.ndarray], float]]] = [
        ("Mean", np.mean),
        ("SD", lambda values: np.std(values, ddof=1) if len(values) > 1 else np.nan),
        ("Smallest", np.min),
        ("Median", np.median),
        ("Largest", np.max),
    ]
    lines = []
    for each in columns:
        there = each.values[np.isfinite(each.values)]
        written = evenly(np.array([float(calculate(there)) for _, calculate in steps]))
        lines.append([_title(each.column, each.unit), f"{len(there):,}", *written])
    pairs = zip(["Measurement", sheet.what, *(name for name, _ in steps)], zip(*lines, strict=True), strict=True)
    columns_ = [Column(title, cells, number=title != "Measurement") for title, cells in pairs]
    return [Grid(columns_, f"{sheet.name}: all together")]


def _kinds(sheet: _Sheet, column: str) -> list[Block]:
    """How many objects each class has."""
    groups = {name: len(rows) for name, rows in sheet.rows.groups(column).items()} if column in sheet.first else {}
    if [*groups] in ([], ["none"]):
        return []
    order = sorted(groups, key=lambda name: -groups[name])
    shown, total = order[:KINDS], sum(groups.values())
    note = "" if len(order) <= KINDS else f"The {KINDS} most frequent of {len(order):,}."
    columns = [
        Column(titled(column, None), shown),
        Column("Objects", [f"{groups[name]:,}" for name in shown], number=True),
        Column("Share (%)", evenly(np.array([100 * groups[name] / total for name in shown])), number=True),
    ]
    return [Grid(columns, f"{sheet.name}: {column}", note)]


# --- how good it is ---

LARGE_NUMBERS = {
    "core.compare_objects": ("f1", "precision", "recall", "count_error_pct"),
    "core.compare_counts": ("compared", "error_pct", "bias_pct", "agreement"),
    "core.fit_to_counts": ("compared", "lowest_score", "error_pct", "error_before_pct", "bias_pct", "agreement"),
    "core.compare_areas": ("cover_error_pct", "cover_bias_pct", "mean_overlap", "images"),
}
MEANINGS = {
    "core.compare_objects": "Precision is the share of the found objects that are real, and recall the share of the "
    "real objects that were found. The F1 score is both in one number. 1 is perfect.",
    "core.compare_counts": "The error says by how much a count is off, whether too high or too low. The bias has a "
    "sign: below zero means too few. The agreement (Lin's concordance) is 1 if all counts are right.",
    "core.fit_to_counts": "The lowest score decides which objects count. It was fitted to counts by hand, but only if "
    "that brought them closer: each count was compared with a score that fits only the others. So the error is the one "
    "to expect in images that nobody has counted, and the more were counted, the surer that is. The error before is "
    "that of the usual score. The bias has a sign: below zero means too few. The agreement (Lin's concordance) is 1 if "
    "all counts are right.",
    "core.compare_areas": "The error is in percentage points of the area. The bias has a sign: below zero means too "
    "little. The overlap is what both have marked, as a share of what at least one of them has marked.",
}


def _checks(story: Story, sheets: list[_Sheet], albums: list[_Album], most: int) -> list[Block]:
    found: list[Block] = []
    doubts = {each.step.node: _too_good(story, each.step) for each in [*sheets, *albums] if each.step.used_by}
    meanings = {}
    for sheet in sheets:
        kind, only = sheet.step.type, sheet.only
        if not sheet.has_checked:
            continue
        found.append(Heading(sheet.name, 2))
        wanted = [name for name in LARGE_NUMBERS.get(kind, ()) if only.get(name) is not None]
        if sheet.wire.output == "summary" and wanted:
            values = {each.column: each for each in _measured(sheet)}
            found.append(Numbers([(_title(name), values[name].text(only[name])) for name in wanted]))
            found.append(_upright(sheet))
            meanings[kind] = MEANINGS[kind]
        else:
            found += _tables(sheet, most)
    if any(sheet.has_checked for sheet in sheets) or not sheets:
        found = [*_albums(albums), *found]
    found += [Words(text, soft=True) for text in meanings.values()]
    found = [Box("Too good", "\n\n".join(doubts.values()), warns=True), *found] if doubts and found else found
    return [Heading("How good is the result?"), *found] if found else []


def _upright(sheet: _Sheet) -> Grid:
    """A single row with many columns is easier to read from top to bottom."""
    values = [each for each in _measured(sheet) if np.isfinite(each.values[0])]
    return Grid(
        [
            Column("Measure", [_title(each.column, each.unit) for each in values]),
            Column(
                "Value", [f"{int(each.values[0]):,}" if each.whole else short(each.values[0]) for each in values], True
            ),
        ],
        sheet.name,
    )


# --- what went wrong, and how it was made ---


def _remarks(story: Story) -> list[Block]:
    entries = []
    for step in story.steps:
        lines = []
        if step.failed:
            reasons = [f"{item} ({message})" for item, message in step.failed.items()]
            lines.append(f"{len(step.failed):,} of {step.items:,} failed: {listed(reasons)}")
        if step.left_out:
            lines.append(f"Made without {listed(step.left_out)}.")
        messages: dict[str, list[str]] = {}
        for item, texts in step.warnings.items():
            for text in texts:
                messages.setdefault(text, []).append(item)
        for text, items in [*messages.items()][:MESSAGES]:
            where = (
                "" if step.items == 1 else f" ({items[0] if len(items) == 1 else f'{len(items):,} of {step.items:,}'})"
            )
            lines.append(f"{text}{where}")
        if len(messages) > MESSAGES:
            lines.append(f"And {len(messages) - MESSAGES:,} more. The record of the run (run.json) has all of them.")
        if lines:
            entries.append((step.title, lines))
    return [Heading("Errors and warnings"), Listing(entries)] if entries else []


def _method(story: Story) -> list[Block]:
    return [
        Heading("How the results were made"),
        Words(story.method),
        Words("You may use this text in the methods section of a paper.", soft=True),
        Heading("References"),
        References([(each["text"], each["link"]) for each in story.references]),
    ]


def _details(story: Story) -> list[Block]:
    steps = []
    for number, step in enumerate(story.steps, 1):
        about = [f"{step.type} {step.version}"]
        about += [f"{step.items:,} items"] if step.items > 1 else []
        about += ["on the graphics card"] if step.device == "gpu" else []
        settings = "; ".join(f"{name}: {value}" for name, value in step.settings)
        steps.append((f"{number}. {step.title}", [", ".join(about), *([settings] if settings else []), *step.notes]))
    found = [Details("All steps and their settings", [Listing(steps)])]
    if models := {step.model["file"]["sha256"]: step.model for step in story.steps if step.model}:
        found.append(Details("Models", [Listing([(card["name"], _about(card)) for card in models.values()])]))
    if files := list(dict.fromkeys((each["name"], each["bytes"], each["sha256"]) for each in story.files)):
        note = f"The first {FILES} of {len(files):,}. The record of the run (run.json) has all of them."
        columns = [
            Column("File", [name for name, _, _ in files[:FILES]]),
            Column("Size (kB)", [f"{size / 1000:,.0f}" for _, size, _ in files[:FILES]], number=True),
            Column("SHA-256", [content for _, _, content in files[:FILES]]),
        ]
        found.append(Details("Files that went in", [Grid(columns, "Files", note if len(files) > FILES else "")]))
    system = story.system
    computer = [system["system"], f"{system['processor']}, {system['memory_gb']:g} GB of memory"]
    computer += [system["gpu"]] if system["gpu"] else []
    versions = [("Nodoscope", [system["app"]]), ("Python", [system["python"]]), ("Computer", computer)]
    for pack, about in story.packs.items():
        libraries = ", ".join(f"{name} {version}" for name, version in about["libraries"].items())
        versions.append((f"Nodes: {pack}", [f"{about['version']}. {libraries}" if libraries else about["version"]]))
    found.append(Details("Versions and computer", [Listing(versions)]))
    return [Heading("Details"), *found]


def _about(card: dict[str, Any]) -> list[str]:
    """What a reader may want to know about a model."""
    use = {"yes": "Commercial use is allowed", "no": "Not for commercial use"}.get(card["commercial"], "")
    licence = ". ".join(filter(None, [card["licence"] and f"Licence: {card['licence']}", use, card["licence_note"]]))
    trained, most = (
        str(PixelSize(card[name], card[name], card.get("unit", "cm"))) if card.get(name) else ""
        for name in ("pixel_size", "coarsest")
    )
    size = trained and f"It was trained with pixels of {trained}" + (f" to {most}" if most else "")
    lines = [
        card["about"],
        card["trained_on"] and f"Trained on {card['trained_on']}",
        card["accuracy"] and f"Accuracy: {card['accuracy']}",
        size,
        licence,
        f"{card['file']['name']}, SHA-256 {card['file']['sha256']}",
        card["page"],
    ]
    return [line for line in lines if line]


# --- pictures ---


def _pictures(ctx: Context, wire: Wire[File], folder: Path, most: int, widest: float) -> Pictures | None:
    found, others, items = [], [], [*wire.items()]
    for number, (item, file) in enumerate(ctx.each(items, total=len(items), text="Pictures")):
        if len(found) == most:
            continue
        place = folder / f"{wire.node}-{wire.output}-{number}"
        picture = _reduced(file.path, place, widest, TALL if len(items) > 1 else TALLEST)
        if picture is None:
            others.append(file.name)
            continue
        path, width, height = picture
        caption = item if len(items) > 1 or item != "all" else ""
        about = f"Picture from {wire.title}{f': {caption}' if caption else ''}"
        found.append(Picture(path, about, caption, width, height))
    if others:
        ctx.warn(
            f"{listed(others)} from {wire.title} can't be shown. A report can only have PNG and JPEG files with up to "
            f"{MOST_PIXELS / 1e6:.0f} million pixels."
        )
    if not found:
        return None
    return Pictures(found, f"{len(found)} of {len(items):,} pictures" if len(items) > len(found) + len(others) else "")


def _reduced(source: Path, place: Path, widest: float, tallest: float) -> tuple[Path, float, float] | None:
    """A copy with as many pixels as a report needs, and its size on paper in millimetres."""
    Pillow.MAX_IMAGE_PIXELS = None  # there is a limit below
    try:
        with Pillow.open(source, formats=("PNG", "JPEG")) as picture:
            if picture.width * picture.height > MOST_PIXELS:
                return None
            dots = picture.info.get("dpi", (0, 0))[0]
            sideways = picture.getexif().get(ORIENTATION, 1) > 4
            across, down = picture.size[::-1] if sideways else picture.size
            plain = _plain(picture)
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        return None
    natural = across / dots * 25.4 if PRINTED <= dots <= 10 * PRINTED else widest
    width = max(1.0, min(natural, widest, tallest * across / down))
    path = place.with_suffix(".png")
    plain.save(path, optimize=True)
    if path.stat().st_size > LARGE:
        path.unlink()
        path = place.with_suffix(".jpg")
        plain.save(path, quality=90)
    return path, width, width * down / across


def _plain(picture: Pillow.Image) -> Pillow.Image:
    """Eight bits for each colour, the right way up, and white where nothing is."""
    picture.draft("RGB", (SHARP, SHARP))  # a JPEG file can be read at a smaller size
    ImageOps.exif_transpose(picture, in_place=True)
    if picture.mode.startswith("I"):  # 16 bits, of which Pillow would make white
        picture = Pillow.fromarray((np.asarray(picture) // 256).astype("uint8"))
    clear = picture.mode in ("RGBA", "LA", "PA") or "transparency" in picture.info
    if picture.mode != (mode := "RGBA" if clear else "RGB"):  # no second copy of a large picture
        picture = picture.convert(mode)
    picture.thumbnail((SHARP, SHARP), Pillow.Resampling.LANCZOS, reducing_gap=3)
    if not clear:
        return picture
    paper = Pillow.new("RGB", picture.size, "white")
    paper.paste(picture, mask=picture)
    return paper
