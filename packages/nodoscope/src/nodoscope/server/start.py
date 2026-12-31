"""`nodoscope edit`: start the server, or find the one that is running, and open the editor in the browser."""

from __future__ import annotations

import json
import logging
import math
import os
import socket
import threading
import time
import webbrowser
from contextlib import suppress
from logging.handlers import QueueHandler, QueueListener
from pathlib import Path
from queue import SimpleQueue
from urllib.parse import urlencode

import uvicorn

from nodoscope import __version__, terminal
from nodoscope.contracts.api import Handover
from nodoscope.engine import Engine
from nodoscope.engine.computers import Computers
from nodoscope.engine.home import home, private
from nodoscope.engine.packs import core_pack
from nodoscope.errors import Trouble
from nodoscope.server import flows
from nodoscope.server.app import create_app
from nodoscope.server.client import NOTE, find
from nodoscope.server.guard import Keys
from nodoscope.server.hub import Hub
from nodoscope.server.service import Service
from nodoscope.view.client import View

PORT = 8733
LARGEST_LOG = 2**20  # bytes


def start(
    workflow: Path | None, *, port: int | None, browser: bool, workers: int | None, alone: float | None = None
) -> None:
    """Blocks until the user stops the server.

    `alone`: another program starts it, and nobody sees a window. It ends when nobody has needed it for so many minutes.
    """
    place, handover = private(home()), None
    if workflow is not None:
        computers = Computers(place)
        computers.name(workflow)  # whoever typed this has named the computer that it is on
        if not workflow.is_file():
            raise Trouble(f'There is no file "{workflow}".', "Templates are in the editor.")
        handover = Handover(opened=flows.open_file(str(workflow), computers), unsaved=False)
    running = find(place)
    if running and port in (None, running.port):
        if alone is None:
            name = running.read(str, "POST", "handovers", handover) if handover else ""
            _welcome(running.port, running.invite().key, running.key, name, browser, "Nodoscope is running already")
        return
    listener = _listen(port)
    port = listener.getsockname()[1]
    _write_log(place / "logs" / "server.log")
    service = Service(
        Engine(place, [core_pack()], workers=workers), View(place / "logs"), Hub(), place, Path.cwd(), __version__
    )
    keys, name = Keys(), service.hand_over(handover) if handover else ""
    server = _Server(
        uvicorn.Config(
            create_app(service, keys, port),
            log_config=None,
            access_log=False,
            proxy_headers=False,
            server_header=False,
            ws_per_message_deflate=False,  # nothing leaves this computer, so there is nothing to save
            timeout_graceful_shutdown=2,
        )
    )
    if alone is None:
        server.tell = lambda: _welcome(port, keys.invite(), keys.key, name, browser, "Nodoscope is running")
    else:
        server.needed, server.patience, service.leave = service.needed, 60 * alone, server.leave
    note = place / NOTE
    _write_note(note, {"port": port, "pid": os.getpid(), "alone": alone is not None, "key": keys.key})
    try:
        server.run(sockets=[listener])
        terminal.say("Stopped. What is finished is kept.")
    finally:
        with suppress(OSError, ValueError):
            if json.loads(note.read_text(encoding="utf-8"))["pid"] == os.getpid():
                note.unlink()


class _Server(uvicorn.Server):
    """Says when it is ready, and returns after Ctrl+C. The original passes the signal on, which ends the program.

    It can also end by itself, when nobody has asked for anything for some time and nobody needs it.
    """

    tell = staticmethod(lambda: None)
    needed = staticmethod(lambda: "")  # why it has to go on, or nothing
    patience = math.inf  # seconds
    _asked, _since = 0, 0.0

    def leave(self) -> None:
        self.should_exit = True

    async def on_tick(self, counter: int) -> bool:
        """Ten times a second."""
        if counter % 10 == 0 and self.patience < math.inf:
            now, asked = time.monotonic(), self.server_state.total_requests
            if counter == 0 or asked != self._asked or self.needed():
                self._asked, self._since = asked, now
            elif now - self._since >= self.patience:
                self.leave()
        return await super().on_tick(counter)

    def handle_exit(self, sig: int, frame: object) -> None:
        self.force_exit = self.should_exit  # the second time, don't wait for anything
        self.should_exit = True

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets)
        if self.started:
            threading.Thread(target=self.tell, daemon=True).start()  # some browsers block until they are closed


def _write_note(path: Path, about: dict[str, object]) -> None:
    """Only for this user, because it holds the key. One of an earlier start may have been readable for others."""
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        json.dump(about, file)


def _welcome(port: int, invitation: str, key: str, handover: str, browser: bool, text: str) -> None:
    """`handover`: what the page should open. The address has no path, because the page opens nothing that an address
    names: every website can send somebody to an address."""
    address, asked = f"http://127.0.0.1:{port}/", {"handover": handover} if handover else {}
    terminal.say(f"{text} at {address}", "bold")
    if browser and webbrowser.open(f"{address}?{urlencode({'key': invitation, **asked})}"):
        terminal.say("It opens in your browser. If it doesn't, use this link:")
    else:
        terminal.say("Open it with this link:")
    terminal.say(f"  {address}?{urlencode({'key': key, **asked})}")
    if text == "Nodoscope is running":
        terminal.say("To stop it, close this window or press Ctrl+C.")


def _listen(wanted: int | None) -> socket.socket:
    """On this computer only. Without a wish, the usual port or the next free one."""
    for port in [wanted] if wanted is not None else [*range(PORT, PORT + 20), 0]:
        found = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # On Windows, SO_REUSEADDR would let two programs share a port. Elsewhere it only allows a quick restart.
        option = socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR
        found.setsockopt(socket.SOL_SOCKET, option, 1)
        # Send small answers at once. Python does so itself, but not for a socket that is made like this.
        found.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            found.bind(("127.0.0.1", port))
        except OSError:
            found.close()
        else:
            return found
    raise Trouble(f"Another program uses port {wanted}.", "Choose another one, or leave out --port.")


def _write_log(path: Path) -> QueueListener:
    """Warnings and mistakes. The terminal shows only the short lines of Nodoscope itself.

    A thread of its own writes them there. Windows holds a program at its next line as long as somebody marks text in
    its window, and one click into the window is enough for that.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with suppress(OSError):
        if path.stat().st_size > LARGEST_LOG:
            path.unlink()
    file = logging.FileHandler(path, encoding="utf-8")
    file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[file], force=True)
    logging.getLogger("asyncio").addFilter(_matters)
    lines: SimpleQueue[logging.LogRecord] = SimpleQueue()
    console = QueueHandler(lines)
    console.setFormatter(_Short())
    logging.getLogger("nodoscope").addHandler(console)
    writer = QueueListener(lines, logging.StreamHandler())
    writer.start()
    return writer


def _matters(record: logging.LogRecord) -> bool:
    """On Windows, asyncio calls it a mistake when a browser closes a connection. The real ones would drown in that."""
    return not (record.exc_info and isinstance(record.exc_info[1], ConnectionError))


class _Short(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return record.getMessage()
