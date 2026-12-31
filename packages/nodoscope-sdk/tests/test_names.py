"""File names that work on every system, and units in the names of columns."""

from __future__ import annotations

import pytest

from nodoscope_sdk.files import LONGEST, plain_name
from nodoscope_sdk.units import unit_of


@pytest.mark.parametrize(
    ("name", "plain"),
    [
        ("Größe in µm.csv", "Größe in µm.csv"),
        ("plot A/photo 1.csv", "plot A_photo 1.csv"),
        ("../../up.csv", ".._.._up.csv"),
        ('a<b>:"c|d?*.png', "a_b___c_d__.png"),
        ("con.txt", "_con.txt"),
        ("COM1", "_COM1"),
        ("console.txt", "console.txt"),
        (" ends with a dot. ", "ends with a dot"),
    ],
)
def test_a_file_name_is_possible_on_every_system(name: str, plain: str) -> None:
    assert plain_name(name) == plain


def test_long_names_are_cut_but_stay_different() -> None:
    first, second = (plain_name("x" * 300 + f"{number}.csv") for number in (1, 2))
    assert first != second
    assert len(first) == len(second) == LONGEST and first.endswith(".csv")


@pytest.mark.parametrize("name", ["", " ", "..", "///"])
def test_a_name_without_letters_is_a_mistake(name: str) -> None:
    with pytest.raises(ValueError, match="can't be a file name"):
        plain_name(name)


@pytest.mark.parametrize(
    ("column", "unit"),
    [
        ("area_um2", "um2"),
        ("mean_area_px", "px"),
        ("density_per_mm2", "per_mm2"),
        ("density_per_ha", "per_ha"),
        ("cover_pct", "pct"),
        ("count", None),
        ("um2", None),
        ("mean_red", None),
    ],
)
def test_the_unit_is_the_end_of_the_name(column: str, unit: str | None) -> None:
    assert unit_of(column) == unit
