"""Which rows of two tables belong together, although people write names in their own way."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, NamedTuple

from nodoscope.core_nodes._open import ENDINGS
from nodoscope.core_nodes._regions import NAMED, listed
from nodoscope_sdk import NodeError, Table
from nodoscope_sdk.rows import SHAPE

ITEM = "item"
#: What people call a column with names, the best first. An id can also be the number of a row.
HEADINGS = tuple(name for name in NAMED if name != "id")
IMAGES = (
    ITEM, "image", "photo", "picture", "file", "filename", "file name", "file_name", "image_name", "image_path",
    "image_id", "path", "map",
)  # fmt: skip


class Names(NamedTuple):
    """The image and the region of each row. None: it isn't about a region, or nobody says which image it is."""

    images: list[Any]
    regions: list[Any]

    def add(self, images: Iterable[Any], regions: Iterable[Any]) -> None:
        self.images.extend(images)
        self.regions.extend(regions)

    @property
    def of_regions(self) -> bool:
        return any(region is not None for region in self.regions)

    @property
    def shown(self) -> list[Any]:
        return [image if region is None else region for image, region in zip(*self, strict=True)]

    @property
    def keys(self) -> list[tuple[Any, Any]]:
        return [(image_key(image), key_of(region)) for image, region in zip(*self, strict=True)]


def key_of(name: Any) -> tuple[int | str, ...] | None:
    """ "Plot 01", "plot-1" and "PLOT_1" are the same, and so are 1, 1.0 and "1". None: there is no name."""
    if name is None or name != name:
        return None
    text = _text(name).strip().casefold()
    parts = re.findall(r"[^\W\d_]+|\d+", text)
    return tuple(int(part) if part.isdecimal() else part for part in parts) or ((text,) if text else None)


def image_key(name: Any) -> tuple[int | str, ...] | None:
    """The same for an image, which people may write with its folder and its ending. Some have two, as in a.JPG.tif."""
    if isinstance(name, str):
        name = re.split(r"[\\/]", name)[-1]
        while ending := next((each for each in ENDINGS if name.casefold().endswith(each)), None):
            name = name[: -len(ending)]
    return key_of(name)


def names_in(
    table: Table, known: Names, image: str | None = None, chosen: str | None = None
) -> tuple[Names, list[str]]:
    """What the rows of a table by hand belong to, and which columns say so.

    `image`: all of them are about this one. `chosen`: the column that the user wants.
    """
    regions = known.of_regions
    of_region = (chosen or column_with(table, known.regions)) if regions else None
    of_image = None
    if image is None:
        by_name = regions or not chosen
        of_image = column_with(table, known.images, images=True, without=of_region) if by_name else chosen
    if not (of_region if regions else image or of_image):
        likely = [name for name in table.names if name.casefold() in (HEADINGS if regions else IMAGES)]
        nothing_fits(known, table[(likely or table.names)[0]].tolist())
    images, places = (table[name].tolist() if name else [None] * len(table) for name in (of_image, of_region))
    return Names(images if image is None else [image] * len(table), places), [*filter(None, (of_region, of_image))]


def column_with(table: Table, names: list[Any], images: bool = False, without: str | None = None) -> str | None:
    """The column with these names: the one that is called like that, or else the only one that holds them.

    With names such as 1, 2 and 3, a column with counts or repetitions seems to hold them as well.
    """
    key, headings = (image_key, IMAGES) if images else (key_of, HEADINGS)
    wanted = {key(name) for name in names} - {None}
    held: dict[str, int] = {}
    for column in table.names:
        if column in (SHAPE, without):
            continue
        values, called = table[column].tolist(), column.casefold() in headings
        # Hardly anybody calls a photo 3, but a column with numbers often has a 3.
        if called or not images or any(isinstance(value, str) for value in values):
            held[column] = len({key(value) for value in values} & wanted)
    possible = sorted((column for column in held if held[column]), key=lambda column: -held[column])
    called = [column for column in possible if column.casefold() in headings]
    if called:
        return min(called, key=lambda column: headings.index(column.casefold()))
    if len(possible) > 1 and held[possible[1]] > held[possible[0]] / 2:
        raise NodeError(
            f"Which column has the names of the {'images' if images else 'regions'}: {listed(possible)}?",
            hint=f"Choose it in More settings, or call it {'Photo' if images else 'Plot'} in the file.",
        )
    return possible[0] if possible else None


def partners(known: Names, others: Names, where: str) -> list[int | None]:
    """The row of `others` that belongs to each row of `known`. A name that is there twice is an error."""
    rows: dict[tuple, int] = {}
    shown = others.shown
    for row, key in enumerate(others.keys):
        if key == (None, None):
            continue
        if key in rows:
            one, other = _text(shown[rows[key]]), _text(shown[row])
            text = f"{one} is there more than once" if one == other else f"{one} and {other} look the same"
            raise NodeError(f"{text} in {where}.", hint="Every row needs a name of its own.")
        rows[key] = row
    found = [rows.get((image, region), rows.get((None, region))) for image, region in known.keys]
    if found and all(row is None for row in found):
        nothing_fits(known, shown)
    return found


def nothing_fits(known: Names, others: Iterable[Any]) -> None:
    raise NodeError(
        "None of the names in the table fits.",
        hint=f"The result has {written(known.shown)}, and the table {written(others)}.",
    )


def written(names: Iterable[Any]) -> str:
    """The first of them, for a message."""
    return listed(list(dict.fromkeys(_text(name) for name in names))) or "nothing"


def _text(name: Any) -> str:
    return str(int(name) if isinstance(name, float) and name.is_integer() else name)
