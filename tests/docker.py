"""A stand-in for Docker, for tests without it. At first it has nothing, and it only knows OpenDroneMap.

with Engine() as engine:
    monkeypatch.setenv("DOCKER_HOST", engine.address)

Its answers are those of version 28.5. A container that is started runs the stand-in for NodeODM at its port.
"""

from __future__ import annotations

import itertools
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Self
from urllib.parse import parse_qsl, unquote, urlsplit

from .nodeodm import NodeODM

PARTS = {"966c395d29cb": 30_000_000, "cb4850cec267": 772_000_000}  # bytes


class Missing(Exception):
    """There is nothing with this name."""


class Engine:
    def __init__(self) -> None:
        self.images: list[str] = []
        self.containers: dict[str, dict[str, Any]] = {}
        self.asked: list[str] = []
        self.lost = ""  # why the download ends early
        self.refuses = ""  # why a container can't start
        self.ends = False  # the program in the container ends at once
        self.gate = threading.Event()  # holds the download in the middle
        self.gate.set()
        self._running: dict[str, NodeODM] = {}
        engine = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:
                engine.answer(self)

            do_POST = do_DELETE = do_GET

            def log_message(self, *_: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True

    @property
    def address(self) -> str:
        return f"tcp://127.0.0.1:{self._server.server_port}"

    def __enter__(self) -> Self:
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        for name in [*self._running]:
            self.stop(name)
        self._server.shutdown()
        self._server.server_close()

    def stop(self, name: str) -> None:
        """As if somebody had stopped the container in Docker Desktop."""
        self.containers[name]["State"]["Running"] = False
        self._running.pop(name).__exit__()

    # --- answers ---

    def answer(self, request: BaseHTTPRequestHandler) -> None:
        parts = urlsplit(request.path)
        content = request.rfile.read(int(request.headers.get("Content-Length") or 0))
        self.asked.append(f"{request.command} {unquote(parts.path)}")
        path, query = unquote(parts.path), dict(parse_qsl(parts.query))
        try:
            found = self._do(request.command, path, json.loads(content) if content else None, query)
            code = 200
        except Missing as problem:
            code, found = 404, {"message": str(problem)}
        except RuntimeError as problem:
            code, found = 500, {"message": str(problem)}
        if isinstance(found, Iterator):
            request.send_response(200)
            request.send_header("Transfer-Encoding", "chunked")
            request.end_headers()
            for line in found:
                data = json.dumps(line).encode() + b"\r\n"
                request.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                request.wfile.flush()
            request.wfile.write(b"0\r\n\r\n")
            return
        data = b"" if found is None else json.dumps(found).encode()
        request.send_response(code if data else 204)
        if data:  # an answer without content must not have a length
            request.send_header("Content-Length", str(len(data)))
        request.end_headers()
        request.wfile.write(data)

    def _do(self, method: str, path: str, body: Any, query: dict[str, str]) -> Any:
        if path == "/version":
            return {"Version": "28.5.1", "Os": "linux"}
        if path == "/images/create":
            return self._download(f"{query['fromImage']}@{query['tag']}")
        kind, _, rest = path.strip("/").partition("/")
        if kind == "images":
            name, _, what = rest.rpartition("/")
            if name not in self.images:
                raise Missing(f"No such image: {name}")
            if what == "tag":
                self.images.append(f"{query['repo']}:{query['tag']}")
                return None
            return {"Id": name}
        if path == "/containers/create":
            if body["Image"] not in self.images:
                raise Missing(f"No such image: {body['Image']}")
            about = {
                "Config": {"Image": body["Image"], "Cmd": body["Cmd"]},
                "HostConfig": body["HostConfig"],
                "State": {"Running": False},
            }
            self.containers[query["name"]] = about
            return {"Id": "1", "Warnings": []}
        name, _, what = rest.partition("/")
        if name not in self.containers:
            raise Missing(f"No such container: {name}")
        if method == "DELETE":
            if name in self._running:
                self.stop(name)
            del self.containers[name]
            return None
        if what == "start":
            return self._start(name)
        return self.containers[name]

    def _start(self, name: str) -> None:
        if self.refuses:
            raise RuntimeError(self.refuses)
        if name in self._running or self.ends:
            return
        ((binding,),) = self.containers[name]["HostConfig"]["PortBindings"].values()
        self._running[name] = NodeODM(self._token(name), port=int(binding["HostPort"])).__enter__()
        self.containers[name]["State"]["Running"] = True

    def _token(self, name: str) -> str:
        option, token = self.containers[name]["Config"]["Cmd"]
        assert option == "--token"
        return token

    def _download(self, name: str) -> Iterator[dict[str, Any]]:
        yield {"status": f"Pulling from {name.partition('@')[0]}", "id": name.partition("@")[2]}
        yield from ({"status": "Pulling fs layer", "progressDetail": {}, "id": part} for part in PARTS)
        for number in itertools.count():
            for part, size in PARTS.items():
                now = {"current": size // 2, "total": size}
                yield {"status": "Downloading", "progressDetail": now, "progress": "[==>  ]", "id": part}
            if self.gate.wait(0.1):
                break
            assert number < 200
        if self.lost:
            yield {"errorDetail": {"message": self.lost}, "error": self.lost}
            return
        for part in PARTS:
            yield {"status": "Download complete", "progressDetail": {"hidecounts": True}, "id": part}
        for part in PARTS:
            yield {"status": "Extracting", "progressDetail": {"current": 1, "units": "s"}, "id": part}
            yield {"status": "Pull complete", "progressDetail": {"hidecounts": True}, "id": part}
        yield {"status": f"Digest: {name.partition('@')[2]}"}
        self.images.append(name)
        yield {"status": f"Status: Downloaded newer image for {name}"}
