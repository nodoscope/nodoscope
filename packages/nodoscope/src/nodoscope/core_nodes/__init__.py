"""The nodes that come with Nodoscope, one file each. They run in workers, and the server never imports them.

They use only the SDK and image libraries, like the nodes of any other pack. Files that begin with an underscore hold
what several nodes share. After a change, run `uv run python scripts/generate.py` to update nodes.json.
"""
