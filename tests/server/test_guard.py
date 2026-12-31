"""Who gets in: our own page with the key, and nobody else."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from nodoscope.server import guard
from nodoscope.server.guard import Keys, proof

from .conftest import ADDRESS, PORT, start

OWN = f"http://{ADDRESS}"


@pytest.fixture(scope="module")
def parts(tmp_path_factory: pytest.TempPathFactory):
    folder = tmp_path_factory.mktemp("guard")
    (folder / "web" / "assets").mkdir(parents=True)
    (folder / "web" / "index.html").write_text("<html>the editor</html>", encoding="utf-8")
    (folder / "web" / "assets" / "app-1a2b.js").write_text("1", encoding="utf-8")
    (folder / "manual" / "nodes" / "add").mkdir(parents=True)
    (folder / "manual" / "nodes" / "add" / "index.html").write_text("<html>what Add does</html>", encoding="utf-8")
    about = {"pages": {"node/fake.add": "nodes/add/"}, "scripts": ["abc=", "def="]}
    (folder / "manual" / "manual.json").write_text(json.dumps(about), encoding="utf-8")
    client, _, keys = start(folder)
    client.headers.pop("Authorization")
    with client:
        yield client, keys


@pytest.fixture
def client(parts) -> TestClient:
    parts[0].cookies.clear()
    return parts[0]


@pytest.fixture
def keys(parts) -> Keys:
    return parts[1]


def with_key(keys: Keys, **headers: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {keys.key}", **{name.replace("_", "-"): value for name, value in headers.items()}}


def test_nothing_works_without_the_key(client: TestClient) -> None:
    routes = [route for route in client.app.openapi()["paths"] if route.startswith("/api/")]
    assert len(routes) > 30
    assert "/api/proof" not in routes
    for route in [*routes, "/api/openapi.json", "/api/something"]:
        path = re.sub(r"\{\w+\}", "x", route)
        for method in ("GET", "POST", "PUT"):
            answer = client.request(method, path)
            assert answer.status_code == 401 and answer.json()["code"] == "locked", (method, path)
    for wrong in ("Bearer", "Bearer x", "Basic x", "Bearer ä"):
        assert client.get("/api/nodes", headers={"Authorization": wrong.encode()}).status_code == 401
    assert client.get("/api/nodes", headers={"Cookie": f"nodoscope-{PORT}=x"}).status_code == 401


def test_the_key_opens_everything(client: TestClient, keys: Keys) -> None:
    assert client.get("/api/nodes", headers=with_key(keys)).status_code == 200
    other_programs = f'theme={{"dark":1}}; a b=c; nodoscope-{PORT}={keys.key}; nodoscope-1=x'
    assert client.get("/api/nodes", headers={"Cookie": other_programs}).status_code == 200


@pytest.mark.parametrize("host", ["example.com", "127.0.0.1.example.com", "localhost.example.com:8733", "", "[::2]"])
def test_other_names_for_this_computer(client: TestClient, keys: Keys, host: str) -> None:
    for path in ("/", "/api/nodes"):
        answer = client.get(path, headers=with_key(keys, Host=host))
        assert answer.status_code == 403 and answer.json()["code"] == "stranger"


@pytest.mark.parametrize("host", ["localhost:8733", "LOCALHOST", "[::1]:8733", "127.0.0.1:9000"])
def test_own_names(client: TestClient, keys: Keys, host: str) -> None:
    """The port may differ, because somebody may forward one from another computer."""
    assert client.get("/api/nodes", headers=with_key(keys, Host=host, Origin=f"http://{host}")).status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://example.com"},
        {"Origin": "null"},
        {"Origin": "http://127.0.0.1:5000"},  # another program on this computer
        {"Origin": f"https://{ADDRESS}"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "none"},  # a link in a mail or in a PDF
    ],
)
def test_other_websites(client: TestClient, keys: Keys, headers: dict[str, str]) -> None:
    for method, path in (("GET", "/api/nodes"), ("POST", "/api/runs")):
        assert client.request(method, path, headers=with_key(keys) | headers).status_code == 403
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(f"ws://{ADDRESS}/api/events", headers=with_key(keys) | headers),
    ):
        pass


def test_events_need_the_key(client: TestClient, keys: Keys) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"ws://{ADDRESS}/api/events"):
        pass
    with client.websocket_connect(f"ws://{ADDRESS}/api/events", headers=with_key(keys, Origin=OWN)) as socket:
        assert socket.receive_json()["type"] == "hello"


def test_the_first_page(client: TestClient, keys: Keys) -> None:
    """The link has the key. It becomes a cookie that scripts can't read, and disappears from the address."""
    answer = client.get("/", params={"key": keys.key, "run": "a b/ä"}, follow_redirects=False)
    assert answer.status_code == 303 and keys.key not in answer.headers["location"]
    assert answer.headers["location"] == "/?run=a+b%2F%C3%A4"
    cookie = answer.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and f"nodoscope-{PORT}=" in cookie
    assert "the editor" in client.get("/").text and client.get("/api/nodes").status_code == 200
    client.cookies.clear()
    answer = client.get("/", params={"key": "wrong"}, follow_redirects=False)
    assert answer.headers["location"] == "/" and "set-cookie" not in answer.headers


def test_an_invitation_works_once(client: TestClient, keys: Keys, monkeypatch: pytest.MonkeyPatch) -> None:
    code = client.post("/api/invitations", headers=with_key(keys)).json()["key"]
    assert code != keys.key and client.get("/api/nodes", headers={"Authorization": f"Bearer {code}"}).status_code == 401
    assert "set-cookie" in client.get("/", params={"key": code}, follow_redirects=False).headers
    assert "set-cookie" not in client.get("/", params={"key": code}, follow_redirects=False).headers
    late = keys.invite()
    now = time.monotonic()
    monkeypatch.setattr(guard.time, "monotonic", lambda: now + guard.INVITED + 1)
    assert not keys.admits(late)


def test_what_answers_may_do(client: TestClient, keys: Keys) -> None:
    page, answer = client.get("/"), client.get("/api/nodes", headers=with_key(keys))
    assert "script-src" not in page.headers["content-security-policy"]  # so default-src 'self' counts for scripts
    assert f"ws://{ADDRESS}" in page.headers["content-security-policy"]
    assert answer.headers["content-security-policy"].startswith("sandbox;")
    for each in (page, answer, client.get("/api/nodes"), client.get("/", headers={"Host": "example.com"})):
        assert each.headers["x-content-type-options"] == "nosniff" and each.headers["referrer-policy"] == "no-referrer"
        assert "access-control-allow-origin" not in each.headers
    assert page.headers["cache-control"] == "no-cache" and answer.headers["cache-control"] == "no-store"
    script = client.get("/assets/app-1a2b.js")
    assert "immutable" in script.headers["cache-control"] and script.headers["content-type"].startswith(
        "text/javascript"
    )
    assert "immutable" not in client.get("/assets/old.js").headers["cache-control"]


def test_every_start_has_another_key() -> None:
    assert len(Keys().key) >= 40 and Keys().key != Keys().key


def test_the_server_proves_that_it_has_the_key(client: TestClient, keys: Keys) -> None:
    """Without telling it, and only for its own port: somebody at another one could pass a question on."""
    said = client.get("/api/proof", params={"of": "abc"}).text
    assert said == proof(keys.key, PORT, "abc") and keys.key not in said
    assert len({said, proof(keys.key, PORT + 1, "abc"), proof(keys.key, PORT, "abd"), proof("x", PORT, "abc")}) == 4
    assert client.get("/api/proof", headers={"Origin": "https://example.com"}).status_code == 403


def test_the_manual_needs_no_key_and_its_scripts_reach_only_the_manual(client: TestClient, keys: Keys) -> None:
    (address,) = client.get("/api/nodes", headers=with_key(keys)).json()["manual"].values()
    page = client.get(f"/manual/{address}")
    assert "what Add does" in page.text
    rules = dict(rule.split(" ", 1) for rule in page.headers["content-security-policy"].split("; "))
    here = f"http://{ADDRESS}/manual/"
    assert rules["script-src"] == f"{here} 'sha256-abc=' 'sha256-def='"
    assert rules["connect-src"] == rules["worker-src"] == here and rules["default-src"] == "'none'"
    assert client.get("/manual/nodes/add", follow_redirects=False).headers["location"].endswith("/manual/nodes/add/")
    missing = client.get("/manual/nodes/remove/")
    assert missing.status_code == 404 and "the editor" not in missing.text
    assert client.get("/manual/nodes/add/", headers={"Host": "example.com"}).status_code == 403
    assert client.get("/manual/..%2fhome/key").status_code == 404


def test_without_a_manual(tmp_path: Path) -> None:
    client, *_ = start(tmp_path)
    with client:
        assert client.get("/api/nodes").json()["manual"] == {}
        answer = client.get("/manual/nodes/add/")
        assert answer.status_code == 404 and "scripts/website.py" in answer.text
