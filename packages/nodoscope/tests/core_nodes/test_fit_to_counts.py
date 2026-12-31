"""The score of a model is fitted to what a person has counted, but never to chance, and never to something worse."""

from __future__ import annotations

import numpy as np
import pytest
import shapely
from tests import networks

from nodoscope.core_nodes import _regions
from nodoscope.core_nodes._objects import described
from nodoscope.core_nodes.count_by_hand import count_by_hand
from nodoscope.core_nodes.count_per_region import count_per_region
from nodoscope.core_nodes.detect_objects import detect_objects
from nodoscope.core_nodes.fit_to_counts import Counted, _between, fit_to_counts, should_be
from nodoscope_sdk import Collection, Image, NodeError, Objects, RasterInfo, Regions, Table

SIZE = 1000
INFO = RasterInfo(SIZE, SIZE, valid_pixels=SIZE * SIZE)
USUAL = 0.6
WEEDS = np.linspace(0.31, 0.39, 10)  # what isn't there, but looks a little like it


def seen(scores: np.ndarray, seed: int = 0) -> tuple[Objects, Objects]:
    """What Detect objects gives: those that count, and the less sure ones, each from top to bottom."""
    places = np.random.default_rng(seed).permutation(len(scores)) * (SIZE - 20) / max(len(scores), 1)
    boxes = np.stack([places, places, places + 10, places + 12], axis=1)
    order = np.argsort(places)
    boxes, scores = boxes[order], np.asarray(scores, "float32")[order]
    sure = scores >= USUAL
    return tuple(
        Objects(described(boxes[some], None, ["plant"] * int(some.sum()), scores[some], ("px", 1, 1)), INFO)
        for some in (sure, ~sure)
    )


def photos(**scores: np.ndarray) -> tuple[Collection[Objects], Collection[Objects]]:
    both = {name: seen(each, seed) for seed, (name, each) in enumerate(scores.items())}
    return tuple(Collection({name: each[at] for name, each in both.items()}) for at in (0, 1))


def plants(count: int, low: float = 0.41, high: float = 0.99) -> np.ndarray:
    """The scores of real plants, and of some weeds."""
    return np.concatenate([np.linspace(low, high, count), WEEDS])


def by_hand(**counts: int) -> Collection[Table]:
    return Collection({name: Table({"count": [count]}) for name, count in counts.items()})


def counts(objects: Collection[Objects]) -> dict[str, int]:
    return {name: len(each) for name, each in objects.items()}


def row(table: Table) -> dict:
    (only,) = table.table.to_pylist()
    return only


# --- the rule ---


@pytest.mark.parametrize(
    ("real", "now", "wanted"),
    [
        (100, 100, 100),
        (0, 0, 0),
        (7, 8, 7.9),  # that can be chance
        (214, 163, 205.6),
        (400, 300, 392),  # a quarter was missed, and that is no chance
        (0, 40, 2),  # nothing but mistakes
        (30, 0, 28),
    ],
)
def test_how_many_there_should_be(real: int, now: int, wanted: float) -> None:
    assert should_be(real, now) == pytest.approx(wanted, abs=0.06)


def test_between_what_was_found_and_what_was_counted() -> None:
    for real, now in np.ndindex(130, 130):
        wanted = should_be(real, now)
        assert min(real, now) <= wanted <= max(real, now)
        assert round(wanted) >= 1 or now == 0


def test_a_score_that_is_easy_to_write() -> None:
    assert (_between(0.4087, 0.4132), _between(0.3, 0.5), _between(0.123456, 0.123457)) == (0.41, 0.4, 0.1234565)
    assert _between(0.5, 0.5) == 0.5  # two objects have the same score, so both count
    for low, high in np.sort(np.random.default_rng(1).random((1000, 2)) ** 8, axis=1):
        assert low < _between(low, high) <= high
        assert low < _between(low, np.nextafter(low, 1)) <= np.nextafter(low, 1)


def test_every_place_is_left_out_once() -> None:
    """The first field needs a lower score than the second, so each of them does badly with that of the other."""
    scores = np.concatenate([np.linspace(0.4, 0.9, 100), np.linspace(0.4, 0.9, 100)])
    order = np.argsort(-scores, kind="stable")
    place = np.repeat([0, 1], 100)[order]
    usual = np.bincount(place[scores[order] >= USUAL], minlength=2)
    counted = Counted(scores[order], place, usual, np.array([90, 30]))
    first, second = counted.fitted(without=1), counted.fitted(without=0)
    assert first < USUAL < second and counted.left_out().tolist() == [
        (scores[:100] >= second).sum(),
        (scores[100:] >= first).sum(),
    ]


# --- the node ---


def test_a_field_with_small_plants(call) -> None:
    """The usual score finds two of three plants. Two photos are counted, and the third one gets better too."""
    objects, unsure = photos(a=plants(60), b=plants(90), c=plants(120))
    assert counts(objects) == {"a": 40, "b": 60, "c": 81}
    result = call(fit_to_counts, objects, by_hand(a=60, b=90), unsure)
    summary = row(result.summary)
    assert 0.39 < summary["lowest_score"] < 0.45 and summary["compared"] == 2
    found = counts(result.objects)
    assert found["a"] in range(56, 61) and found["b"] in range(84, 91) and found["c"] in range(112, 121)
    side = result.rows.table.to_pylist()
    assert [(each["item"], each["by_hand"], each["before"], each["now"]) for each in side] == [
        ("a", 60, 40, found["a"]),
        ("b", 90, 60, found["b"]),
    ]
    # With the score that fits only the other photo, which is a little worse. That is what it says about itself.
    assert side[0]["found"] <= side[0]["now"] and side[0]["found"] - 60 == side[0]["difference"]
    assert summary["found"] == side[0]["found"] + side[1]["found"] and summary["by_hand"] == 150
    assert summary["error_before"] == 25 and summary["error"] < 8
    assert call.said == [
        ("info", "Not checked, for lack of a count by hand: 1 of 3."),
        (
            "info",
            f"The lowest score is {summary['lowest_score']:g} now. A count is off by {summary['error']:g} on average, "
            "and before by 25.",
        ),
    ]


def test_a_click_by_mistake(call) -> None:
    """One point on a photo that nobody has counted, and the new score would have to please that one as well."""
    objects, unsure = photos(a=plants(60), b=plants(90), c=plants(120))
    call(fit_to_counts, objects, by_hand(a=60, b=90, c=1), unsure)
    assert call.warnings == [
        "Look again at c (1 by hand, 81 found), because the other counts are much closer. If a point was set there by "
        "mistake, delete it."
    ]


def test_the_objects_are_like_those_of_detect_objects(call) -> None:
    objects, unsure = photos(a=plants(60), b=plants(90))
    result = call(fit_to_counts, objects, by_hand(a=60, b=90), unsure)
    found, score = result.objects["a"], row(result.summary)["lowest_score"]
    assert found.names == objects["a"].names and found.raster == INFO
    assert found["object"].tolist() == list(range(1, len(found) + 1))
    assert (np.diff(found["top"]) >= 0).all()  # from top to bottom
    assert found["score"].min() >= np.float32(score) and set(found["class"]) == {"plant"}
    assert {*zip(objects["a"]["left"], objects["a"]["score"], strict=True)} < {
        *zip(found["left"], found["score"], strict=True)
    }


def test_a_field_with_weeds(call) -> None:
    """Too many were found, so the score has to be higher. The less sure ones aren't needed for that."""
    objects, unsure = photos(**{name: np.linspace(0.61, 0.99, 100) for name in "abc"})
    for less in (unsure, None):
        result = call(fit_to_counts, objects, by_hand(a=50, c=50), less)
        assert counts(result.objects) == {"a": 52, "b": 52, "c": 52} and call.warnings == []
        assert row(result.summary)["lowest_score"] == pytest.approx(0.8, abs=0.01)


def test_nothing_changes_if_that_isnt_better(call) -> None:
    """One photo has too many and the other one too few. No score is right for both."""
    objects, unsure = photos(a=plants(60), b=plants(90))
    result = call(fit_to_counts, objects, by_hand(a=52, b=48), unsure)
    summary = row(result.summary)
    assert summary["lowest_score"] is None and summary["error"] == summary["error_before"] == 12
    assert all(result.objects[item] is objects[item] for item in "ab")
    assert result.rows["found"].tolist() == result.rows["before"].tolist() == result.rows["now"].tolist() == [40, 60]
    assert call.said == [("info", "The lowest score stays as it is, because no other one brings the counts closer.")]


def test_a_difference_that_can_be_chance(call) -> None:
    objects, unsure = photos(a=np.linspace(0.4, 0.9, 12), b=np.linspace(0.4, 0.9, 12))
    result = call(fit_to_counts, objects, by_hand(a=9, b=8), unsure)
    assert counts(result.objects) == counts(objects) and row(result.summary)["lowest_score"] is None


@pytest.mark.parametrize(
    ("manual", "warning", "compared"),
    [
        ({"a": 60}, "There is a count for only one image, so nobody can check a new score. Count in at least two.", 1),
        ({}, "Nobody has counted in these images, so the lowest score stays as it is.", 0),
    ],
)
def test_too_few_counts(call, manual: dict, warning: str, compared: int) -> None:
    objects, unsure = photos(a=plants(60), b=plants(90))
    result = call(fit_to_counts, objects, by_hand(**manual), unsure)
    assert call.warnings == [warning] and result.objects["b"] is objects["b"]
    assert row(result.summary)["compared"] == compared == len(result.rows)


def test_nothing_was_found(call) -> None:
    objects, unsure = photos(a=np.zeros(0), b=np.zeros(0))
    result = call(fit_to_counts, objects, by_hand(a=60, b=90), unsure)
    assert counts(result.objects) == {"a": 0, "b": 0}
    assert call.warnings == [
        "You have counted 150 objects, and only 0 were found. That is with the less sure ones. Set a lower score in "
        "Detect objects, or look for a model that suits these images."
    ]


def test_more_was_counted_than_there_is(call) -> None:
    objects, unsure = photos(a=plants(60), b=plants(60), c=plants(60))
    result = call(fit_to_counts, objects, by_hand(a=200, b=200), unsure)
    assert counts(result.objects) == {"a": 70, "b": 70, "c": 70} and row(result.summary)["lowest_score"] == 0.31
    assert call.warnings[0].startswith("You have counted 400 objects, and only 140 were found. That is with the less")
    result = call(fit_to_counts, objects, by_hand(a=200, b=200))
    assert counts(result.objects) == {"a": 40, "b": 40, "c": 40} and "Connect Less sure" in call.warnings[0]


def test_plots_on_a_map(call) -> None:
    """The person counts in some of the plots, and everything on the map gets the new score."""
    objects, unsure = photos(field=np.tile(plants(60), 8))
    shapes = np.array([shapely.box(100 * at, 0, 100 * at + 100, SIZE) for at in range(9)])
    names = np.array([f"P{at}" for at in range(1, 10)], object)
    areas = Collection({"field": Regions(_regions.described(INFO, names, shapes, np.ones(9), {}), INFO, shapes)})
    every = seen_plants(objects["field"], unsure["field"], shapes)
    points = [[x, y] for at in (0, 4, 7) for x, y in every[at]]
    image = Image(np.zeros((SIZE, SIZE), "uint8"), name="field")
    manual = call(count_by_hand, image, [{"size": [SIZE, SIZE], "points": points, "none": []}], areas["field"]).counts
    result = call(fit_to_counts, objects, Collection({"field": manual}), unsure, areas)
    side = result.rows.table.to_pylist()
    assert [each["region"] for each in side] == ["P1", "P5", "P8"] and "item" not in side[0]
    assert [each["by_hand"] for each in side] == [len(every[at]) for at in (0, 4, 7)]
    assert row(result.summary)["lowest_score"] < 0.45
    per_plot = call(count_per_region, result.objects["field"], areas["field"]).regions["count"]
    assert per_plot[[0, 4, 7]].tolist() == [each["now"] for each in side]
    real = np.array([len(each) for each in every])
    assert np.abs(per_plot - real).sum() < 0.1 * real.sum()  # also where nobody has counted


def seen_plants(sure: Objects, unsure: Objects, shapes: np.ndarray) -> list[np.ndarray]:
    """The middle of every real plant, by plot."""
    x, y, scores = (np.concatenate([sure[name], unsure[name]]) for name in ("x", "y", "score"))
    places = np.stack([x, y], axis=1)[scores > 0.4]
    return [places[shapely.contains_xy(shape, *places.T)] for shape in shapes]


def test_the_same_plots_for_all_photos(call) -> None:
    """Of one bed at three dates, for example."""
    objects, unsure = photos(may=plants(60), june=plants(90), july=plants(120))
    shapes = np.array([shapely.box(0, 0, SIZE, 500), shapely.box(0, 500, SIZE, SIZE)])
    names = np.array(["north", "south"], object)
    areas = Collection({"beds": Regions(_regions.described(INFO, names, shapes, np.ones(2), {}), INFO, shapes)})
    manual = Table({"image": ["may", "june"], "plot": ["north", "South"], "count": [30, 45]})
    result = call(fit_to_counts, objects, Collection({"counts": manual}), unsure, areas)
    assert [(each["item"], each["region"]) for each in result.rows.table.to_pylist()] == [
        ("may", "north"),
        ("june", "south"),
    ]


def test_what_cant_work(call) -> None:
    objects, unsure = photos(a=plants(60), b=plants(90))
    plain = Collection({name: Objects(each.table.drop(["score"]), INFO) for name, each in objects.items()})
    with pytest.raises(NodeError, match="have no score"):
        call(fit_to_counts, plain, by_hand(a=60, b=90))
    measured = Collection({name: each.with_columns({"area_px": each["x"]}) for name, each in objects.items()})
    with pytest.raises(NodeError, match="same columns") as caught:
        call(fit_to_counts, measured, by_hand(a=60, b=90), unsure)
    assert "after this node" in caught.value.hint
    manual = Collection({"a": Table({"region": ["A1"], "count": [3]})})
    with pytest.raises(NodeError, match="for regions, but the result is for whole images") as caught:
        call(fit_to_counts, objects, manual, unsure)
    assert caught.value.hint == "Connect these regions with this node as well."
    shape = np.array([shapely.box(0, 0, SIZE, SIZE)])
    area = Regions(_regions.described(INFO, np.array(["A1"], object), shape, np.ones(1), {}), INFO, shape)
    with pytest.raises(NodeError, match="There are no regions for b"):
        call(fit_to_counts, objects, manual, unsure, Collection({"a": area, "x": area}))


def test_with_a_network(call, tmp_path) -> None:
    """From the image to the count. The network is as sure of an object as this is bright."""
    model = networks.rectangle_model(tmp_path / "rectangles.onnx")
    pixels = np.zeros((2, 400, 400, 3), "uint8")
    lights = np.linspace(0.355, 0.955, 49)
    for at, light in enumerate(lights):
        top, left = np.array(divmod(at, 7)) * 55 + 10
        pixels[0, top : top + 20, left : left + 20, 1] = pixels[1, left : left + 20, top : top + 20, 1] = 255 * light
    images = {name: Image(each, band_names=("red", "green", "blue"), name=name) for name, each in zip("ab", pixels)}  # noqa: B905
    found = {name: call(detect_objects, image, model, score=USUAL) for name, image in images.items()}
    objects, unsure = (Collection({name: each[at] for name, each in found.items()}) for at in (0, 1))
    assert counts(objects) == dict.fromkeys("ab", int((lights > USUAL).sum()))
    result = call(fit_to_counts, objects, by_hand(a=49, b=49), unsure)
    assert min(counts(result.objects).values()) >= 45 and row(result.summary)["lowest_score"] < 0.42
