"""From the assistant to the server: to the one that is running, or to one that is started for it."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlencode

from nodoscope.engine.home import home
from nodoscope.errors import Trouble
from nodoscope.server.client import Client, find

PATIENCE = 90.0  # seconds. After an update, a virus scanner looks at every library before it can be used
ALONE = 30  # minutes until a server that nobody needs ends by itself
PYTHON = (sys.executable, "-I", "-X", "utf8", "-m")


class Link:
    """Nothing is started before somebody asks for something: programs start all their assistants' servers at once."""

    def __init__(self, place: Path | None = None) -> None:
        self._place, self._lock, self._started = place or home(), threading.Lock(), False

    def client(self) -> Client:
        """Asked for with every call of a tool. The user may have closed Nodoscope since the last one, or opened it."""
        with self._lock:
            return self._find() or self._start()

    def show(self, client: Client, **asked: str) -> bool:
        """Open a page in the user's browser. False if there is none."""
        return webbrowser.open(f"{client.address}?{urlencode({'key': client.invite().key, **asked})}")

    def close(self) -> None:
        """The assistant leaves. A server without a window goes on only if somebody needs it."""
        with self._lock, suppress(Trouble):
            if self._started and (client := self._find()):
                client.ask("POST", "end", timeout=3)

    def _find(self) -> Client | None:
        try:
            return find(self._place)
        except Trouble as problem:  # the user has another version now
            advice = "To use that one, connect it with this assistant: nodoscope mcp --setup says how."
            raise Trouble(problem.message, f"{problem.hint} {advice}") from None

    def _start(self) -> Client:
        log = self._place / "logs" / "assistant.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        server = [*PYTHON, "nodoscope", "edit", "--no-browser", f"--end-after={ALONE}"]
        with subprocess.Popen(
            [*PYTHON, "nodoscope.assistant.apart", str(log), *server],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=Path.home(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as helper:  # fmt: skip
            until = time.monotonic() + PATIENCE
            while time.monotonic() < until:
                ended = helper.poll() is not None  # first, because another server may have been quicker
                if client := self._find():
                    self._started = True
                    return client
                if ended:
                    break
                time.sleep(0.1)
        said = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-5:] if log.is_file() else []
        raise Trouble("Nodoscope doesn't start.", "\n".join(said) or f"See {log.with_name('server.log')}.")
