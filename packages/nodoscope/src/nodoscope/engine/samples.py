"""Sample data for the templates. A little is part of the package. The rest is downloaded from its publisher when
somebody asks for it, and checked."""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from pydantic import JsonValue

from nodoscope.contracts import Workflow
from nodoscope.engine.download import fetch

PREFIX = "sample:"
DONE = "sample.json"  # written last, so a folder without it isn't complete
BUNDLED = Path(__file__).parents[1] / "samples"  # small ones, which are part of the package


@dataclass(frozen=True)
class Archive:
    url: str
    sha256: str
    size: int


@dataclass(frozen=True)
class Sample:
    title: str
    about: str
    page: str
    licence: str
    cite: str
    archives: dict[str, Archive]
    unpack: Callable[[dict[str, zipfile.ZipFile], Path], None]

    @property
    def size(self) -> int:
        return sum(archive.size for archive in self.archives.values())


def folder_of(name: str, samples: Path) -> Path | None:
    """Where this sample data is, if it is on this computer."""
    return next((place / name for place in (BUNDLED, samples) if (place / name / DONE).is_file()), None)


def is_there(name: str, samples: Path) -> bool:
    return folder_of(name, samples) is not None


def on_this_computer(samples: Path) -> dict[str, str]:
    """Names and titles."""
    names = [path.parent.name for path in sorted(BUNDLED.glob(f"*/{DONE}"))] + list(SAMPLES)
    found = {name: folder for name in names if (folder := folder_of(name, samples))}
    return {name: json.loads((folder / DONE).read_text(encoding="utf-8"))["title"] for name, folder in found.items()}


def needed(workflow: Workflow) -> list[str]:
    """The names of the sample data that a workflow reads."""
    values = [value for use in workflow.nodes.values() if use.mode == "run" for value in use.params.values()]
    texts = [text for value in values for text in (value if isinstance(value, list) else [value])]
    found = [text.removeprefix(PREFIX) for text in texts if isinstance(text, str) and text.startswith(PREFIX)]
    return list(dict.fromkeys(name.partition("/")[0] for name in found))


def cited(chosen: JsonValue) -> list[tuple[str, str]]:
    """If somebody chose sample data: how its publisher wants it to be cited, and its page."""
    bundled = {path.parent.name: path for path in BUNDLED.glob(f"*/{DONE}")}
    found = []
    for text in chosen if isinstance(chosen, list) else [chosen]:
        name = text.removeprefix(PREFIX).partition("/")[0] if isinstance(text, str) and text.startswith(PREFIX) else ""
        if name in SAMPLES:
            found.append((SAMPLES[name].cite, SAMPLES[name].page))
        elif name in bundled:
            about = json.loads(bundled[name].read_text(encoding="utf-8"))
            found.append((about["cite"], about["page"]))
    return list(dict.fromkeys(found))


def get(name: str, samples: Path, progress: Callable[[int, int], None] = lambda done, total: None) -> Path:
    """Download and unpack. `progress` gets the bytes that are there, and the bytes in total."""
    sample, folder = SAMPLES[name], samples / name
    if is_there(name, samples):
        return folder
    before = 0
    paths: dict[str, Path] = {}
    for kind, archive in sample.archives.items():
        path = samples / ".downloads" / f"{archive.sha256[:16]}.zip"
        paths[kind] = fetch(
            archive.url,
            path,
            archive.sha256,
            archive.size,
            lambda done, start=before: progress(start + done, sample.size),
        )
        before += archive.size
    archives = {kind: zipfile.ZipFile(path) for kind, path in paths.items()}
    try:
        sample.unpack(archives, folder)
    finally:
        for archive in archives.values():
            archive.close()
    about = {"title": sample.title, "page": sample.page, "licence": sample.licence, "cite": sample.cite}
    (folder / DONE).write_text(json.dumps(about, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for path in paths.values():
        path.unlink()
    return folder


def members(archive: zipfile.ZipFile, ending: str) -> dict[str, zipfile.ZipInfo]:
    """The files with this ending, by name without folders. So no entry can be written outside the chosen folder."""
    found = {}
    for entry in archive.infolist():
        path = PurePosixPath(entry.filename.replace("\\", "/"))
        if path.suffix.lower() == ending and not path.name.startswith("._"):  # those are leftovers of macOS
            found[path.name] = entry
    return found


def copy(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, path: Path, most: int = 2**30) -> None:
    if entry.file_size > most:
        raise ValueError(f"{entry.filename} is larger than expected.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(archive.read(entry))


# --- the samples ---


def _nuclei(archives: dict[str, zipfile.ZipFile], folder: Path) -> None:
    """images/<name>.tif, and truth/<training, validation or test>/<name>.png as the publisher divided them."""
    for name, entry in members(archives["images"], ".tif").items():
        copy(archives["images"], entry, folder / "images" / name)
    masks, lists = members(archives["masks"], ".png"), members(archives["metadata"], ".txt")
    for part in ("training", "validation", "test"):
        for name in archives["metadata"].read(lists[f"{part}.txt"]).decode().split():
            mask = PurePosixPath(name).name
            copy(archives["masks"], masks[mask], folder / "truth" / part / mask)


def _orchard(archives: dict[str, zipfile.ZipFile], folder: Path) -> None:
    for name, entry in members(archives["photos"], ".jpg").items():
        copy(archives["photos"], entry, folder / "photos" / name)


BBBC = "https://data.broadinstitute.org/bbbc/BBBC039"
ZENODO = "https://zenodo.org/api/records"
SAMPLES = {
    "nuclei": Sample(
        title="200 images of cell nuclei, with every nucleus outlined by hand",
        about="Human U2OS cells, 696 x 520 pixels of 0.645 µm, 23,615 nuclei. BBBC039 of the Broad Institute.",
        page="https://bbbc.broadinstitute.org/BBBC039",
        licence="CC0-1.0",
        cite=(
            "We used image set BBBC039v1 Caicedo et al. 2018, available from the Broad Bioimage Benchmark Collection "
            "[Ljosa et al., Nature Methods, 2012]."
        ),
        archives={
            "images": Archive(
                f"{BBBC}/images.zip", "6f30a5d4fe38c928ded972704f085975f8dc0d65d9aa366df00e5a9d449fddd7", 77_915_748
            ),
            "masks": Archive(
                f"{BBBC}/masks.zip", "f9e6043d8ca56344a4886f96a700d804d6ee982f31e2b2cd3194af2a053c2710", 2_753_811
            ),
            "metadata": Archive(
                f"{BBBC}/metadata.zip", "a2c1f900bed9ba92a99553efd4c2ae98598433691c7401d818653ab61110deb2", 17_816
            ),
        },
        unpack=_nuclei,
    ),
    "orchard": Sample(
        title="86 drone photos of a pistachio orchard in Spain",
        about="Straight down from 55 m, 5472 x 3078 pixels of 1.3 cm, 80 % overlap, with positions.",
        page="https://doi.org/10.5281/zenodo.7271542",
        licence="CC BY 4.0",
        cite=(
            "Vélez et al. (2022), High-Resolution UAV RGB Imagery Dataset for Precision Agriculture and 3D "
            "Photogrammetric Reconstruction Captured over a Pistachio Orchard (Pistacia vera L.) in Spain, "
            "https://doi.org/10.3390/data7110157"
        ),
        archives={
            "photos": Archive(
                f"{ZENODO}/7271542/files/images_nadir_RGB.zip/content",
                "157216a972e555d700ad3c981318de349479f7bafa3c69f26a990e8826c78f2e",
                630_278_302,
            ),
        },
        unpack=_orchard,
    ),
}
