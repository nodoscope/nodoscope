"""Stop private terms from entering the repository.

    python scripts/check_private.py --staged             # what is about to be committed (pre-commit hook)
    python scripts/check_private.py --message FILE       # a commit message (commit-msg hook)
    python scripts/check_private.py --all                # every tracked file
    python scripts/check_private.py --history            # every commit: content, names, messages, authors

The terms are in a file that isn't part of the repository, one in each line. Git knows where, only on your computer:

    git config nodoscope.terms ../my-terms.txt

Without this setting there is nothing to check and the script succeeds. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

SETTING = "nodoscope.terms"


def terms_file() -> Path | None:
    """Beginning at the top of the repository, wherever this is called."""
    asked = subprocess.run(["git", "config", "--get", "--type=path", SETTING], capture_output=True, encoding="utf-8")
    if not (place := asked.stdout.strip()):
        return None
    return Path(git("rev-parse", "--show-toplevel").decode("utf-8").strip(), place)


def load_patterns(path: Path) -> list[re.Pattern[str]]:
    patterns = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        source = line[3:] if line.startswith("re:") else rf"(?<!\w){re.escape(line)}(?!\w)"
        patterns.append(re.compile(source, re.IGNORECASE))
    return patterns


def find(text: str, patterns: Iterable[re.Pattern[str]]) -> Iterator[tuple[int, str]]:
    """Line number and matched text of every hit."""
    for pattern in patterns:
        for match in pattern.finditer(text):
            yield text.count("\n", 0, match.start()) + 1, match.group(0)


def git(*args: str, given: bytes | None = None) -> bytes:
    return subprocess.run(["git", *args], input=given, check=True, capture_output=True).stdout


def fields(output: bytes) -> list[str]:
    return [field.decode("utf-8", "replace") for field in output.split(b"\0") if field]


def contents(objects: list[tuple[str, str]]) -> Iterator[tuple[str, str]]:
    """(name, text) for every (object id, name) that is a file.

    One git process reads them all. Starting one per file takes a fifth of a second each on Windows.
    """
    data = git("cat-file", "--batch", given="".join(f"{oid}\n" for oid, _ in objects).encode())
    at = 0
    for _, name in objects:
        end = data.index(b"\n", at)
        header = data[at:end].split()  # id, type, size
        at = end + 1
        if len(header) != 3:  # "missing", for example a submodule
            continue
        size = int(header[2])
        if header[1] == b"blob":
            yield name, data[at : at + size].decode("utf-8", "replace")
        at += size + 1


def sources(args: argparse.Namespace) -> Iterator[tuple[str, str]]:
    """(where, text) of everything to check. File names are checked too."""
    if args.message:
        yield "commit message", args.message.read_text(encoding="utf-8", errors="replace")
        yield "commit author", git("var", "GIT_AUTHOR_IDENT").decode("utf-8", "replace")
        return
    if args.history:
        for commit in fields(git("log", "--all", "-z", "--format=%h%n%an%n%ae%n%cn%n%ce%n%B")):
            short, _, text = commit.partition("\n")
            yield f"{short} message or author", text
        listed = set(fields(git("log", "--all", "-z", "--format=", "--name-only", "--no-renames")))
        lines = git("rev-list", "--all", "--objects", "--no-object-names").decode().split()
        named = git("rev-list", "--all", "--objects").decode("utf-8", "replace").splitlines()
        where = dict(line.split(" ", 1) for line in named if " " in line)
        objects = [(oid, f"history of {where.get(oid, oid[:10])}") for oid in lines]
    elif args.all:
        entries = [entry.split("\t", 1) for entry in fields(git("ls-files", "-s", "-z"))]
        objects = [(meta.split()[1], name) for meta, name in entries]
        listed = {name for _, name in objects}
    else:
        raw = fields(git("diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "--diff-filter=d", "-z"))
        objects = [(meta.split()[3], name) for meta, name in zip(raw[::2], raw[1::2], strict=True)]
        listed = {name for _, name in objects}
    for name in sorted(listed):
        yield "file name", name.strip("\n")
    yield from contents(objects)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stop private terms from entering the repository.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--all", action="store_true")
    mode.add_argument("--history", action="store_true")
    mode.add_argument("--message", type=Path)
    parser.add_argument("--terms", type=Path, default=None)
    args = parser.parse_args(argv)

    place = args.terms or terms_file()
    if not place:
        print(f"Git has no setting {SETTING} here, so there are no private terms to check.")
        return 0
    if not place.is_file() or not (patterns := load_patterns(place)):
        print(f"There are no terms in {place}. Is the setting {SETTING} right?", file=sys.stderr)
        return 1
    hits = [(where, line, text) for where, content in sources(args) for line, text in find(content, patterns)]
    for where, line, text in hits:
        print(f"PRIVATE  {where}:{line}: {text!r}", file=sys.stderr)
    if hits:
        print(f"{len(hits)} private term(s) found. Remove them before you commit.", file=sys.stderr)
        return 1
    print("No private terms found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
