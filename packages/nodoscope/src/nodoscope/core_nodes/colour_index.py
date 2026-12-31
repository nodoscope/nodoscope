from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np

from nodoscope.core_nodes._areas import in_threads, windows
from nodoscope.core_nodes._channels import WORDS, find
from nodoscope_sdk import Choices, Context, Image, NodeError, node
from nodoscope_sdk.raster import Window

Channels = dict[str, np.ndarray]


@dataclass(frozen=True)
class Index:
    name: str
    needs: tuple[str, ...]
    value: Callable[[Channels], np.ndarray]
    photo: bool = False  # does it need colours as a screen shows them, from 0 to 255?


def _ratio(name: str, above: dict[str, float], below: dict[str, float], low: float = -1, high: float = 1) -> Index:
    """One sum of the channels divided by another. Values beyond `low` and `high` are noise."""

    def value(channels: Channels) -> np.ndarray:
        top, bottom = (
            sum(weight * channels[name].astype("float32") for name, weight in weights.items())
            for weights in (above, below)
        )
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            found = np.clip(top / bottom, low, high)
        found[~(bottom > 0)] = np.nan
        return found

    return Index(name, tuple(above | below), value)


_steps = np.arange(256) / 255
LIGHT = np.where(_steps <= 0.04045, _steps / 12.92, ((_steps + 0.055) / 1.055) ** 2.4)  # sRGB, IEC 61966-2-1
X = np.array([0.4124564, 0.3575761, 0.1804375]) / 0.95047  # of red, green and blue. Grey light gives 1 in both
Y = np.array([0.2126729, 0.7151522, 0.0721750])


def _greenness(channels: Channels) -> np.ndarray:
    """The channel a* of the colour space CIE L*a*b*, turned round so that green is above 0 and red below."""
    curves = []
    for weights in (X, Y):
        parts = zip(weights, ("red", "green", "blue"), strict=True)
        light = sum((LIGHT * weight).astype("float32")[channels[name]] for weight, name in parts)
        curve = np.cbrt(light)
        dark = light <= (6 / 29) ** 3
        curve[dark] = light[dark] * (29 / 6) ** 2 / 3 + 4 / 29
        curves.append(curve)
    return 500 * (curves[1] - curves[0])


_green = {"red": -1, "green": 2, "blue": -1}
INDICES = {
    "lab": Index("Greenness", ("red", "green", "blue"), _greenness, photo=True),
    "exg": _ratio("ExG", _green, {"red": 1, "green": 1, "blue": 1}, high=2),
    "exgr": _ratio("ExGR", {"red": -2.4, "green": 3, "blue": -1}, {"red": 1, "green": 1, "blue": 1}, -2.4, 3),
    "gli": _ratio("GLI", _green, {"red": 1, "green": 2, "blue": 1}),
    "ngrdi": _ratio("NGRDI", {"red": -1, "green": 1}, {"red": 1, "green": 1}),
    "vari": _ratio("VARI", {"red": -1, "green": 1}, {"red": 1, "green": 1, "blue": -1}),
    "ndvi": _ratio("NDVI", {"red": -1, "nir": 1}, {"red": 1, "nir": 1}),
    "ndre": _ratio("NDRE", {"rededge": -1, "nir": 1}, {"rededge": 1, "nir": 1}),
}


@node(
    id="core.colour_index",
    version="1.0.0",
    name="Colour index",
    category="Prepare",
    cite=(
        "[index=lab] 10.1002/j.1520-6378.1977.tb00104.x",
        "[index=exg] 10.13031/2013.27838",
        "[index=exgr] 10.1016/j.compag.2008.03.009",
        "[index=gli] 10.1080/10106040108542184",
        "[index=ngrdi] 10.1016/0034-4257(79)90013-0",
        "[index=vari] 10.1016/S0034-4257(01)00289-9",
        "[index=ndvi] 10.1016/0034-4257(79)90013-0",
        "[index=ndre] 10.1016/1011-1344(93)06963-4",
    ),
    method=(
        "[index=lab] The greenness of each pixel was calculated: the channel a* of the colour space CIE L*a*b* with "
        "the opposite sign.",
        "[index=exg] The index excess green (ExG) was calculated for each pixel.",
        "[index=exgr] The index excess green minus excess red (ExGR) was calculated for each pixel.",
        "[index=gli] The green leaf index (GLI) was calculated for each pixel.",
        "[index=ngrdi] The normalized green-red difference index (NGRDI) was calculated for each pixel.",
        "[index=vari] The visible atmospherically resistant index (VARI) was calculated for each pixel.",
        "[index=ndvi] The normalized difference vegetation index (NDVI) was calculated for each pixel.",
        "[index=ndre] The normalized difference red edge index (NDRE) was calculated for each pixel.",
    ),
)
def colour_index(
    ctx: Context,
    image: Image,
    index: Annotated[
        Literal["lab", "exg", "exgr", "gli", "ngrdi", "vari", "ndvi", "ndre"],
        Choices(
            lab="Greenness, a* of Lab",
            exg="ExG, excess green",
            exgr="ExGR, excess green minus excess red",
            gli="GLI, green leaf index",
            ngrdi="NGRDI, green against red",
            vari="VARI, for changing haze",
            ndvi="NDVI, near infrared against red",
            ndre="NDRE, near infrared against red edge",
        ),
    ] = "lab",
) -> Image:
    """Make one number of the colours of each pixel that is high for green plants, whether they are in sun or shade.

    Add Threshold after it to separate plants from soil. A fixed value works better than an automatic one, because it
    also fits images that are all plants or all soil. Good values, found with 3,775 photos of 26 crops:

    - **Greenness**: 2. The best of the first six
    - **ExG**: 0.06, **ExGR**: -0.09, **GLI**: 0.045
    - **NGRDI** and **VARI**: 0.005. They confuse dry soil with plants more often

    Dry or yellow leaves aren't green, so none of the indices finds them.

    Args:
        index: The first six work with every camera. NDVI and NDRE need a camera for near infrared.
    """
    wanted = INDICES[index]
    needed = sorted(wanted.needs, key=[*WORDS, "red", "green", "blue"].index)
    known = dict(zip(needed, find(image, needed, wanted.name), strict=True))
    if wanted.photo and image.dtype != "uint8":
        raise NodeError(
            f"{wanted.name} needs colours from 0 to 255, as in a photo, and {image.name} has other numbers.",
            hint="Choose ExG, which works with any numbers.",
        )

    def work(part: Image, window: Window) -> np.ndarray:
        pixels, valid = part.look(window)
        channels = {name: pixels[..., known[name]] for name in needed}
        if valid is None:
            return wanted.value(channels)
        found = np.full(valid.shape, np.nan, "float32")
        if valid.any():
            found[valid] = wanted.value({name: channel[valid] for name, channel in channels.items()})
        return found

    parts = windows(image)
    with Image.writer(like=image, dtype="float32", bands=1, band_names=(wanted.name,)) as out:
        for window, found in zip(parts, in_threads(ctx, image, work, over=parts), strict=True):
            out.write(window[:2], found)
    return out.result
