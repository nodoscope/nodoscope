"""What the charts have in common. They are made for paper: sizes of text and lines are in points (1/72 inch)."""

from __future__ import annotations

import textwrap
from collections.abc import Callable, Sequence
from itertools import takewhile

import numpy as np
from matplotlib import style
from matplotlib.axes import Axes
from matplotlib.axis import Axis
from matplotlib.figure import Figure
from matplotlib.patches import PathPatch
from matplotlib.path import Path
from matplotlib.ticker import FuncFormatter, MaxNLocator

from nodoscope_sdk import Context, File

INK, SOFT, FAINT, BASE, GRID = "#191919", "#666666", "#d4d4d4", "#c2c2c2", "#e7e7e7"
BLUE = "#257de0"
HAIR = 0.75  # points, a fine line
MOST = 12  # small charts in one picture
#: The font comes with matplotlib, so a chart looks the same on every computer.
STYLE = {
    "font.family": "DejaVu Sans",
    "font.size": 8,
    "text.color": INK,
    "axes.edgecolor": BASE,
    "axes.labelcolor": SOFT,
    "axes.linewidth": HAIR,
    "axes.spines.left": False,
    "axes.spines.right": False,
    "axes.spines.top": False,
    "axes.titlelocation": "left",
    "axes.titlesize": 8,
    "axes.titlepad": 3,
    "axes.unicode_minus": True,
    "axes.xmargin": 0,
    "axes.ymargin": 0,
    "figure.labelsize": 8,
    "grid.color": GRID,
    "grid.linewidth": HAIR,
    "text.parse_math": False,
    "xtick.color": BASE,
    "xtick.labelcolor": SOFT,
    "xtick.labelsize": 7.5,
    "xtick.major.width": HAIR,
    "xtick.major.size": 3,
    "ytick.color": BASE,
    "ytick.labelcolor": SOFT,
    "ytick.labelsize": 7.5,
    "ytick.major.size": 0,
}


def save_chart(
    name: str, width: float, height: float, title: str | None, about: str, draw: Callable[[Figure], None]
) -> File:
    """`width` in millimetres. `height` in points, without the texts above. `draw` fills the rest of the picture."""
    wide = width / 25.4 * 72
    lines, words = textwrap.wrap(title or "", int(wide / 7)), textwrap.wrap(about, int(wide / 4.8))
    first = 14 * len(lines)
    tall = height + first + 11 * len(words) + 5
    with style.context(["default", STYLE]):
        figure = Figure(figsize=(wide / 72, tall / 72), dpi=300, layout="constrained")
        figure.text(4 / wide, 1 - 5 / tall, "\n".join(lines), size=10, weight="bold", va="top", linespacing=1.25)
        figure.text(4 / wide, 1 - (first + 4) / tall, "\n".join(words), color=SOFT, va="top")
        figure.get_layout_engine().set(rect=(0, 0, 1, height / tall))
        draw(figure)
        if any(axes.get_aspect() != "auto" for axes in figure.axes):
            for _ in range(2):  # axes with the same scale find their place step by step. Too early, a label is cut off
                settle(figure)
        file = File.new(f"{name.strip().removesuffix('.png')}.png")
        figure.savefig(file.path, metadata={"Software": None})
    return file


def largest(ctx: Context, groups: dict[str, np.ndarray], about: str) -> tuple[dict[str, np.ndarray], str]:
    """Only the groups with the most rows, in their old order, and what the chart says about that."""
    if len(groups) <= MOST:
        return groups, about
    ctx.warn(f"There are {len(groups)} groups. The chart shows the {MOST} largest.")
    kept = set(sorted(groups, key=lambda name: -len(groups[name]))[:MOST])
    about = f"{about}. Shown: the {MOST} largest of {len(groups)} groups"
    return {name: rows for name, rows in groups.items() if name in kept}, about


def side_by_side(count: int, few: int, width: float) -> int:
    """How many small charts go into a row, each at least 40 mm wide. Up to `few` of them are one below the other."""
    wanted = 1 if count <= few else 2 if count <= max(4, 2 * few) else 3
    return max(1, min(wanted, int(width // 40)))


def small_charts(figure: Figure, count: int, columns: int) -> list[Axes]:
    """Charts with the same axes, so that they can be compared. Only those at the edge have numbers."""
    grid = figure.add_gridspec(-(-count // columns), columns)
    charts: list[Axes] = []
    for at in range(count):
        same = charts[0] if charts else None
        axes = figure.add_subplot(grid[at // columns, at % columns], sharex=same, sharey=same)
        axes.tick_params(labelbottom=at + columns >= count, labelleft=at % columns == 0)
        axes.set_axisbelow(True)
        charts.append(axes)
    return charts


def ticks(axis: Axis, room: float, whole: bool = False) -> None:
    """Round numbers. `room` is the length of the axis in points."""
    most = max(2, int(room / (40 if axis.axis_name == "x" else 26)))
    axis.set_major_locator(MaxNLocator(most, steps=[1, 2, 5, 10], integer=whole))
    axis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,.12g}".replace("-", "\N{MINUS SIGN}")))


def limits(low: float, high: float, margin: float = 0) -> tuple[float, float]:
    """From zero, if the values begin near it."""
    space = (high - low or abs(high) or 1) * margin
    return (0 if 0 <= low < high / 4 else low - space), high + space


def label(figure: Figure, across: str, up: str) -> None:
    """What the axes show, once for all small charts."""
    figure.supxlabel(across, color=SOFT)
    figure.supylabel(up, color=SOFT)


def settle(figure: Figure) -> None:
    """Give every part its place. After this, `points` is right."""
    figure.draw_without_rendering()


def points(axes: Axes) -> tuple[float, float]:
    """How many points one step of each axis is long."""
    box, to = axes.get_window_extent(), 72 / axes.figure.dpi
    (left, right), (bottom, top) = axes.get_xlim(), axes.get_ylim()
    return box.width * to / (right - left), box.height * to / (top - bottom)


def bars(axes: Axes, start: np.ndarray, end: np.ndarray, length: np.ndarray, across: bool = False) -> None:
    """Bars from zero with a round end, and a gap where they would touch. `across`: from left to right."""
    along, up = (abs(length) for length in points(axes)[:: -1 if across else 1])  # an axis can go down
    there = np.flatnonzero(np.nan_to_num(length))
    start, end, length = (np.asarray(values, float)[there] for values in (start, end, length))
    thick = (end - start) * along
    gap = np.minimum(1.5, 0.2 * thick) / along / 2
    start, end = start + gap, end - gap
    sign, height = np.sign(length), np.maximum(np.abs(length), HAIR / up)  # even one object among thousands is seen
    corner = np.minimum(np.minimum(3, 0.3 * thick), height * up)
    side, top = corner / along, sign * (height - corner / up)
    height = sign * height
    zero = np.zeros(len(there))
    outline = [(start, zero), (start, top), (start, height), (start + side, height), (end - side, height)]
    outline += [(end, height), (end, top), (end, zero), (start, zero)]
    corners = np.array([pair[::-1] if across else pair for pair in outline]).transpose(2, 0, 1)  # bar, corner, x and y
    kinds = [Path.MOVETO, Path.LINETO, Path.CURVE3, Path.CURVE3, Path.LINETO, Path.CURVE3, Path.CURVE3, Path.LINETO]
    kinds += [Path.CLOSEPOLY]
    shape = Path(corners.reshape(-1, 2), kinds * len(there))
    axes.add_patch(PathPatch(shape, facecolor=BLUE, linewidth=0))


def headings(charts: Sequence[Axes], names: Sequence[str], abouts: Sequence[str], room: float) -> None:
    """The name of each small chart and a few words about it, in so many points."""
    longest = max(map(long, abouts), default=0)
    for axes, name, about in zip(charts, shortened(names, room - longest - 6), abouts, strict=False):
        text = axes.set_title(name)
        axes.annotate(about, (1, 0), xycoords=text, xytext=(6, 0), textcoords="offset points", color=SOFT, va="bottom")


def shortened(names: Sequence[str], room: float) -> list[str]:
    """Names of files are often long. If they need more points than there are, they lose what they have in common.

    What is still too long loses its middle. The table has the whole names.
    """
    most = max(6, int(room / long("n")))
    if len(names) > 1 and max(map(len, names)) > most:
        start, end = _common(names), _common([name[::-1] for name in names])
        cut = [name[start : len(name) - end] for name in names]
        names = cut if all(cut) else names
    keep = most * 3 // 5
    return [name if len(name) <= most else f"{name[:keep]}…{name[keep + 1 - most :]}" for name in names]


def _common(names: Sequence[str]) -> int:
    """How many letters all of them begin with, without a part of a word."""
    same = len(list(takewhile(lambda letters: len(set(letters)) == 1, zip(*names, strict=False))))
    while same and names[0][same - 1].isalnum():
        same -= 1
    return same


def nothing(axes: Axes, alone: bool = True) -> None:
    """Say so, instead of an axis with made-up numbers. A small chart keeps the axes that it shares with others."""
    axes.text(0.5, 0.5, "No values", color=SOFT, ha="center", va="center", transform=axes.transAxes)
    if alone:
        axes.set(xticks=[], yticks=[])


def long(text: str) -> float:
    """About how many points a text needs."""
    return 5 * len(text)
