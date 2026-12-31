"""What somebody can send who needs help. It should say enough, and nothing about the folders of this computer."""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path

import pytest

from nodoscope import doctor
from nodoscope.contracts import read_workflow
from nodoscope.server import problem

from ..engine.tools import flow
from .conftest import Server, adding
from .test_routes import old_files


@pytest.fixture(autouse=True)
def computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real checks start programs."""
    found = [doctor.Check("Memory", doctor.Status.OK, "4 GB free"), doctor.Check("uv", doctor.Status.FAIL, "not found")]
    monkeypatch.setattr(problem.doctor, "run_checks", lambda _: found)


def report(server: Server, **query: str) -> str:
    answer = server.client.get("/api/problem-report", params=query, headers={"User-Agent": "Firefox 150"})
    assert answer.status_code == 200 and answer.headers["content-type"] == "text/plain; charset=utf-8"
    found = re.fullmatch(r'attachment; filename="(.*)"', answer.headers["content-disposition"])
    assert re.fullmatch(r"Nodoscope problem \d{4}-\d\d-\d\d \d\d\.\d\d\.txt", found[1])
    return answer.text


def part(text: str, title: str) -> str:
    """The lines below this title."""
    return re.search(rf"^{re.escape(title)}\n-+\n(.*?)(?:\n\n\n|\Z)", text, re.MULTILINE | re.DOTALL)[1]


def test_it_says_what_went_wrong(server: Server) -> None:
    old_files(server.folder / "in", a=1, b="broken", c=3)
    server.finish(adding(fail_at=3))
    text = report(server, results=server.check(adding(fail_at=3))["results"])
    assert text.startswith("A problem with Nodoscope\n") and "Please write it here:" in text
    load, add, everything = re.split(r"\n(?=\w)", part(text, "The workflow"))
    assert (
        load == "failed      load (fake_pack.load 1.0.0): 2 done, 1 failed\n    b: b.txt is broken. Take another one."
    )
    assert add.startswith(
        "failed      add (fake_pack.add 1.0.0): 1 done, 1 failed, 1 skipped\n    c: ValueError: 3 isn't"
    )
    assert "\n        ValueError: 3 isn't allowed" in add  # the end of the log
    assert everything.startswith("incomplete  all (fake_pack.gather 1.0.0)")
    assert re.search(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d  .*: incomplete, \d", part(text, "The last runs"))
    assert "that is working now" not in text
    found = part(text, "The computer")
    assert "Nodoscope      1.2.3\n" in found and "Browser        Firefox 150\n" in found
    assert "Memory         4 GB free\nuv             not found (fail)" in found


def test_it_holds_no_folders_but_the_workflow(server: Server) -> None:
    private = server.folder / "Maria's trial"
    old_files(private, a="broken")
    (server.folder / "home" / "logs").mkdir(parents=True, exist_ok=True)
    line = f'FileNotFoundError: "{private / "field.tif"}"'
    (server.folder / "home" / "logs" / "server.log").write_text(line, encoding="utf-8")
    chosen = flow({"load": ("load", {"file": str(private)}), "add": "add"}, "load.table > add.table")
    server.finish(chosen)
    text = report(server, results=server.check(chosen)["results"])
    assert "a: a.txt is broken." in text and part(text, "server.log") == 'FileNotFoundError: "field.tif"'
    for name in {str(server.folder), str(Path.home()), Path.home().name, server.folder.name}:
        assert name not in text and name.replace("\\", "\\\\") not in text
    carried = read_workflow(text[text.index("{") :])
    assert carried.nodes["load"].params == {"file": "Maria's trial"} and len(carried.wires) == 1


def test_it_says_which_run_is_working(server: Server) -> None:
    old_files(server.folder / "in", a=1)
    works = flow(
        {"load": ("load", {"file": "in"}), "slow": ("slow", {"steps": 500, "pause": 0.01})}, "load.table > slow.table"
    )
    name = server.run(works)
    until = time.monotonic() + 10
    while server.get(f"/api/runs/{name}")["info"]["state"] != "running":
        assert time.monotonic() < until
        time.sleep(0.01)
    text = report(server)  # the page has no check yet
    assert part(text, "The workflow") == "There is none on the page."
    assert "slow (fake_pack.slow 1.0.0)" in part(text, "The run that is working now")
    server.post(f"/api/runs/{name}/stop")


def test_a_part_that_fails_leaves_the_others(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_: Path) -> list[doctor.Check]:
        raise PermissionError("Access is denied")

    monkeypatch.setattr(problem.doctor, "run_checks", broken)
    text = report(server)
    assert part(text, "The computer") == "This part is missing: PermissionError: Access is denied"
    assert part(text, "The workflow") == "There is none on the page."


def test_the_end_of_new_logs_is_in_it(server: Server) -> None:
    logs = server.folder / "home" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "core-1.log").write_text("".join(f"line {n}\n" for n in range(100)), encoding="utf-8")
    (logs / "core-2.log").write_text("from last week\n", encoding="utf-8")
    os.utime(logs / "core-2.log", (when := time.time() - 7 * 24 * 3600, when))
    mistakes = [
        f"2026-12-24 10:00:{n:02} ERROR page: number {n}\n" + "    at a place\n" * n for n in (1, 2, 3, 4, 5, 6, 60)
    ]
    (logs / "server.log").write_text("".join(mistakes), encoding="utf-8")
    text = report(server)
    assert part(text, "core-1.log").splitlines() == [f"line {n}" for n in range(70, 100)]
    assert "last week" not in text
    lines = part(text, "server.log").splitlines()
    assert [line.split("number ")[1] for line in lines if "ERROR" in line] == ["2", "3", "4", "5", "6", "60"]
    assert (
        lines.count("    at a place") == 2 + 3 + 4 + 5 + 6 + 9 + 30 and lines.count("    …") == 1
    )  # the long one is cut


def test_mistakes_of_the_page_go_into_the_log(server: Server, caplog: pytest.LogCaptureFixture) -> None:
    assert server.client.post("/api/page-problem", json={"text": "TypeError: x is null\nat Viewer"}).status_code == 204
    (record,) = [record for record in caplog.records if record.name == "page"]
    assert (record.levelno, record.getMessage()) == (logging.ERROR, "TypeError: x is null\nat Viewer")
    assert server.client.post("/api/page-problem", json={"text": "x" * 20_000}).status_code == 422
