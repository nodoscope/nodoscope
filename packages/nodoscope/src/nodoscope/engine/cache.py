"""Results of finished tasks, so that nothing runs twice. See documentation/spec/run.md.

Each task writes into a folder of its own. A result counts only once the index names that folder, so an interrupted run
leaves nothing half finished. The index is an SQLite file. If it is lost, only the cache is lost.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

import psutil

from nodoscope.contracts import Artifact, Item

FORMAT = 1
LIMIT = 20 * 10**9  # bytes
FRESH = 2.0  # seconds; a file that changed just now may change again without a new time
RECENT = 20_000  # results whose description stays in memory, because the editor asks for them after every change

TABLES = """
CREATE TABLE tasks (key TEXT PRIMARY KEY, node TEXT, folder TEXT, result TEXT, bytes INTEGER, used REAL) WITHOUT ROWID;
CREATE INDEX tasks_used ON tasks (used);
CREATE TABLE files (path TEXT PRIMARY KEY, bytes INTEGER, changed INTEGER, sha256 TEXT) WITHOUT ROWID;
CREATE TABLE users (pid INTEGER, born REAL);
"""


class Stored(NamedTuple):
    outputs: dict[str, list[Item]]
    seconds: float
    said: list[tuple[str, str]]  # level and text of what the node told the user


class _Known(NamedTuple):
    stored: Stored
    inputs: tuple[str, ...]  # their paths, because a result may refer to one of them
    files: list[tuple[str, int]]  # path and size


class Stranger(Exception):
    """A node returned a file that it neither wrote into its folder nor got as an input."""


class Cache:
    def __init__(self, folder: Path, limit: int = LIMIT) -> None:
        self.folder, self.limit = folder, limit
        (folder / "tasks").mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._recent: OrderedDict[str, _Known] = OrderedDict()
        self._young: dict[str, tuple[int, int]] = {}  # files that were read right after they had changed
        self._db = sqlite3.connect(folder / "index.sqlite", check_same_thread=False, isolation_level=None, timeout=30)
        self._share()
        self._db.execute("PRAGMA synchronous=NORMAL")
        with self._lock, self._transaction():
            if self._db.execute("PRAGMA user_version").fetchone()[0] != FORMAT:
                for (table,) in self._db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                    self._db.execute(f'DROP TABLE "{table}"')
                for statement in TABLES.split(";"):
                    self._db.execute(statement)
                self._db.execute(f"PRAGMA user_version={FORMAT}")

    def _share(self) -> None:
        """Let several programs use it at once. In a new folder, SQLite doesn't wait for another one that does this."""
        until = time.monotonic() + 30
        while True:
            try:
                self._db.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError:
                if time.monotonic() > until:
                    raise
                time.sleep(0.02)

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- results ---

    def new_folder(self, key: str) -> Path:
        """An empty folder for a task. Short, because Windows allows only 260 characters for a whole path."""
        folder = self.folder / "tasks" / key[:2] / f"{key[2:14]}-{secrets.token_hex(3)}"
        folder.mkdir(parents=True)
        return folder

    def get(self, key: str, inputs: Sequence[Artifact]) -> Stored | None:
        """The result of a task, if it is there and complete. `inputs` are those of the task that asks."""
        paths = tuple(artifact.path for artifact in inputs)
        with self._lock:
            known = self._recent.get(key)
            if known is None or known.inputs != paths:
                row = self._db.execute("SELECT folder, result FROM tasks WHERE key=?", (key,)).fetchone()
                if row is None:
                    return None
                known = self._recent[key] = self._load(row[0], json.loads(row[1]), paths)
                if len(self._recent) > RECENT:
                    self._recent.popitem(last=False)
            self._recent.move_to_end(key)
        if not all(_has_size(path, size) for path, size in known.files):  # deleted by hand
            self.forget(key)
            return None
        return known.stored

    def _load(self, name: str, result: dict[str, Any], inputs: tuple[str, ...]) -> _Known:
        folder = self.folder / "tasks" / name
        outputs: dict[str, list[Item]] = {}
        files = []
        for port, entries in result["outputs"].items():
            outputs[port] = []
            for entry in entries:
                place, size = entry["place"]
                if size is None:  # an input that was passed on
                    path = inputs[place]
                else:
                    path = str(folder / place)
                    files.append((path, size))
                artifact = {**entry["artifact"], "path": path}
                outputs[port].append(Item.model_validate({"key": entry["key"], "artifact": artifact}))
        said = [(level, text) for level, text in result["said"]]
        return _Known(Stored(outputs, result["seconds"], said), inputs, files)

    def put(
        self,
        key: str,
        node: str,
        folder: Path,
        outputs: dict[str, list[Item]],
        inputs: Sequence[Artifact],
        seconds: float,
        said: Sequence[tuple[str, str]] = (),
    ) -> Stored | None:
        """Keep what a task wrote into its folder. If another program was faster, its result counts."""
        known = {_plain(artifact.path): number for number, artifact in reversed(list(enumerate(inputs)))}
        home = _plain(str(folder)) + os.sep
        entries: dict[str, list[dict[str, Any]]] = {}
        for port, items in outputs.items():
            entries[port] = []
            for item in items:
                path = _plain(item.artifact.path)
                if path.startswith(home):
                    place = [os.path.relpath(item.artifact.path, folder), os.path.getsize(item.artifact.path)]
                elif path in known:
                    place = [known[path], None]
                else:
                    raise Stranger(item.artifact.path)
                artifact = item.artifact.model_dump(mode="json", exclude={"path"})
                entries[port].append({"key": item.key, "artifact": artifact, "place": place})
        result = json.dumps({"seconds": seconds, "said": list(said), "outputs": entries})
        size = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())
        name = folder.relative_to(self.folder / "tasks").as_posix()
        with self._lock:
            kept = self._db.execute(
                "INSERT OR IGNORE INTO tasks VALUES (?, ?, ?, ?, ?, ?)", (key, node, name, result, size, time.time())
            ).rowcount
        if not kept:
            self.discard(folder)
        return self.get(key, inputs)

    def forget(self, key: str) -> None:
        with self._lock:
            self._recent.pop(key, None)
            row = self._db.execute("DELETE FROM tasks WHERE key=? RETURNING folder", (key,)).fetchone()
        if row:
            self.discard(self.folder / "tasks" / row[0])

    def discard(self, folder: Path) -> None:
        """Remove the folder of a task. What Windows still holds open goes with the next cleaning."""
        shutil.rmtree(folder, ignore_errors=True)

    def used(self, keys: Sequence[str]) -> None:
        now = time.time()
        with self._lock, self._transaction():
            self._db.executemany("UPDATE tasks SET used=? WHERE key=?", [(now, key) for key in keys])

    # --- hashes of the user's files ---

    def known_hash(self, path: Path, *, read_again: bool = False) -> str | None:
        """The hash from an earlier run, if size and time of change are still the same.

        Right after a file has changed, it may change again without a new time, so a hash from that moment isn't kept.
        `read_again` reads such a file once more. Otherwise it would look like a new one, right after a run.
        """
        about, name = path.stat(), _plain(str(path))
        with self._lock:
            row = self._db.execute(
                "SELECT sha256 FROM files WHERE path=? AND bytes=? AND changed=?",
                (name, about.st_size, about.st_mtime_ns),
            ).fetchone()
        if row:
            return row[0]
        young = read_again and self._young.get(name) == (about.st_size, about.st_mtime_ns)
        return self.hash(path) if young else None

    def hash(self, path: Path, cancelled: Callable[[], bool] = lambda: False) -> str:
        """The SHA-256 of a file. Reads all of it, so this belongs on a thread of its own."""
        before = path.stat()
        content = hashlib.sha256()
        with path.open("rb") as file:
            while chunk := file.read(2**22):
                if cancelled():
                    raise InterruptedError("Stopped.")
                content.update(chunk)
        found, name = content.hexdigest(), _plain(str(path))
        if time.time() - before.st_mtime <= FRESH:
            self._young[name] = before.st_size, before.st_mtime_ns
            return found
        self._young.pop(name, None)
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)", (name, before.st_size, before.st_mtime_ns, found)
            )
        return found

    # --- cleaning ---

    @contextmanager
    def in_use(self) -> Iterator[None]:
        """Cleans the cache, and then keeps other programs from cleaning it as long as this one works with it."""
        me = (os.getpid(), psutil.Process().create_time())
        with self._lock:
            with self._transaction():
                crashed = self._forget_dead_users()
                alone = self._db.execute("SELECT count(*) FROM users").fetchone()[0] == 0
                self._db.execute("INSERT INTO users VALUES (?, ?)", me)
            if alone:
                self.trim()
                if crashed:
                    self.remove_leftovers()
        try:
            yield
        finally:
            with self._lock:
                self._db.execute(
                    "DELETE FROM users WHERE rowid = (SELECT rowid FROM users WHERE pid=? AND born=? LIMIT 1)", me
                )

    def _forget_dead_users(self) -> int:
        dead = 0
        for row, pid, born in self._db.execute("SELECT rowid, pid, born FROM users").fetchall():
            try:
                alive = abs(psutil.Process(pid).create_time() - born) < 1
            except psutil.Error:
                alive = False
            if not alive:
                self._db.execute("DELETE FROM users WHERE rowid=?", (row,))
                dead += 1
        return dead

    def size(self) -> int:
        with self._lock:
            return self._db.execute("SELECT coalesce(sum(bytes), 0) FROM tasks").fetchone()[0]

    def trim(self, limit: int | None = None) -> None:
        """Remove what wasn't used for the longest time, until the rest fits."""
        limit = self.limit if limit is None else limit
        total = self.size()
        if total <= limit:
            return
        with self._lock:
            rows = self._db.execute("SELECT key, bytes FROM tasks ORDER BY used").fetchall()
        for key, size in rows:
            if total <= limit:
                break
            self.forget(key)
            total -= size

    def remove_leftovers(self) -> None:
        """Folders of tasks that never finished, for example because the computer was switched off."""
        with self._lock:
            known = {name for (name,) in self._db.execute("SELECT folder FROM tasks")}
        for folder in (self.folder / "tasks").glob("*/*"):
            if folder.relative_to(self.folder / "tasks").as_posix() not in known:
                self.discard(folder)


def _plain(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _has_size(path: str, size: int) -> bool:
    try:
        return os.path.getsize(path) == size
    except OSError:
        return False
