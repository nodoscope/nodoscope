"""How long something will still need, going by how fast it was until now."""

from __future__ import annotations

from collections import deque

SURE_AFTER = 20.0  # seconds. Before that, nobody can say
LITTLE = 0.002  # of the work. With less, a small mistake would be a large one
RECENT = 0.6  # of the time until now
PATIENCE = 10.0  # seconds without anything new
STANDS_STILL = 2  # times as long as usual without anything new


class Pace:
    """Tell it again and again which share of the work is done."""

    def __init__(self) -> None:
        self._began = 0.0
        self._said: deque[tuple[float, float]] = deque()  # when the share changed, in seconds, and to what

    def left(self, share: float, now: float) -> float | None:
        """Seconds. None as long as it would only be a guess.

        Only the later part of the time counts, because the first results may have been there already: a map that was
        half finished when the computer was switched off jumps to 50 % after a moment.
        """
        said = self._said
        if self._stands_still(now):
            if share == said[-1][1]:
                return None
            said.clear()  # it goes on, maybe at another pace
        if not said:
            self._began = now
        if not said or share != said[-1][1]:
            if len(said) > 1 and now - said[-2][0] < 1:
                said.pop()  # one for each second is enough
            said.append((now, share))
        while len(said) > 2 and now - said[1][0] >= RECENT * (now - self._began):
            said.popleft()
        (then, before), (last, _) = said[0], said[-1]
        if now - self._began < SURE_AFTER or share - before < LITTLE:
            return None
        needed = (last - then) * (1 - share) / (share - before)
        return max(0.0, needed - (now - last))  # it is somewhere between the last news and the next

    def _stands_still(self, now: float) -> bool:
        """Then the pace until now says nothing about the rest."""
        said = self._said
        if len(said) < 2:  # not even the first part is done
            return False
        usual = (said[-1][0] - said[0][0]) / (len(said) - 1)  # seconds between two news
        return now - said[-1][0] > max(PATIENCE, STANDS_STILL * usual)
