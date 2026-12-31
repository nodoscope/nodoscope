"""Workflows that come with Nodoscope.

Those in this folder have sample images. They show what is possible, with settings that suit the samples. Those in the
folder `own` are for somebody's own images. Their settings suit many images, and their notes say what to change if they
don't suit these.

Some need a model that has no public address yet. The editor offers those only where somebody has added the model.

Beside them may be small pictures of their results, 480 × 320 pixels. `scripts/template_pictures.py` makes them.
"""

from __future__ import annotations

from pathlib import Path

ENDING = ".nodoscope.json"
FOLDER = Path(__file__).parent
#: As the editor shows them: first those that work right away, then those that have to download something
WITH_SAMPLES = ("count-nuclei", "count-trees-map", "green-cover", "count-animals", "count-trees")
FOR_OWN_IMAGES = (
    "count-nuclei", "green-cover", "count-plants", "count-animals", "count-trees", "count-crowns", "check-model"
)  # fmt: skip
#: What does the same for somebody's own images, where that has another name
OWN = {"count-trees-map": "count-trees"}


def templates(own: bool = False) -> dict[str, Path]:
    """`own`: those for somebody's own images. One with the same name, or in `OWN`, does the same with samples."""
    folder, names = (FOLDER / "own", FOR_OWN_IMAGES) if own else (FOLDER, WITH_SAMPLES)
    return {name: folder / f"{name}{ENDING}" for name in names}


def picture_of(name: str) -> Path:
    """The same for both with this name."""
    return FOLDER / f"{name}.webp"
