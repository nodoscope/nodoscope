"""Processes of our own: start them, talk to them, end them. See documentation/spec/worker.md.

A `Process` can be anything that connects to our pipe. A `Worker` is one that runs nodes. Everything that a worker does
arrives in the inbox of the pool, as (worker, message). The last message is always `Gone`.
"""

from __future__ import annotations

import os
import secrets
import signal
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Connection, Listener
from pathlib import Path
from queue import SimpleQueue
from typing import Any

import psutil
from pydantic import ValidationError

from nodoscope.contracts import NodeInfo
from nodoscope.contracts.messages import Cancel, RunTask, Stop, Unload, from_worker
from nodoscope.engine.packs import Pack

WINDOWS = os.name == "nt"
LAST_LINES = 50
LONGEST_LINE = 2000
LARGEST_LOG = 5 * 2**20  # bytes on disk for each worker
#: Some libraries tell their makers how they are used, unless these say no. Nodoscope promises that nobody is told.
SILENCE = {"ORT_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1"}
LONGEST_START = 120  # seconds until its first message. A virus scanner may look at every file of a new installation


@dataclass(frozen=True)
class Gone:
    """The process has ended, or never started."""

    code: int | None
    log: str


# --- processes ---


def interpreter(environment: Path | None) -> tuple[str, dict[str, str]]:
    """The Python of an environment, and variables that it needs.

    On Windows, python.exe of an environment only starts the real one as a second process. So we start the real one
    ourselves, and name the first in a variable, as Python's own multiprocessing does.
    """
    if environment is None:
        real = getattr(sys, "_base_executable", sys.executable)
        return (real, {"__PYVENV_LAUNCHER__": sys.executable}) if WINDOWS else (sys.executable, {})
    if not WINDOWS:
        return str(environment / "bin" / "python"), {}
    lines = (environment / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    settings = {key.strip(): value.strip() for key, _, value in (line.partition("=") for line in lines)}
    launcher = environment / "Scripts" / "python.exe"
    return str(Path(settings["home"]) / "python.exe"), {"__PYVENV_LAUNCHER__": str(launcher)}


class Group:
    """Windows: a process and everything that it starts. They end together, at the latest when the server ends."""

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        import ctypes

        class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = (
                ("times", ctypes.c_int64 * 2),
                ("flags", ctypes.c_uint32),
                ("sizes", ctypes.c_size_t * 2),
                ("active", ctypes.c_uint32),
                ("affinity", ctypes.c_size_t),
                ("priority", ctypes.c_uint32 * 2),
                ("io", ctypes.c_uint64 * 6),
                ("memory", ctypes.c_size_t * 4),
            )

        self._api = ctypes.WinDLL("kernel32", use_last_error=True)
        self._api.CreateJobObjectW.restype = ctypes.c_void_p
        self._handle: Any = ctypes.c_void_p(self._api.CreateJobObjectW(None, None))
        limits = Limits(flags=0x2000)  # end everything when the last handle closes
        self._api.SetInformationJobObject(self._handle, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        self._api.AssignProcessToJobObject(self._handle, ctypes.c_void_p(int(process._handle)))  # type: ignore[attr-defined]

    def end(self) -> None:
        if self._handle:
            self._api.TerminateJobObject(self._handle, 1)

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle:
            self._api.CloseHandle(handle)


class Process:
    """A Python process at the other end of a pipe. `received` and `gone` are called on threads of their own."""

    module = ""

    def __init__(
        self, name: str, folder: Path, threads: int, environment: Path | None = None, folders: tuple[Path, ...] = ()
    ) -> None:
        self.name, self.lines = name, deque[str](maxlen=LAST_LINES)
        self._folder, self._threads, self._environment, self._folders = folder, threads, environment, folders
        self._process: subprocess.Popen[bytes] | None = None
        self._pipe: Connection | None = None
        self._group: Group | None = None
        self._ended = False

    def received(self, data: bytes) -> None:
        raise NotImplementedError

    def gone(self, news: Gone) -> None:
        raise NotImplementedError

    @property
    def pid(self) -> int | None:
        return self._process and self._process.pid

    def start(self) -> None:
        """Belongs on a thread that lives as long as the server: Linux ends a process with the thread that made it.

        Nobody watches that thread, so `gone` tells whatever goes wrong on it. Without that, a run would wait forever.
        """
        try:
            self._start()
        except Exception as problem:
            self.kill()
            self.gone(Gone(None, f"{type(problem).__name__}: {problem}"))

    def _start(self) -> None:
        key = secrets.token_bytes(32)
        listener = Listener(family="AF_PIPE" if WINDOWS else "AF_UNIX", authkey=key)
        address = listener.address  # a listener that is closed doesn't know it any more, and that may happen soon
        program, extra = interpreter(self._environment)
        command = [program, "-I", "-u", "-X", "utf8", "-X", "faulthandler", "-m", self.module]
        environ = {name: value for name, value in os.environ.items() if not name.startswith("PYTHON")} | extra
        environ.pop("VIRTUAL_ENV", None)
        environ |= SILENCE | {
            "NODOSCOPE_ADDRESS": str(address),
            "NODOSCOPE_KEY": key.hex(),
            "NODOSCOPE_FOLDERS": os.pathsep.join(map(str, self._folders)),
            "NODOSCOPE_SERVER": str(os.getpid()),
        }
        for library in ("OMP", "OPENBLAS", "MKL", "NUMEXPR", "VECLIB_MAXIMUM"):
            environ[f"{library}_NUM_THREADS"] = str(self._threads)
        self._folder.mkdir(parents=True, exist_ok=True)
        self._process = subprocess.Popen(
            command,
            env=environ,
            cwd=self._folder,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0,
            start_new_session=not WINDOWS,  # so that Ctrl+C in the terminal reaches only the server
        )
        if WINDOWS:
            self._group = Group(self._process)
        if self._ended:  # it isn't wanted any more
            self.kill()
        connected = threading.Event()
        readers = [
            threading.Thread(target=self._read_messages, args=(listener, connected), daemon=True),
            threading.Thread(target=self._read_output, daemon=True),
        ]
        for reader in readers:
            reader.start()
        threading.Thread(target=self._wait, args=(address, key, connected, readers), daemon=True).start()

    # --- threads, one of each kind for each process ---

    def _read_messages(self, listener: Listener, connected: threading.Event) -> None:
        late = threading.Timer(LONGEST_START, self._too_late)
        late.daemon = True
        late.start()
        while not self._pipe:
            try:
                self._pipe = listener.accept()
            except (AuthenticationError, EOFError, ConnectionError):  # a stranger; keep waiting for the right one
                continue
            except OSError:
                break
        connected.set()
        listener.close()
        while self._pipe:
            try:
                data = self._pipe.recv_bytes()
            except (EOFError, OSError):
                break
            late.cancel()
            self.received(data)
        late.cancel()

    def _too_late(self) -> None:
        self.lines.append(f"It gave no answer within {LONGEST_START} seconds. If this computer is busy, try again.")
        self.kill()

    def _read_output(self) -> None:
        """Everything that nodes print. The file has a limit, because a node may print without end."""
        rest, written = b"", 0
        with (self._folder / f"{self.name}.log").open("wb") as log:
            while chunk := self._process.stdout.read1(2**16):  # type: ignore[union-attr]
                if written < LARGEST_LOG:
                    written += log.write(chunk)
                    log.flush()
                *lines, rest = (rest + chunk).split(b"\n")
                rest = rest[:LONGEST_LINE]
                self.lines.extend(_text(line) for line in lines[-LAST_LINES:])
        if rest:
            self.lines.append(_text(rest))

    def _wait(self, address: Any, key: bytes, connected: threading.Event, readers: list[threading.Thread]) -> None:
        code = self._process.wait()  # type: ignore[union-attr]
        if not connected.is_set():  # it ended before it said a word, so end the waiting for it
            with suppress(OSError, EOFError, AuthenticationError):
                Client(address, authkey=key).close()
        self._end_group()  # also what it started itself
        if self._group:
            self._group.close()
        for reader in readers:  # what it said before its end still counts
            reader.join(3)
        self.gone(Gone(code, "\n".join(self.lines)))

    def _end_group(self) -> None:
        if self._group:
            self._group.end()
        elif self._process and not WINDOWS:
            with suppress(OSError):
                os.killpg(self._process.pid, signal.SIGKILL)

    # --- used by the owner ---

    def write(self, data: bytes) -> None:
        """A process that is gone doesn't matter here, because `gone` is on its way."""
        with suppress(OSError):
            if self._pipe:
                self._pipe.send_bytes(data)

    def kill(self) -> None:
        self._ended = True
        if self._process and self._process.returncode is None:
            self._end_group()


class Worker(Process):
    """Runs the nodes of one pack, one task at a time."""

    module = "nodoscope_sdk.worker"

    def __init__(self, pack: Pack, number: int, inbox: SimpleQueue[Any], folder: Path, threads: int) -> None:
        super().__init__(f"{pack.name}-{number}", folder, threads, pack.environment, pack.folders)
        self.pack, self.number = pack, number
        self.ready = False
        self.task: Any = None  # what it is working on, set by the scheduler
        self.holds: set[str] = set()  # nodes that may have kept something large in its memory
        self._inbox = inbox

    def received(self, data: bytes) -> None:
        try:
            self._inbox.put((self, from_worker.validate_json(data)))
        except ValidationError as problem:
            self.lines.append(f"This worker sent a message that makes no sense: {problem.errors()[0]['msg']}")
            self.kill()

    def gone(self, news: Gone) -> None:
        self._inbox.put((self, news))

    def send(self, message: RunTask | Cancel | Unload | Stop) -> None:
        self.write(message.model_dump_json().encode())


def _text(line: bytes) -> str:
    return line[:LONGEST_LINE].decode("utf-8", "replace").rstrip()


# --- all workers ---


def good_number() -> int:
    """How many workers fit on this computer: half the cores, and a gigabyte of free memory for each."""
    free = psutil.virtual_memory().available
    return max(1, min(6, (os.cpu_count() or 2) // 2, free // 2**30))


class Pool:
    """The workers of all packs. They stay between runs, because starting one takes a second."""

    def __init__(self, folder: Path, limit: int | None = None, make: Callable[..., Worker] = Worker) -> None:
        self.inbox: SimpleQueue[Any] = SimpleQueue()
        self.limit = limit or good_number()
        self.workers: list[Worker] = []
        self.on_gpu: Worker | None = None  # the worker that used the graphics card last
        self._folder, self._make = folder, make
        self._starter = ThreadPoolExecutor(1, thread_name_prefix="start-workers")

    @property
    def busy(self) -> list[Worker]:
        return [worker for worker in self.workers if worker.task is not None]

    def free(self, pack: Pack, node: NodeInfo | None = None, wanted: int = 1, on_gpu: bool = False) -> Worker | None:
        """A worker that has nothing to do. If there is none, new ones start, and the scheduler asks again later.

        A node that keeps something large gets the worker that has it already, and the others leave that one alone.

        `wanted` is how many may be starting at the same time. With 0, there will be no new one.
        """
        own = [worker for worker in self.workers if worker.pack.name == pack.name]
        idle = [worker for worker in own if worker.ready and worker.task is None]
        if idle:
            large = node.id if node and node.at_once else ""

            def less_suitable(worker: Worker) -> tuple[bool, bool, int]:
                used_gpu = worker is self.on_gpu
                return on_gpu and not used_gpu, bool(large) and large not in worker.holds, used_gpu + len(worker.holds)

            return min(idle, key=less_suitable)
        starting = sum(not worker.ready for worker in own)
        numbers = (number for number in range(1, self.limit + 1) if number not in {worker.number for worker in own})
        for number in numbers:
            if starting >= wanted:
                break
            worker = self._make(pack, number, self.inbox, self._folder, max(1, (os.cpu_count() or 1) // self.limit))
            self.workers.append(worker)
            self._starter.submit(worker.start)
            starting += 1
        return None

    def remove(self, worker: Worker) -> None:
        self.workers.remove(worker)
        if self.on_gpu is worker:
            self.on_gpu = None

    def close(self) -> None:
        for worker in self.workers:
            worker.kill()
        self.workers.clear()
        self._starter.shutdown()
