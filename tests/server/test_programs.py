"""OpenDroneMap over HTTP: whether it is there, and what happens after a click on Start or Install."""

from __future__ import annotations

import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from nodoscope import docker, installer, programs
from nodoscope.core_nodes import _nodeodm, stitch_photos

from ..docker import Engine
from ..engine.tools import flow, numbers
from ..nodeodm import NodeODM
from ..odm import Windows
from .conftest import Server

PLACE = "/api/programs/opendronemap"
NAME = programs.CONTAINER


@pytest.fixture(autouse=True)
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NODOSCOPE_HOME", str(tmp_path / "home"))


@pytest.fixture
def port(monkeypatch: pytest.MonkeyPatch) -> int:
    """Where OpenDroneMap should be. Nobody answers there yet."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    monkeypatch.setenv(programs.PLACE, f"http://127.0.0.1:{port}")
    return port


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch, port: int) -> Iterator[Engine]:
    with Engine() as engine:
        monkeypatch.setenv("DOCKER_HOST", engine.address)
        yield engine


def finished(server: Server) -> dict[str, Any]:
    until = time.monotonic() + 20
    while (info := server.get(PLACE))["state"] == "loading" and time.monotonic() < until:
        time.sleep(0.02)
    return info


def test_the_first_start_downloads_it(
    server: Server, engine: Engine, port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nodoscope.server.stock.TELL_EVERY", -1)  # every step, however quick
    info = server.get(PLACE)
    assert (info["state"], info["title"], info["startable"], info["get"]) == ("missing", "OpenDroneMap", True, "")
    assert engine.asked == []  # nothing happens without a click
    engine.gate.clear()
    with server.listen() as news:
        news.receive_json()  # hello
        assert server.post(PLACE)["state"] == "loading"
        said = [news.receive_json() for _ in range(4)]
        assert [each["type"] for each in said] == ["program"] * 4
        assert [each["program"]["step"] for each in said] == [None, "docker", "download", "download"]
        assert said[-1]["program"]["done"] == 15_000_000 < said[-1]["program"]["bytes"]
        assert server.post(PLACE)["step"] == "download"  # a second click changes nothing
        engine.gate.set()
        steps = []
        while (last := news.receive_json()["program"])["state"] == "loading":
            steps.append(last["step"])
        assert list(dict.fromkeys(steps)) == ["download", "unpack", "start"]
        assert last["state"] == "here"
    assert server.get(PLACE)["state"] == "here"
    assert _nodeodm.Service(programs.place().address).about()["engineVersion"] == "3.6.2"  # the node finds it there
    assert engine.images == [f"{programs.IMAGE}@{programs.CONTENT}", f"{programs.IMAGE}:{programs.VERSION}"]
    ports = engine.containers[NAME]["HostConfig"]["PortBindings"]
    assert ports == {"3000/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}  # only for this computer


def test_other_users_of_this_computer_cannot_use_it(server: Server, engine: Engine, port: int) -> None:
    """They reach its port as well, and it has photos and maps."""
    server.post(PLACE)
    assert finished(server)["state"] == "here"
    with pytest.raises(_nodeodm.Refused, match="Invalid authentication token"):
        _nodeodm.Service(f"http://127.0.0.1:{port}").about()
    option, token = engine.containers[NAME]["Config"]["Cmd"]
    assert option == "--token" and len(token) == 33 and token.isalnum() and not token[0].isdigit()
    place = programs.place()
    assert place.address.endswith(f"?token={token}") and token not in place.missing + place.hint
    engine.stop(NAME)
    engine.containers[NAME]["Config"]["Cmd"] = None  # one that was made without a token
    server.post(PLACE)
    assert finished(server)["state"] == "here" and engine.containers[NAME]["Config"]["Cmd"] == [option, token]


def test_later_it_only_starts(server: Server, engine: Engine) -> None:
    server.post(PLACE)
    assert finished(server)["state"] == "here"
    engine.stop(NAME)
    assert server.get(PLACE)["state"] == "missing"
    engine.asked.clear()
    server.post(PLACE)
    assert finished(server)["state"] == "here"
    changes = [each for each in engine.asked if not each.startswith("GET")]
    assert changes == [f"POST /containers/{NAME}/start"]


def test_a_container_from_another_version_is_replaced(server: Server, engine: Engine, port: int) -> None:
    server.post(PLACE)
    assert finished(server)["state"] == "here"
    engine.stop(NAME)
    engine.containers[NAME]["Config"]["Image"] = "opendronemap/nodeodm@sha256:old"
    server.post(PLACE)
    assert finished(server)["state"] == "here"
    assert engine.containers[NAME]["Config"]["Image"] == f"{programs.IMAGE}@{programs.CONTENT}"


@pytest.mark.parametrize(
    "said",
    [
        "driver failed programming external connectivity on endpoint x: Bind for 127.0.0.1:1 failed: port is already "
        "allocated",
        "Ports are not available: exposing port TCP 127.0.0.1:1 -> 127.0.0.1:0: listen tcp 127.0.0.1:1: bind: Only one "
        "usage of each socket address (protocol/network address/port) is normally permitted.",
    ],
)
def test_the_port_is_taken(server: Server, engine: Engine, port: int, said: str) -> None:
    engine.refuses = said
    server.post(PLACE)
    info = finished(server)
    assert info["state"] == "failed" and info["message"].startswith(f"Another program uses port {port}. Close it")
    assert server.get(PLACE) == info  # until the next try
    engine.refuses = ""
    server.post(PLACE)
    assert finished(server)["state"] == "here"


def test_docker_says_why_not(server: Server, engine: Engine) -> None:
    engine.lost = "failed to copy: httpReadSeeker: failed open: no route to host"
    server.post(PLACE)
    info = finished(server)
    assert info["state"] == "failed" and "couldn't be downloaded" in info["message"] and "no route" in info["message"]
    engine.lost, engine.refuses = "", "unsupported platform: no space left on device"
    server.post(PLACE)
    assert finished(server)["message"] == "Docker says: unsupported platform: no space left on device"
    engine.refuses, engine.ends = "", True
    server.post(PLACE)
    assert finished(server)["message"].startswith("OpenDroneMap stopped right after its start.")


def test_docker_is_not_there(server: Server, port: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCKER_HOST")
    monkeypatch.setattr(docker, "is_installed", lambda: False)
    monkeypatch.setattr(docker, "find", lambda patience=0: None)
    monkeypatch.setattr(docker, "desktop", lambda: None)
    info = server.get(PLACE)
    assert info["state"] == "missing" and info["get"] == "https://docs.docker.com/get-started/get-docker/"
    server.post(PLACE)
    assert finished(server)["message"].startswith("Docker isn't on this computer.")


def test_somebody_else_is_there(server: Server, engine: Engine, port: int) -> None:
    with Engine() as other:  # any program that isn't OpenDroneMap
        address = other.address.replace("tcp", "http")
        with pytest.MonkeyPatch.context() as here:
            here.setenv(programs.PLACE, address)
            info = server.get(PLACE)
    assert info["state"] == "failed" and info["message"].startswith(f"Another program answers at {address}")


@pytest.mark.parametrize("place", ["https://maps.example.org:3000?token=secret", "http://192.0.2.7:3000"])
def test_it_is_on_another_computer(server: Server, monkeypatch: pytest.MonkeyPatch, place: str) -> None:
    monkeypatch.setenv(programs.PLACE, place)
    monkeypatch.setattr(programs, "version", lambda _: None)  # without asking the internet
    info = server.get(PLACE)
    assert info["state"] == "missing" and not info["startable"]
    assert place.partition("?")[0] in info["message"] and "secret" not in info["message"]
    server.post(PLACE)
    assert finished(server)["message"].startswith("OpenDroneMap isn't on this computer")


def test_a_service_of_the_user_is_as_good(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    with NodeODM(token="secret") as service:  # noqa: S106
        monkeypatch.setenv(programs.PLACE, f"{service.address}?token=secret")
        assert server.get(PLACE)["state"] == "here"
        monkeypatch.setenv(programs.PLACE, service.address)
        assert "Invalid authentication token" in server.get(PLACE)["message"]


def test_a_wrong_address(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(programs.PLACE, "ftp://somewhere")
    assert "'ftp://somewhere' in NODOSCOPE_NODEODM isn't an address." in server.get(PLACE)["message"]


def test_a_workflow_needs_it_only_if_there_is_something_to_do(server: Server) -> None:
    numbers(server.folder / "in", a=1)

    def survey(**more: Any) -> Any:
        return flow({"load": ("load", {"file": "in"}), "survey": ("survey", {}, more)}, "load.table > survey.table")

    assert server.check(flow({"load": ("load", {"file": "in"})}))["programs"] == []
    assert server.check(survey())["programs"] == ["opendronemap"]
    for mode in ("mute", "bypass"):
        assert server.check(survey(mode=mode))["programs"] == []
    assert server.check(flow({"survey": "survey"}))["programs"] == ["opendronemap"]  # soon, there will be a wire
    server.finish(survey())
    assert server.check(survey())["programs"] == []  # the result is there already


def test_a_node_says_when_it_needs_its_program(server: Server) -> None:
    """One finished map needs no OpenDroneMap. And as long as nobody has chosen anything, nobody knows it."""
    numbers(server.folder / "one", a=1)
    numbers(server.folder / "two", a=1, b=2)

    def needed(file: str | None, *wires: str) -> list[str]:
        nodes = {"load": ("load", {"file": file} if file else {}), "join": "join", "add": "add"}
        return server.check(flow(nodes, *wires))["programs"]

    wire = "load.table > join.tables"
    assert needed("one", wire) == [] and needed("two", wire) == ["opendronemap"]
    assert needed(None, wire) == [] and needed("gone", wire) == []
    assert needed("one") == ["opendronemap"]  # soon, there will be a wire
    assert needed("sample:nuclei/images", wire) == ["opendronemap"]  # it isn't downloaded yet
    assert needed(None, "load.table > add.table", "add.table > join.tables") == ["opendronemap"]


def test_only_known_programs(server: Server) -> None:
    assert server.client.post("/api/programs/calculator").status_code == 422


def test_what_a_node_hears_about_a_service(monkeypatch: pytest.MonkeyPatch) -> None:
    ports = {"": 3000, "127.0.0.1:3001": 3001, "http://localhost:3002?token=x": 3002, "http://127.0.0.1": 80}
    ports |= dict.fromkeys(["https://127.0.0.1:3000", "http://localhost.example.org:3000", "http://127.0.0.1/odm"])
    for address, port in ports.items():
        monkeypatch.setenv(programs.PLACE, address)
        place = programs.place()
        assert programs._service().port == port and not place.folder
        assert ("Click on Start" in place.hint) if port else (programs.PLACE in place.hint), address
    assert (stitch_photos.PLACE, stitch_photos.USUAL) == (programs.PLACE, programs.USUAL)  # it can't import them
    monkeypatch.setenv(programs.PLACE, "https://maps.example.org?token=secret")
    place = programs.place()
    assert place.address.endswith("?token=secret") and "secret" not in place.missing + place.hint


# --- on Windows ---


@pytest.fixture
def windows(server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Windows:
    monkeypatch.setattr(installer, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(programs, "home", lambda: tmp_path / "home")
    return Windows(tmp_path / "ODM", monkeypatch)


def test_it_is_installed_after_a_click(
    server: Server, windows: Windows, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nodoscope.server.stock.TELL_EVERY", -1)  # every step, however quick
    info = server.get(PLACE)
    assert (info["state"], info["installs"], info["startable"], info["get"]) == ("missing", True, True, "")
    assert info["bytes"] == installer.LARGE and not windows.did  # nothing happens without a click
    place = programs.place()
    assert "isn't on this computer" in place.missing and "Click on Install" in place.hint and not place.folder
    windows.gate.clear()
    with server.listen() as news:
        news.receive_json()  # hello
        assert server.post(PLACE)["state"] == "loading"
        said = [news.receive_json()["program"] for _ in range(3)]
        assert [(each["step"], each["done"]) for each in said] == [
            (None, 0), ("download", 0), ("download", 100_000_000),
        ]  # fmt: skip
        windows.gate.set()
        said = []
        while not said or said[-1]["state"] == "loading":
            said.append(news.receive_json()["program"])
        assert [each["step"] for each in said] == ["download", "install", None] and said[-1]["state"] == "here"
    assert server.get(PLACE)["state"] == "here" and windows.did == ["download", "install"]
    place = programs.place()
    assert (place.folder, place.work) == (str(tmp_path / "ODM"), str(tmp_path / "home" / "stitching"))
    assert Path(place.work).is_dir() and not [*(tmp_path / "home" / "programs").iterdir()]


def test_the_installer_fails(server: Server, windows: Windows) -> None:
    windows.code = 5
    server.post(PLACE)
    info = finished(server)
    assert info["state"] == "failed" and "Its installer ended with the code 5." in info["message"]
    assert installer.SETUP in info["message"] and info["startable"] and server.get(PLACE) == info
    windows.code = 0
    server.post(PLACE)
    assert finished(server)["state"] == "here"


def test_a_part_of_windows_is_missing(server: Server, windows: Windows) -> None:
    """The installer brings it, but only if the user allows that."""
    windows.runtime = ""
    server.post(PLACE)
    info = finished(server)
    assert info["state"] == "failed" and "Microsoft Visual C++" in info["message"] and not info["startable"]
    windows.runtime = "v14.44.35211.00"
    assert server.get(PLACE)["state"] == "here"


@pytest.mark.parametrize("name", [programs.PLACE, "DOCKER_HOST"])
def test_a_service_that_somebody_wants(
    server: Server, windows: Windows, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    windows.install()
    monkeypatch.setenv(name, "http://127.0.0.1:9")
    assert not server.get(PLACE)["installs"] and programs.place().address == "http://127.0.0.1:9"


def test_a_service_that_runs_already(server: Server, windows: Windows, monkeypatch: pytest.MonkeyPatch) -> None:
    with NodeODM() as service:
        monkeypatch.setattr(programs, "USUAL", service.address)
        assert server.get(PLACE)["state"] == "here" and programs.place().address == service.address
        windows.install()
        assert programs.place().folder  # it needs no service


def test_its_work_has_a_place_with_plain_letters(
    windows: Windows, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OpenDroneMap can't write its files if there is an é in the path, as in the names of many users."""
    windows.install()
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "data"))
    found = []
    for user in ("José", "José", "Zoë"):
        monkeypatch.setattr(programs, "home", lambda user=user: tmp_path / user)
        found.append(Path(programs.place().work))
        assert found[-1].parent == tmp_path / "data" and found[-1].is_dir()
    assert found[0] == found[1] != found[2]  # so the next run goes on, and nobody sees the photos of somebody else
    found[2].rmdir()
    assert Path(programs.place().work).is_dir()
