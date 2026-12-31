"""Write nodes for Nodoscope.

from nodoscope_sdk import Context, Image, Labels, node


@node(id="mypack.bright", version="1.0.0", name="Bright areas", category="Segment")
def bright(ctx: Context, image: Image, above: float = 100) -> Labels:
    '''Mark everything that is brighter than a value.'''
    return Labels(image.read() > above, like=image)
"""

from nodoscope_sdk.context import Cancelled, Context, NodeError
from nodoscope_sdk.decorator import (
    Advanced,
    Choices,
    Classes,
    Column,
    Draw,
    Label,
    Models,
    Number,
    OnCard,
    Picker,
    Slider,
    Text,
    node,
)
from nodoscope_sdk.files import Collection, Expand, File, Model, Several, Wire
from nodoscope_sdk.raster import Image, Labels, RasterInfo, Tile
from nodoscope_sdk.rows import Objects, Regions, Table
from nodoscope_sdk.story import Step, Story
from nodoscope_sdk.units import PixelSize

__version__ = "0.1.0a2.dev0"

__all__ = [
    "Advanced",
    "Cancelled",
    "Choices",
    "Classes",
    "Collection",
    "Column",
    "Context",
    "Draw",
    "Expand",
    "File",
    "Image",
    "Label",
    "Labels",
    "Model",
    "Models",
    "NodeError",
    "Number",
    "Objects",
    "OnCard",
    "Picker",
    "PixelSize",
    "RasterInfo",
    "Regions",
    "Several",
    "Slider",
    "Step",
    "Story",
    "Table",
    "Text",
    "Tile",
    "Wire",
    "__version__",
    "node",
]
