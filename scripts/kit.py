"""Files for people without a terminal: a double click starts Nodoscope, and gets what it needs the first time.

    npm run build                                      # in frontend/
    uv run --no-sync python scripts/website.py         # the manual
    uv run --no-sync python scripts/kit.py dist        # makes "dist/Nodoscope <version>.zip"
        --contact "Write to somebody@example.org."     # where the guide sends questions. It isn't kept anywhere
        --model young-crops --model deepforest-tree    # bring these along, so that nobody has to download them

The zip file has everything that somebody needs to try a version that isn't on PyPI: both packages, a start file for
Windows and one for macOS, and a guide. The start files come from scripts/start/. They get uv from the address and with
the checksum that uv.lock has for it, so that nothing has to be kept up to date by hand.

The file of such a model has to be on this computer, and training/cards/ has to have what its licence wants to go along.
The first start adds it to Nodoscope.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import tomllib
import zipfile
from calendar import timegm
from collections.abc import Iterable
from functools import cache
from hashlib import sha256
from pathlib import Path

import typst
from build import APP, EXPORT, ROOT, WITH_HASHES, build, export
from packaging.markers import Marker
from packaging.tags import compatible_tags, cpython_tags, mac_platforms
from packaging.utils import parse_wheel_filename

from nodoscope import installer
from nodoscope.core_nodes._font import BOLD, PLAIN
from nodoscope.engine.home import home
from nodoscope.engine.models import Models
from nodoscope.launch import NEWEST, NEWEST_ON_INTEL_MACS

LIBRARIES = "libraries.txt"  # each with its version and the checksums of its files, from uv.lock
START, CARDS = ROOT / "scripts" / "start", ROOT / "training" / "cards"
FILES = {"Start Nodoscope.cmd": "windows.cmd", "Start Nodoscope.command": "mac.command"}
UV_FOR = {  # the name in the start files, and how the file for it ends
    "WINDOWS": "-win_amd64.whl",  # also for ARM processors. Windows translates it, as it does with Python
    "MAC_ARM64": "-macosx_11_0_arm64.whl",
    "MAC_X86_64": "-macosx_10_12_x86_64.whl",
    "LINUX_X86_64": "-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
    "LINUX_AARCH64": "-manylinux2014_aarch64.manylinux_2_17_aarch64.musllinux_1_1_aarch64.whl",
}
MADE_ON_UNIX, PROGRAM, TEXT = 3, 0o100755, 0o100644  # so that a Mac knows which file can be started
PYTHON = 30  # megabytes that uv downloads for Python itself
CONTACT = "Tell the person who sent you this file."
MADE = (2026, 1, 1, 0, 0, 0)  # the same for every file, so that the same version always gives the same zip file


def start_files(version: str, *, models: bool = False) -> dict[str, str]:
    """The packages are in the folder "files" next to them. `models`: there are some, too, in "files/models"."""
    lock = read_lock()
    (uv,) = (library for library in lock if library["name"] == "uv")
    values = {
        "VERSION": version,
        "PYTHON": "{}.{}".format(*NEWEST),
        "PYTHON_ON_INTEL_MACS": "{}.{}".format(*NEWEST_ON_INTEL_MACS),
        "OLDEST_MACOS": str(oldest_macos(lock)),
        "UV": uv["version"],
    }
    for name, ending in UV_FOR.items():
        (file,) = (file for file in uv["wheels"] if file["url"].endswith(ending))
        values |= {f"UV_{name}": file["url"], f"UV_{name}_HASH": file["hash"].removeprefix("sha256:")}
        values[f"DOWNLOAD_{name}"] = str(first_download(lock, name))
    app, sdk = (f"{package}-{version}-py3-none-any.whl" for package in ("nodoscope", "nodoscope_sdk"))
    values |= {"APP": app, "SDK": sdk, "LIBRARIES": LIBRARIES}
    values |= {
        "MODELS_WINDOWS": '"%OURS%\\Scripts\\python.exe" -I -m nodoscope model "%HERE%files\\models" || goto failed',
        "MODELS_MAC": '  "$ours/bin/python" -I -m nodoscope model "$here/files/models" || failed',
    } if models else {"MODELS_WINDOWS": "", "MODELS_MAC": ""}  # fmt: skip
    return {name: _fill(START / source, values) for name, source in FILES.items()}


def _fill(path: Path, values: dict[str, str]) -> str:
    text = re.sub(r"@([A-Z0-9_]+)@", lambda found: values[found[1]], path.read_text(encoding="utf-8"))
    # Windows loses its way in a long batch file with other line ends, and reads letters like é in its own way.
    return text.encode("ascii").decode().replace("\n", "\r\n" if path.suffix == ".cmd" else "\n")


def read_lock() -> list[dict]:
    return tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]


def guide(version: str, contact: str = CONTACT, models: Iterable[str] = ()) -> bytes:
    """What people read before they start it: a PDF file with two pages. `models`: those that come along."""
    lock = read_lock()
    known = Models(home() / "models").known
    values = {
        "version": version,
        "contact": contact,
        "macos": oldest_macos(lock),
        "download": max(first_download(lock, name) for name in UV_FOR if not name.startswith("LINUX")),
        "stitching": round(installer.LARGE / 1e6),
        "kinds": len(known["dfine-s"].classes),
        # What a click downloads, in megabytes. Nothing if the model comes along
        **{name: 0 if name in models else round(card.file.bytes / 1e6) for name, card in known.items()},
    }
    with tempfile.TemporaryDirectory(prefix="nodoscope guide ") as fonts:
        for each in (PLAIN, BOLD):
            shutil.copy(each, fonts)
        return typst.compile(
            START / "guide.typ",
            root=ROOT,
            font_paths=[fonts],
            ignore_system_fonts=True,
            sys_inputs={name: str(value) for name, value in values.items()},
            pdf_standards=["ua-1"],  # for programs that read aloud
            timestamp=timegm(MADE),
        )


@cache
def libraries() -> dict[tuple[str, str], str]:
    """Names and versions of all that Nodoscope needs, and which computers need it."""
    lines = [line.partition(";") for line in export(EXPORT).splitlines()]
    return {tuple(library.strip().split("==")): only.strip() for library, _, only in lines}


def first_download(lock: list[dict], name: str) -> int:
    """All that the first start gets, in megabytes."""
    (uv,) = (library for library in lock if library["name"] == "uv")
    (tool,) = (file["size"] for file in uv["wheels"] if file["url"].endswith(UV_FOR[name]))
    return int(round(to_download(lock, name) + tool / 1e6 + PYTHON, -1))


def to_download(lock: list[dict], name: str) -> float:
    """How many megabytes the libraries have for one kind of computer."""
    system, _, machine = name.lower().partition("_")
    python = NEWEST_ON_INTEL_MACS if name == "MAC_X86_64" else NEWEST
    if system == "windows":
        platforms, about = ["win_amd64"], {"sys_platform": "win32", "platform_machine": "AMD64"}
    elif system == "mac":
        platforms, about = [*mac_platforms((26, 0), machine)], {"sys_platform": "darwin", "platform_machine": machine}
    else:
        platforms = [f"manylinux_2_{number}_{machine}" for number in range(40, 4, -1)] + [f"manylinux2014_{machine}"]
        about = {"sys_platform": "linux", "platform_machine": machine}
    order = [*cpython_tags(python, platforms=platforms), *compatible_tags(python, platforms=platforms)]
    place, total = {tag: number for number, tag in enumerate(order)}, 0
    for library in lock:
        only = libraries().get((library["name"], library.get("version")))
        if only is None or (only and not Marker(only).evaluate(about)):
            continue
        fitting = {}
        for file in library["wheels"]:
            tags = [place[tag] for tag in parse_wheel_filename(file["url"].rpartition("/")[2])[3] if tag in place]
            if tags:
                fitting[min(tags)] = file["size"]
        if not fitting:  # it would have to be compiled. Take the last version that has one, as for ONNX Runtime
            sys.exit(f"{library['name']} {library['version']} has no file for {name}.")
        total += fitting[min(fitting)]
    return total / 1e6


def oldest_macos(lock: list[dict]) -> int:
    """The oldest macOS for which every library has a file."""
    python, needed = "cp{}{}".format(*NEWEST), 0
    for library in lock:
        if (library["name"], library.get("version")) in libraries():
            names = [file["url"].rpartition("/")[2].removesuffix(".whl").split("-") for file in library["wheels"]]
            fitting = [name[-1] for name in names if name[-2] in (python, "abi3", "none")]
            versions = [
                int(found) for name in fitting for found in re.findall(r"macosx_(\d+)_\d+_(?:arm64|univ)", name)
            ]
            if versions and "any" not in fitting:
                needed = max(needed, min(versions))
    return needed


def model_files(models: Iterable[str]) -> dict[str, bytes]:
    """Each model with its card and with what its licence wants to go along."""
    here, files = Models(home() / "models"), {}
    for name in models:
        rights, card = CARDS / f"{name}.txt", here.known.get(name)
        if card is None or not rights.is_file():
            raise SystemExit(f"There is no model {name}, or {rights.relative_to(ROOT)} doesn't say who has made it.")
        path = here.path_of(card)
        content = path.read_bytes() if path.is_file() else b""
        if sha256(content).hexdigest() != card.file.sha256:
            raise SystemExit(f"The file of {card.name} isn't on this computer: uv run nodoscope model {name}")
        files |= {f"{name}.onnx": content, f"{name}.txt": rights.read_bytes()}
        files[f"{name}.json"] = card.model_dump_json(indent=2, exclude_defaults=True).encode()
    return files | {"Apache-2.0.txt": (CARDS / "Apache-2.0.txt").read_bytes()} if files else {}


def make(out: Path, contact: str = CONTACT, models: Iterable[str] = (), packages: Path | None = None) -> Path:
    """`packages`: a folder in which they are built already."""
    version = tomllib.loads((APP / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    name = f"Nodoscope {version}"
    along = model_files(models)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nodoscope kit ") as folder:
        if not packages:
            build(Path(folder))
        kit = out / f"{name}.zip"
        with zipfile.ZipFile(kit, "w", zipfile.ZIP_DEFLATED) as file:
            _add(file, f"{name}/Read me first.pdf", guide(version, contact, models))
            for title, text in start_files(version, models=bool(along)).items():
                _add(file, f"{name}/{title}", text.encode(), PROGRAM)
            for wheel in sorted((packages or Path(folder)).glob("*.whl")):
                _add(file, f"{name}/files/{wheel.name}", wheel.read_bytes())
            _add(file, f"{name}/files/{LIBRARIES}", export(WITH_HASHES).encode())
            for title, content in along.items():
                _add(file, f"{name}/files/models/{title}", content)
    return kit


def _add(file: zipfile.ZipFile, name: str, content: bytes, kind: int = TEXT) -> None:
    about = zipfile.ZipInfo(name, MADE)
    about.create_system, about.external_attr, about.compress_type = MADE_ON_UNIX, kind << 16, zipfile.ZIP_DEFLATED
    file.writestr(about, content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Make the zip file for people without a terminal.")
    parser.add_argument("folder", type=Path, nargs="?", default=Path("dist"))
    parser.add_argument("--contact", default=CONTACT, help="a sentence that says where to send questions")
    parser.add_argument("--model", action="append", default=[], help="bring this one along, for example young-crops")
    given = parser.parse_args()
    print(make(given.folder, given.contact, given.model))
