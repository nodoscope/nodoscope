"""Write everything that is generated from the code. Run it after a change to the contracts or to the core nodes.

    uv run python scripts/generate.py

- docs/spec/schema.json and frontend/src/api/contracts.gen.ts, from the contracts
- core_nodes/nodes.json, from the functions of the core nodes
"""

from __future__ import annotations

import sys

from nodoscope.contracts import export
from nodoscope.engine.packs import core_pack, describe_core

if __name__ == "__main__":
    describe_core()
    print(f"core_nodes/nodes.json: {len(core_pack().nodes)} nodes")
    sys.exit(export.main())
