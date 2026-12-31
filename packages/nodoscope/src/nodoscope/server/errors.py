"""Troubles that an answer names with a code of its own. See documentation/spec/http.md."""

from __future__ import annotations

from nodoscope.contracts import BadFile
from nodoscope.engine.computers import FarAway
from nodoscope.engine.models import SameName
from nodoscope.engine.results import NotEmpty
from nodoscope.errors import Trouble


class Gone(Trouble):
    pass


class Exists(Trouble):
    pass


class Outdated(Trouble):
    pass


class CannotRun(Trouble):
    pass


class Busy(Trouble):
    pass


CODES: dict[type[Trouble], tuple[int, str]] = {
    Gone: (404, "gone"),
    Exists: (409, "exists"),
    SameName: (409, "exists"),
    NotEmpty: (409, "not_empty"),
    Outdated: (409, "outdated"),
    Busy: (409, "busy"),
    CannotRun: (400, "cannot_run"),
    BadFile: (400, "bad_file"),
    FarAway: (400, FarAway.code),
    Trouble: (400, "trouble"),
}


def code_of(trouble: Trouble) -> tuple[int, str]:
    return next(CODES[kind] for kind in type(trouble).__mro__ if kind in CODES)
