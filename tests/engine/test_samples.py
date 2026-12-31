"""Downloads are checked, continue after an interruption, and never write outside their folder."""

from __future__ import annotations

import hashlib
import io
import json
import threading
import zipfile
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest
from PIL import Image as Pillow

from nodoscope.engine import download, samples
from nodoscope.engine.download import DownloadError, fetch
from nodoscope.engine.samples import SAMPLES, Archive, Sample, copy, members

CONTENT = bytes(range(256)) * 5000


class Server(BaseHTTPRequestHandler):
    """Serves `files`. Knows ranges unless the path says otherwise, and breaks off after `most` bytes."""

    files: ClassVar[dict[str, bytes]] = {}
    most: int | None = None
    asked: ClassVar[list[str | None]] = []
    heads: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        self.asked.append(self.headers.get("Range"))
        self.heads.append(str(self.headers))
        if self.path not in self.files:
            self.send_error(404)
            return
        data = self.files[self.path]
        start = 0
        if (part := self.headers.get("Range")) and "simple" not in self.path:
            start = int(part.removeprefix("bytes=").rstrip("-"))
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        self.wfile.write(data[start:] if self.most is None else data[start : start + self.most])

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def address(monkeypatch) -> Iterator[str]:
    monkeypatch.setattr(Server, "files", {"/a.bin": CONTENT, "/simple.bin": CONTENT})
    monkeypatch.setattr(Server, "asked", [])
    monkeypatch.setattr(Server, "heads", [])
    monkeypatch.setattr(download, "PAUSE", 0)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("name", ["a.bin", "simple.bin"])
def test_an_interrupted_download_goes_on(name: str, address: str, tmp_path: Path, monkeypatch) -> None:
    """Because the user has closed the program."""
    path, seen = tmp_path / "x" / name, []

    def closed(done: int) -> None:
        if done:
            raise KeyboardInterrupt

    monkeypatch.setattr(Server, "most", 300_000)
    with pytest.raises(KeyboardInterrupt):
        fetch(f"{address}/{name}", path, sha(CONTENT), len(CONTENT), closed)
    assert not path.exists() and path.with_name(f"{name}.part").stat().st_size == 300_000
    monkeypatch.setattr(Server, "most", None)
    fetch(f"{address}/{name}", path, sha(CONTENT), len(CONTENT), seen.append)
    assert path.read_bytes() == CONTENT and not path.with_name(f"{name}.part").exists()
    assert seen[-1] == len(CONTENT) and Server.asked == [None, "bytes=300000-"]
    fetch(f"{address}/{name}", path, sha(CONTENT), len(CONTENT))
    assert len(Server.asked) == 2  # it is already there


def test_a_broken_line_does_not_end_a_download(address: str, tmp_path: Path, monkeypatch) -> None:
    """As long as it gets further, nobody has to click again."""
    monkeypatch.setattr(Server, "most", 500_000)
    fetch(f"{address}/a.bin", tmp_path / "a.bin", sha(CONTENT), len(CONTENT))
    assert (tmp_path / "a.bin").read_bytes() == CONTENT
    assert Server.asked == [None, "bytes=500000-", "bytes=1000000-"]
    with pytest.raises(DownloadError, match="stopped early"):  # this server begins anew each time
        fetch(f"{address}/simple.bin", tmp_path / "simple.bin", sha(CONTENT), len(CONTENT))
    assert len(Server.asked) == 5


def test_nobody_learns_which_program_asks(address: str, tmp_path: Path) -> None:
    fetch(f"{address}/a.bin", tmp_path / "a.bin", sha(CONTENT), len(CONTENT))
    assert len(Server.heads) == 1 and "nodoscope" not in Server.heads[0].lower()


def test_other_content_is_refused(address: str, tmp_path: Path) -> None:
    for data in (CONTENT[:-1] + b"x", CONTENT + b"more"):
        Server.files["/a.bin"] = data
        with pytest.raises(DownloadError, match="doesn't have the expected content"):
            fetch(f"{address}/a.bin", tmp_path / "a.bin", sha(CONTENT), len(CONTENT))
        assert list(tmp_path.iterdir()) == []


def test_no_connection(address: str, tmp_path: Path) -> None:
    with pytest.raises(DownloadError, match=r"missing\.bin: Not Found") as error:
        fetch(f"{address}/missing.bin", tmp_path / "a.bin", sha(b""), 5)
    assert "try again" in error.value.hint


def packed(files: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return stream.getvalue()


def test_a_sample(address: str, tmp_path: Path, monkeypatch) -> None:
    """With the archive layout of the real one, including the leftovers of macOS and a hostile name."""
    lists = {f"metadata/{part}.txt": f"{part}.png\n".encode() for part in ("training", "validation", "test")}
    content = {
        "images": {"images/a.tif": b"a", "../../b.tif": b"b", "__MACOSX/images/._a.tif": b"-", "images/x.exe": b"-"},
        "masks": {f"masks/{part}.png": part.encode() for part in ("training", "validation", "test")},
        "metadata": lists,
    }
    archives = {}
    for name, files in content.items():
        data = packed(files)
        Server.files[f"/{name}.zip"] = data
        archives[name] = Archive(f"{address}/{name}.zip", sha(data), len(data))
    real = SAMPLES["nuclei"]
    fake = Sample(real.title, real.about, real.page, real.licence, real.cite, archives, real.unpack)
    monkeypatch.setitem(SAMPLES, "nuclei", fake)
    seen = []
    folder = samples.get("nuclei", tmp_path / "samples", lambda done, total: seen.append((done, total)))
    found = {path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*") if path.is_file()}
    assert found == {
        "samples/nuclei/images/a.tif",
        "samples/nuclei/images/b.tif",
        "samples/nuclei/truth/training/training.png",
        "samples/nuclei/truth/validation/validation.png",
        "samples/nuclei/truth/test/test.png",
        "samples/nuclei/sample.json",
    }
    assert seen[-1] == (fake.size, fake.size) and seen == sorted(seen)
    assert samples.is_there("nuclei", tmp_path / "samples") and samples.get("nuclei", tmp_path / "samples") == folder


def test_samples_inside_the_package(tmp_path: Path) -> None:
    """They are complete, and what the user downloaded can't take their place."""
    folder = samples.folder_of("nuclei-5", tmp_path)
    assert folder and folder.parent == samples.BUNDLED
    (tmp_path / "nuclei-5").mkdir()
    (tmp_path / "nuclei-5" / samples.DONE).write_text('{"title": "Another"}')
    assert samples.folder_of("nuclei-5", tmp_path) == folder
    images, truth = ({path.stem for path in (folder / kind).iterdir()} for kind in ("images", "truth"))
    assert images == truth and len(images) == 5
    about = json.loads((folder / samples.DONE).read_text(encoding="utf-8"))
    assert about["licence"] == "CC0-1.0" and about["cite"] == SAMPLES["nuclei"].cite
    assert samples.on_this_computer(tmp_path)["nuclei-5"] == about["title"]
    assert not samples.is_there("nuclei", tmp_path)


def test_every_photo_of_the_animals_names_its_photographer() -> None:
    """Their licence asks for it. And each of the marks belongs to one of the photos."""
    folder = samples.BUNDLED / "animals-12"
    about, marks = (json.loads((folder / name).read_text(encoding="utf-8")) for name in (samples.DONE, "marks.json"))
    photos = {photo["id"]: photo for photo in marks["images"]}
    names = {photo["file_name"] for photo in photos.values()}
    assert names == set(about["photos"]) == {path.name for path in (folder / "images").iterdir()} and len(names) == 12
    notice = " ".join((Path(__file__).parents[2] / "NOTICE").read_text(encoding="utf-8").split())
    for credit in about["photos"].values():
        assert credit["title"] and credit["page"].startswith("https://www.flickr.com/") and credit["by"] in notice
    assert "CC BY 2.0" in about["licence"] and about["licence_page"] in notice
    assert {mark["image_id"] for mark in marks["annotations"]} == set(photos) and len(marks["annotations"]) == 67
    for photo in photos.values():
        with Pillow.open(folder / "images" / photo["file_name"]) as opened:
            assert opened.size == (photo["width"], photo["height"])


def test_the_map_names_who_took_its_photos() -> None:
    folder = samples.BUNDLED / "orchard-map"
    about = json.loads((folder / samples.DONE).read_text(encoding="utf-8"))
    notice = " ".join((Path(__file__).parents[2] / "NOTICE").read_text(encoding="utf-8").split())
    assert about["page"] in notice and about["licence"] in notice and about["licence_page"] in notice
    assert about["cite"] == SAMPLES["orchard"].cite and about["changes"]
    assert [path.name for path in sorted(folder.iterdir())] == ["map.tif", samples.DONE]


def test_archives_that_grow(tmp_path: Path) -> None:
    archive = zipfile.ZipFile(io.BytesIO(packed({"a.tif": b"0" * 1000})))
    with pytest.raises(ValueError, match="larger than expected"):
        copy(archive, members(archive, ".tif")["a.tif"], tmp_path / "a.tif", most=999)
