"""Tables and objects."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from nodoscope_sdk import Image, NodeError, Objects, PixelSize, RasterInfo, Table


def objects(**more) -> Objects:
    image = Image(np.zeros((50, 60), "uint8"), pixel_size=PixelSize.of(1, "um"), name="a.tif")
    shapes = [shapely.box(1, 2, 3, 4), None, shapely.box(5, 5, 9, 9)]
    return Objects(
        {"object": [1, 2, 3], "x": [2.0, np.nan, 7.0], "class": ["cell", None, "cell"], **more}, image, shapes
    )


def test_round_trip(tmp_path) -> None:
    before = objects(area_um2=[4.0, 5.0, 16.0])
    after = Objects.open(before.save(tmp_path, "objects"))
    assert after.names == ["object", "x", "class", "area_um2", "shape"]
    assert after.raster == before.raster and after.raster.pixel_size.unit == "um"
    assert np.isnan(after["x"][1]) and after["object"].dtype.kind == "i"
    assert after.shapes[0].equals(shapely.box(1, 2, 3, 4)) and after.shapes[1] is None
    assert after["class"].tolist() == ["cell", None, "cell"]


def test_description() -> None:
    columns = {c["name"]: (c["kind"], c["unit"]) for c in objects(area_um2=[1.0, 2.0, 3.0]).describe()["columns"]}
    assert columns == {
        "object": ("whole", None),
        "x": ("number", "px"),  # where an object is, always in pixels of its image
        "class": ("text", None),
        "area_um2": ("number", "um2"),
        "shape": ("shape", None),
    }


def test_changes_make_a_new_table(tmp_path) -> None:
    before = objects()
    before.save(tmp_path, "before")
    kept = before.where(before["object"] > 1).with_columns({"object": [1, 2], "good": [True, False]})
    assert len(before) == 3 and before.path is not None
    assert len(kept) == 2 and kept.path is None and isinstance(kept, Objects) and kept.raster == before.raster
    assert kept["good"].tolist() == [True, False] and kept.names[0] == "object"


def test_a_missing_column_says_what_to_do() -> None:
    table = objects(area_px=[1.0, 2.0, 3.0])
    with pytest.raises(NodeError, match='no column "area_um2"') as error:
        table["area_um2"]
    assert "area_px" in error.value.hint and "Set scale" in error.value.hint
    with pytest.raises(NodeError) as error:
        objects(area_um2=[1.0, 2.0, 3.0])["area_px"]
    assert error.value.hint == "It has area_um2. The image has a pixel size, so sizes are in real units."
    with pytest.raises(NodeError) as error:
        Table({"a": [1]}).need("b")
    assert error.value.hint == "It has a."


def test_empty_tables_keep_their_columns(tmp_path) -> None:
    nothing = objects().where([False] * 3)
    again = Objects.open(nothing.save(tmp_path, "nothing"))
    assert len(again) == 0 and again.names == objects().names and len(again.shapes) == 0


def test_where_nobody_knows_an_outline_the_box_stands_for_it() -> None:
    found = Objects({"left": [1.0], "top": [2.0], "right": [4.0], "bottom": [8.0]}, RasterInfo(10, 10))
    assert "shape" not in found and [shape.bounds for shape in found.shapes] == [(1, 2, 4, 8)]
    with pytest.raises(NodeError, match='no column "shape"'):
        _ = Objects({"x": [1.0], "y": [2.0]}, RasterInfo(10, 10)).shapes
