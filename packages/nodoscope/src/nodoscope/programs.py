"""Programs that some nodes talk to, and that run beside Nodoscope. So far there is one: OpenDroneMap.

On Windows, the installer of its makers brings it, and a node starts it when it needs it (installer.py). Elsewhere, it
is a service that runs in Docker. Both come only after a click, and nothing in a workflow has an influence on that.
"""

from __future__ import annotations

import http.client
import json
import os
import platform
import re
import secrets
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import parse_qsl, urlencode, urlsplit

from nodoscope import docker, installer
from nodoscope.contracts.api import ProgramInfo
from nodoscope.contracts.messages import ProgramPlace
from nodoscope.docker import Docker, Refused
from nodoscope.engine.home import home
from nodoscope.errors import Trouble

#: A variable with the address of a service, if it isn't on this computer or has another port, for example
#: https://example.org:3000?token=secret. No workflow can change it, or a stranger's could send photos to that stranger
PLACE, USUAL = "NODOSCOPE_NODEODM", "http://127.0.0.1:3000"
#: What Nodoscope is tested with. The hash stands for its content, whatever happens to the name
IMAGE, VERSION = "opendronemap/nodeodm", "3.6.2"
CONTENT = "sha256:fcd99eb23d8db194a7d1dc95f029f518283b3d6be32dd64422395f4e7af56720"
LARGE = 741_000_000 if platform.machine().lower() in ("arm64", "aarch64") else 802_000_000  # bytes
CONTAINER = "nodoscope-opendronemap"
#: Seconds. This computer takes a call at once, but Windows tries for two seconds to reach a port where nobody listens
REACH, ANSWER, READY = 0.3, 5, 90


def installs() -> bool:
    """On Windows it is a program like any other. Whoever has named an address or a Docker wants to use that."""
    return installer.fits() and not any(os.environ.get(name, "").strip() for name in (PLACE, "DOCKER_HOST"))


def place() -> ProgramPlace:
    """What a node has to know about it. This doesn't look whether a service answers."""
    if installs():
        if folder := installer.find():
            return ProgramPlace(folder=str(folder), work=str(_work()))
        hint = "Click on Install above the workflow, or type this into a terminal: nodoscope program opendronemap"
        return ProgramPlace(address=USUAL, missing="OpenDroneMap isn't on this computer yet.", hint=hint)
    service = _service()
    missing = "OpenDroneMap isn't running."
    hint = "Click on Start above the workflow, or type this into a terminal: nodoscope program opendronemap"
    if service.port is None:
        missing = f"OpenDroneMap doesn't answer at {service.shown}."
        hint = f"This address comes from {PLACE} in the settings of your computer."
    return ProgramPlace(address=service.address, missing=missing, hint=hint)


def _work() -> Path:
    """For maps that aren't finished. OpenDroneMap for Windows can't write to a path that has letters like é in it."""
    folder = home() / "stitching"
    folder.mkdir(0o700, parents=True, exist_ok=True)  # nobody else may look at the photos
    if str(folder).isascii():
        return folder
    note = folder / "place.txt"  # always the same place, so that the next run can go on
    if not (note.is_file() and Path(note.read_text(encoding="utf-8")).is_dir()):
        note.write_text(str(installer.private("Nodoscope-")), encoding="utf-8")
    return Path(note.read_text(encoding="utf-8"))


def _token(make: bool = False) -> str:
    """What the service that we start ourselves wants to hear. Other users of this computer reach its port as well, and
    could look at the photos and maps in it, or give it work. Empty if we have never started one."""
    note = home() / "opendronemap.token"
    if make and not note.is_file():
        note.parent.mkdir(parents=True, exist_ok=True)
        with (
            suppress(FileExistsError),  # somebody else was faster
            open(note, "x", encoding="ascii", opener=lambda path, flags: os.open(path, flags, 0o600)) as file,
        ):
            file.write(f"n{secrets.token_hex(16)}")  # the letter, because NodeODM would take 12e4 for a number
    return note.read_text(encoding="ascii") if note.is_file() else ""


class Service(NamedTuple):
    address: str
    port: int | None  # if it is on this computer, where Nodoscope can start it
    shown: str  # the address without anything secret
    token: str = ""


def _service() -> Service:
    given = os.environ.get(PLACE, "").strip() or USUAL
    address = given if "://" in given else f"http://{given}"
    try:
        parts = urlsplit(address)
        port = parts.port or {"http": 80, "https": 443}[parts.scheme]
    except (ValueError, KeyError):
        raise Trouble(f"{given!r} in {PLACE} isn't an address.", f"It should look like {USUAL}") from None
    is_here = parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost") and not parts.path.strip("/")
    token = dict(parse_qsl(parts.query)).get("token", "")
    if is_here and not token and (token := _token()):  # one that was started without a token doesn't mind
        address = parts._replace(query=urlencode({"token": token})).geturl()
    return Service(address, port if is_here else None, f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}", token)


def look() -> ProgramInfo:
    """Is OpenDroneMap ready? This asks only itself and not Docker, so the answer comes at once."""
    own = installs()
    info = ProgramInfo(
        id="opendronemap", title="OpenDroneMap", page="https://opendronemap.org", licence="AGPL-3.0",
        bytes=installer.LARGE if own else LARGE, state="missing", installs=own,
    )  # fmt: skip
    if own and installer.find():
        if lacks := installer.lacks():
            return info.model_copy(update={"state": "failed", "message": lacks, "startable": False})
        return info.model_copy(update={"state": "here"})
    try:
        service = _service()
        if version(service):
            return info.model_copy(update={"state": "here"})
    except Trouble as problem:
        if own:  # something else has the usual address, which doesn't matter then
            return info
        return info.model_copy(update={"state": "failed", "message": f"{problem.message} {problem.hint}".strip()})
    if service.port is None:
        text = (
            f"It doesn't answer at {service.shown}. This address comes from {PLACE} in the settings of your computer."
        )
        return info.model_copy(update={"message": text, "startable": False})
    return info if own or docker.is_installed() else info.model_copy(update={"get": docker.GET})


def version(service: Service) -> str | None:
    """Of OpenDroneMap. None if nobody answers. Raises Trouble if it is another program."""
    parts = urlsplit(service.address)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname, parts.port, timeout=REACH if service.port else ANSWER)
    try:
        connection.connect()
        connection.sock.settimeout(ANSWER)  # it is busy while it makes a map
        connection.request("GET", f"{parts.path.rstrip('/')}/info{f'?{parts.query}' if parts.query else ''}")
        about = json.loads(connection.getresponse().read(1_000_000))
    except (OSError, http.client.HTTPException):
        return None
    except ValueError:
        about = None
    finally:
        connection.close()
    if isinstance(about, dict) and "engineVersion" in about:
        return str(about["engineVersion"])
    if isinstance(about, dict) and "error" in about:
        raise Trouble(f"OpenDroneMap at {service.shown} says: {about['error']}")
    raise Trouble(
        f"Another program answers at {service.shown}, where OpenDroneMap should be.",
        "Close it. Or choose another number, such as 3001: "
        f"set {PLACE} to http://127.0.0.1:3001 in the settings of your computer, and start Nodoscope again.",
    )


def start(say: Callable[..., object]) -> None:
    """Blocks until OpenDroneMap is ready. `say` hears each step, and how many bytes are there during the download."""
    if installs():
        installer.install(say)
    else:
        _start_service(say)


# --- in Docker ---


def _start_service(say: Callable[..., object]) -> None:
    if (service := _service()).port is None:
        raise Trouble(f"OpenDroneMap isn't on this computer, but at {service.shown}.", f"{PLACE} says so.")
    _token(make=True)
    service = _service()
    say(step="docker")
    engine = docker.wake()
    try:
        if _ask(engine, f"/images/{IMAGE}@{CONTENT}/json") is None:
            _download(engine, say)
        say(step="start")
        _run(engine, service.port, service.token)
        _wait(engine, service)
    except Refused as problem:
        if re.search(r"\bports? (is|are)\b", problem.message, re.IGNORECASE):
            raise Trouble(
                f"Another program uses port {service.port}.",
                f"Close it, and try again. Or set {PLACE} to http://127.0.0.1:{service.port + 1} in the settings of "
                "your computer, and start Nodoscope again.",
            ) from problem
        raise Trouble(f"Docker says: {problem.message}") from problem
    except (OSError, ValueError, http.client.HTTPException) as problem:
        raise Trouble("Docker doesn't answer any more.", "See whether it is still running, and try again.") from problem


def _ask(engine: Docker, path: str) -> Any:
    """None if there is nothing with this name."""
    try:
        return engine.ask("GET", path)
    except Refused as problem:
        if problem.status == 404:
            return None
        raise


def _download(engine: Docker, say: Callable[..., object]) -> None:
    """It comes in several parts at once, which are unpacked at the end."""
    waiting: set[str] = set()
    here: dict[str, int] = {}
    say(step="download", done=0)
    for line in engine.follow("/images/create", fromImage=IMAGE, tag=CONTENT):
        part, status = line.get("id", ""), line.get("status", "")
        if "error" in line:
            raise Trouble(
                f"OpenDroneMap couldn't be downloaded. Docker says: {line['error']}",
                "Try again. What is there already isn't lost.",
            )
        if status == "Pulling fs layer":
            waiting.add(part)
        elif status == "Downloading":
            here[part] = (line.get("progressDetail") or {}).get("current") or 0
            say(done=min(sum(here.values()), LARGE))
        elif part in waiting and status in ("Download complete", "Pull complete", "Already exists"):
            waiting.remove(part)
            if not waiting:
                say(step="unpack")
    engine.ask("POST", f"/images/{IMAGE}@{CONTENT}/tag", repo=IMAGE, tag=VERSION)  # a name for people


def _run(engine: Docker, port: int, token: str) -> None:
    """Without a restart of its own, so it isn't there again after the next start of the computer."""
    ports = {"3000/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}  # nobody else can reach it
    wanted = {"Image": f"{IMAGE}@{CONTENT}", "Cmd": ["--token", token], "HostConfig": {"PortBindings": ports}}
    old = _ask(engine, f"/containers/{CONTAINER}/json")
    if old and (old["Config"]["Image"], old["Config"]["Cmd"], old["HostConfig"]["PortBindings"]) != (
        wanted["Image"], wanted["Cmd"], ports,
    ):  # fmt: skip
        engine.ask("DELETE", f"/containers/{CONTAINER}", force=1)  # from another version of Nodoscope
        old = None
    if not old:
        engine.ask("POST", "/containers/create", wanted, name=CONTAINER)
    engine.ask("POST", f"/containers/{CONTAINER}/start")


def _wait(engine: Docker, service: Service) -> None:
    until = time.monotonic() + READY
    look_there = f"Docker shows what its container {CONTAINER} has written."
    while not version(service):
        if not engine.ask("GET", f"/containers/{CONTAINER}/json")["State"]["Running"]:
            raise Trouble("OpenDroneMap stopped right after its start.", look_there)
        if time.monotonic() > until:
            raise Trouble("OpenDroneMap has started, but it doesn't answer.", look_there)
        time.sleep(0.3)
