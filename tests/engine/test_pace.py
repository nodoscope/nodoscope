"""How long something will still need."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from nodoscope.engine.pace import Pace

EVERY = 0.25  # seconds between two looks


def after(seconds: float, share: Callable[[float], float]) -> float | None:
    """What it says at this moment, if it heard all the time how much is done."""
    pace, left = Pace(), None
    for look in range(int(seconds / EVERY) + 1):
        left = pace.left(share(look * EVERY), look * EVERY)
    return left


def test_a_steady_pace() -> None:
    assert after(15, lambda now: now / 600) is None, "too early to say"
    assert [after(now, lambda now: now / 600) for now in (60, 300, 590)] == pytest.approx([540, 300, 10], abs=1)


def test_finished_work_that_was_there_already_doesnt_count() -> None:
    """The first half is there after a second, and the second half needs five minutes."""

    def share(now: float) -> float:
        return 0 if now < 1 else 0.5 + 0.5 * (now - 1) / 300

    assert [after(now, share) for now in (30, 150)] == pytest.approx([271, 151], abs=2)


@pytest.mark.parametrize(("now", "left"), [(80, None), (100, 200), (150, 150), (199, 101), (200, 100), (290, 10)])
def test_a_few_large_items(now: float, left: float | None) -> None:
    """Three of them, 100 seconds each, and no word about how far each is. In between, the time goes on."""
    assert after(now, lambda now: now // 100 / 3) == (left and pytest.approx(left, abs=1))


def test_nobody_can_say_how_long_something_stands_still() -> None:
    """Then it goes on three times as slowly. The time in between says nothing about that."""

    def share(now: float) -> float:
        return min(now, 60) / 120 if now < 200 else 0.5 + (now - 200) / 360

    said = {now: after(now, share) for now in (60, 65, 75, 199, 210, 230, 300)}
    assert [now for now, left in said.items() if left is None] == [75, 199, 210]
    assert [said[now] for now in (60, 65, 230, 300)] == pytest.approx([60, 55, 150, 80], abs=1)


def test_a_very_long_work() -> None:
    assert after(60, lambda now: now / 1e5) is None, "very little is done"
    assert after(600, lambda now: now / 1e5) == pytest.approx(99_400, rel=0.01)
