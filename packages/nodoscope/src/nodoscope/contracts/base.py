"""What every contract shares."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# With `type`, a list of words has a name in the schema and in the types of the editor too.

#: What can travel on a wire.
type WireType = Literal["Image", "Labels", "Objects", "Regions", "Table", "Model", "File"]
#: Lengths are stored in metres. This is only the unit in which people want to read them.
type LengthUnit = Literal["nm", "um", "mm", "cm", "m"]
type Device = Literal["cpu", "gpu"]
#: A program of its own that a node talks to. Nodoscope knows how to start it: see programs.py.
type ProgramName = Literal["opendronemap"]

#: A node on the canvas, for example "n12".
NodeName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
#: A kind of node, for example "core.threshold".
NodeId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")]
#: An input, output or parameter. It is also the name of the Python argument.
PortName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
Version = Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+([.-]?[A-Za-z0-9.]+)?$")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Contract(BaseModel):
    """Unknown fields are an error: a typing mistake must not be ignored silently."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        populate_by_name=True,
        # The server always sends every field, so the types of the editor don't need "?" for them.
        json_schema_serialization_defaults_required=True,
    )
