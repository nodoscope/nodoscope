"""What can leave this computer: workflows and messages without folders. See documentation/spec/workflow.md."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from nodoscope.contracts import ModelCard, Requires, Workflow
from nodoscope.engine.files import SAMPLE
from nodoscope.engine.graph import Checked

MOST_NAMES = 20  # of files in the copy of a workflow. The run record has all of them
MODEL_TEXTS = ("name", "about", "licence", "licence_note", "trained_on", "accuracy")

# How a path looks inside a text. A folder may have spaces in its name, but outside of known folders and Windows drives,
# nobody can tell where such a name begins.
BETWEEN = r"[\\/]+"
PART = r"[^\\/:*?\"<>|\r\n]+"
DEEPER = r"(?:[^\\/\s:'\"]+[\\/]+)*"
START = r"(?:(?<![\w.:/~-])|(?<=file://))"  # not in the middle of a web address or of "km/h"
DRIVE = rf"(?<![A-Za-z])[A-Za-z]:{BETWEEN}(?:{PART}{BETWEEN})*"  # C:\...
SHARE = rf"(?<!\\)\\\\+(?:{PART}{BETWEEN})+"  # \\server\...
ROOTS = "data|etc|home|media|mnt|opt|private|root|run|srv|tmp|Users|usr|var|Volumes"


class Folders:
    """Folders that a run works with. Their names often say more than their owner wants to share."""

    def __init__(self, folders: Iterable[Path]) -> None:
        names = {str(part) for folder in folders for part in (folder, *folder.parents) if part != part.parent}
        known = [BETWEEN.join(map(re.escape, re.split(BETWEEN, name))) for name in sorted(names, key=len, reverse=True)]
        places = "|".join([*known, f"/(?:{ROOTS})"])
        pattern = f"{DRIVE}|{SHARE}|{START}(?:{places}){BETWEEN}{DEEPER}"
        self._pattern = re.compile(pattern, re.IGNORECASE if os.name == "nt" else 0)

    def hide(self, value: Any) -> Any:
        """The same text, but only the last part of every path. Also in a list, and in what the user drew."""
        if isinstance(value, list):
            return [self.hide(entry) for entry in value]
        if isinstance(value, dict):
            return {name: self.hide(entry) for name, entry in value.items()}
        return self._pattern.sub("", value) if isinstance(value, str) else value


def shareable(checked: Checked, folders: Folders) -> Workflow:
    """The workflow for others: without folders, and with the versions of the nodes that are installed here."""
    nodes, packs = {}, {}
    for name, use in checked.workflow.nodes.items():
        if name not in checked.known:  # its pack isn't installed, so nobody knows which settings are files
            hidden = {key: names(folders.hide(value)) for key, value in use.params.items()}
            nodes[name] = use.model_copy(update={"params": hidden})
            continue
        pack, info = checked.known[name]
        pickers = {port.name for port in info.inputs if port.picker}
        params = {key: names(value) if key in pickers else folders.hide(value) for key, value in use.params.items()}
        nodes[name] = use.model_copy(update={"params": params, "version": info.version})
        packs[pack.name] = pack.catalog.version
    models = {name: _without_folders(card, folders) for name, card in checked.models.items()}
    requires = Requires(packs=packs, models=models)
    return checked.workflow.model_copy(update={"nodes": nodes, "requires": requires})


def _without_folders(card: ModelCard, folders: Folders) -> ModelCard:
    """What somebody wrote about a model can hold a path. Names of classes are results, so they stay as they are."""
    texts = {name: folders.hide(getattr(card, name)) for name in MODEL_TEXTS}
    return card.model_copy(update=texts)


def names(value: Any) -> Any:
    """Files that the user chose on a node, without their folders. Samples stay, because everybody can get them."""
    if isinstance(value, list):
        more = [f"… and {len(value) - MOST_NAMES} more"] if len(value) > MOST_NAMES else []
        return [names(entry) for entry in value[:MOST_NAMES]] + more
    if not isinstance(value, str) or value.strip().startswith(SAMPLE):
        return value
    return re.split(BETWEEN, value.strip().rstrip("\\/"))[-1]
