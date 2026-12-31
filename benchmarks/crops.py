"""Photos of young crop plants from above, in which people have marked every plant.

Two open datasets, both CC-BY-4.0, 2 GB together:

- Three crops: 189 plots of maize, sugar beet and sunflower at 14 places in France, with 16,000 plants. Made by INRAE
  and others, https://zenodo.org/records/4890370, described in https://doi.org/10.1101/2021.04.27.441631
- MatchPlant: 27 photos of a maize field in the USA with 8,701 plants, in three lines of the flight,
  https://doi.org/10.5281/zenodo.14856123, described in https://doi.org/10.1016/j.atech.2026.102421

`TEST` was chosen before the first training, and no network of ours has seen it. Line 3 of MatchPlant is another part of
a field that the training knows. The other seven are at places that it doesn't know.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from typing import NamedTuple

import numpy as np
from remote import Remote

ZENODO = "https://zenodo.org/api/records"
THREE_CROPS, PHOTOS, MARKS = "UAVmulticrop.zip", "UAV images.zip", "Annotation file.zip"
#: Where each archive is, and the SHA-256 of the list of its files: name, size and check value of each
ARCHIVES = {
    THREE_CROPS: (4890370, "3859a864b5f4d4b24f59c53c9dbd1d7ccdc1d568510658639f721d0e5d3585c1"),
    PHOTOS: (14856123, "ac0d0a13c9233bac6139aa5e2e4ba7dc4d3ee00b1ff6cbddfa1062a682bb3738"),
    MARKS: (14856123, "fcfbbe9f543982e12bdda75fca5241833925647de33890ff47f7d7ee4b71e5fd"),
}
CROPS = {"maize": "maize", "sugarbeet": "sugar beet", "sunflower": "sunflower"}  # folder and name
#: Millimetres. For MatchPlant, from the rows: they are 294 pixels apart, and 36 inches is usual there. The article
#: gives 3 mm for the map that was made of the photos.
PIXEL, PIXEL_OF_MATCHPLANT = 2.5, 3.0
#: The first and the last number of the photos in each line of the flight
LINES = {"line 1": (14, 65), "line 2": (309, 364), "line 3": (647, 700)}

TEST = (
    "maize/line 3",
    "maize/1_hermine_2019_1",
    "maize/2_blois_2019_1",
    "maize/3_menainville_2016_1",
    "sugar beet/2_bucy_2017_1",
    "sugar beet/3_bucy_2017_2",
    "sunflower/1_terres_inovia_2019_1",
    "sunflower/3_rivière_2017_1",
)


class Field(NamedTuple):
    """The photos of one flight over one field."""

    name: str
    crop: str
    pixel: float  # millimetres
    photos: list[Path]
    marks: list[Path]  # COCO files


def fields(folder: Path, names: tuple[str, ...] = ()) -> list[Field]:
    """These fields, or all of them. What isn't in the folder yet is downloaded, each file on its own.

    Who has the archives already can put them into the folder, and nothing is downloaded.
    """
    return [*_three_crops(folder, names), *_matchplant(folder, names)]


def _three_crops(folder: Path, names: tuple[str, ...]) -> list[Field]:
    archive, found = _Archive(folder, THREE_CROPS), []
    for table in (name for name in archive.files if name.endswith(".json")):
        crop, session = CROPS[table.split("/")[1]], table.split("/")[2].removesuffix(".json")
        if (name := f"{crop}/{session}") in names or not names:
            photos = [each for each in archive.files if each.startswith(f"{table.removesuffix('.json')}/")]
            found.append(Field(name, crop, PIXEL, [archive.get(each) for each in photos], [archive.get(table)]))
    return found


def _matchplant(folder: Path, names: tuple[str, ...]) -> list[Field]:
    found = []
    for line, (first, last) in LINES.items():
        if (name := f"maize/{line}") in names or not names:
            photos, marks = (
                [archive.get(each) for each in archive.files if first <= int(each.split("DJI_")[1][:4]) <= last]
                for archive in (_Archive(folder, PHOTOS), _Archive(folder, MARKS))
            )
            found.append(Field(name, "maize", PIXEL_OF_MATCHPLANT, photos, marks))
    return found


class _Archive:
    """A ZIP file on this computer or on the server."""

    def __init__(self, folder: Path, name: str) -> None:
        record, wanted = ARCHIVES[name]
        self._folder, self._list = folder / Path(name).stem, folder / f"{name}.txt"
        self._place = folder / name
        self._address = f"{ZENODO}/{record}/files/{name.replace(' ', '%20')}/content"
        self._open: zipfile.ZipFile | None = None
        folder.mkdir(parents=True, exist_ok=True)
        if not self._list.exists():
            about = sorted(
                f"{each.filename} {each.file_size} {each.CRC:08x}"
                for each in self._archive.infolist()
                if not each.is_dir()
            )
            self._list.write_text("\n".join(about), encoding="utf-8", newline="\n")
        if hashlib.sha256(self._list.read_bytes()).hexdigest() != wanted:
            raise SystemExit(f"{name} isn't the file that was expected.")
        self.files = [each.rsplit(" ", 2)[0] for each in self._list.read_text(encoding="utf-8").split("\n")]

    @property
    def _archive(self) -> zipfile.ZipFile:
        if self._open is None:
            self._open = zipfile.ZipFile(self._place if self._place.exists() else Remote(self._address))
        return self._open

    def get(self, name: str) -> Path:
        """One of its files. Reading it compares its check value."""
        path = self._folder.joinpath(*name.split("/")[1:])
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(f"{path.name}.part")
            part.write_bytes(self._archive.read(name))
            part.replace(path)
        return path


def plants(field: Field) -> dict[str, np.ndarray]:
    """For each photo: left, top, right and bottom of every plant."""
    found: dict[str, list] = {path.name: [] for path in field.photos}
    for path in field.marks:
        marks = json.loads(path.read_text(encoding="utf-8"))
        names = {each["id"]: each["file_name"] for each in marks["images"]}
        for each in marks["annotations"]:
            left, top, width, height = each["bbox"]
            found[names[each["image_id"]]].append([left, top, left + width, top + height])
    return {name: np.array(boxes, float).reshape(-1, 4) for name, boxes in found.items()}
