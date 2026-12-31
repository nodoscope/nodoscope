"""Makes five photos of a flight. Each shows 15 x 10 m, and the second and the fourth show the same ground as others.

python flight.py <folder>
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2]))

from tests import cameras

folder = Path(sys.argv[1]) / "flight"
folder.mkdir(parents=True, exist_ok=True)
for north in (0, 4, 11, 15, 22):
    cameras.photo(folder, at=(0, north), RelativeAltitude="+10.0", GimbalPitchDegree="-90.0", GimbalYawDegree="+0.0")
