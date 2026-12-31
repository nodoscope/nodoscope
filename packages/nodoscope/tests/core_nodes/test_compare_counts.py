"""Counts by hand, and other tables that people bring along, find their plots and images although names are written
differently. What can't be known for sure is an error or at least a message, and never a guess."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
import shapely
from PIL import Image as Picture

from nodoscope.core_nodes import _regions
from nodoscope.core_nodes._counts import _of_the_others, far_apart
from nodoscope.core_nodes._match import image_key, key_of
from nodoscope.core_nodes.add_columns import add_columns
from nodoscope.core_nodes.compare_counts import compare_counts
from nodoscope.core_nodes.count_by_hand import count_by_hand
from nodoscope.core_nodes.count_per_region import count_per_region
from nodoscope_sdk import Collection, Image, NodeError, Objects, PixelSize, RasterInfo, Regions, Table

SIZE = 1000
INFO = RasterInfo(SIZE, SIZE, pixel_size=PixelSize.of(2, "cm"), valid_pixels=SIZE * SIZE)
MISSING = float("nan")


def plots(share: Any = 1.0, **columns: Any) -> Regions:
    """Plots side by side with these names and counts."""
    names = columns.pop("region")
    shapes = np.array([shapely.box(10 * at, 0, 10 * at + 10, SIZE) for at in range(len(names))])
    share = np.broadcast_to(np.array(share, float), len(names))
    regions = Regions(_regions.described(INFO, np.array(names, object), shapes, share, {}), INFO, shapes)
    return _regions.with_results(regions, {name: np.array(values) for name, values in columns.items()})


def points(count: int) -> Objects:
    places = np.linspace(1, SIZE - 1, count)
    return Objects({"object": np.arange(1, count + 1), "x": places, "y": places}, INFO)


def rows(table: Table) -> list[dict[str, Any]]:
    return table.table.to_pylist()


def counts(table: Table) -> list[tuple]:
    """The names, and both numbers."""
    return [tuple(value for name, value in row.items() if not name.startswith("difference")) for row in rows(table)]


@pytest.mark.parametrize(
    "same",
    [("Plot 01", "plot-1", " PLOT_1 "), (1, 1.0, "1", "001"), ("A1", "a 1", "A-01"), ("1-2", "1_2", "1.2"), ("+",)],
)
def test_the_same_name(same: tuple) -> None:
    assert len({key_of(name) for name in same}) == 1 and key_of(same[0])


def test_other_names() -> None:
    names = ["A1", "A11", "1", "1-1", "11", "1.10", "A", "Ä", "A1b", "-"]
    assert len({key_of(name) for name in names}) == len(names)
    assert {key_of(name) for name in (None, MISSING, "", "  ")} == {None}


def test_names_of_images() -> None:
    names = [r"D:\flight 3\DJI_0001.JPG", "photos/dji_0001.jpg", "DJI_0001", "dji-1.tiff"]
    assert {image_key(name) for name in names} == {("dji", 1)}
    assert image_key(7) == image_key("7.png") == (7,) and image_key(None) is None


def test_plots_and_a_table_from_excel(call) -> None:
    found = Collection({"field": plots(region=["101", "102", "103", "201", "202"], count=[8, 12, 0, 21, 5])})
    table = Table(
        {
            "Plot": [202, 103, 102, 101, 201],
            "Rep": [2, 1, 1, 1, 2],
            "Plants counted": [5.0, 1.0, 10.0, 10.0, MISSING],
            "Notes": [None, None, "weeds", None, "hail"],
        }
    )
    result = call(compare_counts, found, Collection({"May": table}))
    assert counts(result.rows) == [("101", 8, 10), ("102", 12, 10), ("103", 0, 1), ("202", 5, 5)]
    assert result.rows["difference"].tolist() == [-2, 2, -1, 0]
    assert result.rows["difference_pct"].tolist() == [-20, 20, -100, 0]
    (summary,) = rows(result.summary)
    assert (summary["compared"], summary["found"], summary["by_hand"]) == (4, 25, 26)
    assert (summary["error"], summary["bias"]) == (1.25, -0.25) and summary["rmse"] == 1.5
    assert (summary["error_pct"], summary["bias_pct"]) == pytest.approx((500 / 26, -100 / 26))
    assert call.said == [
        ("info", '"May" has the names under Plot, and the counts under Plants counted.'),
        ("info", "Not checked, for lack of a count by hand: 1 of 5."),
    ]


def test_the_numbers(call) -> None:
    random = np.random.default_rng(2)
    real = random.integers(0, 60, 50)
    seen = np.maximum(0, real - 3 + random.integers(-6, 7, 50))
    names = [f"plot {number}" for number in range(50)]
    order = random.permutation(50)
    manual = Table({"name": np.array(names, object)[order], "count": real[order]})
    result = call(compare_counts, Collection({"a": plots(region=names, count=seen)}), Collection({"b": manual}))
    assert [row[1:] for row in counts(result.rows)] == [*zip(seen.tolist(), real.tolist(), strict=True)]
    (summary,) = rows(result.summary)
    slope = np.corrcoef(seen, real)[0, 1]
    assert (summary["error"], summary["bias"]) == pytest.approx((np.abs(seen - real).mean(), seen.mean() - real.mean()))
    assert summary["rmse"] == pytest.approx(np.sqrt(np.mean((seen - real) ** 2)))
    assert summary["r2"] == pytest.approx(slope**2)
    lin = 2 * slope * seen.std() * real.std() / (seen.var() + real.var() + (seen.mean() - real.mean()) ** 2)
    assert summary["agreement"] == pytest.approx(lin) and lin < slope
    with Picture.open(result.chart.path) as picture:
        assert picture.width == pytest.approx(100 / 25.4 * 300, abs=1)
    again = call(compare_counts, Collection({"a": plots(region=names, count=seen)}), Collection({"b": manual}))
    assert again.chart.path.read_bytes() == result.chart.path.read_bytes()


def test_half_of_everything_agrees_badly(call) -> None:
    names, real = list("abcdef"), np.array([10, 20, 30, 40, 50, 60])
    manual = Collection({"b": Table({"plot": names, "count": real})})
    (summary,) = rows(call(compare_counts, Collection({"a": plots(region=names, count=real // 2)}), manual).summary)
    assert summary["r2"] == pytest.approx(1) and summary["agreement"] < 0.5
    (summary,) = rows(call(compare_counts, Collection({"a": plots(region=names, count=real)}), manual).summary)
    assert (summary["r2"], summary["agreement"]) == pytest.approx((1, 1))


@pytest.mark.parametrize("real", [[4, 4, 4], [1, 2]])
def test_too_little_for_a_correlation(call, real: list[int]) -> None:
    names = list("abc")[: len(real)]
    manual = Collection({"b": Table({"plot": names, "count": real})})
    (summary,) = rows(
        call(compare_counts, Collection({"a": plots(region=names, count=[1, 2, 3][: len(real)])}), manual)[2]
    )
    assert (
        summary["r2"] is summary["agreement"] is None
        and summary["error"] == np.abs(np.subtract([1, 2, 3][: len(real)], real)).mean()
    )


def test_photos(call) -> None:
    found = Collection({f"DJI_{number:04}": points(number) for number in (3, 5, 9)})
    manual = Table(
        {"Date": ["2026-05-03"] * 3, "Photo": ["dji_0009.JPG", "DJI_0005.JPG", "DJI_0011.JPG"], "Gulls": [9, 6, 2]}
    )
    result = call(compare_counts, found, Collection({"counts": manual}))
    assert result.rows.names[0] == "item"
    assert counts(result.rows) == [("DJI_0005", 5, 6), ("DJI_0009", 9, 9)]
    assert call.warnings == ["Counted by hand, but not in the result: DJI_0011.JPG."]
    summary = Table({"item": ["DJI_0003", "DJI_0005"], "count": [3, 5], "cover_pct": [1.5, 2.5]})
    assert counts(call(compare_counts, Collection({"all": summary}), Collection({"counts": manual})).rows) == [
        ("DJI_0005", 5, 6)
    ]


def test_the_same_plots_on_several_maps(call) -> None:
    maps = {"May": plots(region=["A1", "A2"], count=[1, 2]), "June": plots(region=["A1", "A2"], count=[3, 4])}
    both = Table({"plot": ["a1", "a2", "a1", "a2"], "flight": ["June", "June", "May", "May"], "n": [30, 40, 10, 20]})
    result = call(compare_counts, Collection(maps), Collection({"by hand": both}))
    assert counts(result.rows) == [
        ("May", "A1", 1, 10),
        ("May", "A2", 2, 20),
        ("June", "A1", 3, 30),
        ("June", "A2", 4, 40),
    ]
    # One file for each map, named like it.
    one, other = (Table({"plot": ["A2", "A1"], "count": values}) for values in ([20, 10], [40, 30]))
    assert counts(call(compare_counts, Collection(maps), Collection({"may": one, "june": other})).rows) == counts(
        result.rows
    )
    # Nobody says which map it was, so the plots had the same number of plants every time.
    result = call(compare_counts, Collection(maps), Collection({"by hand": one}))
    assert [row[-1] for row in counts(result.rows)] == [10, 20, 10, 20]
    assert call.said[-1] == ("info", "The counts by hand don't say for which image they are, so they are used for all.")


def test_counted_in_the_viewer(call) -> None:
    image = Image(np.zeros((SIZE, SIZE), "uint8"), pixel_size=PixelSize.of(2, "cm"))
    regions = plots(share=0.5, region=["A1", "A2", "B1"], count=[4, 4, 4])
    sheet = {"size": [SIZE, SIZE], "points": [[2, 5], [3, 9], [15, 5]], "none": []}
    by_hand = call(count_by_hand, image, [sheet], regions).counts
    result = call(compare_counts, Collection({"field": regions}), Collection({"field": by_hand}))
    assert counts(result.rows) == [("A1", 4, 2), ("A2", 4, 1)]
    assert call.warnings == []  # both have seen the same half of the plots
    by_hand = call(count_by_hand, image, [sheet]).counts
    result = call(compare_counts, Collection({"one": points(5), "two": points(3)}), Collection({"two": by_hand}))
    assert counts(result.rows) == [("two", 3, 3)]


@pytest.mark.parametrize(
    ("by_hand", "wrong"),
    [
        ({"A1": 15, "B1": 48, "B2": 129}, ""),
        (
            {"A1": 15, "A2": 1, "B1": 48, "B2": 129},
            "A2 (1 by hand, 61 found), because the other counts are much closer",
        ),
        ({"A1": 15, "A2": 1}, "A2 (1 by hand, 61 found), because the other counts are much closer"),
        ({"A2": 1}, "A2 (1 by hand, 61 found)"),
        ({"A1": 26, "A2": 600, "B2": 129}, "A2 (600 by hand, 61 found), because the other counts are much closer"),
        ({"A1": 3, "A2": 7, "B1": 6, "B2": 14}, ""),  # it finds nine times too many everywhere, so that is no slip
        ({"A1": 27, "A2": 61, "C1": 1}, ""),  # and eight objects can be mistakes of the computer
    ],
)
def test_a_click_by_mistake(call, by_hand: dict[str, int], wrong: str) -> None:
    """Somebody counts trees in some plots, and one of the points lies in another plot. Then this one has a count of 1,
    which makes a good result look bad."""
    found = plots(region=["A1", "A2", "B1", "B2", "C1"], count=[27, 61, 53, 134, 9])
    table = Table({"plot": [*by_hand], "count": [*by_hand.values()]})
    result = call(compare_counts, Collection({"map": found}), Collection({"counts": table}))
    assert len(result.rows) == len(by_hand)  # it only asks
    advice = "If a point was set there by mistake, delete it."
    assert call.warnings == ([f"Look again at {wrong}. {advice}"] if wrong else [])


def test_what_stands_out_from_many_counts() -> None:
    """The others are the same with and without a loop, whatever their number is."""
    random = np.random.default_rng(3)
    for count in (1, 2, 3, 4, 9, 10):
        values = random.normal(size=count)
        others = [np.median(np.delete(values, at)) if count > 1 else 0 for at in range(count)]
        assert _of_the_others(values) == pytest.approx(others)
    assert not far_apart(np.zeros(0), np.zeros(0)).any()


@pytest.mark.parametrize("width", [60, 85, 100, 180])
@pytest.mark.parametrize("scale", [1, 100])
def test_nothing_of_the_chart_is_cut_off(call, width: int, scale: int) -> None:
    """Both axes have the same scale, and matplotlib needs a few rounds until such a chart has its place. Asked too
    early, it draws "Counted by hand" below the end of the picture."""
    found = Collection({name: points(count * scale) for name, count in zip("abc", (12, 6, 4), strict=True)})
    manual = Collection({"counts": Table({"image": [*"abc"], "count": [14 * scale, 5 * scale, 6 * scale]})})
    with Picture.open(call(compare_counts, found, manual, width=width).chart.path) as picture:
        shown = np.asarray(picture.convert("L"))
    assert min(shown[0].min(), shown[-1].min(), shown[:, 0].min(), shown[:, -1].min()) == 255
    words = np.flatnonzero((shown[-60:] < 200).any(axis=1))  # the name of the lower axis is there, with some room below
    assert len(words) > 10 and words[-1] < 58


def test_images_that_nobody_has_counted(call) -> None:
    """As in a run for a single image: then no counts by hand arrive, and the rest of the workflow is worth having."""
    result = call(compare_counts, Collection({"one": points(5)}), Collection({}))
    assert rows(result.summary) == [{"compared": 0}] and len(result.rows) == 0
    assert result.rows.names[:3] == ["item", "found", "by_hand"]


def test_a_plot_that_the_image_shows_only_in_part(call) -> None:
    found = Collection({"map": plots(share=[1, 0.6, 0.4], region=["A1", "A2", "A3"], count=[4, 4, 4])})
    call(compare_counts, found, Collection({"b": Table({"plot": ["A1", "A2"], "count": [4, 7]})}))
    assert call.warnings == ["The image shows only a part of A2. Do the counts by hand mean the same part?"]


FIELD = {"map": plots(region=["A1", "A2", "A3"], count=[1, 2, 3])}


@pytest.mark.parametrize(
    ("found", "manual", "message", "hint"),
    [
        (FIELD, {"plot": ["X1", "X2"], "count": [1, 2]}, "None of the names", "has A1, A2, A3, and the table X1, X2."),
        (FIELD, {"plot": ["A1", "a-1"], "count": [1, 2]}, "A1 and a-1 look the same in the counts", "name of its own"),
        (FIELD, {"plot": ["A1", "A1"], "count": [1, 2]}, "A1 is there more than once", "name of its own"),
        (FIELD, {"plot": ["A1"], "plants": [1], "weeds": [2]}, "Which column", "Counts by hand, in More settings"),
        (FIELD, {"plot": ["A1"], "note": ["many"]}, "no counts in", "It has the columns plot, note."),
        ({"all": Table({"count": [1, 2]})}, {"plot": ["A1"], "count": [1]}, "don't say to which", "Count per region"),
        ({"b": points(3)}, {"region": ["A1"], "count": [1]}, "for regions, but the result", "Count per region"),
        ({"m": plots(region=["1", "2", "3"], count=[7, 8, 9])}, {"Parcela": [1, 2, 3], "Plantas": [2, 3, 5]},
         "Which column has the names of the regions: Parcela, Plantas", "call it Plot"),
    ],
)  # fmt: skip
def test_nobody_can_know(call, found: dict, manual: dict, message: str, hint: str) -> None:
    with pytest.raises(NodeError, match=message) as caught:
        call(compare_counts, Collection(found), Collection({"b": Table(manual)}))
    assert hint in caught.value.hint


def test_columns_that_the_user_chooses(call) -> None:
    table = Table({"plot": ["A1", "A2"], "place": ["A2", "A1"], "Ann": [5, 6], "Ben": [7, 8]})
    settings = {"column": "x", "by_hand": "Ben", "names": "place"}
    result = call(compare_counts, Collection(FIELD), Collection({"b": table}), **settings)
    assert counts(result.rows) == [("A1", 5.0, 8.0), ("A2", 15.0, 7.0)]
    with pytest.raises(NodeError, match="place holds no numbers"):
        call(compare_counts, Collection(FIELD), Collection({"b": table}), by_hand="place")


def test_a_value_that_is_missing_in_the_result(call) -> None:
    found = Collection({"map": plots(region=["A1", "A2"], count=[MISSING, 2.0])})
    result = call(compare_counts, found, Collection({"b": Table({"plot": ["A1", "A2"], "count": [1, 2]})}))
    assert counts(result.rows) == [("A2", 2, 2)]
    assert call.warnings == ["There is no value in the result for A1."]


# --- more about regions ---


def test_a_plan_from_excel(call) -> None:
    regions = plots(region=["1", "2", "3"], count=[7, 8, 9])
    plan = Table({"Plot": [3, 1, 4], "Variety": ["Elio", "Ada", "Zoe"], "N (kg/ha)": [50, 0, 50], "count": [1, 2, 3]})
    found = call(add_columns, regions, plan)
    assert found.names[:5] == ["region", "Variety", "N (kg/ha)", "count (table)", "count"] and isinstance(
        found, Regions
    )
    assert found["Variety"].tolist() == ["Ada", None, "Elio"] and found["count"].tolist() == [7, 8, 9]
    np.testing.assert_equal(found["count (table)"].tolist(), [2, MISSING, 1])
    assert found.raster == regions.raster and (found.shapes == regions.shapes).all()
    assert call.said == [
        ("info", "The table has the names under Plot. New: Variety, N (kg/ha), count (table)."),
        ("warning", "The table says nothing about 2."),
    ]
    trees = Objects({"object": [1, 2], "x": [5.0, 25.0], "y": [5.0, 5.0]}, INFO)
    assert call(count_per_region, trees, found).objects["Variety"].tolist() == ["Ada", "Elio"]
    assert call(add_columns, regions, plan, columns=["Variety"]).names[:3] == ["region", "Variety", "count"]
    with pytest.raises(NodeError, match='no column "Dose"'):
        call(add_columns, regions, plan, columns=["Dose"])


def test_what_is_wrong_can_be_seen_on_the_map(call) -> None:
    maps = Collection(
        {"May": plots(region=["A1", "A2"], count=[1, 2]), "June": plots(region=["A1", "A2"], count=[3, 4])}
    )
    both = Table({"plot": ["A1", "A2", "A1"], "map": ["June", "June", "May"], "count": [30, 40, 10]})
    side = call(compare_counts, maps, Collection({"b": both})).rows
    found = call(add_columns, maps["June"], side, key="June")
    assert found["by_hand"].tolist() == [30, 40] and found["difference"].tolist() == [-27, -36]
    np.testing.assert_equal(call(add_columns, maps["May"], side, key="May")["by_hand"].tolist(), [10, MISSING])
