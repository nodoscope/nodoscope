"""What the channels of an image are. Cameras, stitching programs and people write the same name in many ways."""

from __future__ import annotations

import re
from collections.abc import Sequence

from nodoscope_sdk import Image, NodeError

GREY = (0.299, 0.587, 0.114)  # how bright red, green and blue look to people (ITU-R BT.601)
WORDS = {"nir": "near infrared", "rededge": "red edge"}
MEANS = {"r": "red", "g": "green", "b": "blue", "n": "nir", "nearinfrared": "nir", "nearir": "nir", "re": "rededge"}


def meaning(name: str) -> str:
    """ "Red edge", "RedEdge-717" and "RE" are all "rededge"."""
    letters = re.sub(r"[\W\d_]", "", name.casefold())
    return MEANS.get(letters, letters)


def places(names: Sequence[str]) -> dict[str, int]:
    """Where each kind of channel is. If a camera has several of one kind, the one without a number is the usual one."""
    found: dict[str, int] = {}
    for at, name in sorted(enumerate(names), key=lambda each: bool(re.search(r"\d", each[1]))):
        found.setdefault(meaning(name), at)
    return found


def names_of(image: Image) -> list[str]:
    known = image.info.band_names
    return [(known[band] if band < len(known) else "") or f"c{band + 1}" for band in range(image.bands)]


def find(image: Image, needed: Sequence[str], who: str) -> list[int]:
    """Where the channels are that `who` needs. It isn't guessed, because the results would look right and be wrong."""
    known = places(names_of(image))
    kinds = [meaning(name) or name for name in needed]
    if missing := [WORDS.get(kind, name) for kind, name in zip(kinds, needed, strict=True) if kind not in known]:
        *most, last = missing
        what = f"{', '.join(most)} and {last}" if most else last
        raise NodeError(
            f"{who} needs {what}, and {image.name} has no channel{'s' if most else ''} with "
            f"{'these names' if most else 'this name'}.",
            hint=f"{listed(image)} If you know what they are, write their names under Channels in Load images.",
        )
    return [known[kind] for kind in kinds]


def listed(image: Image) -> str:
    return f"It has {', '.join(f'{number} ({name})' for number, name in enumerate(names_of(image), 1))}."
