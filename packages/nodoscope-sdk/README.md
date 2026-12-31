# nodoscope-sdk

The small library with which nodes for [Nodoscope](https://pypi.org/project/nodoscope/) are written, the visual editor
that turns drone and microscope images into counts, sizes and maps. All nodes that come with Nodoscope use it.

You don't have to install it. It comes with Nodoscope, and only somebody who writes nodes needs to know about it.

A node is a function. Its types say what goes in and what comes out, and Nodoscope makes the fields, the wires and the
help text from it:

```python
from nodoscope_sdk import Context, Image, Labels, node


@node(id="mine.bright", version="1.0.0", name="Bright areas", category="Segment")
def bright(ctx: Context, image: Image, above: float = 100) -> Labels:
    """Mark everything that is brighter than a value."""
    return Labels(image.read() > above, like=image)
```

Images can be larger than the memory, because a node can also read and write them in pieces. It runs in a process of its
own, so a mistake in it never stops the editor.

**So far, only the nodes inside Nodoscope can use this.** Nodes of your own come with a later version, and until then the
functions can change. [How nodes work](https://nodoscope.github.io/nodoscope/spec/nodes/) is described in the documentation.

GPL-3.0. The source is [on GitHub](https://github.com/nodoscope/nodoscope).
