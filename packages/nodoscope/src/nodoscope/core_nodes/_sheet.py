"""A picture as a file: names on it, and below it what its colours mean and how large things are."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import NamedTuple

import numpy as np
from PIL import Image as Pillow
from PIL import ImageDraw, ImageFont

from nodoscope.core_nodes._drawing import Paint, Writer, draw_shapes, fitting_line, middles, on_ramp, round_length
from nodoscope.core_nodes._font import font
from nodoscope_sdk import Context, File, PixelSize, Regions
from nodoscope_sdk.units import METRES, WRITTEN

SMALLEST = 12  # pixels, of letters that can be read
WHITE: Paint = (255, 255, 255)

Groups = Sequence[tuple[str, Paint]]  # what the legend says, and in which colour


class Ramp(NamedTuple):
    """Numbers that go from light to dark: what they are, the lowest and the highest."""

    title: str
    low: str
    high: str


def outline(picture: np.ndarray, regions: Regions, factor: float, width: float | None = None) -> None:
    """Plots in white. Their names follow with `Sheet.name`, when everything else is drawn."""
    paints = np.full((len(regions), 3), WHITE, "uint8")
    draw_shapes(picture, regions.shapes, paints, factor, width or fitting_line(regions.shapes, factor))


class Sheet:
    """`factor`: how many times the picture is as large as the image. `pixel`: the size of a pixel of the image."""

    def __init__(
        self, picture: np.ndarray, factor: float, pixel: PixelSize | None, groups: Groups, ramp: Ramp | None = None
    ) -> None:
        height, width = picture.shape[:2]
        self.factor, self.letters = factor, font(max(SMALLEST, round(width / 90)))
        self._height, self._strip = height, _Strip(self.letters, width, groups, ramp, pixel, factor)
        self._canvas = Pillow.new("RGB", (width, height + self._strip.height))
        self._canvas.paste(Pillow.fromarray(picture))
        self._pen = ImageDraw.Draw(self._canvas)
        self._writer, self._without = Writer(self._pen, width, height), 0

    def write(
        self,
        texts: Iterable[str],
        places: np.ndarray,
        paints: np.ndarray,
        letters: ImageFont.FreeTypeFont | None = None,
        beside: float = 0,
    ) -> None:
        """Each at its place in the picture. Those that would cover another one are left out."""
        self._without += self._writer.write(texts, places, paints, letters or self.letters, beside)

    def name(self, regions: Regions) -> None:
        names = [str(name) for name in regions["region"]]
        self.write(names, middles(regions.shapes, self.factor), np.full((len(regions), 3), WHITE, "uint8"))

    def save(self, ctx: Context) -> File:
        if self._without:
            ctx.log(f"{self._without:,} numbers or names have no room in the picture. A longer side gives them more.")
        self._strip.draw(self._pen, self._height)
        file = File.new(f"{ctx.key}.png")
        self._canvas.save(file.path, compress_level=3)  # half the time of the usual 6, and a tenth larger
        return file


class _Strip:
    """What the colours mean, and the scale bar at the right. If there is nothing to say, it has no height."""

    def __init__(
        self,
        letters: ImageFont.FreeTypeFont,
        width: int,
        groups: Groups,
        ramp: Ramp | None,
        pixel: PixelSize | None,
        factor: float,
    ) -> None:
        self.letters, self.width, self.ramp = letters, width, ramp
        self.gap = letters.size
        self.bar = 0.0  # pixels
        if pixel:
            size = pixel.x / factor / METRES[pixel.unit]  # of a pixel of the picture, in the unit that people read
            length = round_length(width / 6 * size)
            self.bar, self.text = length / size, f"{length:g} {WRITTEN[pixel.unit]}"
        room = width - 2 * self.gap
        scale = self.bar + self._long(self.text) + 2.5 * self.gap if pixel else 0
        self.lines: list[list[tuple[float, str, Paint]]] = [[]]
        x = 0.0
        if ramp:
            x = sum(map(self._long, ramp)) + 7.5 * self.gap + 2 * self.gap
        for text, paint in groups:
            long = self._long(text)
            if x and x + long > room - (scale if len(self.lines) == 1 else 0):
                self.lines.append([])
                x = 0.0
            self.lines[-1].append((x, text, paint))
            x += long + 2 * self.gap
        self.line = round(2.2 * letters.size)
        self.height = self.line * len(self.lines) if groups or ramp or pixel else 0

    def _long(self, text: str) -> float:
        return self.letters.getlength(text)

    def draw(self, pen: ImageDraw.ImageDraw, top: int) -> None:
        for row, line in enumerate(self.lines):
            y = top + (row + 0.5) * self.line
            for x, text, paint in line:
                pen.text((self.gap + x, y), text, paint, self.letters, anchor="lm")
        y = top + self.line / 2
        if self.ramp:
            self._draw_ramp(pen, y, *self.ramp)
        if self.bar:
            right = self.width - self.gap
            left = right - self.bar
            pen.rectangle((left, y - 1, right, y + 1), "white")
            pen.text((left - self.gap / 2, y), self.text, "white", self.letters, anchor="rm")

    def _draw_ramp(self, pen: ImageDraw.ImageDraw, y: float, title: str, low: str, high: str) -> None:
        """The name of the column, and its lowest and highest value with the colours in between."""
        x, half = float(self.gap), self.letters.size * 0.4
        for text in (title, low):
            pen.text((x, y), text, "white", self.letters, anchor="lm")
            x += self._long(text) + self.gap / 2
        wide = 6 * self.gap
        for at, colour in enumerate(on_ramp(np.linspace(0, 1, round(wide))).tolist()):
            pen.line((x + at, y - half, x + at, y + half), tuple(colour))
        pen.text((x + wide + self.gap / 2, y), high, "white", self.letters, anchor="lm")
