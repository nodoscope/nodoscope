"""A result opens as the workflow that made it, and is the same for all other programs."""

from __future__ import annotations

import json
import shutil
import sqlite3
import struct
import time
import zipfile
import zlib
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pyarrow as pa
import pyogrio
import pytest
import rasterio
import shapely
import tifffile
import typst
from matplotlib.figure import Figure
from PIL import Image as Pillow
from pypdf import PdfReader
from rasterio.transform import from_origin

from nodoscope.contracts import BadFile, Workflow, write_workflow
from nodoscope.core_nodes._excel import CARRIED, write_excel
from nodoscope.engine.carry import STANDARD, copy_with_workflow, open_workflow

WORKFLOW = Workflow.model_validate(
    {
        "name": "Größe in µm",
        "nodes": {"n1": {"type": "core.threshold", "version": "1.0.0", "params": {"adjust": 0.5}, "ui": {"x": 10}}},
        "notes": [{"text": 'Quotes " and \\ and\nlines'}],
    }
)


@pytest.fixture
def picture(tmp_path: Path) -> Path:
    Pillow.effect_noise((300, 200), 50).save(tmp_path / "x.png")
    return tmp_path / "x.png"


def test_png(tmp_path: Path, picture: Path) -> None:
    copy_with_workflow(picture, tmp_path / "copy.png", WORKFLOW)
    with Pillow.open(tmp_path / "copy.png") as copy, Pillow.open(picture) as original:
        assert copy.tobytes() == original.tobytes()
        assert json.loads(copy.text["nodoscope"])["name"] == "Größe in µm"  # any program can read it
    assert open_workflow(tmp_path / "copy.png") == WORKFLOW


PIXELS = np.random.default_rng(4).integers(0, 255, (80, 120, 3), "uint8")
TIFFS = {
    "ordinary": {"photometric": "rgb"},
    "with tiles": {"photometric": "rgb", "tile": (32, 32), "compression": "deflate"},
    "for large files": {"photometric": "rgb", "bigtiff": True, "tile": (32, 32)},
    "of old Macintoshes": {"photometric": "rgb", "byteorder": ">"},
    "large and of old Macintoshes": {"photometric": "rgb", "byteorder": ">", "bigtiff": True},
    "of ImageJ": {"imagej": True, "resolution": (2, 2), "metadata": {"unit": "um", "axes": "YXS"}},
    "of microscopes": {"ome": True, "photometric": "rgb", "metadata": {"axes": "YXS", "PhysicalSizeX": 0.5}},
}


@pytest.mark.parametrize("kind", TIFFS)
def test_tiff(kind: str, tmp_path: Path) -> None:
    tifffile.imwrite(tmp_path / "x.tif", PIXELS, **TIFFS[kind])
    copy_with_workflow(tmp_path / "x.tif", tmp_path / "copy.tif", WORKFLOW)
    assert open_workflow(tmp_path / "copy.tif") == WORKFLOW
    with tifffile.TiffFile(tmp_path / "copy.tif") as copy, tifffile.TiffFile(tmp_path / "x.tif") as original:
        np.testing.assert_array_equal(copy.asarray(), PIXELS)
        before, after = ({tag.name: tag.value for tag in tiff.pages[0].tags.values()} for tiff in (original, copy))
        assert "Größe in µm" in after.pop("XMP").decode() and after == before
        assert copy.flags == original.flags and copy.imagej_metadata == original.imagej_metadata
    if kind != "large and of old Macintoshes":  # Pillow can't open these at all
        with Pillow.open(tmp_path / "copy.tif") as picture:
            assert picture.size == (120, 80)
    assert (tmp_path / "copy.tif").stat().st_size < (tmp_path / "x.tif").stat().st_size + 2500


def test_a_map(tmp_path: Path) -> None:
    where = {"crs": "EPSG:32630", "transform": from_origin(500_000, 4_600_000, 0.02, 0.02)}
    with rasterio.open(
        tmp_path / "x.tif", "w", driver="GTiff", width=1200, height=800, count=2, dtype="uint16", tiled=True, nodata=7,
        blockxsize=256, blockysize=256, **where,
    ) as file:  # fmt: skip
        file.write(np.kron(PIXELS[..., :2], np.ones((10, 10, 1), "uint16")).transpose(2, 0, 1))
        file.set_band_description(1, "near infrared")
        file.build_overviews([2, 4])
    copy_with_workflow(tmp_path / "x.tif", tmp_path / "copy.tif", WORKFLOW)
    assert open_workflow(tmp_path / "copy.tif") == WORKFLOW
    with rasterio.open(tmp_path / "x.tif") as before, rasterio.open(tmp_path / "copy.tif") as after:
        assert after.profile == before.profile and after.descriptions == ("near infrared", None)
        assert after.overviews(1) == [2, 4]
        for size in ((2, 800, 1200), (2, 200, 300)):
            np.testing.assert_array_equal(after.read(out_shape=size), before.read(out_shape=size))
        assert "Größe in µm" in after.tags(ns="xml:XMP")["xml:XMP"]


def test_tiff_files_that_stay_as_they_are(tmp_path: Path) -> None:
    """Somebody else has written there already, or the order of everything in the file matters."""
    tifffile.imwrite(tmp_path / "taken.tif", PIXELS, extratags=[(700, 1, 5, b"<xmp>", True)])
    about = b"GDAL_STRUCTURAL_METADATA_SIZE=000140 bytes\nLAYOUT=IFDS_BEFORE_DATA\n".ljust(192)
    page = struct.pack("<HHHIII", 1, 256, 4, 1, 120, 0)
    (tmp_path / "web.tif").write_bytes(struct.pack("<4sI", b"II*\0", 8 + len(about)) + about + page)
    whole = (tmp_path / "taken.tif").read_bytes()
    (tmp_path / "damaged.tif").write_bytes(whole[:4] + b"\xf0\xff\xff\xff")
    (tmp_path / "impossible.tif").write_bytes(b"II+\0\x08\0\0\0" + b"\xff" * 8 + bytes(100))
    for name in ("taken", "web", "damaged", "impossible"):
        copy_with_workflow(tmp_path / f"{name}.tif", tmp_path / "copy", WORKFLOW)
        assert (tmp_path / "copy").read_bytes() == (tmp_path / f"{name}.tif").read_bytes()
        with pytest.raises(BadFile, match="holds no workflow"):
            open_workflow(tmp_path / "copy", f"{name}.tif")
        (tmp_path / "copy").unlink()


@pytest.mark.parametrize("ending", ["jpg", "jpeg", "JPG"])
def test_jpeg(ending: str, tmp_path: Path) -> None:
    about = Pillow.Exif()
    about[0x0110] = "Camera 1"
    Pillow.fromarray(PIXELS).save(tmp_path / f"x.{ending}", exif=about, dpi=(300, 300))
    copy_with_workflow(tmp_path / f"x.{ending}", tmp_path / f"copy.{ending}", WORKFLOW)
    assert open_workflow(tmp_path / f"copy.{ending}") == WORKFLOW
    with Pillow.open(tmp_path / f"copy.{ending}") as copy, Pillow.open(tmp_path / f"x.{ending}") as original:
        assert copy.tobytes() == original.tobytes() and copy.getexif()[0x0110] == "Camera 1"
        assert copy.info["dpi"] == (300, 300) and "Größe in µm" in copy.info["xmp"].decode()


def test_jpeg_files_that_stay_as_they_are(tmp_path: Path) -> None:
    """Drones write their height there, and there isn't much room."""
    Pillow.fromarray(PIXELS).save(tmp_path / "drone.jpg", xmp=b"<x:xmpmeta>height</x:xmpmeta>")
    Pillow.fromarray(PIXELS).save(tmp_path / "x.jpg")
    long = WORKFLOW.model_copy(update={"description": "long " * 20_000})
    (tmp_path / "cut.jpg").write_bytes((tmp_path / "x.jpg").read_bytes()[:9])
    (tmp_path / "other.jpg").write_bytes(b"ab\xff\xff")
    for name, workflow in (("drone", WORKFLOW), ("x", long), ("cut", WORKFLOW), ("other", WORKFLOW)):
        copy_with_workflow(tmp_path / f"{name}.jpg", tmp_path / "copy", workflow)
        assert (tmp_path / "copy").read_bytes() == (tmp_path / f"{name}.jpg").read_bytes()
        with pytest.raises(BadFile, match="holds no workflow"):
            open_workflow(tmp_path / "copy", f"{name}.jpg")
        (tmp_path / "copy").unlink()


NASTY = WORKFLOW.model_copy(update={"name": "</script><script>alert(1)</script> <!-- &amp; ]]> \\) endstream µ"})


class Scripts(HTMLParser):
    """Everything in <script>, and all tags."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.found, self.tags = [], []
        self.feed(text)

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attributes)))

    def handle_data(self, data: str) -> None:
        if self.tags and self.tags[-1][0] == "script":
            self.found.append(data)


@pytest.mark.parametrize("encoding", ["utf-8", "latin-1"])
def test_web_page(encoding: str, tmp_path: Path) -> None:
    text = "<!DOCTYPE html>\n<html>\n<body>\n<p>Größe &lt;/body></p>\n</BODY>\n</html>\n"
    (tmp_path / "x.html").write_text(text, encoding=encoding)
    copy_with_workflow(tmp_path / "x.html", tmp_path / "copy.html", NASTY)
    assert open_workflow(tmp_path / "copy.html") == NASTY
    page = Scripts(copy := (tmp_path / "copy.html").read_text(encoding))
    about = {"type": "application/json", "id": "nodoscope-workflow"}
    assert page.tags == [("html", {}), ("body", {}), ("p", {}), ("script", about)]
    assert json.loads(page.found[0])["name"] == NASTY.name
    assert copy.startswith(text[: text.index("</BODY>")]) and copy.endswith("</script>\n</BODY>\n</html>\n")


def report(path: Path, more: str = "", **settings: object) -> Path:
    text = f'#set document(title: "Trees")\n#title()\n= Results\nThere are 5 trees.\n#pagebreak()\nThe end.\n{more}'
    path.write_bytes(typst.compile(text.encode(), timestamp=1_766_000_000, **settings))
    return path


def test_pdf(tmp_path: Path) -> None:
    """As an attachment, which any program for PDF files can save."""
    report(tmp_path / "x.pdf", pdf_standards=["a-3a", "ua-1"])
    chart = Figure()
    chart.subplots().plot([1, 2, 3])
    chart.savefig(tmp_path / "chart.pdf")
    for name in ("x", "chart"):
        original, copy = tmp_path / f"{name}.pdf", tmp_path / f"copy of {name}.pdf"
        copy_with_workflow(original, copy, NASTY)
        assert open_workflow(copy) == NASTY
        assert copy.read_bytes().startswith(original.read_bytes())  # all of it is still there
        before, after = PdfReader(original, strict=True), PdfReader(copy, strict=True)
        assert [page.extract_text() for page in after.pages] == [page.extract_text() for page in before.pages]
        assert after.metadata == before.metadata
        assert [*after.attachments] == ["workflow.nodoscope.json"]
        (text,) = after.attachments["workflow.nodoscope.json"]
        assert json.loads(text)["name"] == NASTY.name
        about = after.trailer["/Root"]["/AF"][0].get_object()
        assert about["/AFRelationship"] == "/Source" and "/ModDate" in about["/EF"]["/F"]["/Params"]
        assert set(after.trailer["/Root"]) - set(before.trailer["/Root"]) == {"/AF", "/Names"}
        if "/ID" in before.trailer:
            assert (
                after.trailer["/ID"][0] == before.trailer["/ID"][0]
                and after.trailer["/ID"][1] != before.trailer["/ID"][1]
            )
        copy_with_workflow(original, tmp_path / "again", NASTY)
        assert (tmp_path / "again").read_bytes() == copy.read_bytes()
        (tmp_path / "again").unlink()


def test_pdf_files_that_stay_as_they_are(tmp_path: Path) -> None:
    report(tmp_path / "attached.pdf", '#pdf.attach("a.txt", bytes("a"), mime-type: "text/plain")')
    whole = report(tmp_path / "x.pdf").read_bytes()
    table = int(whole[whole.rindex(b"startxref") :].split()[1])
    files = {
        "attached": (tmp_path / "attached.pdf").read_bytes(),
        "empty": b"%PDF-1.7\n",
        "cut": whole[:-200],
        "other kind of table": whole[:table] + b"5 0 obj<</Type/XRef>>" + whole[table + 21 :],
        "changed before": whole.replace(b"trailer\n<<", b"trailer\n<</Prev 10"),
        "secret": whole.replace(b"trailer\n<<", b"trailer\n<</Encrypt 5 0 R"),
        "wrong place": whole.replace(b"startxref\n%d" % table, b"startxref\n%d" % (10**12)),
    }
    for name, content in files.items():
        (tmp_path / f"{name}.pdf").write_bytes(content)
        copy_with_workflow(tmp_path / f"{name}.pdf", tmp_path / "copy", WORKFLOW)
        assert (tmp_path / "copy").read_bytes() == content, name
        with pytest.raises(BadFile, match="holds no workflow"):
            open_workflow(tmp_path / "copy", f"{name}.pdf")
        (tmp_path / "copy").unlink()


@pytest.mark.parametrize("ending", ["}", "}\n", "}\r\n  "])
def test_geojson(tmp_path: Path, ending: str) -> None:
    text = '{"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"a": "}"}}]'
    (tmp_path / "x.geojson").write_text(text + ending, encoding="utf-8")
    copy_with_workflow(tmp_path / "x.geojson", tmp_path / "copy.geojson", WORKFLOW)
    data = json.loads((tmp_path / "copy.geojson").read_text(encoding="utf-8"))
    assert list(data) == ["type", "features", "nodoscope"] and data["features"][0]["properties"] == {"a": "}"}
    assert open_workflow(tmp_path / "copy.geojson") == WORKFLOW


@pytest.fixture
def trees(tmp_path: Path) -> Path:
    folder = tmp_path / "field trial #1 50% done"
    folder.mkdir()
    shapes = np.array([shapely.box(500_000, 4_600_000, 500_010, 4_600_020)])
    pyogrio.raw.write(
        folder / "trees.gpkg", shapely.to_wkb(shapes), [np.array([5])], ["count"], crs="EPSG:32630",
        geometry_type="Polygon", layer="trees",
    )  # fmt: skip
    return folder / "trees.gpkg"


def test_geopackage(tmp_path: Path, trees: Path) -> None:
    before = trees.read_bytes()
    for name in ("copy.gpkg", "again.gpkg"):
        copy_with_workflow(trees, tmp_path / name, WORKFLOW)
        assert open_workflow(tmp_path / name) == WORKFLOW
    assert trees.read_bytes() == before and (tmp_path / "copy.gpkg").read_bytes() == (tmp_path / name).read_bytes()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["again.gpkg", "copy.gpkg", trees.parent.name]
    # For other programs it is a normal GeoPackage, and the text is something they can show.
    assert pyogrio.list_layers(tmp_path / name).tolist() == [["trees", "Polygon"]]
    meta, _, _, fields = pyogrio.raw.read(tmp_path / name)
    assert "32630" in meta["crs"] and fields[0].tolist() == [5]
    said = pyogrio.read_info(tmp_path / name)["dataset_metadata"]
    assert json.loads(said["GPKG_METADATA_ITEM_1"])["name"] == "Größe in µm"
    # A copy of a copy holds the new workflow.
    other = WORKFLOW.model_copy(update={"name": "Newer"})
    copy_with_workflow(tmp_path / name, tmp_path / "third.gpkg", other)
    assert open_workflow(tmp_path / "third.gpkg") == other


def test_geopackages_without_a_workflow(tmp_path: Path, trees: Path) -> None:
    with pytest.raises(BadFile, match=r"trees\.gpkg holds no workflow"):
        open_workflow(trees)
    (tmp_path / "text.gpkg").write_bytes(b"text")
    (tmp_path / "broken.gpkg").write_bytes(trees.read_bytes()[:3000])
    with closing(sqlite3.connect(tmp_path / "other.gpkg")) as base, base:
        base.execute("CREATE TABLE something (a)")
    for name in ("text", "broken", "other"):
        copy_with_workflow(tmp_path / f"{name}.gpkg", tmp_path / "copy", WORKFLOW)
        assert (tmp_path / "copy").read_bytes() == (tmp_path / f"{name}.gpkg").read_bytes()
        with pytest.raises(BadFile, match="holds no workflow"):
            open_workflow(tmp_path / "copy", f"{name}.gpkg")
        (tmp_path / "copy").unlink()


@pytest.mark.parametrize(
    "work",
    [
        "WITH RECURSIVE more(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM more) SELECT count(*) FROM more",
        "SELECT hex(zeroblob(200000000))",
    ],
)
def test_a_geopackage_cant_keep_the_computer_busy(tmp_path: Path, work: str) -> None:
    """Instead of a table, a stranger's file can hold a question that never ends."""
    with closing(sqlite3.connect(tmp_path / "x.gpkg")) as base, base:
        base.execute(
            f"CREATE VIEW gpkg_metadata AS SELECT 1 AS id, ({work}) AS metadata, "
            "'https://github.com/nodoscope/nodoscope/blob/main/docs/spec/workflow.md' AS md_standard_uri"
        )
    start = time.perf_counter()
    with pytest.raises(BadFile):
        open_workflow(tmp_path / "x.gpkg")
    assert time.perf_counter() - start < 10


@pytest.fixture
def sheet(tmp_path: Path) -> Path:
    write_excel(pa.table({"plot": ["A1", "A2"], "count": [23, 0]}), tmp_path / "x.xlsx")
    return tmp_path / "x.xlsx"


def parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as file:
        assert file.testzip() is None
        return {name: file.read(name) for name in file.namelist()}


def test_excel(tmp_path: Path, sheet: Path) -> None:
    copy = tmp_path / "copy.xlsx"
    copy_with_workflow(sheet, copy, WORKFLOW)
    assert open_workflow(copy) == WORKFLOW
    old, new = parts(sheet), parts(copy)
    assert [*old] == [*new] and [name for name in old if old[name] != new[name]] == [CARRIED]
    assert ElementTree.fromstring(new[CARRIED]).tag == f"{{{STANDARD}}}workflow"  # noqa: S314 - it is our own


def test_excel_keeps_the_workflow_when_it_saves_the_file(tmp_path: Path, sheet: Path) -> None:
    """In another order, with other names, and written in its own way."""
    copy_with_workflow(sheet, tmp_path / "copy.xlsx", WORKFLOW)
    with zipfile.ZipFile(tmp_path / "saved.xlsx", "w", zipfile.ZIP_DEFLATED) as file:
        file.writestr("customXml/item1.xml", '<?xml version="1.0"?><note xmlns="urn:x">Something else</note>')
        text = parts(tmp_path / "copy.xlsx")[CARRIED].decode()
        text = text.replace("<workflow xmlns=", "<ns0:workflow xmlns:ns0=").replace("</workflow", "</ns0:workflow")
        file.writestr("customXml/item2.xml", text)
        file.writestr("xl/workbook.xml", "<workbook/>")
    assert open_workflow(tmp_path / "saved.xlsx") == WORKFLOW


def test_excel_files_that_stay_as_they_are(tmp_path: Path, sheet: Path) -> None:
    copy_with_workflow(sheet, tmp_path / "carries.xlsx", WORKFLOW)  # it has a workflow already
    with zipfile.ZipFile(tmp_path / "other.xlsx", "w") as file:
        file.writestr("xl/workbook.xml", "<workbook/>")
    with zipfile.ZipFile(tmp_path / "empty.xlsx", "w"):
        pass
    (tmp_path / "cut.xlsx").write_bytes(sheet.read_bytes()[:-30])
    for name in ("carries", "other", "empty", "cut"):
        content = (tmp_path / f"{name}.xlsx").read_bytes()
        copy_with_workflow(tmp_path / f"{name}.xlsx", tmp_path / "copy.xlsx", Workflow(name="Another one"))
        assert (tmp_path / "copy.xlsx").read_bytes() == content, name
        (tmp_path / "copy.xlsx").unlink()
        if name != "carries":
            with pytest.raises(BadFile):
                open_workflow(tmp_path / f"{name}.xlsx")


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("table.csv", b"a,b\n1,2\n"),
        ("not really.png", b"text"),
        ("short.png", b"\x89PNG\r\n\x1a\n"),
        ("lines.geojson", b'{"type": "Feature"}\n{"type": "Feature"}\n'),  # one object in each line
        ("cut.geojson", b'{"type": "FeatureCollection", "features": ['),
    ],
)
def test_other_files_are_copied_unchanged(tmp_path: Path, name: str, content: bytes) -> None:
    (tmp_path / name).write_bytes(content)
    copy_with_workflow(tmp_path / name, tmp_path / "copy", WORKFLOW)
    if not name.startswith("short"):
        assert (tmp_path / "copy").read_bytes() == content


def test_nothing_is_overwritten(tmp_path: Path, picture: Path) -> None:
    shutil.copy(picture, tmp_path / "y.png")
    with pytest.raises(FileExistsError):
        copy_with_workflow(picture, tmp_path / "y.png", WORKFLOW)


def test_a_workflow_file_with_a_byte_order_mark(tmp_path: Path) -> None:
    (tmp_path / "x.nodoscope.json").write_text(write_workflow(WORKFLOW), encoding="utf-8-sig")
    assert open_workflow(tmp_path / "x.nodoscope.json") == WORKFLOW


def test_files_without_a_workflow(tmp_path: Path, picture: Path) -> None:
    (tmp_path / "counts.csv").write_text("a,b", encoding="utf-8")
    (tmp_path / "x.geojson").write_text('{"type": "FeatureCollection", "features": []}', encoding="utf-8")
    (tmp_path / "empty.json").write_text("", encoding="utf-8")
    (tmp_path / "list.json").write_text("[1]", encoding="utf-8")
    for name in ("counts.csv", "x.geojson", "empty.json", "list.json", "x.png"):
        with pytest.raises(BadFile, match=f"{name} holds no workflow") as error:
            open_workflow(tmp_path / name)
        assert error.value.hint == ""
    (tmp_path / "run.json").write_text("{}", encoding="utf-8")
    with pytest.raises(BadFile) as error:
        open_workflow(tmp_path / "counts.csv")
    assert error.value.hint == f"Open run.json in the folder {tmp_path.name} instead."


def test_a_small_excel_file_cant_fill_the_memory(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("nodoscope.engine.carry.LARGEST", 1000)
    text = f'<workflow xmlns="{STANDARD}">{{"nodoscope": 1, "name": "{"x" * 10_000_000}"}}</workflow>'
    with zipfile.ZipFile(tmp_path / "bomb.xlsx", "w", zipfile.ZIP_DEFLATED) as file:
        file.writestr("customXml/item1.xml", text)
    assert (tmp_path / "bomb.xlsx").stat().st_size < 100_000
    with pytest.raises(BadFile):
        open_workflow(tmp_path / "bomb.xlsx")


def test_an_excel_file_cant_keep_the_computer_busy(tmp_path: Path) -> None:
    """A text can be made so that a search in it never ends, and there can be many of them."""
    with zipfile.ZipFile(tmp_path / "x.xlsx", "w", zipfile.ZIP_DEFLATED) as file:
        for number in range(30):
            file.writestr(f"customXml/item{number}.xml", f"<workflow {STANDARD * 100_000}")
    start = time.perf_counter()
    with pytest.raises(BadFile):
        open_workflow(tmp_path / "x.xlsx")
    assert time.perf_counter() - start < 10


def test_a_small_picture_cant_fill_the_memory(tmp_path: Path, picture: Path, monkeypatch) -> None:
    monkeypatch.setattr("nodoscope.engine.carry.LARGEST", 1000)
    data = b"nodoscope\0\1\0\0\0" + zlib.compress(b"[" * 10_000_000)
    note = struct.pack(">I", len(data)) + b"iTXt" + data + struct.pack(">I", zlib.crc32(b"iTXt" + data))
    content = picture.read_bytes()
    (tmp_path / "bomb.png").write_bytes(content[:33] + note + content[33:])
    with pytest.raises(BadFile):
        open_workflow(tmp_path / "bomb.png")
