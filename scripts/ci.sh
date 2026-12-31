#!/bin/sh
# Everything CI checks, on macOS and Linux. The steps are in ci.py.
exec uv run --no-project --python 3.12 python "$(dirname "$0")/ci.py" "$@"
