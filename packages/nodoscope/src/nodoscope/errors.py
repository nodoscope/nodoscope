"""Problems that the user can solve."""

from __future__ import annotations


class Trouble(Exception):
    """What went wrong, and what to do about it. Both texts are written for the user."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message, self.hint = message, hint
