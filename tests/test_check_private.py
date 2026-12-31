"""The guard that keeps private terms out of the repository, run against small throwaway repositories."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_private.py"
spec = importlib.util.spec_from_file_location("check_private", SCRIPT)
assert spec and spec.loader
check_private = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_private)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "a repo. with spaces"
    folder.mkdir()
    git(folder, "init", "-q")
    git(folder, "config", "user.name", "Somebody")
    git(folder, "config", "user.email", "somebody@example.org")
    git(folder, "config", "core.hooksPath", "no-hooks")
    git(folder, "config", "nodoscope.terms", "of mine/terms.txt")
    (folder / "of mine").mkdir()
    (folder / "of mine" / "terms.txt").write_text("# comment\nacme\nre:Users[\\\\/]+Jane\n", encoding="utf-8")
    (folder / ".gitignore").write_text("of mine/\n", encoding="utf-8")
    monkeypatch.chdir(folder)
    return folder


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("made for ACME fields\n", 1),
        ("the pinnacmes are fine\n", 0),  # only whole words match
        ("open C:\\Users\\Jane\\data\n", 1),
        ("open c:/users/jane/data\n", 1),
        ("nothing to see\n", 0),
    ],
)
def test_staged_text(repo: Path, text: str, status: int) -> None:
    (repo / "notes.md").write_text(text, encoding="utf-8")
    git(repo, "add", ".")
    assert check_private.main(["--staged"]) == status


def test_reports_file_and_line_and_checks_names(repo: Path, capsys) -> None:
    (repo / "acme.md").write_text("one\ntwo acme\n", encoding="utf-8")
    git(repo, "add", ".")
    assert check_private.main(["--staged"]) == 1
    errors = capsys.readouterr().err
    assert "acme.md:2: 'acme'" in errors
    assert "file name:1: 'acme'" in errors


def test_unstaged_changes_do_not_count(repo: Path) -> None:
    note = repo / "notes.md"
    note.write_text("clean\n", encoding="utf-8")
    git(repo, "add", ".")
    note.write_text("acme\n", encoding="utf-8")
    assert check_private.main(["--staged"]) == 0


def test_history_finds_a_term_that_was_later_removed(repo: Path) -> None:
    note = repo / "notes.md"
    note.write_text("acme\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "First")
    note.write_text("clean\n", encoding="utf-8")
    git(repo, "commit", "-qam", "Second")
    assert check_private.main(["--all"]) == 0
    assert check_private.main(["--history"]) == 1


def test_history_reads_messages_and_authors(repo: Path) -> None:
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "Prepare for acme")
    assert check_private.main(["--history"]) == 1


def test_message_file_and_author(repo: Path) -> None:
    message = repo / "MESSAGE"
    message.write_text("Add nodes\n", encoding="utf-8")
    assert check_private.main(["--message", str(message)]) == 0
    git(repo, "config", "user.name", "Acme Bot")
    assert check_private.main(["--message", str(message)]) == 1


def test_the_list_is_found_from_any_folder(repo: Path, monkeypatch) -> None:
    (repo / "notes.md").write_text("acme\n", encoding="utf-8")
    git(repo, "add", ".")
    (repo / "inside").mkdir()
    monkeypatch.chdir(repo / "inside")
    assert check_private.main(["--staged"]) == 1


def test_without_a_list_there_is_nothing_to_check(repo: Path) -> None:
    git(repo, "config", "--unset", "nodoscope.terms")
    assert check_private.main(["--all"]) == 0


def test_a_list_that_has_gone_is_an_error(repo: Path) -> None:
    """Otherwise nobody would see that nothing guards the commits any more."""
    (repo / "of mine" / "terms.txt").unlink()
    assert check_private.main(["--all"]) == 1


def test_hooks_are_executable() -> None:
    """On macOS and Linux, Git skips a hook that isn't, and then nothing guards the commits."""
    root = SCRIPT.parents[1]
    listing = subprocess.run(
        ["git", "ls-files", "-s", ".githooks", "scripts/ci.sh"], cwd=root, check=True, capture_output=True, text=True
    ).stdout.splitlines()
    assert len(listing) == 3
    assert [line for line in listing if not line.startswith("100755")] == []
