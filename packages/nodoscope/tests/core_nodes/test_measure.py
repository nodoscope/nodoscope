"""Measurements, compared with scikit-image and with shapes whose size is known."""

from __future__ import annotations

import math

import numpy as np
import pytest
import shapely
from skimage import draw
from skimage.measure import label, regionprops_table

from nodoscope.core_nodes import _areas
from nodoscope.core_nodes._gdal import features
from nodoscope.core_nodes.filter_objects import filter_objects
from nodoscope.core_nodes.measure_objects import measure_objects
from nodoscope.core_nodes.summarise import summarise
from nodoscope_sdk import Collection, Image, Labels, NodeError, Objects, PixelSize

RANDOM = np.random.default_rng(0)


def blobs(random: np.random.Generator, shape: tuple[int, int] = (60, 80)) -> np.ndarray:
    return label(random.random(shape) < random.choice([0.3, 0.55]), connectivity=2).astype("uint16")


@pytest.mark.parametrize("size", [17, 2048])
def test_like_scikit_image(size: int, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    random = np.random.default_rng(size)
    for _ in range(6):
        pixels = blobs(random)
        light = random.integers(0, 60000, pixels.shape, "uint16")
        found = call(measure_objects, Labels(pixels), Image(light))
        wanted = (
            "label",
            "area",
            "centroid",
            "bbox",
            "intensity_mean",
            "intensity_min",
            "intensity_max",
            "intensity_std",
        )
        expected = regionprops_table(pixels, light, wanted)
        for ours, theirs, shift in [
            ("object", "label", 0),
            ("area_px", "area", 0),
            ("x", "centroid-1", 0.5),  # the middle of the first pixel is at 0.5
            ("y", "centroid-0", 0.5),
            ("left", "bbox-1", 0),
            ("top", "bbox-0", 0),
            ("right", "bbox-3", 0),
            ("bottom", "bbox-2", 0),
            ("mean_brightness", "intensity_mean", 0),
            ("min_brightness", "intensity_min", 0),
            ("max_brightness", "intensity_max", 0),
            ("sd_brightness", "intensity_std", 0),
        ]:
            np.testing.assert_allclose(found[ours], expected[theirs] + shift, rtol=1e-6, atol=1e-3, err_msg=ours)
        np.testing.assert_allclose(found["total_brightness"], found["mean_brightness"] * found["area_px"])
        shapes = found.shapes
        assert shapely.is_valid(shapes).all()
        np.testing.assert_array_equal(shapely.area(shapes), found["area_px"])
        assert found["area_px"].dtype.kind == "i"


def test_shapes_of_known_size(call) -> None:
    pixels = np.zeros((400, 500), "uint8")
    pixels[draw.disk((100, 100), 60)] = 1
    pixels[draw.ellipse(270, 250, 40, 160, rotation=math.radians(30))] = 2
    pixels[10:30, 200:460] = 3
    found = call(measure_objects, Labels(pixels, pixel_size=PixelSize.of(0.5, "um")))
    np.testing.assert_allclose(found["area_um2"], [math.pi * 30**2, math.pi * 20 * 80, 10 * 130], rtol=0.01)
    np.testing.assert_allclose(found["diameter_um"][:2], [60, 80], rtol=0.01)
    np.testing.assert_allclose(found["length_um"], [60, 160, 130 * 2 / math.sqrt(3)], rtol=0.01)
    np.testing.assert_allclose(found["width_um"], [60, 40, 10 * 2 / math.sqrt(3)], rtol=0.02)
    np.testing.assert_allclose(found["roundness"][:2], [1, 0.25], rtol=0.02)
    assert (found["solidity"][:2] > 0.95).all() and found["solidity"][2] == 1


def test_pixels_that_are_not_square(call) -> None:
    """A circle of 60 µm looks like an ellipse if the pixels are twice as high as wide."""
    pixels = np.zeros((200, 300), "uint8")
    pixels[draw.ellipse(100, 150, 30, 60)] = 1
    found = call(measure_objects, Labels(pixels, pixel_size=PixelSize.of(0.5, "um", 1.0)))
    assert found["length_um"][0] == pytest.approx(60, rel=0.02) and found["width_um"][0] == pytest.approx(60, rel=0.02)
    assert found["area_um2"][0] == pytest.approx(math.pi * 900, rel=0.02)


def test_one_pixel_and_pieces(call) -> None:
    pixels = np.zeros((9, 9), "uint8")
    pixels[4, 4] = 1
    pixels[0, 0] = pixels[1, 1] = 2  # touch at a corner
    pixels[7, 0] = pixels[7, 8] = 5  # apart
    found = call(measure_objects, Labels(pixels))
    assert found["object"].tolist() == [1, 2, 5] and found["area_px"].tolist() == [1, 2, 2]
    assert found["x"].tolist() == [4.5, 1.0, 4.5] and found["width_px"][0] == pytest.approx(4 / math.sqrt(12))
    assert [shape.geom_type for shape in found.shapes] == ["Polygon", "MultiPolygon", "MultiPolygon"]


@pytest.mark.parametrize("size", [5, 23, 2048])
def test_outlines_follow_the_pixels(size: int, call, monkeypatch) -> None:
    """Like those of GDAL, and the same ones however large the windows are."""
    monkeypatch.setattr(_areas, "SIZE", size)
    random = np.random.default_rng(3)
    for _ in range(25):
        shape = random.integers(1, 50, 2)
        pixels = (random.integers(0, 4, shape) * (random.random(shape) < random.choice([0.5, 0.8, 1]))).astype("uint8")
        found = call(measure_objects, Labels(pixels))
        assert shapely.is_valid(found.shapes).all()
        for number, outline in zip(found["object"], found.shapes, strict=True):
            pieces = [shapely.geometry.shape(piece) for piece, _ in features.shapes(pixels, pixels == number)]
            assert outline.equals(shapely.union_all(pieces))
            assert shapely.get_num_geometries(outline) == len(pieces)
            assert shapely.get_num_coordinates(outline) == shapely.get_num_coordinates(pieces).sum()


def test_a_pixel_size_from_the_image(call) -> None:
    """Labels from another program don't always know it."""
    image = Image(np.ones((5, 5), "uint8"), pixel_size=PixelSize.of(2, "cm"), name="photo.tif")
    found = call(measure_objects, Labels(np.ones((5, 5), "uint8"), name="labels.png"), image)
    assert found["area_cm2"].tolist() == [100] and found.raster.pixel_size.unit == "cm" and found.name == "photo.tif"


def test_sizes_in_the_unit_that_the_user_wants(call) -> None:
    pixels = np.zeros((40, 50), "uint8")
    pixels[10:30, 10:20] = 1
    labels = Labels(pixels, pixel_size=PixelSize(0.02, 0.02, "m"))
    metres, centimetres = call(measure_objects, labels), call(measure_objects, labels, unit="cm")
    assert (metres["area_m2"][0], centimetres["area_cm2"][0]) == pytest.approx((0.08, 800))
    assert centimetres["length_cm"][0] == pytest.approx(100 * metres["length_m"][0])
    assert "area_m2" not in centimetres and centimetres.raster == metres.raster  # the scale bar stays
    (row,) = call(summarise, Collection({"a": centimetres})).table.to_pylist()
    assert row["cover_pct"] == pytest.approx(10) and row["mean_area_cm2"] == pytest.approx(800)
    with pytest.raises(NodeError, match="no pixel size"):
        call(measure_objects, Labels(pixels), unit="cm")


def test_brightness_of_each_channel(call) -> None:
    pixels = np.dstack([np.full((4, 4), value, "uint8") for value in (1, 2, 3, 4)])
    names = ("DAPI 405", "nm", "Grün", "nm")
    found = call(measure_objects, Labels(np.ones((4, 4), "uint8")), Image(pixels, band_names=names))
    means = {name: found[name][0] for name in found.names if name.startswith("mean_")}
    assert means == {"mean_dapi_405": 1, "mean_nm_channel": 2, "mean_grün": 3, "mean_nm_channel_4": 4}


def test_pixels_without_a_value(call) -> None:
    light = np.array([[1.0, 3.0, np.nan, np.nan]], "float32")
    found = call(measure_objects, Labels(np.array([[1, 1, 1, 2]], "uint8")), Image(light))
    assert found["mean_brightness"][0] == 2 and np.isnan(found["mean_brightness"][1])
    assert found["total_brightness"][0] == 4 and np.isnan(found["max_brightness"][1])


@pytest.mark.parametrize("dtype", ["uint8", "float32"])
def test_empty_parts_of_a_map(dtype: str, call) -> None:
    """They change neither the brightness of an object nor the area that a density refers to."""
    light = np.full((10, 20), 50, dtype)
    seen = np.ones((10, 20), bool)
    seen[:, 12:] = False
    image = Image(light, valid=seen, pixel_size=PixelSize.of(1, "m"))
    pixels = np.zeros((10, 20), "uint8")
    pixels[2:4, 10:14], pixels[8, 15] = 1, 2  # from another program, which didn't know about the empty part
    found = call(measure_objects, Labels(pixels), image)
    assert found["mean_brightness"][0] == found["min_brightness"][0] == 50 and found["total_brightness"][0] == 200
    assert np.isnan(found["mean_brightness"][1]) and found.raster.valid_pixels == 120
    found = call(measure_objects, Labels(pixels, like=image), image)
    row = call(summarise, Collection({"a": found})).table.to_pylist()[0]
    assert row["count"] == 1 and row["density_per_m2"] == pytest.approx(1 / 120)
    assert row["cover_pct"] == pytest.approx(100 * 4 / 120)


def test_no_objects(call) -> None:
    found = call(measure_objects, Labels(np.zeros((5, 5), "uint8")), Image(np.zeros((5, 5), "uint8")))
    assert len(found) == 0 and {"object", "area_px", "mean_brightness", "shape"} <= set(found.names)
    row = call(summarise, Collection({"a": found})).table.to_pylist()[0]
    assert row["count"] == 0 and row["cover_pct"] == 0 and row["mean_area_px"] is None


def test_labels_with_classes(call) -> None:
    labels = Labels(np.array([[1, 1, 0, 3], [0, 0, 0, 3], [2, 0, 4, 0]]), classes={"crop": 2, "soil": 0, "weed": 2})
    found = call(measure_objects, labels)
    assert found["class"].tolist() == ["crop", "crop", "weed", "weed"] and found["area_px"].tolist() == [2, 1, 2, 1]
    assert found.names[7:9] == ["class", "area_px"]
    empty = call(measure_objects, Labels(np.zeros((3, 4), "uint8"), classes={"crop": 0, "weed": 0}))
    assert len(empty) == 0 and empty.names == found.names
    assert "class" not in call(measure_objects, Labels(np.ones((3, 4), "uint8"))).names


def test_an_image_of_another_size(call) -> None:
    with pytest.raises(NodeError, match="is 6 x 5 pixels, but the objects were found in an image of 5 x 5"):
        call(measure_objects, Labels(np.ones((5, 5), "uint8")), Image(np.zeros((5, 6), "uint8"), name="b.tif"))


# --- filter ---


def table(**columns) -> Objects:
    size = columns.pop("size", PixelSize.of(1, "um"))
    image = Image(np.zeros((1000, 2000), "uint8"), pixel_size=size)
    return Objects({"object": np.arange(1, 1 + len(next(iter(columns.values())))), **columns}, image)


def test_filter(call) -> None:
    objects = table(area_um2=[5.0, 10.0, 20.0, np.nan], kind=["a", "b", "c", "d"])
    kept, removed = call(filter_objects, objects, "area_um2", 5, 10)
    assert kept["object"].tolist() == [1, 2] and removed["object"].tolist() == [3, 4]
    assert call.warnings == ["1 object is removed, because area_um2 is missing there."]
    kept, _ = call(filter_objects, objects.where([1, 1, 1, 0]), "area_um2", largest=9)
    assert kept["object"].tolist() == [1] and not call.warnings
    call(filter_objects, objects, "object")
    assert call.warnings == ["No limit is set, so nothing is removed."]
    with pytest.raises(NodeError, match="holds no numbers"):
        call(filter_objects, objects, "kind", 1)
    with pytest.raises(NodeError) as error:
        call(filter_objects, table(area_px=[1.0]), "area_um2", 1)
    assert "Set scale" in error.value.hint


# --- summarise ---


def test_summarise(call) -> None:
    """2 mm x 1 mm with 3 objects."""
    first = table(area_um2=[1000.0, 2000.0, 6000.0], length_um=[1.0, 2.0, np.nan])
    second = table(area_um2=[500.0], length_um=[4.0])
    found = call(summarise, Collection({"b": first, "a": second}))
    rows = found.table.to_pylist()
    assert [row["item"] for row in rows] == ["b", "a"] and [row["count"] for row in rows] == [3, 1]
    assert rows[0]["density_per_mm2"] == pytest.approx(1.5) and rows[0]["cover_pct"] == pytest.approx(0.45)
    assert (rows[0]["mean_area_um2"], rows[0]["median_area_um2"]) == (3000, 2000)
    assert (
        rows[0]["sd_area_um2"] == pytest.approx(np.std([1000, 2000, 6000], ddof=1)) and rows[1]["sd_area_um2"] is None
    )
    units = {column["name"]: column["unit"] for column in found.describe()["columns"]}
    assert (units["density_per_mm2"], units["mean_area_um2"], units["cover_pct"]) == ("per_mm2", "um2", "pct")
    rows = call(summarise, Collection({"b": first}), ["length_um"]).table.to_pylist()
    assert rows[0]["mean_length_um"] == 1.5 and "mean_area_um2" not in rows[0] and "cover_pct" in rows[0]


@pytest.mark.parametrize(
    ("size", "name", "density"),
    [
        (PixelSize.of(10, "nm"), "density_per_mm2", 2 / (0.02 * 0.01)),
        (PixelSize.of(0.1, "mm"), "density_per_cm2", 2 / (20 * 10)),
        (PixelSize.of(1, "cm"), "density_per_m2", 2 / (20 * 10)),
        (PixelSize.of(0.5, "m"), "density_per_m2", 2 / (1000 * 500)),
        (PixelSize.of(0.5, "m"), "density_per_ha", 2 / (10 * 5)),
    ],
)
def test_density_in_a_useful_unit(size, name: str, density: float, call) -> None:
    (row,) = call(summarise, Collection({"a": table(object=[1, 2], size=size)})).table.to_pylist()
    assert row[name] == pytest.approx(density) and "cover_pct" not in row


def test_a_summary_of_nothing(call) -> None:
    assert len(call(summarise, Collection({}))) == 0


def test_a_count_for_each_class(call) -> None:
    """A photo without sheep has 0 of them, also if nothing at all is on it. A class called m isn't a length."""
    one = table(object=[1, 2, 3]).with_columns({"class": ["sheep", "cow", "cow"]})
    other = table(object=[1, 2]).with_columns({"class": ["m", None]})
    found = call(summarise, Collection({"a": one, "b": other, "c": table(object=[])}), by="class")
    counts = {"count_cow": [2, 0, 0], "count (m)": [0, 1, 0], "count_sheep": [1, 0, 0], "count_none": [0, 1, 0]}
    assert {name: found[name].tolist() for name in found.names if "count_" in name or "(" in name} == counts
    assert found.names[:2] == ["item", "count"] and found["count"].tolist() == [3, 2, 0]


def test_images_with_and_without_a_scale(call) -> None:
    """Both units appear. Nothing is mixed."""
    found = call(summarise, Collection({"a": table(area_um2=[4.0]), "b": table(area_px=[9.0], size=None)}))
    first, second = found.table.to_pylist()
    assert first["mean_area_um2"] == 4 and first["mean_area_px"] is None
    assert second["mean_area_um2"] is None and second["mean_area_px"] == 9 and second["density_per_mm2"] is None
    with pytest.raises(NodeError, match='b: There is no column "area_um2"'):
        call(summarise, Collection({"a": table(area_um2=[4.0]), "b": table(area_px=[9.0], size=None)}), ["area_um2"])
