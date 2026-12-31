"""How other programs on this computer find the server and talk to it. See documentation/spec/http.md."""

from __future__ import annotations

import hmac
import json
import secrets
import time
import urllib.error
import urllib.request
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from pydantic import TypeAdapter, ValidationError

from nodoscope import __version__
from nodoscope.contracts.api import Invitation, Refusal
from nodoscope.contracts.base import Contract
from nodoscope.errors import Trouble
from nodoscope.server.guard import PROOF, proof

NOTE = "server.json"  # in Nodoscope's folder. A server says there how to reach it, and its key
LEAVING = 15.0  # seconds until one that was asked to end is gone

#: Without the proxy that somebody may have set up for the web.
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Refused(Trouble):
    """The server has said no, and why."""

    def __init__(self, refusal: Refusal) -> None:
        super().__init__(refusal.message, refusal.hint)
        self.code = refusal.code


class Unreachable(Trouble):
    """Nobody answers, or it is another program."""


@cache
def _adapter(kind: Any) -> TypeAdapter[Any]:
    return TypeAdapter(kind)


class Client:
    def __init__(self, port: int, key: str) -> None:
        self.port, self.key = port, key

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def ask(
        self, method: str, path: str, body: Contract | None = None, /, *, timeout: float = 600, **query: Any
    ) -> tuple[str, bytes]:
        """Media type and content. `path` is what stands behind /api/."""
        given = urlencode({name: value for name, value in query.items() if value is not None})
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/{quote(path)}{'?' if given else ''}{given}",
            None if body is None else body.model_dump_json(by_alias=True).encode(),
            {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
            method=method,
        )
        try:
            with _direct.open(request, timeout=timeout) as answer:
                return answer.headers.get_content_type(), answer.read()
        except urllib.error.HTTPError as problem:
            try:
                raise Refused(Refusal.model_validate_json(problem.read())) from None
            except ValidationError:
                raise Unreachable("Another program answers instead of Nodoscope.") from None
        except (OSError, ValueError) as problem:
            raise Unreachable("Nodoscope doesn't answer.", str(problem)) from None

    def read[T](
        self,
        kind: type[T],
        method: str,
        path: str,
        body: Contract | None = None,
        /,
        *,
        timeout: float = 600,
        **query: Any,
    ) -> T:
        """An answer in JSON, as what it is: a contract, or a list of them."""
        return _adapter(kind).validate_json(self.ask(method, path, body, timeout=timeout, **query)[1])

    def is_server(self) -> bool:
        """Is it the one with this key? After a crash, somebody else may listen there. They don't get to see the key."""
        said = secrets.token_urlsafe(24)
        try:
            with _direct.open(f"http://127.0.0.1:{self.port}{PROOF}?of={said}", timeout=3) as answer:
                given = answer.read(200)
        except (OSError, ValueError):  # HTTPError is one of them
            return False
        return hmac.compare_digest(given, proof(self.key, self.port, said).encode())

    def invite(self) -> Invitation:
        """For a page that is opened now. It also says which version is running."""
        return self.read(Invitation, "POST", "invitations", timeout=3)


def find(place: Path) -> Client | None:
    """The server that is running for this folder. Raises `Trouble` if it is one of another version."""
    note = _note(place)
    try:
        client = Client(int(note["port"]), str(note["key"]))
        if not client.is_server():
            return None
        version = client.invite().version
    except (KeyError, TypeError, ValueError, Trouble):  # it is gone, or this is another program
        return None
    if version == __version__:
        return client
    if note.get("alone"):  # nobody would find a window to end it
        if end(place, client):
            return None
        advice = "An assistant has started it. Close its page in the browser, and try again when nothing runs any more."
    else:
        advice = "Stop the other one first: press Ctrl+C in its window."
    raise Trouble(f"Nodoscope {version} is still running at {client.address}, and this is {__version__}.", advice)


def end(place: Path, client: Client) -> bool:
    """End a server without a window, and wait until it is gone. False if somebody needs it."""
    try:
        client.ask("POST", "end", timeout=5)
    except Refused:
        return False
    except Unreachable:
        return True
    until = time.monotonic() + LEAVING
    while _note(place).get("port") == client.port and time.monotonic() < until:
        time.sleep(0.05)
    return True


def _note(place: Path) -> dict[str, Any]:
    """What the server has written there. Empty if there is none."""
    try:
        note = json.loads((place / NOTE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return note if isinstance(note, dict) else {}
