"""What a user draws on images in the viewer: areas and points. It is the value of a setting.

See documentation/spec/nodes.md.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, FiniteFloat, model_validator

from nodoscope.contracts.base import Contract

#: x and y, in pixels or on the ground
Spot = tuple[FiniteFloat, FiniteFloat]
Several = Annotated[int, Field(ge=1, le=500)]


class Plots(Contract):
    """Divides an area with four corners into rows and columns. The first row lies between its first two corners."""

    rows: Several = 1
    columns: Several = 1
    between_rows: FiniteFloat = Field(0, ge=0, description="Width of the gaps, in metres on a map and otherwise in px")
    between_columns: FiniteFloat = Field(0, ge=0, description="The same between the plots of a row")
    names: Literal["A1", "1", "101"] = Field(
        "A1", description="Of the first plot. The second one is A2, 2 or 102, and the second row begins with B1 or 201"
    )
    back: bool = Field(False, description="In every second row, the plots are counted in the other direction")


class Area(Contract):
    name: str = Field("", description="If it is divided, it stands before the names of the plots")
    corners: list[Spot] = Field(min_length=3)
    plots: Plots | None = None

    @model_validator(mode="after")
    def _four_corners(self) -> Self:
        if self.plots and len(self.corners) != 4:
            raise ValueError("only an area with four corners can be divided")
        return self


class Sheet(Contract):
    """Areas or points that share the kind of place: on the ground if `crs` is there, otherwise pixels of an image."""

    item: str | None = Field(None, description="The image that it belongs to. Missing means all of them")
    crs: str | None = Field(None, description="Places are map coordinates in this projection, an EPSG code or WKT")
    size: tuple[Annotated[int, Field(gt=0)], Annotated[int, Field(gt=0)]] | None = Field(
        None, description="Places are pixels of an image that is so wide and so high"
    )
    areas: list[Area] = []
    points: list[Spot] = []
    none: list[str] = Field([], description="Regions that the user has looked at and found nothing in")

    @model_validator(mode="after")
    def _one_kind_of_place(self) -> Self:
        if (self.crs is None) == (self.size is None):
            raise ValueError("either crs or size says what the places mean")
        return self
