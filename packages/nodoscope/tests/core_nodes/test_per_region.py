"""Counts and cover per region, compared with asking for each object and each pixel."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
import shapely
from rasterio import features

from nodoscope.core_nodes import _areas, _regions
from nodoscope.core_nodes.count_per_region import count_per_region
from nodoscope.core_nodes.measure_cover import measure_cover
from nodoscope.core_nodes.measure_objects import measure_objects
from nodoscope.core_nodes.summarise import summarise
from nodoscope_sdk import Collection, Image, Labels, NodeError, Objects, PixelSize, RasterInfo, Regions

WIDTH, HEIGHT = 900, 600
PIXEL = 0.02  # metres
RANDOM = np.random.default_rng(5)
INFO = RasterInfo(WIDTH, HEIGHT, pixel_size=PixelSize.of(2, "cm"), valid_pixels=WIDTH * HEIGHT)
METRES = RasterInfo(WIDTH, HEIGHT, pixel_size=PixelSize(PIXEL, PIXEL, "m"), valid_pixels=WIDTH * HEIGHT)


def regions(shapes: list, info: RasterInfo = METRES, share: Any = 1.0, **own: Any) -> Regions:
    names, shapes = [f"plot {number}" for number in range(1, len(shapes) + 1)], np.array(shapes)
    own = {name: np.array(values) for name, values in own.items()}
    share = np.broadcast_to(np.array(share, float), len(shapes))
    return Regions(_regions.described(info, names, shapes, share, own), info, shapes)


def objects(x: Any, y: Any, info: RasterInfo = METRES, **more: Any) -> Objects:
    return Objects({"object": np.arange(1, len(x) + 1), "x": np.array(x, float), "y": np.array(y, float), **more}, info)


def test_the_same_as_asking_for_each_object(call) -> None:
    turned = shapely.Polygon([(500, 60), (760, 150), (700, 420), (440, 330)])
    ring = shapely.Point(200, 420).buffer(120).difference(shapely.Point(200, 420).buffer(50))
    two = shapely.MultiPolygon([shapely.box(780, 450, 880, 580), shapely.box(600, 500, 700, 590)])
    shapes = [shapely.box(20, 30, 220, 180), turned, ring, two, shapely.box(150, 100, 300, 200)]  # the last overlaps
    x, y = RANDOM.uniform(0, WIDTH, 4000), RANDOM.uniform(0, HEIGHT, 4000)
    size, light = RANDOM.lognormal(0, 1, 4000), np.where(RANDOM.random(4000) < 0.1, np.nan, RANDOM.random(4000))
    share = [1, 1, 0.5, 1, 1]
    plots = regions(shapes, share=share, dose=[0, 9, 0, 9, 0])
    trees = objects(x, y, area_m2=size, mean_red=light)
    found, marked = call(count_per_region, trees, plots, columns=["area_m2", "mean_red"])
    inside = np.array([shapely.contains_xy(shape, x, y) for shape in shapes])
    assert found["count"].tolist() == inside.sum(1).tolist() and inside.sum(1).min() > 50
    ground = np.array([shape.area * PIXEL**2 for shape in shapes])
    np.testing.assert_allclose(found["density_per_m2"], inside.sum(1) / ground / share)
    np.testing.assert_allclose(found["density_per_ha"], 10_000 * inside.sum(1) / ground / share)
    np.testing.assert_allclose(found["area_m2"], ground)
    for name, values in (("area_m2", size), ("mean_red", light)):
        np.testing.assert_allclose(found[f"mean_{name}"], [np.nanmean(values[each]) for each in inside])
        np.testing.assert_allclose(found[f"median_{name}"], [np.nanmedian(values[each]) for each in inside])
        np.testing.assert_allclose(found[f"sd_{name}"], [np.nanstd(values[each], ddof=1) for each in inside])
    assert found.names[:4] == ["region", "count", "density_per_m2", "density_per_ha"] and isinstance(found, Regions)
    several = (inside.sum(0) > 1).sum()
    assert call.warnings == [f"Some regions overlap, so {several} objects are counted in more than one."]
    first = [int(np.argmax(each)) if each.any() else None for each in inside.T]
    _, everything = call(count_per_region, trees, plots, outside=True)
    assert everything["region"].tolist() == [None if at is None else f"plot {at + 1}" for at in first]
    assert [None if value != value else value for value in everything["dose"].tolist()] == [
        None if at is None else [0, 9, 0, 9, 0][at] for at in first
    ]
    there = [at for at in first if at is not None]
    assert marked["region"].tolist() == [f"plot {at + 1}" for at in there] and len(there) < len(everything) == 4000
    assert marked["dose"].tolist() == [[0, 9, 0, 9, 0][at] for at in there] and marked["object"][0] > 0
    assert marked["object"].tolist() == [number for number, at in enumerate(first, 1) if at is not None]
    assert "count" not in marked and "data_pct" not in marked


def test_a_count_for_each_class(call) -> None:
    plots = regions([shapely.box(0, 0, 100, 100), shapely.box(200, 0, 300, 100), shapely.box(0, 200, 50, 250)])
    trees = objects([10, 20, 210, 500], [10, 20, 10, 500]).with_columns({"class": ["oak", "elm", "elm", "ash"]})
    found, _ = call(count_per_region, trees, plots, by="class")
    counted = {name: found[name].tolist() for name in found.names if name.startswith("count")}
    assert counted == {"count": [2, 1, 0], "count_ash": [0, 0, 0], "count_elm": [1, 1, 0], "count_oak": [1, 0, 0]}
    found, _ = call(count_per_region, objects([], []), plots, by="class")
    assert found["count"].tolist() == [0, 0, 0]


def test_objects_on_a_border_count_once(call) -> None:
    grid = [shapely.box(x, y, x + 100, y + 100) for y in (0, 100) for x in (0, 100, 200)]
    x, y = (each.ravel() for each in np.meshgrid(np.arange(0, 301, 50), np.arange(0, 201, 50)))
    found, marked = call(count_per_region, objects(x, y), regions(grid))
    assert found["count"].sum() == len(x) and not call.warnings
    assert found["count"].tolist() == [9, 6, 6, 6, 4, 4]
    corner = np.flatnonzero((x == 100) & (y == 100))[0]
    assert marked["region"][corner] == "plot 1"


def test_nothing_found(call) -> None:
    plots = [shapely.box(0, 0, 100, 100), shapely.box(200, 0, 300, 100)]
    found, marked = call(count_per_region, objects([50, 60], [50, 60], area_m2=[1.0, 3.0]), regions(plots))
    assert found["count"].tolist() == [2, 0] and found["density_per_m2"].tolist() == [0.5, 0]
    assert found["mean_area_m2"][0] == 2 and np.isnan(found["mean_area_m2"][1])
    found, marked = call(count_per_region, objects([], [], area_m2=np.zeros(0)), regions(plots))
    assert found["count"].tolist() == [0, 0] and len(marked) == 0 and "region" in marked and not call.warnings
    trees = objects([500, 510], [500, 500])
    _, marked = call(count_per_region, trees, regions(plots))
    assert call.warnings == ["None of the objects is in a region."] and len(marked) == 0 and "region" in marked
    assert call(count_per_region, trees, regions(plots), outside=True).objects["region"].tolist() == [None, None]


def test_a_count_by_hand_stays(call) -> None:
    plots = regions([shapely.box(0, 0, 100, 100)], count=[7], treatment=["N50"])
    found, _ = call(count_per_region, objects([5], [5]), plots)
    assert found["count"].tolist() == [1] and found["count (before)"].tolist() == [7]
    again, marked = call(count_per_region, objects([5, 6], [5, 6]), found)
    assert [again[name][0] for name in ("count", "count (before)", "count (before 2)")] == [2, 7, 1]
    assert marked["treatment"].tolist() == ["N50", "N50"] and not any("count" in name for name in marked.names)


def test_without_a_pixel_size(call) -> None:
    info = RasterInfo(WIDTH, HEIGHT)
    found, _ = call(count_per_region, objects([5], [5], info), regions([shapely.box(0, 0, 10, 10)], info))
    assert found["area_px"].tolist() == [100] and not any("density" in name for name in found.names)


def test_regions_of_another_image(call) -> None:
    other = RasterInfo(WIDTH, 100)
    with pytest.raises(NodeError, match="of 900 x 600 and 900 x 100 pixels") as error:
        call(count_per_region, objects([5], [5]), regions([shapely.box(0, 0, 10, 10)], other))
    assert error.value.hint == "Connect the same image before both."
    here, there = (RasterInfo(WIDTH, HEIGHT, crs="EPSG:32630", transform=(1, 0, x, 0, -1, 9.0)) for x in (5.0, 6.0))
    with pytest.raises(NodeError, match="belong to different images"):
        call(count_per_region, objects([5], [5], here), regions([shapely.box(0, 0, 10, 10)], there))


@pytest.mark.parametrize("size", [100, 2048])
def test_cover(size: int, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    marked = np.kron(RANDOM.random((HEIGHT // 12, WIDTH // 12)) < 0.3, np.ones((12, 12))) > 0
    data = np.hypot(*np.mgrid[-HEIGHT // 2 : HEIGHT // 2, -WIDTH // 2 : WIDTH // 2]) < 420  # a map without corners
    marked &= data
    image = Image(np.ones((HEIGHT, WIDTH), "uint8"), valid=data, pixel_size=PixelSize(PIXEL, PIXEL, "m"))
    labels = Labels(marked.astype("uint8"), like=image)
    shapes = [shapely.box(300, 200, 500, 330), shapely.Point(60, 90).buffer(80), shapely.box(800, 250, 1000, 350)]
    inside = [features.rasterize([shape], (HEIGHT, WIDTH)) > 0 for shape in shapes]
    on_image = [shapely.intersection(shape, shapely.box(0, 0, WIDTH, HEIGHT)).area / shape.area for shape in shapes]
    share = [part * data[each].mean() for part, each in zip(on_image, inside, strict=True)]
    found = call(measure_cover, labels, regions(shapes, labels.info, share, dose=[1, 2, 3]))
    np.testing.assert_allclose(found["cover_pct"], [100 * marked[each].sum() / data[each].sum() for each in inside])
    np.testing.assert_allclose(found["covered_m2"], [marked[each].sum() * PIXEL**2 for each in inside])
    assert found.names[:3] == ["region", "cover_pct", "covered_m2"] and found["dose"].tolist() == [1, 2, 3]

    whole = call(measure_cover, labels)
    assert whole["region"].tolist() == ["whole image"] and whole["area_m2"][0] == pytest.approx(900 * 600 * PIXEL**2)
    assert whole["cover_pct"][0] == pytest.approx(100 * marked.sum() / data.sum())
    assert whole["data_pct"][0] == pytest.approx(100 * data.mean())
    summary = call(summarise, Collection({"a": call(measure_objects, labels)}))
    assert summary["cover_pct"][0] == pytest.approx(whole["cover_pct"][0])


@pytest.mark.parametrize("size", [100, 2048])
def test_cover_of_each_class(size: int, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    kinds = np.kron(RANDOM.choice(3, (HEIGHT // 12, WIDTH // 12), p=[0.5, 0.3, 0.2]), np.ones((12, 12), int))
    # Every pixel is an object of its own, and those of the first class have the lowest numbers.
    counts = [int((kinds == kind).sum()) for kind in (1, 2)]
    pixels = np.zeros(kinds.shape, int)
    pixels[kinds == 1], pixels[kinds == 2] = np.arange(1, counts[0] + 1), np.arange(counts[0] + 1, sum(counts) + 1)
    labels = Labels(pixels, like=METRES, classes={"crop": counts[0], "stone": 0, "weed": counts[1]})
    shapes = [shapely.box(300, 200, 500, 330), shapely.Point(300, 290).buffer(80)]
    inside = [features.rasterize([shape], (HEIGHT, WIDTH)) > 0 for shape in shapes]
    found = call(measure_cover, labels, regions(shapes, labels.info))
    for name, wanted in (("cover", (1, 2)), ("cover_crop", (1,)), ("cover_stone", ()), ("cover_weed", (2,))):
        marked = [np.isin(kinds[each], wanted) for each in inside]
        np.testing.assert_allclose(found[f"{name}_pct"], [100 * each.mean() for each in marked])
        covered = found[f"covered{name.removeprefix('cover')}_m2"]
        np.testing.assert_allclose(covered, [each.sum() * PIXEL**2 for each in marked])
    assert found.names[:5] == ["region", "cover_pct", "cover_crop_pct", "cover_stone_pct", "cover_weed_pct"]
    # With one class, its cover is the cover.
    alone = call(measure_cover, Labels(kinds == 1, classes={"crop": 1}))
    assert [name for name in alone.names if name.startswith("cover")] == ["cover_pct", "covered_px"]
    assert not call.said


def test_a_model_with_many_classes(call) -> None:
    classes = {f"thing {number}": 0 for number in range(150)}
    found = call(measure_cover, Labels(np.zeros((5, 5), "uint8"), classes=classes))
    assert len([name for name in found.names if name.startswith("cover_thing")]) == 150
    ((kind, text),) = call.said
    assert kind == "info" and text.startswith("The labels have 150 classes, and each has columns of its own.")


def test_cover_in_pixels(call) -> None:
    labels = Labels(np.eye(10, dtype="uint8"))
    found = call(measure_cover, labels)
    assert found["covered_px"].tolist() == [10] and found["cover_pct"].tolist() == [10]
    with pytest.raises(NodeError, match="belong to different images"):
        call(measure_cover, labels, regions([shapely.box(0, 0, 10, 10)]))
