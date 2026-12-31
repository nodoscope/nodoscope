"""Charts say what is in the table, and nothing else."""

from __future__ import annotations

import matplotlib
import numpy as np
import pytest
import shapely
from matplotlib.figure import Figure
from matplotlib.text import Text
from PIL import Image as Pillow

from nodoscope.core_nodes._charts import BLUE, shortened
from nodoscope.core_nodes._regions import described
from nodoscope.core_nodes._rows import short
from nodoscope.core_nodes.bar_chart import bar_chart
from nodoscope.core_nodes.histogram import Bins, histogram
from nodoscope.core_nodes.scatter_plot import scatter_plot
from nodoscope_sdk import Collection, NodeError, Objects, RasterInfo, Regions, Table

RASTER = RasterInfo(60, 40, 1, "uint8")


@pytest.fixture
def words(monkeypatch) -> list[str]:
    """Every text in the last chart."""
    found: list[str] = []
    save = Figure.savefig

    def look(self: Figure, *args, **settings) -> None:
        save(self, *args, **settings)
        found[:] = [text.get_text() for text in self.findobj(Text) if text.get_visible() and text.get_text()]

    monkeypatch.setattr(Figure, "savefig", look)
    return found


def nuclei(*areas: float, kind: str | list[str] = "round") -> Objects:
    kinds = [kind] * len(areas) if isinstance(kind, str) else kind
    numbers = np.arange(1, len(areas) + 1)
    return Objects({"object": numbers, "x": numbers * 1.0, "area_um2": np.array(areas, float), "class": kinds}, RASTER)


def summary(**columns) -> Collection[Table]:
    return Collection({"all": Table(columns)})


def blue(file) -> np.ndarray:
    with Pillow.open(file.path) as picture:
        return (np.asarray(picture.convert("RGB")) == matplotlib.colors.to_rgba_array(BLUE)[0, :3] * 255).all(axis=2)


def test_a_histogram_of_all_images(call, words) -> None:
    file = call(histogram, Collection({"a": nuclei(1, 2, 3), "b": nuclei(3, 4)}), title="Sizes", name="sizes.png")
    assert file.name == "sizes.png" and call.warnings == []
    assert {"Sizes", "5 objects in 2 images", "Area (µm²)", "Number of objects", "Median 3 µm²"} <= set(words)
    with Pillow.open(file.path) as picture:
        assert picture.width == round(120 / 25.4 * 300) and round(picture.info["dpi"][0]) == 300


def test_a_chart_is_the_same_on_every_computer(call) -> None:
    """People can have their own look for matplotlib."""
    pictures = []
    for look in ({}, {"axes.facecolor": "red", "font.size": 20, "text.usetex": False, "savefig.dpi": 40}):
        with matplotlib.rc_context(look):
            pictures.append(call(histogram, Collection({"a": nuclei(1, 2, 2, 5)})).path.read_bytes())
    assert pictures[0] == pictures[1]


def test_groups_have_charts_of_their_own(call, words) -> None:
    images = Collection({"photo_10": nuclei(1, 2, 3), "photo_9": nuclei(), "photo_2": nuclei(4, 5)})
    call(histogram, images, groups="item")
    assert [word for word in words if word.startswith("photo")] == ["photo_10", "photo_9", "photo_2"]  # as in the input
    assert {"n = 3", "n = 0", "n = 2", "No values", "Share of the objects (%)"} <= set(words)

    many = {f"{number}": nuclei(*range(1, number + 2)) for number in range(15)}
    call(histogram, Collection(many), groups="item")
    assert call.warnings == ["There are 15 groups. The chart shows the 12 largest."]
    assert "120 objects in 15 images. Shown: the 12 largest of 15 groups" in words
    assert "14" in words and "2" not in {word for word in words if f"n = {3}" == word}


def test_values_that_are_missing(call, words) -> None:
    call(histogram, Collection({"a": nuclei(1, np.nan, 3)}))
    assert call.warnings == ["Not in the chart, because area_um2 is missing: 1 of 3 rows."] and "2 objects" in words
    for node, settings in ((histogram, {}), (bar_chart, {}), (scatter_plot, {"x": "x", "y": "area_um2"})):
        call(node, Collection({"a": nuclei(), "b": nuclei()}), **settings)
        assert "0 objects in 2 images" in words
        assert ("No values" in words) == (node is not bar_chart)  # none is a count too
        assert call.warnings == ([] if node is bar_chart else ["There are no values, so the chart is empty."])


def test_the_wrong_column(call) -> None:
    with pytest.raises(NodeError, match="class holds no numbers"):
        call(histogram, Collection({"a": nuclei(1)}), "class")
    with pytest.raises(NodeError, match=r'^There is no column "area_um2"') as problem:
        call(histogram, Collection({"a": Objects({"area_px": [5.0]}, RASTER)}), "area_um2")
    assert "no pixel size" in problem.value.hint
    with pytest.raises(NodeError, match="no column with measured numbers"):
        call(histogram, summary(item=["a"], note=["b"]))
    with pytest.raises(NodeError, match="too narrow"):
        call(histogram, Collection({"a": nuclei(1, 1000)}), step=0.01)


def test_images_with_and_without_a_pixel_size(call) -> None:
    """Whichever comes first, somebody who has never heard of columns has to understand what is wrong."""
    known, unknown = nuclei(1, 2), Objects({"area_px": [5.0]}, RASTER)
    for images in ({"a": known, "b": unknown, "c": known}, {"b": unknown, "a": known}):
        for column in (None, "area_um2", "area_px"):
            with pytest.raises(NodeError) as problem:
                call(histogram, Collection(images), column)
            assert problem.value.message.endswith("so their sizes can't be put together with those of the others: b.")
            assert "Set scale" in problem.value.hint
    with pytest.raises(NodeError, match=r'^b: There is no column "round"'):  # that has nothing to do with sizes
        call(histogram, Collection({"a": Objects({"area_um2": [1.0], "round": [1.0]}, RASTER), "b": unknown}), "round")


@pytest.mark.parametrize("whole", [False, True])
@pytest.mark.parametrize("step", [None, 0.1, 3])
@pytest.mark.parametrize("size", [1e-3, 1, 30])
def test_every_value_is_inside_its_bar(size, step, whole) -> None:
    random = np.random.default_rng(5)
    for count in (1, 2, 3, 10, 100, 1000):
        values = random.normal(random.normal(0, 5) * size, size / 3, count)
        values = np.rint(values) if whole else np.round(values / size * 10) * size / 10  # often right at an edge
        bins = Bins.of(values, whole, step)
        counts, edges, place = bins.counts(values), bins.edges, bins.place(values)
        assert counts.sum() == count and counts[0] and counts[-1] and len(counts) == len(edges) - 1
        assert (edges[place] <= values + 1e-9 * size).all() and (values < edges[place + 1] - 1e-9 * size).all()
        assert step or len(counts) <= 100
        if whole and not step:
            assert (edges % 1 == 0.5).all()  # a bar never ends at a number that occurs


def test_bars_are_as_long_as_their_values(call, words) -> None:
    file = call(bar_chart, summary(item=["plot 1", "plot 2", "plot 3"], count=[10, 20, 40]))
    lengths = blue(file).sum(axis=1)
    rows = np.flatnonzero(np.diff(np.r_[0, lengths > 0, 0]))
    longest = [lengths[start:end].max() for start, end in rows.reshape(-1, 2)]
    assert len(longest) == 3 and np.array(longest) / longest[0] == pytest.approx([1, 2, 4], rel=0.01)
    assert {"plot 1", "plot 2", "plot 3", "10", "20", "40", "Count", "3 images"} <= set(words)


def test_bars_count_objects(call, words) -> None:
    """Without a value. An image without objects has a bar of zero instead of none."""
    images = Collection({"a": nuclei(1, 2, 3), "b": nuclei(), "c": nuclei(4, 5, kind=["long", "round"])})
    call(bar_chart, images)
    assert words[:0] == [] and {"a", "b", "c", "3", "0", "2", "Number of objects"} <= set(words)
    call(bar_chart, images, names="class")
    assert [word for word in words if word in ("round", "long")] == ["round", "long"]  # the largest first
    assert {"4", "1"} <= set(words)
    with pytest.raises(NodeError, match='3 rows are called "a"'):
        call(bar_chart, images, "area_um2")


def test_bars_of_regions(call, words) -> None:
    shapes = np.array([shapely.box(0, 0, 9, 9), shapely.box(10, 0, 19, 9)], object)
    count = {"count": np.array([3, 4])}
    plots = Regions(described(RASTER, ["A1", "A2"], shapes, np.ones(2), count), RASTER, shapes)
    for table in (plots, Table({"region": ["A1", "A2"], **count})):
        call(bar_chart, Collection({"field": table}), "count", "region")
        assert {"A1", "A2", "3", "4", "2 regions"} <= set(words)


def test_bars_of_regions_have_their_names_by_themselves(call, words) -> None:
    """Whole images have one region each, and a map has many. A template can't know which it will be."""

    def cover(**images: list[str]) -> Collection[Table]:
        return Collection(
            {key: Table({"region": names, "cover_pct": [9.0] * len(names)}) for key, names in images.items()}
        )

    for images, names in [
        ({"a": ["whole image"], "b": ["whole image"]}, {"a", "b"}),
        ({"map": ["A1", "A2"]}, {"A1", "A2"}),
        ({"a": ["A1", "A2"], "b": ["A1"]}, {"a: A1", "a: A2", "b: A1"}),
    ]:
        call(bar_chart, cover(**images))
        assert names <= set(words) and not call.warnings
    call(bar_chart, summary(item=["a", "a", "b"], region=["A1", "A2", "A1"], count=[1, 2, 3]))
    assert {"a: A1", "a: A2", "b: A1"} <= set(words)


def test_bars_without_and_below_zero(call, words) -> None:
    call(bar_chart, summary(item=["a", "b", "c"], count_difference=[-3, 0, None]))
    assert {"\N{MINUS SIGN}3", "0", "no value", "Count difference"} <= set(words)
    assert call.warnings == ["There is no count_difference in 1 of 3 rows."]


def test_long_names_stay_different() -> None:
    names = [f"IXMtest_{number:03}_1051DAA7C-7042-435F-99F0-1E847D9B42CB" for number in range(3)]
    assert shortened(names, 400) == names
    assert shortened(names, 100) == ["000", "001", "002"]
    assert shortened(["IXMtest_A02_s1_w1051DAA7C-7042", "IXMtest_A02_s2_w2F0B5E93A-1C0D"], 75) == [
        "s1_w1051D…-7042",
        "s2_w2F0B5…-1C0D",
    ]
    assert shortened(["a long name", "a long name_2"], 50) == ["name", "name_2"]
    assert len(set(shortened(["a long name_", "a long name_2"], 50))) == 2  # otherwise nothing would be left of one
    assert shortened(["only one with a long name"], 50) == ["only o…ame"]


def test_more_bars_than_names(call, words) -> None:
    names = [f"image {number}" for number in range(100)]
    file = call(bar_chart, summary(item=names, count=np.arange(100)))
    assert "In the order of the table" in words and not any(word.startswith("image ") for word in words)
    assert 0.3 < blue(file).any(axis=0).mean() < 1


def test_points(call, words) -> None:
    table = summary(item=list("abcd"), truth=[1.0, 2, 3, 4], found=[2.0, 4, 6, np.nan], lab=["x", "x", "y", "y"])
    file = call(scatter_plot, table, "truth", "found")
    assert {"3 images, r = 1.00", "Truth", "Found"} <= set(words) and blue(file).any()
    assert call.warnings == ["Not in the chart, because one of the two values is missing: 1 of 4 rows."]
    call(scatter_plot, table, "truth", "found", "lab")
    assert {"x", "n = 2", "y", "n = 1"} <= set(words)  # too few for r


@pytest.mark.parametrize(
    ("value", "text"),
    [(0, "0"), (0.000123456, "0.000123"), (1.999, "2"), (45.67, "45.7"), (356.2, "356"), (12345.6, "12,346"),
     (-0.5, "\N{MINUS SIGN}0.5"), (1e9, "1,000,000,000")],
)  # fmt: skip
def test_numbers_as_people_write_them(value, text) -> None:
    assert short(value) == text
