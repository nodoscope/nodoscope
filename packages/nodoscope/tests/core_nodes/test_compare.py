"""The scores decide whether people trust a result, so they are compared with a slow version that counts pixels."""

from __future__ import annotations

import numpy as np
import pytest
import shapely
from skimage.measure import label

from nodoscope.core_nodes import _areas
from nodoscope.core_nodes.compare_areas import compare_areas
from nodoscope.core_nodes.compare_objects import compare_objects
from nodoscope.core_nodes.filter_objects import filter_objects
from nodoscope.core_nodes.measure_objects import measure_objects
from nodoscope_sdk import Collection, Image, Labels, NodeError, Objects


def slow_f1(found: np.ndarray, truth: np.ndarray, level: float) -> tuple[int, float | None]:
    """Counts pixels. For more than half an overlap, each object has at most one partner."""
    matched = 0
    for one in range(1, found.max() + 1):
        for other in range(1, truth.max() + 1):
            both, either = ((found == one) & (truth == other)).sum(), ((found == one) | (truth == other)).sum()
            matched += both / either > level
    total = found.max() + truth.max()
    return matched, 2 * matched / total if total else None


def pair(random: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Squares, and the same ones moved a little, with some missing."""
    found, truth = np.zeros((2, 60, 60), "uint8")
    for row in range(2, 50, 14):
        for column in range(2, 50, 14):
            for pixels, share in ((found, 0.8), (truth, 0.9)):
                if random.random() < share:
                    top, left = np.array([row, column]) + random.integers(0, 4, 2)
                    pixels[top : top + random.integers(5, 10), left : left + random.integers(5, 10)] = 1
    return label(found).astype("uint8"), label(truth).astype("uint8")


def test_like_a_slow_version(call) -> None:
    random = np.random.default_rng(0)
    pairs = {f"image {number}": pair(random) for number in range(8)}
    measured = [
        Collection({name: call(measure_objects, Labels(both[side])) for name, both in pairs.items()}) for side in (0, 1)
    ]
    objects, images, summary, _ = call(compare_objects, *measured)
    averages = []
    for row, (name, (found, truth)) in zip(images.table.to_pylist(), pairs.items(), strict=True):
        matched, f1 = slow_f1(found, truth, 0.5)
        assert (row["item"], row["found"], row["truth"]) == (name, found.max(), truth.max())
        assert (row["matched"], row["extra"], row["missed"]) == (matched, found.max() - matched, truth.max() - matched)
        assert row["f1"] == pytest.approx(f1)
        averages.append(np.mean([slow_f1(found, truth, level)[1] for level in np.arange(50, 100, 5) / 100]))
        assert row["average_f1"] == pytest.approx(averages[-1])
        assert row["count_difference"] == int(found.max()) - int(truth.max())
        counted = dict(zip(*np.unique(objects[name]["result"].tolist(), return_counts=True), strict=True))
        assert counted == {
            k: v for k, v in (("matched", matched), ("extra", row["extra"]), ("missed", row["missed"])) if v
        }
    (row,) = summary.table.to_pylist()
    difference = images["found"] - images["truth"]
    assert row["images"] == 8 and row["matched"] == images["matched"].sum()
    assert row["average_f1"] == pytest.approx(np.mean(averages))
    assert row["count_error"] == np.abs(difference).mean() and row["count_bias"] == difference.mean()
    assert row["count_error_pct"] == pytest.approx(100 * np.abs(difference).sum() / images["truth"].sum())
    assert row["precision"] == pytest.approx(images["matched"].sum() / images["found"].sum())


def squares(*places: tuple[int, int, int], size: int = 100) -> Objects:
    """Boxes without outlines, as from a detector: left, top, side."""
    left, top, side = np.array(places, float).reshape(-1, 3).T
    columns = {
        "object": np.arange(1, len(left) + 1),
        "left": left,
        "top": top,
        "right": left + side,
        "bottom": top + side,
    }
    return Objects(columns, Image(np.zeros((size, size), "uint8")))


def test_what_is_missed_and_extra(call) -> None:
    found = squares((0, 0, 10), (50, 50, 10), (70, 10, 10)).with_columns(
        {"score": [0.9, 0.8, 0.7], "class": ["a", "b", "a"]}
    )
    truth = squares((30, 80, 10), (51, 50, 10))
    objects, *_ = call(compare_objects, Collection({"a": found}), Collection({"a": truth}))
    rows = objects["a"].table.to_pylist()
    assert [(row["object"], row["result"], row["truth"]) for row in rows] == [
        (1, "extra", None),
        (2, "matched", 2),
        (3, "extra", None),
        (None, "missed", 1),
    ]
    assert rows[1]["overlap"] == pytest.approx(9 / 11) and rows[3]["left"] == 30 and rows[3]["score"] is None


def test_each_object_has_one_partner(call) -> None:
    """Two boxes around the same plant: the better one counts, the other is extra."""
    found = squares((11, 10, 20), (10, 10, 20), (10, 12, 20))
    _, images, *_ = call(compare_objects, Collection({"a": found}), Collection({"a": squares((10, 10, 20))}), 0.3)
    assert images.table.to_pylist()[0] | {"matched": 1, "extra": 2, "missed": 0} == images.table.to_pylist()[0]
    assert images["mean_overlap"][0] == 1


def test_outlines_against_boxes(call) -> None:
    """If one side has only boxes, boxes are compared with boxes."""
    ring = np.ones((20, 20), "uint8")
    ring[4:16, 4:16] = 0
    pixels = np.zeros((100, 100), "uint8")
    pixels[30:50, 30:50] = ring
    outlined = call(measure_objects, Labels(pixels))
    _, images, *_ = call(compare_objects, Collection({"a": outlined}), Collection({"a": squares((30, 30, 20))}))
    assert images["mean_overlap"][0] == 1


def test_images_without_ground_truth(call) -> None:
    found = Collection({name: squares((0, 0, 10)) for name in "abc"})
    truth = Collection({"b": squares((0, 0, 10)), "z": squares()})
    objects, images, summary, _ = call(compare_objects, found, truth)
    assert images["item"].tolist() == ["b"] and summary["images"][0] == 1
    assert {name: marked["result"].tolist() for name, marked in objects.items()} == {
        "a": ["not checked"],
        "b": ["matched"],
        "c": ["not checked"],
    }
    assert call.said[0] == ("warning", "1 image has a ground truth, but no result: z.")
    assert call.said[1] == ("info", "Not checked, for lack of a ground truth: 2 of 3 images.")
    with pytest.raises(NodeError, match="No image has a ground truth with the same name") as error:
        call(compare_objects, found, Collection({"x": squares()}))
    assert error.value.hint == "The images are called a, b, c, and the ground truth x."


@pytest.mark.parametrize("truth", [None, Collection({})])
def test_without_any_ground_truth_the_workflow_goes_on(truth, call) -> None:
    """For example if somebody uses a template with their own images, or tries a setting on one image."""
    objects, images, summary, _ = call(compare_objects, Collection({"a": squares((0, 0, 10)), "b": squares()}), truth)
    assert call.warnings == ["There is no ground truth, so nothing was checked."]
    assert objects["a"]["result"].tolist() == ["not checked"] and len(objects) == 2
    (row,) = summary.table.to_pylist()
    assert len(images) == 0 and (row["images"], row["precision"], row["count_error"]) == (0, None, None)


def test_empty_images(call) -> None:
    """Nothing there and nothing found is right, but has no F1. Something found where nothing is has an F1 of 0."""
    found = Collection({"a": squares(), "b": squares((0, 0, 10)), "c": squares((0, 0, 10)), "d": squares()})
    truth = Collection({"a": squares(), "b": squares(), "c": squares((0, 0, 10)), "d": squares((0, 0, 10))})
    _, images, summary, _ = call(compare_objects, found, truth)
    rows = {row["item"]: row for row in images.table.to_pylist()}
    assert [rows[name]["average_f1"] for name in "abcd"] == [None, 0, 1, 0]
    assert rows["b"]["recall"] is None and rows["d"]["precision"] is None
    assert summary["average_f1"][0] == pytest.approx(1 / 3) and summary["count_bias"][0] == 0
    _, _, summary, _ = call(compare_objects, Collection({"a": squares()}), Collection({"a": squares()}))
    assert np.isnan(summary["f1"].astype(float)[0]) and summary["count_error"][0] == 0


def test_another_size(call) -> None:
    with pytest.raises(NodeError, match="a is 100 x 100 pixels, but its ground truth is 90 x 90"):
        call(compare_objects, Collection({"a": squares()}), Collection({"a": squares(size=90)}))


def test_classes(call) -> None:
    """A sheep that was taken for a cow is wrong twice: one cow too many, and a sheep that is missing."""
    found = squares((0, 0, 10), (50, 50, 10), (70, 10, 10)).with_columns({"class": ["cow", "Cow", "goat"]})
    truth = squares((0, 0, 10), (50, 50, 10), (80, 80, 5)).with_columns({"class": ["cow", "sheep", None]})
    objects, images, summary, classes = call(compare_objects, Collection({"a": found}), Collection({"a": truth}))
    assert objects["a"]["result"].tolist() == ["matched", "extra", "extra", "missed", "missed"]
    assert images["matched"].tolist() == [1] and summary["f1"].tolist() == [1 / 3]
    assert [tuple(row.values())[:6] for row in classes.table.to_pylist()] == [
        ("cow", 1, 2, 1, 0, 1),
        ("sheep", 1, 0, 0, 1, 0),
        (None, 1, 0, 0, 1, 0),
        ("goat", 0, 1, 0, 0, 1),
    ]
    assert classes["precision"].tolist()[0] == 0.5 and np.isnan(classes["recall"][3])
    assert "Never found: sheep" in call.said[0][1]
    *_, classes = call(compare_objects, Collection({"a": found}), Collection({"a": truth}), same_class=False)
    assert classes.table.to_pylist()[0] | {"class": "all", "matched": 2} == classes.table.to_pylist()[0]


@pytest.mark.parametrize(("names", "level"), [(["Baum", "Baum"], "info"), (["Baum", "Kuh"], "warning")])
def test_classes_with_other_names(names, level, call) -> None:
    """If somebody calls a tree Baum, it is still found."""
    boxes = squares((0, 0, 10), (50, 50, 10))
    found, truth = (Collection({"a": boxes.with_columns({"class": each})}) for each in (["tree", "tree"], names))
    _, _, summary, classes = call(compare_objects, found, truth)
    assert summary["matched"].tolist() == [2] and classes["class"].tolist() == ["all"]
    assert call.said == [(level, call.said[0][1])] and "tree in the result, and Baum" in call.said[0][1]


def dots(*places: tuple[float, float], size: int = 100) -> Objects:
    x, y = np.array(places, float).reshape(-1, 2).T
    return Objects(
        {"object": np.arange(1, len(x) + 1), "x": x, "y": y}, squares(size=size).raster, shapely.points(x, y)
    )


def test_points_as_ground_truth(call) -> None:
    """The first point is on both boxes, and the second one only on the first box. So both boxes are right."""
    boxes = squares((10, 10, 20), (20, 10, 20), (60, 60, 10))
    points = dots((22, 20), (12, 20), (90, 90))
    found = Collection({"a": boxes, "b": squares((0, 0, 5))})
    truth = Collection({"a": points, "b": dots()})
    objects, images, summary, _ = call(compare_objects, found, truth)
    assert objects["a"]["result"].tolist() == ["matched", "matched", "extra", "missed"]
    assert objects["a"]["truth"].tolist()[:2] == [2, 1] and np.isnan(objects["a"]["overlap"].astype(float)).all()
    assert images["matched"].tolist() == [2, 0] and images["average_f1"].tolist() == images["mean_overlap"].tolist()
    assert summary["f1"].tolist() == [4 / 7] and summary["average_f1"].tolist() == summary["overlap"].tolist() == [None]
    *_, turned, _ = call(compare_objects, truth, found)
    assert turned["f1"].tolist() == summary["f1"].tolist() and turned["count_bias"][0] == -summary["count_bias"][0]
    with pytest.raises(NodeError, match="only points"):
        call(compare_objects, Collection({"a": points}), Collection({"a": points}))


def test_as_many_points_as_possible(call) -> None:
    """Like trying one way after the other, until no more points find a box."""
    random = np.random.default_rng(1)
    for _ in range(20):
        boxes = squares(*((*random.integers(0, 70, 2), 30) for _ in range(random.integers(1, 9))))
        points = dots(*random.uniform(0, 100, (random.integers(1, 9), 2)))
        near = shapely.intersects(boxes.shapes[:, None], points.shapes[None, :])

        def partner(box: int, seen: set[int], taken: dict[int, int], near: np.ndarray = near) -> bool:
            for point in np.flatnonzero(near[box]).tolist():
                if point not in seen:
                    seen.add(point)
                    if point not in taken or partner(taken[point], seen, taken):
                        taken[point] = box
                        return True
            return False

        taken: dict[int, int] = {}
        most = sum(partner(box, set(), taken) for box in range(len(boxes)))
        _, images, *_ = call(compare_objects, Collection({"a": boxes}), Collection({"a": points}))
        assert images["matched"][0] == most


def test_a_filter_counts(call) -> None:
    """What a filter removes is missed. With label images instead of tables, this would go unnoticed."""
    found = squares((0, 0, 10), (50, 50, 20)).with_columns({"area_px": [100, 400]})
    kept, _ = call(filter_objects, found, "area_px", smallest=200)
    _, images, *_ = call(compare_objects, Collection({"a": kept}), Collection({"a": found}))
    assert images["missed"][0] == 1


# --- areas ---


def test_areas(call, monkeypatch) -> None:
    """Like counting pixels, whatever number an object has, and however large the windows are."""
    monkeypatch.setattr(_areas, "SIZE", 32)
    random = np.random.default_rng(0)
    pixels = [{name: random.random((60, 70)) < random.random() for name in "abcde"} for _ in range(2)]
    results = [{name: Labels(label(marked)) for name, marked in each.items()} for each in pixels]
    images, summary = call(compare_areas, *map(Collection, results))
    differences, overlaps = [], []
    for row, one, other in zip(images.table.to_pylist(), *(each.values() for each in pixels), strict=True):
        differences.append(100 * (one.mean() - other.mean()))
        overlaps.append((one & other).sum() / (one | other).sum())
        expected = [100 * one.mean(), 100 * other.mean(), differences[-1], overlaps[-1]]
        expected += [(one & other).sum() / one.sum(), (one & other).sum() / other.sum()]
        assert list(row.values())[1:] == pytest.approx(expected)
    (row,) = summary.table.to_pylist()
    one, other = (np.stack(list(each.values())) for each in pixels)
    assert row == pytest.approx(
        {
            "images": 5,
            "found_pct": 100 * one.mean(),
            "truth_pct": 100 * other.mean(),
            "cover_error_pct": np.abs(differences).mean(),
            "median_error_pct": np.median(np.abs(differences)),
            "cover_bias_pct": np.mean(differences),
            "mean_overlap": np.mean(overlaps),
            "total_overlap": (one & other).sum() / (one | other).sum(),
            "precision": (one & other).sum() / one.sum(),
            "recall": (one & other).sum() / other.sum(),
        }
    )


def test_areas_of_a_map(call) -> None:
    """The share refers to what was photographed."""
    seen = np.zeros((10, 10), bool)
    seen[:5] = True
    marked, truth = np.zeros((2, 10, 10), bool)
    marked[:2], truth[:1] = True, True
    found = Labels(marked, like=Image(np.ones((10, 10), "uint8"), valid=seen))
    images, _ = call(compare_areas, Collection({"map": found}), Collection({"map": Labels(truth)}))
    assert (images["found_pct"][0], images["truth_pct"][0], images["overlap"][0]) == (40, 20, 0.5)


def test_images_without_any_area(call) -> None:
    """To find nothing where nothing is, is right."""
    some, none = np.eye(9, dtype=bool), np.zeros((9, 9), bool)
    found = Collection({"a": Labels(none), "b": Labels(some), "c": Labels(none)})
    truth = Collection({"a": Labels(none), "b": Labels(none), "c": Labels(some)})
    images, summary = call(compare_areas, found, truth)
    assert images["overlap"].tolist() == [1, 0, 0]
    assert images.table["recall"].to_pylist() == [None, None, 0] and images.table["precision"].to_pylist()[1] == 0
    assert summary["mean_overlap"][0] == pytest.approx(1 / 3) and summary["cover_bias_pct"][0] == 0


def test_not_every_image_has_a_ground_truth(call) -> None:
    found = Collection({"a": Labels(np.eye(9, dtype=bool)), "b": Labels(np.eye(9, dtype=bool))})
    images, _ = call(compare_areas, found, Collection({"b": Labels(np.eye(9, dtype=bool))}))
    assert images["item"].tolist() == ["b"]
    with pytest.raises(NodeError, match="b is 9 x 9 pixels, but its ground truth is 8 x 9"):
        call(compare_areas, found, Collection({"b": Labels(np.zeros((9, 8), bool))}))
