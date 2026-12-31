"""The manual: the pages of the web site, which also work here, without the internet.

`scripts/website.py` puts them into the package. Beside them is `manual.json` with what the editor and the guard have to
know. The program also works without them, for example right after cloning.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field

from nodoscope.contracts.base import Contract

MANUAL = Path(__file__).parents[1] / "manual"


class Manual(Contract):
    pages: dict[str, str] = Field(default={}, description="As in Library")
    scripts: list[str] = Field(
        default=[], description="The SHA-256 of each script that stands inside a page, in base64"
    )


def read_manual(folder: Path) -> Manual:
    """An empty one, if nobody has built it."""
    path = folder / "manual.json"
    return Manual.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else Manual()
