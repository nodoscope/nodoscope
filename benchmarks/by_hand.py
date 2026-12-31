"""Do a few counts by hand make the counts of all the other photos better?

    uv run python benchmarks/by_hand.py <folder for crops> <folder for trees> [--out <folder>] [--results <folder>]

For the node *Fit to counts by hand*. Uses the photos of stand_count.py and trees.py, in which people have marked every
plant and every tree, and the models young-crops and deepforest-tree, which have to be on this computer.

For each field, it chooses two photos, then three, then five, in every possible way (or in 400 by chance). What people
have marked in them is taken for counts by hand. The node finds a score with them, and the other photos of the field
say what that is worth. The count of a photo is off by the mean distance from the marked number, as a share of the
mean marked number, as in *Compare with manual counts*. F1 says whether the right things are counted, too.

Runs the nodes like a user would, in about 10 minutes. `--out` keeps their results, and `--results` looks at those of
an earlier time and runs nothing. `--score` begins with another lowest score than that of the card, as if the card were
wrong.

Fails if the counts don't get better for crops, if they get worse for trees, if the node promises too much, or if it
can't tell a real count from one click by mistake.
"""

from __future__ import annotations

import argparse
import itertools
import random
import re
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import numpy as np
import trees
from crops import TEST, Field, fields
from stand_count import compared, read, run

from nodoscope.core_nodes._counts import FAR, LEAST, far_apart
from nodoscope.core_nodes.fit_to_counts import Counted
from nodoscope.engine.home import home
from nodoscope.engine.models import Models

COUNTED = (2, 3, 5)  # photos
WAYS = 400  # to choose them, for each field and number
WORSE = 0.05  # than without the node: so much more of the mean count
#: With two counted photos, the count of another one may be off by this for crops, times what it was before. It was 0.42
BETTER = 0.6
#: And for trees, where the model is about as good as it gets. It was 0.93
AS_GOOD = 1.0
PROMISE = 0.03  # by so much more than the node says, the counts of the other photos may be off
NOTICED = 0.95  # of the photos with one click by mistake, the node has to ask about so many


class Photo(NamedTuple):
    real: int  # what people have marked
    usual: int  # how many objects count without the node
    scores: np.ndarray  # of all objects: first those that count without the node, then the less sure ones
    good: np.ndarray  # is there really one?


class Result(NamedTuple):
    """How good the other photos are, as a mean over all ways to choose those that are counted by hand.

    The first ones say by how much a photo is off."""

    before: float
    after: float
    exact: float  # if the score followed the counts to the end, without the check
    worse: float  # share of the ways in which it got worse by more than WORSE
    changed: float  # share of the ways in which the score changed
    said: float  # by how much it is off according to the node
    twice: float  # share of the ways in which it is off by more than twice as much as the node says
    f1_before: float
    f1_after: float


def look(out: Path, places: list[Field]) -> dict[str, list[Photo]]:
    found = {}
    for number, field in enumerate(places):
        marked, sure, less = (read(out / f"{name}{number}.csv", field.photos) for name in ("load", "find", "less"))
        every = compared({name: np.concatenate([sure[name], less[name]]) for name in marked}, marked)
        found[field.name] = [
            Photo(real, len(sure[name]), scores, good) for name, (scores, good, real) in zip(marked, every, strict=True)
        ]
    return found


def by_place(photos: dict[str, Photo]) -> dict[str, list[Photo]]:
    """The photos of trees come from forests all over the USA. Four letters in the name say from which."""
    places = defaultdict(list)
    for name, photo in photos.items():
        places[next(part for part in name.split("_") if re.fullmatch("[A-Z]{4}", part))].append(photo)
    return dict(places)


def together(photos: list[Photo]) -> Counted:
    scores = np.concatenate([photo.scores for photo in photos])
    place = np.repeat(np.arange(len(photos)), [len(photo.scores) for photo in photos])
    order = np.argsort(-scores, kind="stable")
    real, usual = (np.array(each) for each in zip(*((photo.real, photo.usual) for photo in photos), strict=True))
    return Counted(scores[order], place[order], usual, real)


def off(photos: Counted, found: np.ndarray) -> float:
    return np.abs(found - photos.real).mean() / photos.real.mean()


def f1(photos: list[Photo], score: float | None) -> float:
    """None: with the usual score."""
    good, found = 0, 0
    for photo in photos:
        kept = np.arange(len(photo.scores)) < photo.usual if score is None else photo.scores >= score
        good, found = good + photo.good[kept].sum(), found + kept.sum()
    return 2 * good / (found + sum(photo.real for photo in photos))


def exactly(photos: Counted) -> float | None:
    """The score that gives as many objects as a person has counted, whatever that is worth."""
    wanted = min(int(photos.real.sum()), len(photos.scores))
    return None if wanted == photos.usual.sum() or not wanted else float(photos.scores[wanted - 1])


def ways(photos: list[Photo], count: int) -> Iterator[tuple[list[Photo], list[Photo]]]:
    """The photos that a person has counted, and the others."""
    chosen = list(itertools.combinations(range(len(photos)), count))
    if len(chosen) > WAYS:
        chosen = random.Random(1).sample(chosen, WAYS)  # noqa: S311
    for some in chosen:
        yield [photos[at] for at in some], [photo for at, photo in enumerate(photos) if at not in some]


def play(photos: list[Photo], count: int) -> Result:
    rows = []
    for some, rest in ways(photos, count):
        counted, others = together(some), together(rest)
        score, checked = counted.best()
        before, after = off(others, others.usual), off(others, others.found(score))
        exact = off(others, others.found(exactly(counted)))
        said = off(counted, checked)
        row = before, after, exact, after > before + WORSE, score is not None, said, after > 2 * said
        rows.append((*row, f1(rest, None), f1(rest, score)))
    return Result(*np.mean(rows, axis=0))


def mistakes(places: list[list[Photo]]) -> tuple[int, int, int, int]:
    """In how many of all ways the node would doubt a real count, and how often it doubts one click on another photo."""
    tries, doubts, clicks, noticed = 0, 0, 0, 0
    for photos, count in itertools.product(places, COUNTED):
        for some, rest in ways(photos, count) if len(photos) > count else ():
            usual, real = (np.array(each) for each in zip(*((photo.usual, photo.real) for photo in some), strict=True))
            tries, doubts = tries + 1, doubts + far_apart(usual, real).any()
            for photo in rest:
                if photo.usual > LEAST:
                    clicks += 1
                    noticed += far_apart(np.append(usual, photo.usual), np.append(real, 1))[-1]
    return tries, doubts, clicks, noticed


def table(title: str, places: dict[str, list[Photo]]) -> dict[int, Result]:
    means = {}
    for count in COUNTED:
        results = {name: play(photos, count) for name, photos in places.items() if len(photos) > count + 1}
        print(f"\n{title}, {count} photos of each field counted by hand:\n")
        cells = "Field", "Photos", "Objects per photo", "Off by before", "After", "Exactly as counted", "Worse in"
        cells = *cells, "Changed in", "Says about itself", "More than twice that in", "F1 before", "F1 after"
        print(f"| {' | '.join(cells)} |\n{'|---' * len(cells)}|")
        for name, result in results.items():
            photos = places[name]
            line(name, str(len(photos)), f"{np.mean([photo.real for photo in photos]):.0f}", result)
        means[count] = Result(*np.mean([*results.values()], axis=0))
        line(f"**Mean of {len(results)}**", "", "", means[count])
    return means


def line(name: str, photos: str, objects: str, result: Result) -> None:
    before, after, exact, worse, changed, said, twice, *both = result
    cells = (
        f"{before:.1%}",
        f"{after:.1%}",
        f"{exact:.1%}",
        f"{worse:.0%}",
        f"{changed:.0%}",
        f"{said:.1%}",
        f"{twice:.0%}",
    )
    print(f"| {' | '.join((name, photos, objects, *cells, *(f'{each:.3f}' for each in both)))} |")


def passed(good: bool, text: str) -> bool:
    print(f"\n{'Passed' if good else 'FAILED'}: {text}")
    return good


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("crops", type=Path, help="Where the photos of crops are, or a new folder where they should go")
    parser.add_argument("trees", type=Path, help="The same for the photos of trees")
    parser.add_argument("--score", type=float, help="Begin with this lowest score, and not with that of the card")
    parser.add_argument("--out", type=Path, help="Keep the results of the nodes in this folder")
    parser.add_argument("--results", type=Path, help="Look at the results in this folder, and run no nodes")
    options = parser.parse_args()
    models = Models(home() / "models").all()
    cards = [models.get(name) for name in ("young-crops", "deepforest-tree")]
    if None in cards:
        parser.error("the models young-crops and deepforest-tree have to be on this computer")

    folder = options.trees.resolve()
    forest = trees.get(folder)
    marks = [folder / "annotations" / f"{photo.stem}.xml" for photo in forest]
    fields_of = [
        sorted(fields(options.crops.resolve(), TEST), key=lambda field: TEST.index(field.name)),
        [Field("trees", "trees", 100, forest, marks)],
    ]
    with tempfile.TemporaryDirectory(prefix="nodoscope-") as place:
        out = options.results or options.out or Path(place, "results")
        if not options.results:
            for name, places, card in zip(("crops", "trees"), fields_of, cards, strict=True):
                run(places, card, out / name, score=options.score)
        crops = look(out / "crops", fields_of[0])
        [photos] = look(out / "trees", fields_of[1]).values()
    sites = by_place(dict(zip([photo.stem for photo in forest], photos, strict=True)))

    results = table("Crops", crops), table("Trees", dict(sorted(sites.items())))
    if options.score is not None:
        return 0  # the limits below are for the scores of the cards
    (field, forest), few = (each[COUNTED[0]] for each in results), COUNTED[0]
    tries, doubts, clicks, noticed = mistakes([*crops.values(), *sites.values()])
    good = [
        passed(
            field.after <= BETTER * field.before,
            f"with {few} counted photos, the count of another photo of crops is off by {field.after:.1%} instead of "
            f"{field.before:.1%}. At most {BETTER} times as much is allowed.",
        ),
        passed(
            forest.after <= AS_GOOD * forest.before,
            f"for trees it is off by {forest.after:.1%} instead of {forest.before:.1%}. It must not be more.",
        ),
        passed(
            all(each.after <= each.said + PROMISE for means in results for each in means.values()),
            "the node says itself how good the counts are. The others are off by at most "
            f"{100 * PROMISE:.0f} points more than that.",
        ),
        passed(
            not doubts and noticed >= NOTICED * clicks,
            f"in {doubts:,} of {tries:,} ways to choose the photos, the node would doubt a real count, because it is "
            f"{FAR} times further off than the others. If somebody has clicked once on another photo by mistake, it "
            f"asks about that in {noticed / clicks:.1%} of {clicks:,} tries. {NOTICED:.0%} are needed.",
        ),
    ]
    return 0 if all(good) else 1


if __name__ == "__main__":
    sys.exit(main())
