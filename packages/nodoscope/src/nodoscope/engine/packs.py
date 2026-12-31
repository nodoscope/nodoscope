"""Packs: which nodes there are, and which Python runs them. The server reads descriptions and never imports a node."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path

from nodoscope import __version__
from nodoscope.contracts import Catalog, NodeInfo

CORE = Path(__file__).parents[1] / "core_nodes"
#: In the order in which people need them. Packs can have others, which come last.
CATEGORIES = ("Input", "Prepare", "Segment", "Detect", "Measure", "Check", "Output", "Other")


def versions(names: Iterable[str], site: Path | None = None) -> dict[str, str]:
    """Installed versions of these packages and of everything they need. `site` is another environment's site-packages.

    They are part of the cache key: a new version of scipy may change a result, even if the node only uses scikit-image.
    """
    where = {"path": [str(site)]} if site else {}
    found: dict[str, str] = {}
    waiting = list(names)
    while waiting:
        name = re.sub(r"[-_.]+", "-", waiting.pop()).lower()
        if name in found:
            continue
        installed = next(iter(metadata.distributions(name=name, **where)), None)
        if installed is None:  # optional, or for another system
            continue
        found[name] = installed.version
        for line in installed.requires or []:
            if not re.search(r"extra\s*==", line):
                waiting.append(re.match(r"[A-Za-z0-9._-]+", line)[0])
    return dict(sorted(found.items()))


@dataclass(frozen=True)
class Pack:
    catalog: Catalog
    libraries: dict[str, str] = field(default_factory=dict)
    environment: Path | None = None  # None: the Python that runs the server
    folders: tuple[Path, ...] = ()  # where the code is, if it isn't installed in that environment

    @property
    def name(self) -> str:
        return self.catalog.pack

    @cached_property
    def nodes(self) -> dict[str, NodeInfo]:
        return {info.id: info for info in self.catalog.nodes}


class Packs:
    def __init__(self, packs: Iterable[Pack]) -> None:
        self._packs = {pack.name: pack for pack in packs}

    def __iter__(self) -> Iterator[Pack]:
        return iter(self._packs.values())

    def get(self, name: str) -> Pack | None:
        return self._packs.get(name)

    def by_category(self) -> dict[str, list[NodeInfo]]:
        infos = sorted((info for pack in self for info in pack.catalog.nodes), key=lambda info: info.name)
        names = {info.category for info in infos}
        order = [*(name for name in CATEGORIES if name in names), *sorted(names - set(CATEGORIES))]
        return {name: [info for info in infos if info.category == name] for name in order}

    def find(self, node_type: str) -> tuple[Pack, NodeInfo] | None:
        pack = self._packs.get(node_type.partition(".")[0])
        info = pack.nodes.get(node_type) if pack else None
        return (pack, info) if pack and info else None


# --- the nodes that come with Nodoscope ---


def core_pack() -> Pack:
    """Their description is part of the package. While Nodoscope is being developed, it is updated when needed."""
    described = CORE / "nodes.json"
    libraries: dict[str, str] = {}
    if ".dev" in __version__:
        sources = [*CORE.glob("*.py"), *_sdk().glob("*.py")]
        if not described.exists() or described.stat().st_mtime < max(path.stat().st_mtime for path in sources):
            describe_core()
        # Its version stays the same during development, so its content counts.
        code = b"".join(path.read_bytes() for path in sorted(_sdk().glob("*.py")))
        libraries["nodoscope-sdk code"] = hashlib.sha256(code).hexdigest()[:16]
    catalog = Catalog.model_validate_json(described.read_bytes())
    return Pack(catalog, versions([*catalog.uses, "nodoscope-sdk"]) | libraries)


def describe_core() -> None:
    """In another process, because this one never imports nodes."""
    command = [
        "nodoscope.core_nodes",
        "--pack",
        "core",
        "--distribution",
        "nodoscope",
        "--out",
        str(CORE / "nodes.json"),
    ]
    done = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", "-m", "nodoscope_sdk.inspect", *command],
        capture_output=True,
        encoding="utf-8",
    )
    if done.returncode:
        raise RuntimeError(done.stderr.strip())


def _sdk() -> Path:
    return Path(find_spec("nodoscope_sdk").origin).parent
