"""Where Nodoscope keeps its own files. NODOSCOPE_HOME moves them somewhere else."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def home() -> Path:
    if given := os.environ.get("NODOSCOPE_HOME"):
        return Path(given).expanduser().absolute()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "nodoscope"


def private(folder: Path) -> Path:
    """There it is, and other users of this computer can't look into it. On Windows, they can't anyway."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    own = os.name != "nt" and "NODOSCOPE_HOME" not in os.environ  # somebody may share the folder that they have named
    if own and folder.stat().st_uid == os.getuid() and folder.stat().st_mode & 0o077:
        folder.chmod(0o700)
    return folder
