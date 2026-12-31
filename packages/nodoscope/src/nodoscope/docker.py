"""Docker, through its own interface, because its command doesn't say how far a download is.

Only the one on this computer counts. See https://docs.docker.com/reference/api/engine/
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from typing import Any
from urllib.parse import urlencode, urlsplit

from nodoscope.errors import Trouble

GET = "https://docs.docker.com/get-started/get-docker/"
START = 300  # seconds for Docker Desktop. The first time, it asks a few things and prepares itself
SLOW = 60  # seconds without an answer, or without the next line of one
STUCK = 5  # seconds for an answer when the time is over
PAUSE = 1.0  # seconds between two tries
WINDOWS = os.name == "nt"
PIPES = ("docker_engine", "dockerDesktopLinuxEngine")  # of Docker Desktop on Windows
SOCKETS = ("~/.docker/run/docker.sock", "~/.docker/desktop/docker.sock", "/var/run/docker.sock")
ENTRY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Docker Desktop"


class Refused(Exception):
    """Docker says that it can't do this, and why."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


class Docker:
    def __init__(self, address: str) -> None:
        self._address = address

    def ask(self, method: str, path: str, body: Any = None, /, **query: Any) -> Any:
        with self._answer(method, path, body, query) as answer:
            content = answer.read()
        return json.loads(content) if content else None

    def follow(self, path: str, /, **query: Any) -> Iterator[dict[str, Any]]:
        """For what takes long. It says line by line how far it is."""
        with self._answer("POST", path, None, query) as answer:
            for line in answer:
                yield json.loads(line)

    @contextmanager
    def _answer(self, method: str, path: str, body: Any, query: dict[str, Any]) -> Iterator[http.client.HTTPResponse]:
        connection = _Connection(self._address)
        content, kind = (None, {}) if body is None else (json.dumps(body), {"Content-Type": "application/json"})
        try:
            connection.request(method, f"{path}?{urlencode(query)}" if query else path, content, kind)
            answer = connection.getresponse()
            if answer.status >= 400:
                raise Refused(answer.status, _reason(answer.read()))
            yield answer
        finally:
            connection.close()


def _reason(content: bytes) -> str:
    try:
        return str(json.loads(content)["message"])
    except (ValueError, LookupError, TypeError):
        return content.decode(errors="replace").strip()


class _Connection(http.client.HTTPConnection):
    """Docker listens at a pipe on Windows, and at a file elsewhere. Some people let it listen at a port as well."""

    def __init__(self, address: str) -> None:
        super().__init__("docker")
        self._address = address

    def connect(self) -> None:
        kind, _, place = self._address.partition("://")
        if kind == "npipe" and WINDOWS:
            self.sock = _Pipe(place.replace("/", "\\"))
            return
        if kind == "unix" and not WINDOWS:
            self.sock = socket.socket(socket.AF_UNIX)
            self.sock.settimeout(SLOW)
            self.sock.connect(place)
            return
        parts = urlsplit(self._address)
        if kind not in ("tcp", "http") or parts.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise OSError(f"{self._address} isn't on this computer")
        self.sock = socket.create_connection((parts.hostname, parts.port or 2375), timeout=SLOW)


class _Pipe:
    """A pipe of Windows, with what `http.client` needs of a socket."""

    def __init__(self, path: str) -> None:
        for wait in (0.02, 0.1, 0.5, None):
            try:
                self._file = open(path, "r+b", buffering=0)
                return
            except (FileNotFoundError, PermissionError):
                raise
            except OSError:  # somebody else has just connected to it
                if wait is None:
                    raise
                time.sleep(wait)

    def sendall(self, data: bytes) -> None:
        left = memoryview(data)
        while left:
            left = left[self._file.write(left) :]

    def makefile(self, *_: Any) -> Any:
        """Like a file of a socket, it can still be read after the pipe itself was closed."""
        return os.fdopen(os.dup(self._file.fileno()), "rb")

    def close(self) -> None:
        self._file.close()


# --- where it is ---


def _addresses() -> Iterator[str]:
    if given := os.environ.get("DOCKER_HOST"):
        yield given
        return
    if chosen := _chosen():
        yield chosen
    yield from (f"npipe:////./pipe/{name}" for name in PIPES) if WINDOWS else (f"unix://{path}" for path in _sockets())


def _chosen() -> str:
    """Whoever has several of them, which Docker calls contexts, has chosen one."""
    folder = Path(os.environ.get("DOCKER_CONFIG") or Path.home() / ".docker")
    try:
        name = os.environ.get("DOCKER_CONTEXT") or json.loads((folder / "config.json").read_bytes())["currentContext"]
        place = folder / "contexts/meta" / hashlib.sha256(name.encode()).hexdigest() / "meta.json"
        return str(json.loads(place.read_bytes())["Endpoints"]["docker"]["Host"])
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return ""


def _sockets() -> list[Path]:
    return [Path(name).expanduser() for name in SOCKETS]


def find(patience: float = 0) -> Docker | None:
    """The one that answers within so many seconds."""
    found: Queue[Docker | Trouble | None] = Queue()

    def look() -> None:
        until = time.monotonic() + patience
        while (result := _look()) is None and time.monotonic() < until:
            time.sleep(PAUSE)
        found.put(result)

    # On a thread of its own, because an answer can take any time while Docker Desktop is starting.
    threading.Thread(target=look, name="docker", daemon=True).start()
    try:
        result = found.get(timeout=patience + STUCK)
    except Empty:
        return None
    if isinstance(result, Trouble):
        raise result
    return result


def _look() -> Docker | Trouble | None:
    forbidden = None
    for address in _addresses():
        docker = Docker(address)
        try:
            docker.ask("GET", "/version")
            return docker
        except PermissionError:
            join = "Ask whoever manages this computer to add you to the group docker-users."
            if not WINDOWS:
                join = "Add yourself to its group with: sudo usermod -aG docker $USER. Then log out, and in again."
            forbidden = Trouble("You aren't allowed to use Docker on this computer.", join)
        except (OSError, ValueError, http.client.HTTPException, Refused):
            continue
    return forbidden


# --- Docker Desktop, for Windows and macOS ---


def desktop() -> Path | None:
    """The program that the user would click on, if it is installed."""
    if WINDOWS:
        import winreg

        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, ENTRY) as key:
                    program = Path(winreg.QueryValueEx(key, "InstallLocation")[0], "Docker Desktop.exe")
            except OSError:
                continue
            if program.is_file():
                return program
        return None
    program = Path("/Applications/Docker.app")
    return program if sys.platform == "darwin" and program.is_dir() else None


def is_installed() -> bool:
    """Without asking it, so this is quick."""
    if os.environ.get("DOCKER_HOST") or desktop():
        return True
    if WINDOWS:
        return not set(PIPES).isdisjoint(os.listdir("//./pipe/"))
    return any(path.exists() for path in _sockets()) or bool(shutil.which("docker"))


def wake() -> Docker:
    """Starts Docker Desktop if nothing answers, and waits for it."""
    if docker := find():
        return docker
    if given := os.environ.get("DOCKER_HOST"):
        raise Trouble("Docker isn't running.", f"DOCKER_HOST in the settings of your computer says it is at {given}.")
    program = desktop()
    if program is None:
        if is_installed():
            start = "Start it, and try again." if WINDOWS else "Start it with: sudo systemctl start docker"
            raise Trouble("Docker isn't running.", start)
        raise Trouble("Docker isn't on this computer.", f"Get it from {GET}")
    try:
        if WINDOWS:
            os.startfile(program)  # noqa: S606
        else:
            subprocess.run(["/usr/bin/open", program], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as problem:
        raise Trouble("Docker Desktop can't be started.", "Start it yourself, and try again.") from problem
    if docker := find(START):
        return docker
    raise Trouble("Docker Desktop doesn't start.", "Open its window and see what it says. Then try again.")
