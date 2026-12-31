"""What a program can do for a release.

    uv run --no-sync python scripts/release.py version 0.1.0   # writes it everywhere, also into the changelog
    uv run --no-sync python scripts/release.py check v0.1.0    # does everything fit to this tag?
    uv run --no-sync python scripts/release.py pack dist       # all files that people can get, and the notes

GitHub does the last two when somebody pushes a tag (.github/workflows/publish-pypi.yml). `pack` needs the built editor
and the manual, as scripts/build.py does.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE, DEMO = "https://nodoscope.github.io/docs/", "https://nodoscope.github.io/nodoscope/demo/"
HOME = "https://github.com/nodoscope/nodoscope"
UV = "https://docs.astral.sh/uv/getting-started/installation/"
RELEASE = re.compile(r"\d+\.\d+\.\d+((a|b|rc)\d+)?")  # with letters, it is one for testers
PLACES = {  # where the version is written by hand
    "packages/nodoscope/pyproject.toml": 'version = "{}"',
    "packages/nodoscope-sdk/pyproject.toml": 'version = "{}"',
    "packages/nodoscope/src/nodoscope/__init__.py": '__version__ = "{}"',
    "packages/nodoscope-sdk/src/nodoscope_sdk/__init__.py": '__version__ = "{}"',
}
CHANGELOG, NEXT = "CHANGELOG.md", "Unreleased"
NOT_YET = {  # what isn't true any more after the first release. A person has to write something better
    "README.md": ("There is no release yet", "until there is a release"),
    "packages/nodoscope/README.md": ("This is a first version for testers",),
    "documentation/index.md": ("Version 0.1 isn't released yet",),
    "documentation/guide/install.md": ("Version 0.1 isn't released yet",),
    "documentation/scripts/make_site.py": ("RELEASED = False",),
}
ASK = "Ask at github.com/nodoscope/nodoscope/issues."  # in the guide that comes with the zip file
KIT = "Nodoscope.zip"  # always the same name, so that a link to the newest one never changes


def read(place: str) -> str:
    return (ROOT / place).read_text(encoding="utf-8")


def write(place: str, text: str) -> None:
    (ROOT / place).write_text(text, encoding="utf-8", newline="\n")


def is_final(version: str) -> bool:
    return bool(re.fullmatch(r"[\d.]+", version))


def versions() -> dict[str, str]:
    """What stands in each place."""
    found = {place: re.findall(_pattern(form), read(place), re.MULTILINE) for place, form in PLACES.items()}
    if wrong := [place for place, there in found.items() if len(there) != 1]:
        raise SystemExit(f"There isn't exactly one version in {', '.join(wrong)}.")
    return {place: there[0] for place, there in found.items()}


def _pattern(form: str) -> str:
    before, after = map(re.escape, form.split("{}"))
    return rf"^{before}(.+){after}$"


def section(title: str, changelog: str) -> tuple[str, str]:
    """The day and the text below a heading such as "## 0.1.0 - 2027-01-15". Both are empty if there is none."""
    heading = rf"^## {re.escape(title)}(?: - (\d{{4}}-\d\d-\d\d))?\n(.*?)(?=^## |\Z)"
    found = re.search(heading, changelog, re.MULTILINE | re.DOTALL)
    return (found[1] or "", found[2].strip()) if found else ("", "")


def problems(tag: str) -> list[str]:
    """Why this tag can't become a release."""
    version = tag.removeprefix("v")
    if tag == version or not RELEASE.fullmatch(version):
        return [f'"{tag}" isn\'t a tag such as v0.1.0, or v0.1.0rc1 for testers.']
    found = [f"{place} has the version {there}." for place, there in versions().items() if there != version]
    if not is_final(version):
        return found
    day, text = section(version, read(CHANGELOG))
    if not day or not text:
        found.append(f"{CHANGELOG} has no section with a day for {version}.")
    for place in ("README.md", "packages/nodoscope/README.md"):
        if DEMO not in read(place):
            found.append(f"{place} doesn't lead to the demo.")
    pages = {place: " ".join(read(place).split()) for place in NOT_YET}  # a line may end anywhere in a sentence
    return found + [
        f'{place} still says "{text}".' for place in NOT_YET for text in NOT_YET[place] if text in pages[place]
    ]


def set_version(version: str) -> None:
    if not RELEASE.fullmatch(version.removesuffix(".dev0")):
        raise SystemExit(f"{version} isn't a version such as 0.1.0, 0.1.0rc1 or 0.2.0.dev0.")
    for place, form in PLACES.items():
        write(place, re.sub(_pattern(form), form.format(version), read(place), flags=re.MULTILINE))
    changelog = read(CHANGELOG)
    if is_final(version) and not section(version, changelog)[1]:
        write(CHANGELOG, changelog.replace(f"## {NEXT}\n", f"## {NEXT}\n\n## {version} - {date.today()}\n", 1))
    # The lock file and the list of nodes have it as well. The list takes it from what is installed.
    for command in (["uv", "sync"], [sys.executable, "scripts/generate.py"]):
        subprocess.run(command, cwd=ROOT, check=True)


def notes(version: str) -> str:
    """What stands on the page of the release."""
    text = section(version if is_final(version) else NEXT, read(CHANGELOG))[1]
    text = re.sub(r"\]\((?!https://)", f"]({HOME}/blob/v{version}/", text)  # there, a link can't begin in our folders
    first = "" if is_final(version) else "This version is for testers.\n\n"
    return f"""{first}**Without a terminal:** get `{KIT}` below. *Read me first* in it says how to start Nodoscope.

**With a terminal:** get [uv]({UV}), and type `uvx nodoscope@{version}`.

[What you need, and what to do if it doesn't start]({SITE}guide/install/)

{in_long_lines(text)}
"""


def in_long_lines(text: str) -> str:
    """On the page of a release, GitHub begins a new line wherever the file does."""
    return re.sub(r"(?<!\n)\n(?!\n| *(?:- |#|\||>|\d+\. )) *", " ", text)


def pack(out: Path) -> None:
    from build import build
    from kit import make

    (version,) = {*versions().values()}
    build(out)
    make(out, ASK, packages=out).replace(out / KIT)
    (out / "notes.md").write_text(notes(version), encoding="utf-8", newline="\n")
    for file in sorted(path for path in out.iterdir() if path.is_file() and not path.name.startswith(".")):
        print(f"{file.name}: {file.stat().st_size / 1e6:.2f} MB")


def main() -> None:
    parser = argparse.ArgumentParser(description="What a program can do for a release.")
    parts = parser.add_subparsers(dest="part", required=True)
    parts.add_parser("version", help="write a version everywhere").add_argument("version")
    parts.add_parser("check", help="does everything fit to this tag?").add_argument("tag")
    parts.add_parser("pack", help="make all files of a release").add_argument("folder", type=Path)
    given = parser.parse_args()
    if given.part == "version":
        set_version(given.version)
    elif given.part == "pack":
        pack(given.folder)
    elif found := problems(given.tag):
        raise SystemExit("\n".join(found))
    else:
        if is_final(given.tag.removeprefix("v")):  # the web site is about this version from now on
            subprocess.run([sys.executable, "scripts/website.py", "--check"], cwd=ROOT, check=True)
        print(f"Everything fits to {given.tag}.")


if __name__ == "__main__":
    main()
