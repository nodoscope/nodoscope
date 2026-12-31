"""Files for people and other programs."""

from __future__ import annotations

import csv
import html
import json
import re
import sqlite3
import zipfile
from contextlib import closing
from xml.etree import ElementTree

import numpy as np
import pyogrio
import pytest
import rasterio
import shapely
import tifffile
from affine import Affine
from PIL import Image as Pillow
from rasterio.warp import transform
from skimage.measure import label

from nodoscope.core_nodes import _excel, _formats
from nodoscope.core_nodes._drawing import COLOURS, RAMP
from nodoscope.core_nodes.draw_objects import draw_objects
from nodoscope.core_nodes.export_image import export_image
from nodoscope.core_nodes.export_objects import export_objects
from nodoscope.core_nodes.export_table import export_table
from nodoscope.core_nodes.load_images import load_images
from nodoscope.core_nodes.load_labels import load_labels
from nodoscope.core_nodes.load_regions import load_regions
from nodoscope.core_nodes.load_table import load_table
from nodoscope.core_nodes.measure_objects import measure_objects
from nodoscope_sdk import Collection, Image, Labels, NodeError, Objects, PixelSize, RasterInfo, Regions, Table

PIXELS = label(np.random.default_rng(1).random((40, 60)) < 0.4, connectivity=2).astype("uint16")
PLACE = Affine(0.05, 0, 500000, 0, -0.05, 4600000)
ON_THE_MAP = {"crs": "EPSG:32630", "transform": tuple(PLACE)[:6], "pixel_size": PixelSize.of(5, "cm")}
#: One in two pieces, and one with a hole
TREES = [
    shapely.MultiPolygon([shapely.box(10, 10, 20, 20), shapely.box(30, 12, 34, 18)]),
    shapely.Polygon([(40, 5), (55, 8), (50, 30), (41, 25)], [[(45, 12), (45, 15), (48, 15), (48, 12)]]),
]


def trees(on_the_map: bool = True, **columns) -> Objects:
    info = RasterInfo(60, 40, **(ON_THE_MAP if on_the_map else {}))
    x, y = shapely.get_coordinates(shapely.centroid(TREES)).T
    return Objects({"object": [1, 2], "x": x, "y": y, "area_m2": [0.31, np.nan], **columns}, info, TREES)


def on_the_ground(shapes, crs: str = "EPSG:32630") -> np.ndarray:
    placed = shapely.transform(np.array(shapes), lambda xy: np.column_stack(PLACE @ (xy[:, 0], xy[:, 1])))
    if crs == "EPSG:32630":
        return placed
    return shapely.transform(placed, lambda xy: np.column_stack(transform("EPSG:32630", crs, xy[:, 0], xy[:, 1])))


def rows(file) -> list[dict[str, str]]:
    with file.path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def test_table(call) -> None:
    tables = Collection(
        {
            "photo_1": Table({"count": [3, 4], "area_um2": [0.1, np.nan]}),
            "photo_2": Table({"count": [5], "class": ["a, b"]}),
        }
    )
    file = call(export_table, tables, "counts.csv", "csv", key="all")
    assert file.name == "counts.csv" and file.path.read_bytes().isascii()
    assert rows(file) == [
        {"item": "photo_1", "count": "3", "area_um2": "0.1", "class": ""},
        {"item": "photo_1", "count": "4", "area_um2": "", "class": ""},
        {"item": "photo_2", "count": "5", "area_um2": "", "class": "a, b"},
    ]


def test_accents_work_in_excel(call) -> None:
    names = ["=1+1", "@SUM(A1)", "+cmd|x", "-A1", "\t=1", "-3.5", "+1e-5", "tree", "a=b", None]
    file = call(export_table, Collection({"=x": Table({"class": names, "=y": [1.5] * 10})}), kind="csv")
    found = rows(file)
    assert [row["class"] for row in found] == [
        "'=1+1", "'@SUM(A1)", "'+cmd|x", "'-A1", "'\t=1", "-3.5", "+1e-5", "tree", "a=b", "",
    ], "a program for tables would calculate them"  # fmt: skip
    assert {row["item"] for row in found} == {"'=x"} and {row["'=y"] for row in found} == {"1.5"}
    file = call(export_table, Collection({"árbol": Table({"count": [1]})}), "a/b", "csv")
    assert file.name == "a_b.csv" and file.path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert rows(file) == [{"item": "árbol", "count": "1"}]


def test_summaries_and_outlines_in_tables(call) -> None:
    summary = Table({"item": ["a", "b"], "count": [1, 2]})
    assert rows(call(export_table, Collection({"all": summary}), kind="csv"))[1] == {"item": "b", "count": "2"}
    assert list(rows(call(export_table, Collection({"x": summary}), kind="csv"))[0]) == ["source", "item", "count"]
    objects = call(measure_objects, Labels(PIXELS))
    table = rows(call(export_table, Collection({"a": objects}), kind="csv"))
    assert len(table) == len(objects) and "shape" not in table[0]
    assert [float(row["area_px"]) for row in table] == objects["area_px"].tolist()
    assert "x" not in table[0]  # every length has a unit
    assert [float(row["x_px"]) for row in table] == objects["x"].tolist()


def test_a_table_says_where_things_are_on_the_ground(call) -> None:
    objects = trees()
    table = rows(call(export_table, Collection({"a": objects, "photo": trees(False)}), kind="csv"))
    longitude, latitude = transform("EPSG:32630", "EPSG:4326", *(PLACE @ (objects["x"], objects["y"])))
    assert [float(row["longitude"]) for row in table[:2]] == pytest.approx(list(longitude), abs=1e-9)
    assert [float(row["latitude"]) for row in table[:2]] == pytest.approx(list(latitude), abs=1e-9)
    assert table[2]["longitude"] == table[2]["latitude"] == ""
    assert "longitude" not in rows(call(export_table, Collection({"photo": trees(False)}), kind="csv"))[0]
    known = rows(call(export_table, Collection({"a": trees(Latitude=[1, 2])}), kind="csv"))[0]
    assert known["Latitude"] == "1" and "latitude" not in known  # the file with the plots says it already


def test_nothing_to_export(call) -> None:
    file = call(export_table, Collection({}), kind="csv")
    assert (
        rows(file) == []
        and "item" in file.path.read_text()
        and call.warnings == ["There are no tables, so the file is empty."]
    )
    assert rows(call(export_table, Collection({"a": Table({"count": np.array([], "int64")})}), kind="csv")) == []


EXCEL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def cells(file) -> tuple[list[list], dict[str, str]]:
    """Every row of an Excel file as Excel understands it, and the parts of the file."""
    with zipfile.ZipFile(file.path) as archive:
        parts = {name: archive.read(name).decode() for name in archive.namelist()}

    def value(cell: ElementTree.Element):
        kind, text = cell.get("t"), "".join(cell.itertext())
        if kind == "inlineStr":
            return re.sub("_x([0-9A-Fa-f]{4})_", lambda found: chr(int(found[1], 16)), text)
        return None if not text else text == "1" if kind == "b" else float(text)

    trees = {name: ElementTree.fromstring(text) for name, text in parts.items()}  # noqa: S314 - all of them are XML
    lines = trees["xl/worksheets/sheet1.xml"].iter(f"{EXCEL}row")
    return [[value(cell) for cell in line] for line in lines], parts


def test_an_excel_file(call) -> None:
    names = ["map_x1024_y0", ' "a" & <b> ', "=1+1", "two\nlines\x07"]
    columns = {
        "name": names,
        "area_m2": [43.7123456789, np.nan, np.inf, 1e-7],
        "count": [3, 0, -5, 2**40],
        "checked": [True, False, True, False],
        "barcode": [1234567890123456789, 1, 2, 3],
    }
    tables = Collection({"photo_1": Table(columns), "photo_2": Table({"count": [7]})})
    file = call(export_table, tables, "trees per block")
    assert file.name == "trees per block.xlsx"
    found, parts = cells(file)
    assert found == [
        ["item", "name", "area_m2", "count", "checked", "barcode"],
        ["photo_1", "map_x1024_y0", 43.7123456789, 3, True, "1234567890123456789"],
        ["photo_1", ' "a" & <b> ', None, 0, False, "1"],
        ["photo_1", "=1+1", None, -5, True, "2"],
        ["photo_1", "two\nlines", 1e-7, 2**40, False, "3"],
        ["photo_2", None, None, 7, None, None],
    ]
    sheet = parts["xl/worksheets/sheet1.xml"]
    assert 'state="frozen"' in sheet and '<autoFilter ref="A1:F6"/>' in sheet
    assert 'name="trees per block"' in parts["xl/workbook.xml"]
    again = call(export_table, tables, "trees per block")
    assert again.path.read_bytes() == file.path.read_bytes()


def test_an_excel_file_can_be_loaded_again(call) -> None:
    rows = 60_000  # they are written in several parts
    rng = np.random.default_rng(0)
    table = Table(
        {
            "plot": [f"tile_x{number % 10_000:04}_é" for number in range(rows)],
            "count": rng.integers(0, 1000, rows),
            "area_m2": rng.random(rows) * 100,
        }
    )
    found = call(load_table, call(export_table, Collection({"all": table})))
    assert found.table.column_names == ["plot", "count", "area_m2"]
    assert all((found[name] == table[name]).all() for name in found.table.column_names)


@pytest.mark.parametrize(
    ("values", "shown"),
    [
        ([43.7123, 5.2, 120.4], "0.00"),
        ([0.8734, 0.21], "0.0000"),
        ([5123.4, 9000.1], "0"),
        ([3.0, 4.0], "0"),
        ([1.5e-12, 2e-12], ""),  # Excel finds a way
    ],
)
def test_excel_shows_about_four_digits(call, values: list[float], shown: str) -> None:
    _, parts = cells(call(export_table, Collection({"all": Table({"a": values})})))
    style = re.search(r'</row><row><c(?: s="(\d+)")?', parts["xl/worksheets/sheet1.xml"])[1]
    looks = re.findall(r"<xf[^>]*>", parts["xl/styles.xml"].partition("<cellXfs")[2])
    number = re.search(r'numFmtId="(\d+)"', looks[int(style)])[1] if style else None
    kinds = dict(re.findall(r'numFmtId="(\d+)" formatCode="([^"]*)"', parts["xl/styles.xml"]))
    assert kinds.get(number, "") == shown


@pytest.mark.parametrize("name", ["History", "a [b]: c*?", "'x'", "a name that is longer than a sheet may have", "R&D"])
def test_names_that_excel_does_not_allow_for_a_sheet(call, name: str) -> None:
    _, parts = cells(call(export_table, Collection({"all": Table({"count": [1]})}), name))
    title = html.unescape(re.search('<sheet name="([^"]*)"', parts["xl/workbook.xml"])[1])
    assert 0 < len(title) <= 31 and not set(title) & set("[]:*?/\\") and title.strip("'") == title != "History"


def test_a_table_that_is_too_large_for_excel(call, monkeypatch) -> None:
    monkeypatch.setattr(_excel, "MOST_ROWS", 3)
    call(export_table, Collection({"all": Table({"count": [1, 2]})}))
    with pytest.raises(NodeError, match=r"has 3 rows\. Excel can't hold more than 2") as problem:
        call(export_table, Collection({"all": Table({"count": [1, 2, 3]})}))
    assert "CSV" in problem.value.hint


def test_geojson(call) -> None:
    objects = call(measure_objects, Labels(PIXELS)).with_columns({"note": [np.nan] * int(PIXELS.max())})
    file = call(export_objects, objects, key="plot 1/part 2")
    assert file.name == "plot 1_part 2.geojson"
    found = json.loads(file.path.read_text(encoding="utf-8"))
    assert found["type"] == "FeatureCollection" and len(found["features"]) == len(objects)
    for feature, shape in zip(found["features"], objects.shapes, strict=True):
        assert shapely.geometry.shape(feature["geometry"]).equals(shape)
        assert feature["properties"]["note"] is None and "shape" not in feature["properties"]
        assert {"x_px", "left_px"} < set(feature["properties"])
    nothing = json.loads(call(export_objects, objects.where([False] * len(objects))).path.read_text())
    assert nothing == {"type": "FeatureCollection", "features": []}


def test_geojson_of_a_map_is_in_longitude_and_latitude(call) -> None:
    file = call(export_objects, trees(), key="field")
    meta, _, geometry, _ = pyogrio.raw.read(file.path)
    shapes = shapely.from_wkb(geometry)
    assert "4326" in meta["crs"]
    assert shapely.hausdorff_distance(shapes, on_the_ground(TREES, "EPSG:4326")).max() < 1e-9  # 0.1 mm
    rings = [ring for shape in shapes for part in shapely.get_parts(shape) for ring in (part.exterior, *part.interiors)]
    assert [ring.is_ccw for ring in rings] == [True, True, True, False]  # as RFC 7946 wants it


def test_geopackage_of_a_map(call) -> None:
    objects = trees(count=[5, 6], Count=[1, 2], fid=[8, 9], geom=["a", None], ripe=[True, False])
    file = call(export_objects, objects, "geopackage", key="field 1/north")
    assert file.name == "field 1_north.gpkg"
    assert pyogrio.list_layers(file.path).tolist() == [["field 1_north", "MultiPolygon"]]
    meta, _, geometry, fields = pyogrio.raw.read(file.path)
    assert "32630" in meta["crs"] and shapely.equals(shapely.from_wkb(geometry), on_the_ground(TREES)).all()
    table = {name: values.tolist() for name, values in zip(meta["fields"], fields, strict=True)}
    assert table["area_m2"][0] == 0.31 and np.isnan(table["area_m2"][1])
    assert table["object"] == [1, 2] and table["ripe"] == [True, False] and {"x_px", "y_px"} < set(table)
    # A GeoPackage doesn't tell "count" from "Count", and keeps two names for itself.
    assert (table["count"], table["Count (2)"], table["fid (2)"], table["geom (2)"]) == (
        [5, 6], [1, 2], [8, 9], ["a", None],
    )  # fmt: skip


@pytest.mark.parametrize("on_the_map", [True, False])
@pytest.mark.parametrize("kind", ["geopackage", "geojson"])
def test_exported_objects_come_back_as_regions(kind: str, on_the_map: bool, call) -> None:
    objects = trees(on_the_map, region=["A", "B"])
    image = Image(np.zeros((40, 60), "uint8"), objects.raster)
    regions = call(load_regions, image, call(export_objects, objects, kind))
    assert not call.warnings and regions["region"].tolist() == ["A", "B"]
    assert shapely.hausdorff_distance(regions.shapes, np.array(TREES)).max() < 0.01  # pixels


def test_a_photo_in_qgis(call) -> None:
    """QGIS counts upwards from 0, so the first row of a photo is at the top, and all others are below 0."""
    file = call(export_objects, trees(False), "geopackage")
    left, bottom, right, top = pyogrio.read_info(file.path)["total_bounds"]
    assert (left, bottom, right, top) == (10, -30, 55, -5) and pyogrio.read_info(file.path)["crs"] is None


def test_the_same_objects_make_the_same_file(call) -> None:
    """Otherwise nobody could compare the results of two runs."""
    for kind in ("geojson", "geopackage", "labels"):
        one, other = (call(export_objects, trees(), kind).path.read_bytes() for _ in range(2))
        assert one == other
    with closing(sqlite3.connect(call(export_objects, trees(), "geopackage").path)) as base:
        assert base.execute("SELECT last_change FROM gpkg_contents").fetchall() == [("2000-01-01T00:00:00.000Z",)]


def test_names_that_a_geopackage_doesnt_allow(call) -> None:
    for key in ("gpkg_1", "rtree_a", "sqlite_b", 'a "quoted" name; x', "árbol 5.2"):
        file = call(export_objects, trees(), "geopackage", key=key)
        assert len(pyogrio.raw.read(file.path)[2]) == 2
    empty = call(export_objects, trees().where([False, False]), "geopackage")
    assert pyogrio.read_info(empty.path)["features"] == 0


@pytest.mark.parametrize("size", [None, PixelSize.of(0.5, "um"), PixelSize.of(2, "cm", 3)])
@pytest.mark.parametrize("large", [False, True])
def test_label_images_come_back_the_same(large: bool, size, call, monkeypatch) -> None:
    if large:
        monkeypatch.setattr(_formats, "LARGE", 1000)
        monkeypatch.setattr(_formats, "STEP", 16)
    objects = call(measure_objects, Labels(PIXELS, pixel_size=size))
    file = call(export_objects, objects, "labels")
    labels = call(load_labels, file, objects="values")
    np.testing.assert_array_equal(labels.read(), PIXELS)
    if size:
        assert labels.pixel_size.value() == pytest.approx(size.value()) and labels.pixel_size.unit == size.unit
        with tifffile.TiffFile(file.path) as tiff:
            assert tiff.is_ome if large else tiff.is_imagej
    else:
        assert labels.pixel_size is None
    assert file.path.read_bytes() == call(export_objects, objects, "labels").path.read_bytes()  # see below
    nothing = objects.where(np.zeros(len(objects), bool))
    assert not call(load_labels, call(export_objects, nothing, "labels"), objects="values").read().any()


def test_a_file_says_nothing_about_the_computer(call, monkeypatch) -> None:
    # tifffile put a UUID into OME files that was made of the network address of the computer and the time.
    monkeypatch.setattr(_formats, "LARGE", 1000)
    size = {"pixel_size": PixelSize.of(0.5, "um")}
    for file in (
        call(export_objects, call(measure_objects, Labels(PIXELS, **size)), "labels"),
        call(export_image, Image(PIXELS, **size)),
    ):
        with tifffile.TiffFile(file.path) as tiff:
            assert tiff.is_ome and "uuid" not in tiff.ome_metadata.casefold().replace("ome/2016-06", "")


def test_later_objects_cover_earlier_ones_and_a_point_is_one_pixel(call) -> None:
    image = Image(np.zeros((30, 40), "uint8"))
    shapes = [shapely.box(2, 2, 12, 12), shapely.Point(5.9, 5.1), shapely.box(8, 8, 45, 20), shapely.Point(25, 25)]
    objects = Objects({"object": [7, 300, 9, 2]}, image, shapes)
    expected = np.zeros((30, 40), "uint16")
    expected[2:12, 2:12], expected[5, 5], expected[8:20, 8:40], expected[25, 25] = 7, 300, 9, 2
    np.testing.assert_array_equal(tifffile.imread(call(export_objects, objects, "labels").path), expected)


def test_simpler_outlines(call) -> None:
    y, x = np.mgrid[:200, :300]
    pixels = np.where(np.hypot(x - 80, y - 90) < 60, 1, np.where(np.hypot(x - 220, y - 110) < 50.5, 2, 0))
    pixels[100:102, 80:82], pixels[5, 5] = 0, 3  # a small hole, and an object of one pixel
    objects = call(measure_objects, Labels(pixels.astype("uint8")))
    points = {}
    for kind in ("geojson", "geopackage"):
        for most in (0, 1, 5):
            shapes = shapely.from_wkb(pyogrio.raw.read(call(export_objects, objects, kind, simplify=most).path)[2])
            shapes = shapely.transform(shapes, lambda xy: np.abs(xy))
            assert shapely.is_valid(shapes).all()
            around, before = shapely.get_exterior_ring(shapes), shapely.get_exterior_ring(objects.shapes)
            assert shapely.hausdorff_distance(around, before).max() <= 1.3 * most
            assert shapely.get_num_interior_rings(shapes[0]) == (most < 5)  # a hole that is smaller than that is gone
            assert shapely.area(shapes) == pytest.approx(objects["area_px"], rel=0.002)
            points[kind, most] = int(shapely.get_num_coordinates(shapes).sum())
        assert points[kind, 5] < points[kind, 1] < points[kind, 0] / 2


def test_a_label_image_of_a_map_knows_its_place(call, monkeypatch) -> None:
    whole = call(export_objects, call(measure_objects, Labels(PIXELS, **ON_THE_MAP)), "labels")
    monkeypatch.setattr(_formats, "STEP", 16)
    file = call(export_objects, call(measure_objects, Labels(PIXELS, **ON_THE_MAP)), "labels")
    assert file.path.read_bytes() == whole.path.read_bytes()
    with rasterio.open(file.path) as found:
        assert found.crs.to_epsg() == 32630 and found.transform == PLACE and found.nodata == 0
        np.testing.assert_array_equal(found.read(1), PIXELS)
    labels = call(load_labels, file, objects="values")
    assert labels.info.crs == "EPSG:32630" and labels.pixel_size.value() == pytest.approx((0.05, 0.05))


# --- pictures ---


def square(result: list[str] | None = None, size=None) -> tuple[Image, Objects]:
    image = Image(np.full((100, 200), 50, "uint8"), pixel_size=size, name="a.tif")
    shapes = [shapely.box(20, 30, 60, 70), shapely.box(120, 30, 160, 70)]
    more = {"result": result} if result else {}
    return image, Objects({"object": [1, 2], **more}, image, shapes)


def near(picture: np.ndarray, x: float, y: float, name: str) -> bool:
    """Is this colour within a pixel of the place?"""
    part = picture[int(y) - 1 : int(y) + 2, int(x) - 1 : int(x) + 2].astype(int)
    return bool((np.abs(part - COLOURS[name]).max(axis=-1) < 60).any())


def test_outlines_are_where_the_objects_are(call) -> None:
    file = call(draw_objects, *square(), longest=800, key="a")
    picture = np.asarray(Pillow.open(file.path))
    assert file.name == "a.png" and picture.shape[1] == 800 and picture.shape[0] > 400
    for left in (20, 120):
        assert near(picture, left * 4, 50 * 4, "yellow") and near(picture, (left + 40) * 4, 50 * 4, "yellow")
        assert not near(picture, (left + 20) * 4, 50 * 4, "yellow")


def test_every_part_of_an_object_is_outlined(call) -> None:
    """For example a label in two pieces. It counts as one object."""
    image = Image(np.zeros((100, 100), "uint8"))
    pair = shapely.MultiPolygon([shapely.box(10, 10, 30, 30), shapely.box(60, 60, 90, 90)])
    picture = np.asarray(Pillow.open(call(draw_objects, image, Objects({"object": [1]}, image, [pair])).path))
    size = picture.shape[1] / 100
    assert near(picture, 10 * size, 20 * size, "yellow") and near(picture, 90 * size, 75 * size, "yellow")


def test_colours_say_what_was_found(call) -> None:
    file = call(draw_objects, *square(["matched", "missed"]), longest=200)
    picture = np.asarray(Pillow.open(file.path))
    assert near(picture, 20, 50, "blue") and near(picture, 120, 50, "yellow")
    file = call(draw_objects, *square(["not checked", "not checked"]), longest=200)
    assert near(np.asarray(Pillow.open(file.path)), 120, 50, "white")


def test_a_picture_with_everything(call) -> None:
    image, objects = square(size=PixelSize.of(0.5, "um"))
    plain = np.asarray(Pillow.open(call(draw_objects, image, objects, longest=800).path))
    numbered = np.asarray(Pillow.open(call(draw_objects, image, objects, numbers=True, longest=800).path))
    down, across = np.nonzero((plain != numbered).any(axis=2))
    assert np.abs(down - 200).max() < 10 and np.minimum(abs(across - 160), abs(across - 560)).max() < 10
    row = (plain[401 + (plain.shape[0] - 400) // 2] > 200).all(axis=1)
    bar = max(len(run) for run in "".join("x" if bright else " " for bright in row).split())
    assert bar == 10 / 0.5 * 4 + 1  # 10 µm, at half a µm for each of 4 pixels


def drawn(call, *args, **settings) -> np.ndarray:
    """The picture without the strip below it, as numbers that can be negative."""
    image = args[0]
    picture = np.asarray(Pillow.open(call(draw_objects, *args, **settings).path)).astype(int)
    return picture[: round(image.height * picture.shape[1] / image.width)]


@pytest.mark.parametrize("width", [0.7, 1, 2, 3, 6])
def test_lines_have_their_width_and_a_dark_edge(width: float, call) -> None:
    _, objects = square()
    on_black, on_white = (
        drawn(call, Image(np.full((100, 200, 3), value, "uint8")), objects, line_width=width, longest=200)[50, 5:36]
        for value in (0, 255)
    )
    red = on_black[:, 0] / COLOURS["yellow"][0]  # how much of each pixel the line covers
    assert red.sum() == pytest.approx(width, abs=0.3)
    # Between pixels 19 and 20 is the edge of the object.
    assert np.average(np.arange(5, 36), weights=red) == pytest.approx(19.5, abs=0.2)
    dark = (255 - on_white[:, 0] - 15 * red) / 130  # and how much of it the dark edge
    assert dark.sum() == pytest.approx(min(width, 2), abs=0.4)


def test_objects_counted_by_hand_are_dots(call) -> None:
    """They are points, so there is no outline to draw."""
    image = Image(np.zeros((100, 200, 3), "uint8"))
    points = Objects({"object": [1, 27]}, image, shapely.points([20, 120], [50, 50]))
    picture = drawn(call, image, points, longest=800)
    for left in (20, 120):
        assert tuple(picture[200, left * 4]) == COLOURS["yellow"]
    seen = picture[..., 0] > COLOURS["yellow"][0] / 2
    assert seen.any(axis=0).sum() == pytest.approx(2 * 8, abs=2) and seen.any(axis=1).sum() == pytest.approx(8, abs=1)
    assert seen.sum() == pytest.approx(2 * np.pi * 4**2, rel=0.15)  # they are round

    numbered = drawn(call, image, points, numbers=True, longest=800)
    new = np.flatnonzero((numbered != picture).any(axis=(0, 2)))
    assert not ((new > 70) & (new < 86) | (new > 470) & (new < 486)).any()  # beside the dots, and not on them
    assert ((new > 86) & (new < 110)).any() and ((new > 486) & (new < 520)).any()


def test_dots_leave_room_for_each_other(call) -> None:
    image = Image(np.zeros((400, 400, 3), "uint8"))
    x, y = np.stack(np.meshgrid(np.arange(5, 400, 10), np.arange(5, 400, 10))).reshape(2, -1)
    picture = drawn(call, image, Objects({"object": np.arange(len(x))}, image, shapely.points(x, y)), longest=400)
    assert picture[::10, :].max() == 0 and picture[5::10, 5::10, 0].min() > 200


def test_small_objects_get_thin_lines(call) -> None:
    """So that the image can still be seen inside of them."""
    image = Image(np.full((400, 400, 3), 100, "uint8"))
    corners = np.stack(np.meshgrid(np.arange(4, 390, 10), np.arange(4, 390, 10)), axis=-1).reshape(-1, 2)
    small = Objects({"object": np.arange(len(corners))}, image, shapely.box(*corners.T, *(corners.T + 5)))
    for width, seen in ((None, True), (3, False)):
        picture = drawn(call, image, small, longest=400, line_width=width)
        assert (picture[6::10, 6::10][:39, :39] == 100).all() == seen
        assert (picture[6::10, 4::10][:39, :39, 0] > 110).all()


def test_objects_can_be_filled(call) -> None:
    """By half, so that the image is still there. Holes stay open."""
    image = Image(np.full((100, 200, 3), 100, "uint8"))
    ring = shapely.box(20, 20, 80, 80).difference(shapely.box(40, 40, 60, 60))
    objects = Objects({"object": [1, 2]}, image, [ring, shapely.box(120, 20, 180, 80)])
    picture = drawn(call, image, objects, fill=50, longest=200)
    half = (np.array(COLOURS["yellow"]) + 100) / 2
    for x, y in [(30, 50), (150, 50)]:
        np.testing.assert_allclose(picture[y, x], half, atol=2)
    assert picture[50, 50].tolist() == picture[50, 100].tolist() == [100, 100, 100]


def test_numbers_go_from_light_to_dark(call) -> None:
    image = Image(np.zeros((100, 400), "uint8"))
    shapes = [shapely.box(left, 30, left + 40, 70) for left in (20, 120, 220, 320)]
    objects = Objects({"object": [1, 2, 3, 4], "cover_pct": [10.0, 50.0, 90.0, np.nan]}, image, shapes)
    picture = drawn(call, image, objects, colour_by="cover_pct", fill=100, longest=400)
    grey = (150, 150, 150)
    for x, paint in zip((40, 140, 240, 340), (RAMP[0], RAMP[2], RAMP[4], grey), strict=True):
        np.testing.assert_allclose(picture[50, x], paint, atol=4)
    same = objects.with_columns({"cover_pct": [5.0] * 4})
    np.testing.assert_allclose(
        drawn(call, image, same, colour_by="cover_pct", fill=100, longest=400)[50, 40], RAMP[2], atol=4
    )
    call(draw_objects, image, objects.with_columns({"cover_pct": [np.nan] * 4}), colour_by="cover_pct")


def test_more_classes_than_colours(call) -> None:
    """The rest is grey, so that no colour stands for two of them."""
    image = Image(np.zeros((100, 1000), "uint8"))
    shapes = [shapely.box(left, 30, left + 40, 70) for left in range(20, 1000, 100)]
    objects = Objects({"object": range(10), "class": [f"class {at}" for at in range(10)]}, image, shapes)
    picture = drawn(call, image, objects, colour_by="class", fill=100, longest=1000)
    colours = [tuple(picture[50, left + 20]) for left in range(20, 1000, 100)]
    assert colours[:7] == list(COLOURS.values()) and set(colours[7:]) == {(150, 150, 150)}


def plots(image: Image, names: list[str]) -> Regions:
    shapes = [shapely.box(5 + 100 * at, 5, 95 + 100 * at, 95) for at in range(len(names))]
    return Regions({"region": names}, image, shapes)


def test_plots_are_drawn_on_top_with_their_names(call) -> None:
    image, objects = square()
    regions = plots(image, ["A1", "A2"])
    without, picture = drawn(call, image, objects, longest=800), drawn(call, image, objects, regions, longest=800)
    assert near(picture, 5 * 4, 200, "white") and near(picture, 195 * 4, 200, "white")
    assert near(picture, 20 * 4, 200, "yellow")
    new = (picture != without).any(axis=2)
    for middle in (200, 600):  # the names, in the middle of each plot
        assert new[190:210, middle - 15 : middle + 15].any() and not new[230:300, middle - 60 : middle + 60].any()
    # And the regions themselves, for example with what was counted in them.
    alone = drawn(call, image, regions, numbers=True, longest=800)
    assert near(alone, 5 * 4, 200, "yellow") and (alone[190:210, 180:220] > 240).all(axis=2).any()


def test_names_do_not_cover_each_other(call) -> None:
    image = Image(np.zeros((100, 200), "uint8"))
    shapes = [shapely.box(50, 50, 60 + at, 60) for at in range(5)]
    crowd = Regions({"region": [f"a long name {at}" for at in range(5)]}, image, shapes)
    call(draw_objects, image, crowd, numbers=True, longest=200)
    assert call.said == [("info", "4 numbers or names have no room in the picture. A longer side gives them more.")]


def test_plots_of_another_map(call) -> None:
    image, objects = square()
    other = plots(Image(np.zeros((100, 300), "uint8")), ["A1"])
    with pytest.raises(NodeError, match="different images"):
        call(draw_objects, image, objects, other)


def test_what_colours_mean_has_room(call) -> None:
    """Long names go into another line, and never over the scale bar."""
    image, objects = square(size=PixelSize.of(1, "cm"))
    classes = objects.with_columns({"class": ["a very long name of a class", "another long name of a class"]})
    short, tall = (
        Pillow.open(call(draw_objects, image, each, colour_by=column, longest=400).path).height
        for each, column in ((objects, None), (classes, "class"))
    )
    assert short == 200 + 26 and tall == 200 + 2 * 26


@pytest.mark.parametrize("shape", [(30, 50), (30, 50, 2), (30, 50, 3), (30, 50, 4), (30, 50, 6)])
@pytest.mark.parametrize("dtype", ["uint8", "uint16", "float32"])
def test_every_kind_of_image(shape, dtype: str, call) -> None:
    pixels = np.random.default_rng(0).integers(0, 200, shape).astype(dtype)
    if dtype == "float32":
        pixels.flat[0] = np.nan
    image = Image(pixels)
    nothing = Objects({"object": np.zeros(0, int)}, image, [])
    picture = Pillow.open(call(draw_objects, image, nothing).path)
    assert picture.mode == "RGB" and picture.width == 200


@pytest.mark.parametrize("dtype", ["uint16", "float32"])
def test_empty_parts_of_a_map_are_black(dtype: str, call) -> None:
    """And they don't decide how bright the rest is."""
    pixels = np.tile(np.linspace(1000, 1200, 200), (100, 1)).astype(dtype)
    there = np.arange(200) >= 100
    image = Image(pixels, valid=np.tile(there, (100, 1)))
    nothing = Objects({"object": np.zeros(0, int)}, image, [])
    for longest in (200, 400, 1000):  # smaller, twice, and four times as large
        picture = np.asarray(Pillow.open(call(draw_objects, image, nothing, longest=longest).path)).astype(int)
        factor = picture.shape[1] / 200
        middle = picture[round(50 * factor), :, 0]
        assert not middle[: round(98 * factor)].any()
        assert middle[round(103 * factor)] < 60 and middle[-3] > 240
        assert np.median(middle[round(100 * factor) :]) > 100


def test_large_images_get_smaller(call) -> None:
    image = Image(np.zeros((900, 3000), "uint8"))
    objects = Objects({"object": [1]}, image, [shapely.box(1000, 300, 2000, 600)])
    picture = np.asarray(Pillow.open(call(draw_objects, image, objects, colour="pink", longest=1500).path))
    assert picture.shape[1] == 1500 and near(picture, 500, 200, "pink")


# --- images ---


def some_pixels(kind: str, bands: int = 1) -> np.ndarray:
    values = np.random.default_rng(3).integers(0, 200, (40, 60, bands))
    return (values if bands > 1 else values[..., 0]).astype(kind)


MICROSCOPE = {"pixel_size": PixelSize.of(0.5, "um")}
SOME = np.arange(2400).reshape(40, 60) % 7 > 0


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize(
    ("pixels", "info", "valid"),
    [
        (some_pixels("uint8", 3), {"band_names": ("red", "green", "blue")}, None),
        (some_pixels("uint8", 3), {"band_names": ("red", "green", "blue"), **ON_THE_MAP}, SOME),
        (some_pixels("uint16", 5), {"band_names": ("blue", "green", "red", "nir", "red edge"), **ON_THE_MAP}, None),
        (some_pixels("float32"), ON_THE_MAP, SOME),
        (some_pixels("uint16"), MICROSCOPE, None),
        (some_pixels("uint16"), MICROSCOPE, SOME),
        (some_pixels("uint8", 3), {"band_names": ("red", "green", "blue"), **MICROSCOPE}, None),
        (some_pixels("float32", 2), {"band_names": ("DAPI", "GFP"), **MICROSCOPE}, None),
        (some_pixels("uint32"), MICROSCOPE, None),
        (some_pixels("float64"), {}, None),
    ],
)
def test_an_exported_image_comes_back_the_same(call, monkeypatch, large: bool, pixels, info, valid) -> None:
    if large:
        monkeypatch.setattr(_formats, "LARGE", 1000)
        monkeypatch.setattr(_formats, "STEP", 16)
    image = Image(pixels, valid=valid, **info)
    file = call(export_image, image, key="field 1/north")
    assert file.name == "field 1_north.tif"
    again = call(load_images, file)
    np.testing.assert_array_equal(again.read(), image.read())
    np.testing.assert_array_equal(again.valid(), image.valid())
    assert again.info.crs == image.info.crs and again.info.transform == image.info.transform
    assert str(again.pixel_size) == str(image.pixel_size)
    if "band_names" in info and not (large and info.get("pixel_size") == MICROSCOPE["pixel_size"]):
        assert again.info.band_names == info["band_names"]
    assert file.path.read_bytes() == call(export_image, image).path.read_bytes()  # nothing about when and where


def test_pictures_look_like_in_the_viewer(call) -> None:
    colours = Image(some_pixels("uint8", 3), valid=SOME)
    with Pillow.open(call(export_image, colours, "png").path) as picture:
        assert picture.mode == "RGBA"
        np.testing.assert_array_equal(np.array(picture)[..., :3], colours.read())
        np.testing.assert_array_equal(np.array(picture)[..., 3] > 0, SOME)
    file = call(export_image, Image(some_pixels("uint8", 3)), "jpeg", longest=100, key="b")
    with Pillow.open(file.path) as picture:
        assert (file.name, picture.mode, picture.size) == ("b.jpg", "RGB", (60, 40))  # never larger
    dim = Image(some_pixels("uint16") + 1000)
    with Pillow.open(call(export_image, dim, "jpeg", longest=30).path) as picture:
        assert (picture.mode, picture.size) == ("L", (30, 20)) and np.ptp(np.array(picture)) > 100
    with Pillow.open(call(export_image, Image(some_pixels("float32"), valid=SOME), "jpeg").path) as picture:
        assert np.array(picture)[~SOME].min() > 150  # empty parts are white, as far as JPEG can


def test_a_picture_of_a_large_map(call, monkeypatch) -> None:
    monkeypatch.setattr("nodoscope.core_nodes.export_image.LARGEST", 1000)
    image = Image(some_pixels("uint8", 3), name="map.tif")
    with pytest.raises(NodeError, match=r"map\.tif is too large for a picture \(60 x 40 pixels\)") as error:
        call(export_image, image, "png")
    assert "Longest side" in error.value.hint
    assert Pillow.open(call(export_image, image, "png", longest=30).path).size == (30, 20)
