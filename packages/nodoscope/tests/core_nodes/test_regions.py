"""Plots and other areas on a map, from files as other programs write them."""

from __future__ import annotations

import warnings
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pyogrio
import pytest
import shapely
from affine import Affine
from rasterio import features
from rasterio.warp import transform

from nodoscope.core_nodes import _areas, _regions
from nodoscope.core_nodes.load_regions import load_regions
from nodoscope_sdk import File, Image, NodeError, PixelSize, RasterInfo

WIDTH, HEIGHT = 700, 500
SEEN = np.hypot(*np.mgrid[-250:250, -350:350]) < 360  # the corners of the map are empty
PLACE = Affine(0.05, 0, 500000, 0, -0.05, 4600000)
MAP = Image(
    np.ones((HEIGHT, WIDTH, 3), "uint8"), valid=SEEN, name="map.tif", pixel_size=PixelSize.of(5, "cm"),
    crs="EPSG:32630", transform=tuple(PLACE)[:6],
)  # fmt: skip
PHOTO = Image(np.ones((HEIGHT, WIDTH, 3), "uint8"), name="photo.jpg")
#: In pixels: in the middle, turned, with a part that has no data, and half beyond the image
PLOTS = [
    shapely.box(200, 100, 300, 180),
    shapely.Polygon([(400, 200), (460, 230), (430, 290), (370, 260)]),
    shapely.box(0, 50, 80, 130),
    shapely.box(650, 240, 750, 260),
]


def on_ground(shapes: list[shapely.Geometry], crs: str = "EPSG:32630") -> np.ndarray:
    placed = shapely.transform(np.array(shapes), lambda xy: np.column_stack(PLACE @ (xy[:, 0], xy[:, 1])))
    if crs == "EPSG:32630":
        return placed
    return shapely.transform(placed, lambda xy: np.column_stack(transform("EPSG:32630", crs, xy[:, 0], xy[:, 1])))


def write(path: Path, shapes: Any, crs: str | None = "EPSG:32630", layer: str = "", **columns: list) -> Path:
    drivers = {".kml": "LIBKML", ".kmz": "LIBKML", ".json": "GeoJSON"}
    more: dict[str, Any] = {"layer": layer, "append": path.exists()} if layer else {}
    if path.suffix == ".fgb":
        more["SPATIAL_INDEX"] = "NO"  # which sorts the areas by their place
    kinds = [np.array(each, object if isinstance(each[0], str) or None in each else None) for each in columns.values()]
    with warnings.catch_warnings(action="ignore"):  # for a file without a projection
        pyogrio.raw.write(
            path, geometry=shapely.to_wkb(np.array(shapes)), field_data=kinds, fields=list(columns), crs=crs,
            geometry_type="Unknown", driver=drivers.get(path.suffix), **more,
        )  # fmt: skip
    return path


@pytest.mark.parametrize("ending", ["gpkg", "shp", "zip", "geojson", "json", "kml", "kmz", "fgb"])
@pytest.mark.parametrize("size", [120, 2048])
def test_files_of_all_kinds(ending: str, size: int, tmp_path, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    crs = "EPSG:32630" if ending in ("gpkg", "fgb") else "EPSG:4326"
    columns = {"Name": ["A1", "Nº 2", "B1", "B2"], "treatment": ["N0", "N50", "N0", "N50"], "row": [1, 2, 1, 2]}
    path = tmp_path / f"plots.{'shp' if ending == 'zip' else ending}"
    write(path, on_ground(PLOTS, crs), crs, **columns)
    if ending == "zip":
        with zipfile.ZipFile(tmp_path / "plots.zip", "w") as bundle:
            for each in tmp_path.glob("plots.*"):
                if each.suffix != ".zip":
                    bundle.write(each, each.name)
        path = tmp_path / "plots.zip"
    regions = call(load_regions, MAP, File(path))
    assert not call.warnings and list(regions["region"]) == columns["Name"]
    assert (
        list(regions["treatment"]) == columns["treatment"] and [int(each) for each in regions["row"]] == columns["row"]
    )
    assert {"object", "fid", "id", "begin", "Name"}.isdisjoint(regions.names)
    assert max(shapely.hausdorff_distance(regions.shapes, np.array(PLOTS))) < 0.1  # of a pixel
    np.testing.assert_allclose(regions["area_cm2"], [shape.area * 25 for shape in PLOTS], rtol=1e-3)
    there = [features.rasterize([shape], (HEIGHT, WIDTH)) > 0 for shape in PLOTS]
    share = [(inside & SEEN).sum() / shape.area for inside, shape in zip(there, PLOTS, strict=True)]
    np.testing.assert_allclose(regions["data_pct"], 100 * np.array(share), atol=1.5)
    assert regions["data_pct"][0] == pytest.approx(100) and regions.raster == MAP.info
    np.testing.assert_allclose([regions["x"][0], regions["y"][0]], [250, 140], atol=0.05)
    np.testing.assert_allclose(
        [regions[side][0] for side in ("left", "top", "right", "bottom")], [200, 100, 300, 180], atol=0.1
    )


def test_regions_that_the_map_hardly_shows(tmp_path, call) -> None:
    beyond = shapely.box(680, 200, 780, 260)  # a fifth of it is on the map
    path = write(tmp_path / "a.gpkg", on_ground([*PLOTS, beyond]), name=["A", "B", "C", "D", "E"])
    regions = call(load_regions, MAP, File(path))
    assert list(regions["region"]) == ["A", "B", "C", "D", "E"] and regions["data_pct"][4] == pytest.approx(20)
    assert call.warnings == [
        "map.tif shows less than half of some regions: E. Least data, in More settings, can leave them out."
    ]
    assert list(call(load_regions, MAP, File(path), least=20)["region"]) == ["A", "B", "C", "D", "E"]
    regions = call(load_regions, MAP, File(path), least=95)
    assert list(regions["region"]) == ["A", "B"] and not call.warnings
    assert call.said == [("info", "Left out, because less than 95 % of them can be seen: C, D, E.")]
    path = write(tmp_path / "b.gpkg", on_ground([beyond]))
    with pytest.raises(NodeError, match="less than 50 % of every region"):
        call(load_regions, MAP, File(path), least=50)


def test_names(tmp_path, call) -> None:
    path = write(tmp_path / "a.gpkg", on_ground(PLOTS), id=[4, 3, 2, 1], block=["b", None, "a", "b"], left=[9, 9, 9, 9])
    regions = call(load_regions, MAP, File(path))
    assert list(regions["region"]) == ["4", "3", "2", "1"] and regions["left"][0] == pytest.approx(200, abs=0.1)
    regions = call(load_regions, MAP, File(path), names="Block")
    assert list(regions["region"]) == ["b", "unnamed 2", "a", "b (2)"] and "block" not in regions
    assert call.warnings == ["Several regions have the same name: b. The later ones got a number."]
    with pytest.raises(NodeError, match='no column "plot"') as error:
        call(load_regions, MAP, File(path), names="plot")
    assert error.value.hint == "It has id, block, left."
    path = write(tmp_path / "b.gpkg", on_ground(PLOTS), name=["x", "x", "y", "z"], plot=[1.0, 2.0, 3.0, 4.0])
    assert list(call(load_regions, MAP, File(path))["region"]) == ["1", "2", "3", "4"]  # those of "name" aren't unique
    path = write(tmp_path / "c.gpkg", on_ground(PLOTS), treatment=["n", "n", "n", "n"])
    assert list(call(load_regions, MAP, File(path))["region"]) == ["1", "2", "3", "4"]


def test_a_name_that_exists_already_isnt_given_twice() -> None:
    assert _regions.all_different(["a", "a", "a (2)", "a"]) == (["a", "a (3)", "a (2)", "a (4)"], ["a"])


def test_regions_that_are_elsewhere(tmp_path, call) -> None:
    far = shapely.box(5000, 5000, 5100, 5100)
    empty = shapely.box(0, 0, 20, 20)  # in the corner, where the map has no data
    path = write(tmp_path / "a.gpkg", on_ground([PLOTS[0], far, empty]), plot=["in", "far", "corner"])
    regions = call(load_regions, MAP, File(path))
    assert list(regions["region"]) == ["in"]
    assert call.warnings == ["Left out, because map.tif shows nothing there: far, corner."]
    path = write(tmp_path / "b.gpkg", on_ground([far]))
    with pytest.raises(NodeError, match=r"b\.gpkg has 1 region, but none on map\.tif"):
        call(load_regions, MAP, File(path))


def test_areas_on_a_photo_are_in_pixels(tmp_path, call) -> None:
    """GeoJSON always claims to hold longitude and latitude."""
    regions = call(load_regions, PHOTO, File(write(tmp_path / "wells.geojson", PLOTS, "EPSG:4326", name=list("abcd"))))
    np.testing.assert_allclose(shapely.area(regions.shapes), shapely.area(PLOTS))
    np.testing.assert_allclose(regions["data_pct"], [100, 100, 100, 50])
    np.testing.assert_allclose(regions["area_px"], shapely.area(PLOTS))
    with pytest.raises(NodeError, match=r"photo\.jpg isn't a map"):
        call(load_regions, PHOTO, File(write(tmp_path / "a.gpkg", on_ground(PLOTS))))


@pytest.mark.parametrize("crs", [None, "EPSG:4326"])
def test_areas_drawn_on_a_photo_in_qgis(crs: str | None, tmp_path, call) -> None:
    """It shows a photo below 0, and asks for a projection although there is none."""
    below = shapely.transform(np.array(PLOTS), lambda xy: xy * (1, -1))
    regions = call(load_regions, PHOTO, File(write(tmp_path / "a.gpkg", below, crs)))
    assert not call.warnings and max(shapely.hausdorff_distance(regions.shapes, np.array(PLOTS))) < 1e-6


def test_a_file_without_a_projection(tmp_path, call) -> None:
    path = write(tmp_path / "a.shp", on_ground(PLOTS), None, plot=[1, 2, 3, 4])
    regions = call(load_regions, MAP, File(path))
    assert max(shapely.hausdorff_distance(regions.shapes, np.array(PLOTS))) < 0.1
    assert call.warnings == ["a.shp doesn't say in which projection its areas are, so that of map.tif is used."]


def test_a_map_without_a_projection(tmp_path, call) -> None:
    """Such as a TIFF whose place is in a .tfw file."""
    image = Image(np.ones((HEIGHT, WIDTH), "uint8"), name="map.tif", transform=tuple(PLACE)[:6])
    regions = call(load_regions, image, File(write(tmp_path / "a.gpkg", on_ground(PLOTS))))
    assert max(shapely.hausdorff_distance(regions.shapes, np.array(PLOTS))) < 0.1
    assert call.warnings == ["map.tif doesn't say in which projection it is, so that of a.gpkg is used."]


UNKNOWN = 'LOCAL_CS["Undefined Cartesian SRS",UNIT["unknown",0]]'


@pytest.mark.parametrize(("ending", "crs"), [("shp", None), ("gpkg", UNKNOWN), ("geojson", None)])
def test_a_map_with_made_up_coordinates(ending: str, crs: str | None, tmp_path, call) -> None:
    info = {"crs": 'LOCAL_CS["Arbitrary",UNIT["metre",1]]', "transform": tuple(PLACE)[:6]}
    image = Image(np.ones((HEIGHT, WIDTH), "uint8"), name="map.tif", **info)
    with pytest.raises(NodeError, match="are made up, because its photos had no GPS position"):
        call(load_regions, image, File(write(tmp_path / "real.gpkg", on_ground(PLOTS))))
    regions = call(load_regions, image, File(write(tmp_path / f"a.{ending}", on_ground(PLOTS), crs)))
    assert not call.warnings and max(shapely.hausdorff_distance(regions.shapes, np.array(PLOTS))) < 0.1


def test_layers(tmp_path, call) -> None:
    path = tmp_path / "field.gpkg"
    write(path, on_ground(PLOTS[:2]), layer="blocks", name=["b1", "b2"])
    write(path, on_ground([shapely.Point(9, 9)]), layer="taps", name=["tap"])
    pyogrio.raw.write(
        tmp_path / "points.gpkg", geometry=shapely.to_wkb(on_ground([shapely.Point(9, 9)])), field_data=[], fields=[],
        crs="EPSG:32630", geometry_type="Point",
    )  # fmt: skip
    with pytest.raises(NodeError, match=r"field\.gpkg has 2 layers with areas: blocks, taps"):
        call(load_regions, MAP, File(path))
    assert list(call(load_regions, MAP, File(path), layer="Blocks")["region"]) == ["b1", "b2"]
    with pytest.raises(NodeError, match='no layer "plots"') as error:
        call(load_regions, MAP, File(path), layer="plots")
    assert error.value.hint == "It has blocks, taps."
    for wanted in (tmp_path / "points.gpkg", path):
        with pytest.raises(NodeError, match="holds no areas, only points or lines"):
            call(load_regions, MAP, File(wanted), layer="taps" if wanted == path else "")


def test_an_outline_that_crosses_itself(tmp_path, call) -> None:
    bow = shapely.Polygon([(200, 100), (300, 200), (300, 100), (200, 200)])
    line = shapely.Polygon([(200, 100), (300, 200), (200, 100)])
    regions = call(
        load_regions, MAP, File(write(tmp_path / "a.geojson", on_ground([bow, line], "EPSG:4326"), "EPSG:4326"))
    )
    assert len(regions) == 1 and regions["area_cm2"][0] == pytest.approx(5000 * 25, rel=1e-3)


def test_damaged_files(tmp_path, call) -> None:
    (tmp_path / "a.gpkg").write_bytes(b"SQLite format 3\0 and then nothing")
    with pytest.raises(NodeError, match=r"a\.gpkg can't be read as a file with areas"):
        call(load_regions, MAP, File(tmp_path / "a.gpkg"))


def test_only_files_with_areas(tmp_path, call) -> None:
    (tmp_path / "a.json").write_text("name,WKT\n1,POINT (3 4)\n")  # this is CSV
    with pytest.raises(NodeError, match=r"a\.json can't be read as a file with areas"):
        call(load_regions, MAP, File(tmp_path / "a.json"))


def test_counting_pixels(call, monkeypatch) -> None:
    """Compared with one drawing of each area on the whole image."""
    chosen = np.random.default_rng(3).random((HEIGHT, WIDTH)) < 0.3
    shapes = np.array(
        [*PLOTS, shapely.box(-50, -50, 900, 900), shapely.Point(350, 250).buffer(200), PLOTS[0].buffer(9)]
    )
    inside = [features.rasterize([shape], (HEIGHT, WIDTH)) > 0 for shape in shapes]

    def run(ctx, image: Image) -> tuple[np.ndarray, np.ndarray]:
        def look(part, window):
            left, top, width, height = window
            return chosen[top : top + height, left : left + width]

        return _regions.pixels_inside(ctx, image, shapes, look, "")

    for size in (64, 300, 2048):
        monkeypatch.setattr(_areas, "SIZE", size)
        total, those = call(run, Image(np.zeros((HEIGHT, WIDTH), "uint8"), RasterInfo(WIDTH, HEIGHT)))
        assert total.tolist() == [each.sum() for each in inside]
        assert those.tolist() == [(each & chosen).sum() for each in inside]
