"""Who may use the server. See documentation/spec/http.md.

Every website can send requests to this computer, and other people may work on it too. The name of the host stops
websites whose name suddenly points here, the origin stops all other websites, and the key stops other people.

Whoever has the key gives it only to a program that has proved to have it too. After a crash, somebody else may listen
where this server was.
"""

from __future__ import annotations

import hmac
import re
import secrets
import time
from collections.abc import Iterable
from urllib.parse import parse_qsl, urlencode

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import cookie_parser
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from nodoscope.contracts.api import Refusal

HOST = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?", re.IGNORECASE)
INVITED = 120.0  # seconds that an invitation works
YEAR = 365 * 24 * 3600
PROOF = "/api/proof"

ALWAYS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
}
PAGE = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; "
    "connect-src 'self' ws://{host}; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
#: The manual has scripts by others, for its search and its colours. They may load files of the manual and nothing else.
MANUAL = (
    "default-src 'none'; script-src {here} {scripts}; style-src {here} 'unsafe-inline'; img-src {here} data:; "
    "connect-src {here}; worker-src {here}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
#: A result can be a web page or a drawing with a script inside. Opened directly, it must not act for the user.
ANSWER = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'"
#: The viewer shows this one in a frame. A click on a link in it may open the web, in a tab without these limits.
SHOWN, LINKS = "/api/artifact/page", "sandbox allow-popups allow-popups-to-escape-sandbox;"


class Keys:
    """The key of this start of the server, and invitations. An invitation opens one page, once."""

    def __init__(self) -> None:
        self.key = secrets.token_urlsafe(32)
        self._invited: dict[str, float] = {}

    def invite(self) -> str:
        now = time.monotonic()
        self._invited = {code: until for code, until in self._invited.items() if until > now}
        code = secrets.token_urlsafe(24)
        self._invited[code] = now + INVITED
        return code

    def is_key(self, given: str) -> bool:
        return hmac.compare_digest(given.encode(), self.key.encode())

    def admits(self, given: str) -> bool:
        """For the first request of a page, which may have an invitation instead of the key."""
        return self._invited.pop(given, 0) > time.monotonic() or self.is_key(given)


def proof(key: str, port: int, said: str) -> str:
    """That somebody has the key, without the key. It counts for one port, so nobody can fetch it at another one."""
    return hmac.new(key.encode(), f"{port} {said}".encode(), "sha256").hexdigest()


class Guard:
    """Around the whole app, because a route that forgets to ask would be open."""

    def __init__(self, app: ASGIApp, keys: Keys, port: int, scripts: Iterable[str] = ()) -> None:
        """`scripts`: the SHA-256 of those that stand inside the pages of the manual."""
        self._app, self._keys, self._port, self._cookie = app, keys, port, f"nodoscope-{port}"
        self._scripts = " ".join(f"'sha256-{each}'" for each in scripts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return
        headers, private = Headers(scope=scope), scope["path"].startswith("/api/")
        answer: Response | None = None
        if not self._is_neighbour(headers, private):
            answer = refuse(403, "stranger", "This request came from another website.")
        elif scope["path"] == PROOF:
            answer = PlainTextResponse(proof(self._keys.key, self._port, asked_for(scope, "of") or ""))
        elif private and not self._has_key(headers):
            hint = "Open Nodoscope with the link that it shows when it starts."
            answer = refuse(401, "locked", "This browser isn't connected to Nodoscope yet.", hint)
        elif scope["type"] == "http" and scope["path"] == "/" and (found := self._welcome(scope)):
            answer = found
        if answer is None:
            await self._app(scope, receive, self._sealed(scope, headers.get("host", ""), private, send))
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4401, "reason": "locked"})
        else:
            await answer(scope, receive, self._sealed(scope, "", private, send))

    def _is_neighbour(self, headers: Headers, private: bool) -> bool:
        host, origin, site = headers.get("host", ""), headers.get("origin"), headers.get("sec-fetch-site")
        if not HOST.fullmatch(host):
            return False
        if origin is not None and origin.lower() != f"http://{host.lower()}":
            return False
        # "none" is an address that somebody has typed, but also a link in a mail or in a PDF.
        return not private or site in (None, "same-origin")

    def _has_key(self, headers: Headers) -> bool:
        kind, _, given = headers.get("authorization", "").partition(" ")
        if kind.lower() == "bearer":
            return self._keys.is_key(given.strip())
        return self._keys.is_key(cookie_parser(headers.get("cookie", "")).get(self._cookie, ""))

    def _welcome(self, scope: Scope) -> Response | None:
        """/?key=… becomes a cookie, and the key disappears from the address."""
        given = asked_for(scope, "key")
        if given is None:
            return None
        rest = urlencode([(name, value) for name, value in _asked(scope) if name != "key"])
        answer = RedirectResponse("/" + (f"?{rest}" if rest else ""), 303)
        if self._keys.admits(given):
            answer.set_cookie(self._cookie, self._keys.key, max_age=YEAR, httponly=True, samesite="strict")
        return answer

    def _sealed(self, scope: Scope, host: str, private: bool, send: Send) -> Send:
        """Tell the browser what the answer may do, and how long to keep it."""
        path = scope["path"]
        if private:
            rules = ANSWER.replace("sandbox;", LINKS) if path == SHOWN else ANSWER
        elif path.startswith("/manual/"):
            rules = MANUAL.format(here=f"http://{host}/manual/", scripts=self._scripts)
        else:
            rules = PAGE.format(host=host)

        async def sealed(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(ALWAYS)
                headers["Content-Security-Policy"] = rules
                forever = path.startswith("/assets/") and message["status"] == 200  # their names have a hash
                keep = "private, max-age=31536000, immutable" if forever else "no-store" if private else "no-cache"
                headers.setdefault("Cache-Control", keep)
            await send(message)

        return sealed


def _asked(scope: Scope) -> list[tuple[str, str]]:
    return parse_qsl(scope["query_string"].decode("latin-1"), keep_blank_values=True)


def asked_for(scope: Scope, wanted: str) -> str | None:
    return next((value for name, value in _asked(scope) if name == wanted), None)


def refuse(status: int, code: str, message: str, hint: str = "") -> JSONResponse:
    return JSONResponse(Refusal(message=message, hint=hint, code=code).model_dump(), status)
