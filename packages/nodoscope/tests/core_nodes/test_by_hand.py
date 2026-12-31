"""Areas and points that the user has drawn in the viewer."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
import shapely
from affine import Affine
from rasterio.warp import transform

from nodoscope.contracts import Sheet
from nodoscope.core_nodes._drawn import plots
from nodoscope.core_nodes.count_by_hand import count_by_hand
from nodoscope.core_nodes.count_per_region import count_per_region
from nodoscope.core_nodes.draw_regions import draw_regions
from nodoscope_sdk import Image, NodeError, PixelSize, Regions

EXAMPLES = json.loads((Path(__file__).parents[4] / "tests" / "shared" / "plots.json").read_text(encoding="utf-8"))
GREY = np.ones((200, 300), "uint8")
PHOTO = Image(GREY, name="photo.jpg")
UTM = "EPSG:32630"


def a_map(pixel: float, left: float, top: float, crs: str = UTM, name: str = "june.tif") -> Image:
    width, height = round(60 / pixel), round(40 / pixel)
    place = (pixel, 0, left, 0, -pixel, top)
    size = PixelSize.of(pixel, "m")
    return Image(np.ones((height, width), "uint8"), name=name, pixel_size=size, crs=crs, transform=place)


JUNE = a_map(0.1, 500000, 4600000)


def sheet(**fields) -> dict:
    """As the engine hands it to a node."""
    return Sheet.model_validate(fields).model_dump(mode="json", exclude_defaults=True)


def on_photo(*areas: dict, item: str | None = None) -> dict:
    return sheet(size=[300, 200], areas=list(areas), item=item)


def box(left: float, top: float, right: float, bottom: float, **more) -> dict:
    return {"corners": [[left, top], [right, top], [right, bottom], [left, bottom]], **more}


def on_ground(image: Image, area: dict) -> dict:
    """The same area in map coordinates."""
    place = Affine(*image.info.transform)
    return {**area, "corners": [list(place @ tuple(corner)) for corner in area["corners"]]}


# --- plots ---


@pytest.mark.parametrize("example", EXAMPLES, ids=[example["about"] for example in EXAMPLES])
def test_plots_are_those_that_the_editor_shows(example: dict, call) -> None:
    (sheet_,) = [sheet(size=[1, 1], areas=example["areas"])]
    found = plots(sheet_["areas"], tuple(example.get("pixel", (1, 1))))
    if "Pond (2)" not in example["names"]:  # the node makes names different
        assert [plot.name for plot in found] == example["names"]
    for at, corners in example["corners"].items():
        assert np.allclose(found[int(at)].corners, corners)


def test_gaps_without_room_for_plots() -> None:
    wide = box(0, 0, 100, 50, plots={"columns": 11, "between_columns": 10})
    with pytest.raises(NodeError, match="no room for the plots"):
        plots([wide], (1, 1))


# --- Draw regions by hand ---


def test_regions_on_a_photo(call) -> None:
    everywhere = on_photo(box(10, 10, 60, 40, name="Leaf"))
    own = on_photo({"corners": [[100, 100], [200, 100], [100, 180]]}, box(0, 0, 0, 90, name="Line"), item="a")
    found = call(draw_regions, PHOTO, [everywhere, own])
    assert isinstance(found, Regions) and list(found["region"]) == ["Leaf", "2"]
    assert list(found["area_px"]) == [1500, 4000] and list(found["data_pct"]) == [100, 100]
    assert "row" not in found and call.warnings == ["Left out, because they have no area: Line."]


def test_what_is_seen_completely_is_100_percent(call) -> None:
    """And not 99.99999999999997, because then a table would also have a standard deviation."""
    turned = {"corners": [[101.3, 52.7], [251.9, 80.2], [230.4, 190.1], [80.6, 162.9]]}
    found = call(draw_regions, PHOTO, [on_photo({**turned, "plots": {"columns": 9, "rows": 5}})])
    assert len(found) == 45 and set(found["data_pct"].tolist()) == {100}


def test_plots_know_their_place_in_the_block(call) -> None:
    block = box(0, 0, 80, 20, name="West", plots={"rows": 2, "columns": 4, "names": "101", "back": True})
    found = call(draw_regions, PHOTO, [on_photo(block)])
    assert list(found["region"][:5]) == ["West 101", "West 102", "West 103", "West 104", "West 204"]
    assert list(found["block"]) == ["West"] * 8 and list(found["row"]) == [1] * 4 + [2] * 4
    assert list(found["column"]) == [1, 2, 3, 4, 4, 3, 2, 1] and found["row"].dtype == "int64"
    mixed = call(draw_regions, PHOTO, [on_photo(block, box(100, 0, 120, 20))])
    assert mixed["region"][-1] == "2" and math.isnan(mixed["row"][-1]) and mixed["block"][-1] == "2"


def test_a_drawing_keeps_its_place_on_the_ground(call) -> None:
    """The next flight has another projection, other pixels, and another corner."""
    block = box(100, 80, 420, 280, plots={"rows": 2, "columns": 4, "between_columns": 0.5})
    drawn = [sheet(crs=UTM, areas=[on_ground(JUNE, block)])]
    first = call(draw_regions, JUNE, drawn)
    july = a_map(0.04, 499995, 4600008, name="july.tif")
    second = call(draw_regions, july, drawn)
    longitude, latitude = transform(UTM, "EPSG:4326", [500000, 500060], [4600000, 4599960])
    step = (longitude[1] - longitude[0]) / 600, (latitude[1] - latitude[0]) / 400
    degrees = Image(
        np.ones((400, 600), "uint8"), name="degrees.tif", pixel_size=PixelSize.of(0.1, "m"), crs="EPSG:4326",
        transform=(step[0], 0, longitude[0], 0, step[1], latitude[0]),
    )  # fmt: skip
    third = call(draw_regions, degrees, drawn)
    assert list(first["region"]) == list(second["region"]) == ["A1", "A2", "A3", "A4", "B1", "B2", "B3", "B4"]
    assert np.allclose(first["area_m2"], (32 - 3 * 0.5) / 4 * 10)
    assert np.allclose(second["area_m2"], first["area_m2"]) and np.allclose(
        third["area_m2"], first["area_m2"], rtol=0.01
    )
    assert np.allclose(second["x"] * 0.04 - 5, first["x"] * 0.1) and np.allclose(
        second["y"] * 0.04 - 8, first["y"] * 0.1
    )
    assert np.allclose(third["x"], first["x"], atol=1) and np.allclose(third["y"], first["y"], atol=1)


def test_plots_that_the_next_flight_doesnt_show(call) -> None:
    block = box(0, 0, 600, 100, plots={"columns": 6})
    drawn = [sheet(crs=UTM, areas=[on_ground(JUNE, block)])]
    found = call(draw_regions, a_map(0.1, 500013, 4600000), drawn)
    assert list(found["region"]) == ["A2", "A3", "A4", "A5", "A6"] and round(found["data_pct"][0]) == 70
    assert call.warnings == ["Left out, because june.tif shows nothing there: A1."]


def test_names_that_are_there_twice(call) -> None:
    found = call(draw_regions, PHOTO, [on_photo(box(0, 0, 9, 9, name="Pond"), box(20, 0, 29, 9, name=" Pond "))])
    assert list(found["region"]) == ["Pond", "Pond (2)"]
    assert call.warnings == ["Several regions have the same name: Pond. The later ones got a number."]


def test_an_outline_that_crosses_itself(call) -> None:
    bow = {"corners": [[0, 0], [40, 40], [40, 0], [0, 40]]}
    assert list(call(draw_regions, PHOTO, [on_photo(bow)])["area_px"]) == [800]


LOCAL = 'LOCAL_CS["made up",UNIT["metre",1]]'


@pytest.mark.parametrize(
    ("image", "drawn", "message"),
    [
        (PHOTO, [sheet(size=[600, 400], areas=[box(0, 0, 9, 9)])], "300 x 200 pixels, but the drawing was made on"),
        (PHOTO, [sheet(crs=UTM, areas=[box(0, 0, 9, 9)])], "photo.jpg isn't a map"),
        (a_map(0.1, 0, 0, LOCAL), [sheet(crs=UTM, areas=[box(0, 0, 9, 9)])], "are made up"),
        (JUNE, [sheet(crs=UTM, areas=[box(0, 0, 9, 9)])], "The drawing has 1 region, but none on june.tif"),
        (PHOTO, [], "Nothing is drawn on a yet"),
        (PHOTO, [on_photo(box(0, 0, 0, 9))], "What is drawn on a has no area"),
    ],
)
def test_drawings_that_dont_fit(image: Image, drawn: list, message: str, call) -> None:
    with pytest.raises(NodeError, match=message) as error:
        call(draw_regions, image, drawn)
    assert error.value.hint


# --- Count by hand ---


def points(*places: tuple[float, float], none: tuple[str, ...] = ()) -> dict:
    return sheet(item="a", size=[300, 200], points=places, none=none)


def test_count_on_an_image(call) -> None:
    objects, counts = call(count_by_hand, PHOTO, [points((10, 20), (30.5, 40), (10, 20))])
    assert list(objects["x"]) == [10, 30.5, 10] and list(objects["object"]) == [1, 2, 3]
    assert shapely.equals(objects.shapes[1], shapely.Point(30.5, 40)) and counts.table.to_pylist() == [{"count": 3}]
    objects, counts = call(count_by_hand, PHOTO, [points()])  # somebody has looked, and there is nothing
    assert len(objects) == 0 and counts.table.to_pylist() == [{"count": 0}]


def test_count_in_some_regions(call) -> None:
    plots_ = call(draw_regions, PHOTO, [on_photo(box(0, 0, 200, 50, plots={"columns": 4}))])
    places = [(10, 10), (20, 10), (110, 10), (50, 25), (250, 150)]  # one on a border, and one outside
    objects, counts = call(count_by_hand, PHOTO, [points(*places, none=("A4", "Z9"))], plots_)
    assert counts.table.to_pylist() == [
        {"region": "A1", "count": 3},
        {"region": "A3", "count": 1},
        {"region": "A4", "count": 0},
    ]
    assert list(objects["region"]) == ["A1", "A1", "A3", "A1", None]
    assert call.warnings == ["Outside of all regions, so not counted: 1 of 5 points."]
    assert "Not counted yet: A2. If there" in call.said[1][1]
    automatic = call(count_per_region, objects, plots_).regions
    assert list(automatic["count"]) == [3, 0, 1, 0]  # the same points, by the node that counts what was found


def test_count_on_a_map(call) -> None:
    places = [[500001, 4599999], [500002, 4599990]]
    objects, _ = call(count_by_hand, JUNE, [sheet(item="a", crs=UTM, points=places)])
    assert np.allclose(np.column_stack([objects["x"], objects["y"]]), [[10, 10], [20, 100]])
