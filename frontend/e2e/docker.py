"""The stand-in for Docker of tests/docker.py as a program, and some photos of a drone.

python docker.py <folder>

It prints its address. Then it does what it reads, line by line: `go` lets the download come to its end, and `stop`
stops the container.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT))

from tests.docker import Engine  # noqa: E402
from tests.nodeodm import photo  # noqa: E402

for number in range(1, 5):
    photo(Path(sys.argv[1]) / "flight" / f"DJI_{number:04}.JPG", number)
with Engine() as engine:
    engine.gate.clear()
    print(engine.address, flush=True)
    for line in sys.stdin:
        if line.strip() == "go":
            engine.gate.set()
        elif line.strip() == "stop":
            engine.stop("nodoscope-opendronemap")
        print("done", flush=True)
