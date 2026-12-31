from __future__ import annotations

import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from nodoscope.contracts import Artifact, Item
from nodoscope.engine.cache import Cache, Stranger


@pytest.fixture
def cache(tmp_path: Path):
    cache = Cache(tmp_path / "cache")
    yield cache
    cache.close()


def artifact(path: Path, name: str = "a") -> Artifact:
    return Artifact(id="x", type="File", path=str(path), name=name)


def keep(cache: Cache, key: str, size: int = 10, inputs: tuple = ()):
    folder = cache.new_folder(key)
    (folder / "out.bin").write_bytes(b"x" * size)
    outputs = {"file": [Item(key="", artifact=artifact(folder / "out.bin"))]}
    return cache.put(key, "test.node", folder, outputs, inputs, 1.5, [("warning", "Careful.")])


def test_what_goes_in_comes_out(cache: Cache) -> None:
    assert cache.get("k" * 64, ()) is None
    stored = keep(cache, "k" * 64)
    assert stored == cache.get("k" * 64, ())
    assert (stored.seconds, stored.said) == (1.5, [("warning", "Careful.")])
    assert Path(stored.outputs["file"][0].artifact.path).read_bytes() == b"x" * 10
    assert cache.size() == 10


def test_a_result_that_was_damaged_by_hand_doesnt_count(cache: Cache) -> None:
    for damage in (Path.unlink, lambda path: path.write_bytes(b"short")):
        damage(Path(keep(cache, "k" * 64).outputs["file"][0].artifact.path))
        assert cache.get("k" * 64, ()) is None
        assert cache.size() == 0


def test_an_input_that_is_passed_on_isnt_copied(cache: Cache, tmp_path: Path) -> None:
    (tmp_path / "photo.png").write_bytes(b"1")
    folder = cache.new_folder("k" * 64)
    given = artifact(tmp_path / "photo.png")
    cache.put("k" * 64, "test.node", folder, {"file": [Item(key="", artifact=given)]}, [given], 0)
    # The same photo, but in another place now: the result refers to the new place.
    (tmp_path / "photo.png").rename(tmp_path / "moved.png")
    stored = cache.get("k" * 64, [artifact(tmp_path / "moved.png")])
    assert stored.outputs["file"][0].artifact.path == str(tmp_path / "moved.png")


def test_a_foreign_file_is_refused(cache: Cache, tmp_path: Path) -> None:
    folder = cache.new_folder("k" * 64)
    with pytest.raises(Stranger):
        cache.put("k" * 64, "test.node", folder, {"file": [Item(key="", artifact=artifact(tmp_path / "x"))]}, [], 0)
    beside = folder.with_name(folder.name + "x") / "file"
    with pytest.raises(Stranger):
        cache.put("k" * 64, "test.node", folder, {"file": [Item(key="", artifact=artifact(beside))]}, [], 0)


def test_the_first_of_two_equal_results_stays(cache: Cache) -> None:
    first, second = keep(cache, "k" * 64), keep(cache, "k" * 64)
    assert first == second
    assert len(list((cache.folder / "tasks").glob("*/*"))) == 1


def test_the_least_recently_used_goes_first(cache: Cache) -> None:
    for name in "abc":
        keep(cache, name * 64, size=100)
        time.sleep(0.002)
    cache.used(["a" * 64])
    cache.trim(250)
    assert [cache.get(name * 64, ()) is not None for name in "abc"] == [True, False, True]


def test_cleaning_waits_for_other_programs(cache: Cache, tmp_path: Path) -> None:
    keep(cache, "a" * 64, size=100)
    cache.limit = 50
    leftover = cache.new_folder("b" * 64)
    # Another program that is still running: this one, under another name.
    cache._db.execute(
        "INSERT INTO users SELECT ?, ?", (os.getppid(), __import__("psutil").Process(os.getppid()).create_time())
    )
    with cache.in_use():
        assert cache.get("a" * 64, ()) and leftover.exists()
    # Now that program has crashed.
    cache._db.execute("UPDATE users SET born = 1")
    with cache.in_use():
        assert cache.get("a" * 64, ()) is None and not leftover.exists()
    assert cache._db.execute("SELECT count(*) FROM users").fetchone() == (0,)


def test_hashes_are_remembered_until_a_file_changes(cache: Cache, tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_text("one")
    first = cache.hash(path)
    assert cache.known_hash(path) is None  # written just now, so it may still change
    assert cache.known_hash(path, read_again=True) == first
    os.utime(path, ns=(10**18, 10**18))
    assert cache.hash(path) == first == cache.known_hash(path)
    path.write_text("two")
    assert cache.known_hash(path, read_again=True) is None  # nobody has read this content yet
    assert cache.hash(path) != first
    with pytest.raises(InterruptedError):
        cache.hash(path, cancelled=lambda: True)


def test_several_programs_may_start_in_a_new_folder_at_once(tmp_path: Path) -> None:
    def start(number: int) -> None:
        together.wait()
        Cache(tmp_path / str(number)).close()

    for number in range(10):
        together = threading.Barrier(6)
        with ThreadPoolExecutor(6) as programs:
            assert [*programs.map(start, [number] * 6)] == [None] * 6


def test_a_cache_of_another_format_starts_again(cache: Cache) -> None:
    keep(cache, "a" * 64)
    cache.close()
    with sqlite3.connect(cache.folder / "index.sqlite") as index:
        index.execute("PRAGMA user_version=99")
    index.close()
    again = Cache(cache.folder)
    assert again.get("a" * 64, ()) is None and keep(again, "a" * 64)
    again.close()
