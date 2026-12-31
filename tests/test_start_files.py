"""The files that people double-click who don't use a terminal.

The whole way, with everything that is downloaded, needs a network: `scripts/first_result.py --start-file`.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tomllib
import venv
import zipfile
from hashlib import sha256
from pathlib import Path
from types import ModuleType

import pypdf
import pytest

from nodoscope.contracts import read_workflow
from nodoscope.engine.models import Models
from nodoscope.templates import FOLDER

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
STRANGE = "Zoé & Søn (100% new!)"  # what people call their folders
VERSION, LIBRARIES = "0.9.8", "libraries.txt"


@pytest.fixture(scope="module")
def kit() -> ModuleType:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import kit
    finally:
        sys.path.pop(0)
    return kit


@pytest.fixture(scope="module")
def files(kit: ModuleType) -> dict[str, str]:
    return kit.start_files(VERSION)


@pytest.fixture
def ours(files: dict[str, str]) -> str:
    return files["Start Nodoscope.cmd" if WINDOWS else "Start Nodoscope.command"]


def start(text: str, folder: Path, *words: str) -> subprocess.CompletedProcess[str]:
    """As a double click does it, but nobody reads what it says."""
    place = folder / STRANGE
    place.mkdir(exist_ok=True)
    file = place / ("Start Nodoscope.cmd" if WINDOWS else "Start Nodoscope.command")
    file.write_bytes(text.encode())
    return subprocess.run(
        [*([] if WINDOWS else ["sh"]), file, *words],
        env={**os.environ, "NODOSCOPE_HOME": str(folder / f"home of {STRANGE}")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def test_they_get_what_the_lock_file_names(files: dict[str, str]) -> None:
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    windows, mac = files.values()
    for text, count in ((windows, 1), (mac, 4)):
        addresses, sums = (
            re.findall(r"https://files\.pythonhosted\.org/\S+?\.whl", text),
            re.findall(r"\b\w{64}\b", text),
        )
        assert len(addresses) == len(sums) == count
        for address, checksum in zip(addresses, sums, strict=True):
            assert f'{{ url = "{address}", hash = "sha256:{checksum}"' in lock
        assert not re.search(r"@[A-Z]", text)
    assert windows.isascii() and windows.count("\n") == windows.count("\r\n") and "\r" not in mac


def test_they_add_the_models_that_come_along(kit: ModuleType, files: dict[str, str]) -> None:
    """Before they write down that everything is ready, so that a start that was interrupted adds them, too."""
    windows, mac = kit.start_files(VERSION, models=True).values()
    for text, folder, ready in (
        (windows, "%HERE%files\\models", "echo %VERSION%"),
        (mac, "$here/files/models", 'echo "$version"'),
    ):
        steps = [text.index(step) for step in ("pip install", f'-m nodoscope model "{folder}"', ready)]
        assert steps == sorted(steps)
    assert not any("nodoscope model" in text for text in files.values())


def test_only_the_files_that_were_tested_are_installed(kit: ModuleType, files: dict[str, str]) -> None:
    """Also if somebody adds another file to a version that has been there for long."""
    for text in files.values():
        libraries, ours = re.findall(r"^.* pip install .*$", text, re.MULTILINE)
        assert "--no-deps --require-hashes -r" in libraries and kit.LIBRARIES in libraries and "--no-deps" in ours
    listed = re.split(r"\n(?=\S)", kit.export(kit.WITH_HASHES).strip())
    assert len(listed) == len(kit.libraries()) > 40
    assert all("==" in each and "--hash=sha256:" in each for each in listed)


def test_the_oldest_macos(kit: ModuleType, files: dict[str, str]) -> None:
    """Every library has to have a file for it. The documentation names it as well."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]
    oldest = kit.oldest_macos(lock)
    assert f'stop "Nodoscope needs macOS {oldest} or newer."' in files["Start Nodoscope.command"]
    assert f"macOS {oldest}" in (ROOT / "documentation/guide/install.md").read_text(encoding="utf-8")


def test_they_say_how_much_is_downloaded(files: dict[str, str]) -> None:
    """Whoever pays for each megabyte wants to know it before. The numbers come from the lock file."""
    windows, mac = files.values()
    sizes = [int(size) for size in re.findall(r"about (\d+) MB|download=(\d+)", windows + mac) for size in size if size]
    assert len(sizes) == 5 and all(250 <= size <= 500 for size in sizes), sizes


def test_the_guide_calls_things_by_their_names() -> None:
    """Whoever reads it looks for exactly these words on the page."""
    texts = json.loads((ROOT / "frontend/src/i18n/en.json").read_text(encoding="utf-8")).values()
    nodes = json.loads((FOLDER.parent / "core_nodes/nodes.json").read_text(encoding="utf-8"))["nodes"]
    templates = [read_workflow(path.read_text(encoding="utf-8")).name for path in FOLDER.rglob("*.nodoscope.json")]
    guide = (ROOT / "scripts/start/guide.typ").read_text(encoding="utf-8")
    names = re.findall(r"#ui\[([^]]+)\]", guide) + re.findall(r'^  \(\[.+?\], "([^"]+)", \[', guide, re.MULTILINE)
    assert len(names) > 12 and set(names) <= {*texts, *templates, *(node["name"] for node in nodes)}
    assert {"Start Nodoscope", "Start Nodoscope.command"} <= set(re.findall(r"#other\[([^]]+)\]", guide))


def test_the_guide_has_two_pages(kit: ModuleType) -> None:
    """And it says who helps, in the words of whoever sends it."""
    guide = pypdf.PdfReader(io.BytesIO(kit.guide(VERSION, "Call Ana [the *best*], #1.")))
    first, second = (" ".join(page.extract_text().split()) for page in guide.pages)
    assert f"Nodoscope {VERSION}" in first and "macOS 15" in first
    assert "Call Ana [the *best*], #1." in second and "(80 kinds)" in second
    assert "Count young crop plants" in second and "Count trees in a forest" in second
    sizes = [round(card.file.bytes / 1e6) for card in Models(Path()).known.values()]
    assert all(f"downloads a model after a click ({size} MB)" in second for size in sizes) and len(sizes) == 3


def test_the_guide_with_a_model_that_comes_along(kit: ModuleType) -> None:
    """Then it says nothing about a download."""
    guide = pypdf.PdfReader(io.BytesIO(kit.guide(VERSION, models=("young-crops", "deepforest-tree"))))
    _, second = (" ".join(page.extract_text().split()) for page in guide.pages)
    assert "Count young crop plants" in second and second.count("downloads a model") == 1


def test_opened_inside_of_the_zip_file(ours: str, tmp_path: Path) -> None:
    """Windows takes out only the file that is double-clicked."""
    done = start(ours, tmp_path)
    assert done.returncode == 1 and ("Extract All" if WINDOWS else "folder that it came in") in done.stdout
    assert not (tmp_path / f"home of {STRANGE}").exists()


def test_something_else_arrives(ours: str, tmp_path: Path) -> None:
    """Such as the page on which a hotel wants a password. It must not be started."""
    other = tmp_path / "other"
    other.write_bytes(b"Welcome to our network!")
    address = other.as_uri().replace("%", "%%" if WINDOWS else "%")
    beside = tmp_path / STRANGE / "files"
    beside.mkdir(parents=True)
    for file in (*(f"{package}-{VERSION}-py3-none-any.whl" for package in ("nodoscope", "nodoscope_sdk")), LIBRARIES):
        (beside / file).touch()
    done = start(re.sub(r"https://files\.pythonhosted\.org/\S+?\.whl", lambda _: address, ours), tmp_path)
    assert done.returncode == 1 and "That didn't work." in done.stdout, done.stdout + done.stderr
    program = tmp_path / f"home of {STRANGE}" / "program"
    assert [path.name for path in program.iterdir()] == ["uv.part"]


@pytest.mark.skipif(WINDOWS, reason="tests the other file")
@pytest.mark.parametrize("lacks", ["unzip", "shasum"])
def test_the_whole_first_start(kit: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lacks: str) -> None:
    """With a small uv that only writes down what it should do. No system has every program."""
    ours = kit.start_files(VERSION, models=True)["Start Nodoscope.command"]
    tool = re.search(r"uv-([\d.]+)-", ours)[1]
    small_uv = """#!/bin/sh
echo "$@" >>"$(dirname "$0")/asked.txt"
[ "$1" = venv ] || exit 0
for place; do :; done
mkdir -p "$place/bin" && printf '#!/bin/sh\\necho started "$@"\\n' >"$place/bin/python" && chmod +x "$place/bin/python"
"""
    wheel = tmp_path / "uv.whl"
    with zipfile.ZipFile(wheel, "w") as file:
        file.writestr("uv/__init__.py", "")  # a folder with the same name as the program
        file.writestr(f"uv-{tool}.data/scripts/uv", small_uv)
    text = re.sub(r"https://files\.pythonhosted\.org/\S+?\.whl", lambda _: wheel.as_uri(), ours)
    text = re.sub(r"\b\w{64}\b", sha256(wheel.read_bytes()).hexdigest(), text)
    programs = tmp_path / "programs"
    programs.mkdir()
    for folder in os.environ["PATH"].split(os.pathsep):
        for program in Path(folder).glob("*"):
            if program.name != lacks and not (programs / program.name).is_symlink():
                (programs / program.name).symlink_to(program)
    monkeypatch.setenv("PATH", str(programs))
    beside = tmp_path / STRANGE / "files"
    beside.mkdir(parents=True)
    for file in (*(f"{package}-{VERSION}-py3-none-any.whl" for package in ("nodoscope", "nodoscope_sdk")), LIBRARIES):
        (beside / file).touch()
    for first in (True, False):
        done = start(text, tmp_path, "edit")
        assert done.returncode == 0 and "started -I -m nodoscope edit" in done.stdout, done.stdout + done.stderr
        assert (f"started -I -m nodoscope model {beside}/models" in done.stdout) == first
    program = tmp_path / f"home of {STRANGE}" / "program"
    asked = (program / "asked.txt").read_text(encoding="utf-8").splitlines()
    assert [line.split()[0] for line in asked] == ["python", "venv", "pip", "pip"]  # and the second time nothing
    assert sorted(path.name for path in program.iterdir()) == [VERSION, "asked.txt", f"uv-{tool}"]


def test_the_second_time_it_only_starts_nodoscope(ours: str, tmp_path: Path) -> None:
    """And no file of the user can take the place of a library, whatever is in the folder where it runs."""
    place = tmp_path / f"home of {STRANGE}" / "program" / VERSION
    venv.create(place, symlinks=not WINDOWS)
    packages = place / "Lib/site-packages" if WINDOWS else next(place.glob("lib/python*/site-packages"))
    (packages / "nodoscope").mkdir()
    (packages / "nodoscope" / "__main__.py").write_text(
        "import os, sys\nprint(sys.argv[1:], os.getcwd() == os.path.expanduser('~'), sys.flags.isolated)\n"
        "sys.exit(len(sys.argv) - 2)\n"
    )
    (place / "ready.txt").write_text(VERSION)
    done = start(ours, tmp_path, "edit")
    assert done.returncode == 0 and "['edit'] True 1" in done.stdout, done.stdout + done.stderr
    assert start(ours, tmp_path, "edit", "a b").returncode == 1
