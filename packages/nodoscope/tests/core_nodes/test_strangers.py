"""A file from somebody else can't make this computer ask a server, or open files that the user didn't choose."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
import tifffile
from PIL import Image as Pillow
from PIL import UnidentifiedImageError

import nodoscope
from nodoscope.core_nodes import _gdal
from nodoscope.core_nodes._maps import pixel_size
from nodoscope.core_nodes.load_images import load_images
from nodoscope.core_nodes.load_regions import load_regions
from nodoscope.view.pictures import thumbnail
from nodoscope_sdk import File, Image, NodeError

SERVER = """
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        with open(sys.argv[1], "a") as log:
            print(self.path, file=log)
        self.send_response(404)
        self.end_headers()
    do_HEAD = do_GET
    def log_message(self, *args): pass

server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(server.server_port, flush=True)
server.serve_forever()
"""
#: What a program does that uses the libraries as they are
CARELESS = """
import sys
import pyogrio
import rasterio

for path in sys.argv[1:]:
    try:
        if path.endswith(".tif"):
            with rasterio.open(path) as source:
                source.dataset_mask()
                source.read(1, out_shape=(50, 50))
        else:
            pyogrio.raw.read(path)
    except Exception as error:
        print(type(error).__name__, path)
"""
PIXELS = np.full((600, 600, 3), 200, "uint8")


@pytest.fixture
def server(tmp_path) -> Iterator[tuple[str, Callable[[], set[str]]]]:
    """Its address, and what it was asked for."""
    log = tmp_path / "asked.txt"
    log.touch()
    process = subprocess.Popen([sys.executable, "-c", SERVER, log], stdout=subprocess.PIPE, text=True)
    try:
        yield f"http://127.0.0.1:{int(process.stdout.readline())}", lambda: set(log.read_text().split())
    finally:
        process.terminate()
        process.wait()


def tempting(folder: Path, server: str) -> list[Path]:
    """Files that name an address. It ends in the name of the file."""

    def tiff(name: str, *extra: tuple) -> Path:
        with tifffile.TiffWriter(folder / name) as out:
            out.write(PIXELS, tile=(256, 256), photometric="rgb", extratags=extra, metadata=None)
        return folder / name

    def reference(name: str) -> str:
        return f"/vsicurl/{server}/{name}"

    def virtual(name: str) -> str:
        source = f'<SourceFilename relativeToVRT="0">{reference(name)}</SourceFilename><SourceBand>1</SourceBand>'
        return (
            '<VRTDataset rasterXSize="600" rasterYSize="600">'
            '<Metadata><MDI key="INTERNAL_MASK_FLAGS_1">2</MDI></Metadata><VRTRasterBand dataType="Byte" band="1">'
            f"<SimpleSource>{source}</SimpleSource></VRTRasterBand></VRTDataset>"
        )

    item = f'<Item name="OVERVIEW_FILE" domain="OVERVIEWS">{reference("inside.tif")}</Item>'
    files = [tiff("inside.tif", (42112, "s", 0, f"<GDALMetadata>{item}</GDALMetadata>", False))]
    files += [tiff("plain.tif", (42112, "s", 0, f"<GDALMetadata>{item}</GDALMetadata>".replace(
        reference("inside.tif"), f"{server}/plain.tif"), False))]  # fmt: skip
    files += [tiff("copies.tif"), tiff("mask.tif"), tiff("notes.tif"), folder / "itself.tif"]
    (folder / "copies.tif.ovr").write_text(virtual("copies.tif"))
    (folder / "mask.tif.msk").write_text(virtual("mask.tif"))
    note = f'<Metadata domain="OVERVIEWS"><MDI key="OVERVIEW_FILE">{reference("notes.tif")}</MDI></Metadata>'
    (folder / "notes.tif.aux.xml").write_text(f"<PAMDataset>{note}</PAMDataset>")
    (folder / "itself.tif").write_text(virtual("itself.tif"))

    square = {"type": "Polygon", "coordinates": [[[0, 0], [90, 0], [90, 90], [0, 0]]]}
    link = {"type": "link", "properties": {"href": f"{server}/link.geojson"}}
    plots = {"type": "FeatureCollection", "crs": link, "features": [{"type": "Feature", "geometry": square}]}
    (folder / "link.geojson").write_text(json.dumps(plots))
    layer = f"<SrcDataSource>{reference('other.geojson')}</SrcDataSource>"
    (folder / "other.geojson").write_text(
        f'<OGRVRTDataSource><OGRVRTLayer name="a">{layer}</OGRVRTLayer></OGRVRTDataSource>'
    )
    steps = f"gdal vector pipeline ! read {reference('steps.json')} ! write streamed --output-format stream"
    (folder / "steps.json").write_text(json.dumps({"type": "gdal_streamed_alg", "command_line": steps}))
    return [*files, *(folder / name for name in ("link.geojson", "other.geojson", "steps.json"))]


def test_no_file_makes_us_ask_a_server(server, tmp_path, call) -> None:
    address, asked = server
    files = tempting(tmp_path, address)
    before = {path: path.read_bytes() for path in files}
    env = {name: value for name, value in os.environ.items() if not name.startswith(("GDAL_", "OGR_", "CPL_"))}
    subprocess.run([sys.executable, "-W", "ignore", "-c", CARELESS, *files], env=env, check=True, timeout=60)
    assert {f"/{path.name}" for path in files} <= asked(), "a file has lost its temptation, so this test shows nothing"

    (tmp_path / "asked.txt").write_text("")
    for path in files:
        if path.suffix == ".tif" and path.name != "itself.tif":
            np.testing.assert_array_equal(call(load_images, File(path)).read(), PIXELS)
            assert thumbnail(path, 100)[0] == "image/jpeg"
        elif path.suffix == ".tif":
            with pytest.raises(NodeError, match="can't be read as an image"):
                call(load_images, File(path))
            with pytest.raises(UnidentifiedImageError):
                thumbnail(path, 100)
        else:
            with contextlib.suppress(NodeError):
                call(load_regions, Image(PIXELS, name="photo.png"), File(path))
    assert asked() == set() and {path: path.read_bytes() for path in files} == before


def test_only_the_formats_that_we_need() -> None:
    """If this fails after an update, look at what the new format can do, and leave it out."""
    code = """
import warnings
from nodoscope.core_nodes._gdal import rasterio
from nodoscope.core_nodes._vector import pyogrio
with rasterio.Env() as env:
    print(*sorted(env.drivers()), sep=", ")
print(*sorted(pyogrio.list_drivers()), sep=", ")
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.splitlines() == [
        "GTiff, MEM",
        "CSV, ESRI Shapefile, ESRIJSON, FlatGeobuf, GPKG, GeoJSON, KML, LIBKML, MEM, ODS, TopoJSON, XLSX",
    ]
    assert not done.stderr  # such as a warning for a format that doesn't exist any more


@pytest.mark.parametrize(("library", "home"), [("rasterio", "_gdal.py"), ("pyogrio", "_vector.py")])
def test_there_is_one_way_to_import(library: str, home: str) -> None:
    folder = Path(nodoscope.__file__).parent
    starts = (f"import {library}", f"from {library}")
    users = [
        path.name
        for path in folder.rglob("*.py")
        if any(line.strip().startswith(starts) for line in path.read_text("utf-8").splitlines())
    ]
    assert users == [home]


def test_a_file_shows_only_itself(tmp_path, call) -> None:
    """The files of one OME-TIFF set name each other, and Micro-Manager and other programs do the same."""
    names, planes = ("a.ome.tif", "b.ome.tif"), np.random.default_rng(0).integers(0, 255, (2, 40, 60), "uint8")
    parts = "".join(
        f'<TiffData FirstC="{n}" IFD="0" PlaneCount="1"><UUID FileName="{name}">urn:uuid:{n}</UUID></TiffData>'
        for n, name in enumerate(names)
    )
    for number, name in enumerate(names):
        size = 'SizeX="60" SizeY="40" SizeC="2" SizeZ="1" SizeT="1" PhysicalSizeX="0.5" PhysicalSizeY="0.5"'
        text = (
            '<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" '
            f'UUID="urn:uuid:{number}"><Image ID="Image:0">'
            f'<Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="uint8" {size}><Channel ID="Channel:0:0" Name="DAPI"/>'
            f'<Channel ID="Channel:0:1" Name="GFP"/>{parts}</Pixels></Image></OME>'
        )
        with tifffile.TiffWriter(tmp_path / name) as out:
            out.write(planes[number], description=text, metadata=None)
    for name, plane in zip(names, planes, strict=True):
        image = call(load_images, File(tmp_path / name))
        assert image.bands == 1 and str(image.pixel_size) == "0.5 \u00b5m"
        np.testing.assert_array_equal(image.read(band=0), plane)


def test_a_large_file_shows_only_itself(tmp_path, monkeypatch) -> None:
    """A viewer asks for the smaller copies in a file, and tifffile looks for them in the whole set."""
    parts = "".join(
        f'<TiffData FirstC="{n}" IFD="0" PlaneCount="1"><UUID FileName="{name}">urn:uuid:{n}</UUID></TiffData>'
        for n, name in enumerate(("a.ome.tif", "secret.tif"))
    )
    text = (
        '<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:0">'
        '<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="uint8" SizeX="600" SizeY="600" '
        f'SizeC="2" SizeZ="1" SizeT="1">{parts}</Pixels></Image></OME>'
    )
    for name in ("a.ome.tif", "secret.tif"):
        with tifffile.TiffWriter(tmp_path / name) as out:
            out.write(PIXELS[..., 0], tile=(256, 256), description=text, metadata=None)
    opened, real = [], tifffile.FileHandle.__init__

    def heard(self, file, *given, **named) -> None:
        opened.append(str(file))
        real(self, file, *given, **named)

    monkeypatch.setattr(tifffile.FileHandle, "__init__", heard)
    image = Image.open(tmp_path / "a.ome.tif")
    assert image.smaller() == [] and image.read(band=0).shape == (600, 600)
    assert opened and not any("secret" in each for each in opened)


GRID = r"\\evil\share\x.gsb"


@pytest.mark.parametrize(
    "projection",
    [
        rf"+proj=longlat +ellps=clrk66 +nadgrids={GRID} +no_defs",
        "+proj=longlat +ellps=clrk66 +nadgrids=@conus,@C:/other/x.gsb +no_defs",
        "+proj=utm +zone=30 +ellps=intl +geoidgrids=/net/evil/g.gtx +vunits=m +no_defs",
        f'GEOGCS["x",DATUM["x",SPHEROID["x",6378206,294],EXTENSION["PROJ4_GRIDS","{GRID}"]],PRIMEM["Greenwich",0],'
        'UNIT["degree",0.0174532925199433]]',
    ],
)
def test_a_projection_cannot_name_a_file(monkeypatch, projection: str) -> None:
    """PROJ opens it wherever it is, also on another computer."""
    asked: list[object] = []
    monkeypatch.setattr(_gdal, "_transform", lambda *given: asked.append(given))
    crs = _gdal.CRS.from_user_input(projection)
    with pytest.raises(NodeError, match="needs a file that isn't part of it"):
        pixel_size(crs, (1, 0, 0, 0, -1, 0), 10, 10)
    assert asked == []


def test_usual_projections_name_no_file() -> None:
    earth = _gdal.CRS.from_epsg(4326)
    for code in (32630, 2154, 27700, 28992, 31370, 3857, 5070, 2193, 25830, 4277):
        x, y = _gdal.transform(earth, _gdal.CRS.from_epsg(code), [0.0], [50.0])
        assert np.isfinite([*x, *y]).all()
    known = "+proj=longlat +ellps=clrk66 +nadgrids=@conus,@null +no_defs"
    assert _gdal.transform(_gdal.CRS.from_user_input(known), earth, [10.0], [50.0])[0] == [10.0]


@pytest.mark.parametrize("ending", ["png", "jpg", "bmp"])
def test_a_picture_that_is_a_program_for_a_printer(tmp_path, call, monkeypatch, ending: str) -> None:
    """Pillow goes by the content, and would start Ghostscript for this one."""
    path = tmp_path / f"photo.{ending}"
    Pillow.new("RGB", (40, 30)).save(path, "EPS")
    with Pillow.open(path) as careless:
        assert careless.format == "EPS", "it has lost its temptation, so this test shows nothing"
    with pytest.raises(NodeError, match="can't be read as an image"):
        call(load_images, File(path))
    with pytest.raises(UnidentifiedImageError):
        thumbnail(path, 100)
