"""The film of the README: which picture is there at which time. frontend/e2e/film.ts takes the pictures."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image


def moments(**at: float) -> list[dict]:
    return [{"at": time, "file": f"{name}.png"} for name, time in at.items()]


def test_a_picture_stays_until_there_is_another_one(
    script: Callable[[str], ModuleType], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    for name, high, shade in (("one", 32, 0), ("two", 32, 120), ("three", 32, 250), ("a", 8, 60), ("b", 8, 200)):
        Image.new("RGB", (64, high), (shade, shade, shade)).save(tmp_path / f"{name}.png")
    first = {"frames": moments(one=0, two=0.5), "texts": moments(a=0, b=1), "seconds": 2}
    second = {"frames": moments(three=0.3), "texts": moments(a=0), "seconds": 1}
    (tmp_path / "film.json").write_text(json.dumps({"scenes": [first, second]}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["film.py", str(tmp_path), str(tmp_path / "film.webp")])
    script("film").main()
    assert capsys.readouterr().out.startswith("film.webp: 64 x 40, 4 pictures, 5.0 s, ")

    # New pictures come 15 times in a second, so the second one comes at 0.53 s and not at 0.5
    expected = [(533, 0, 60), (467, 120, 60), (1000, 120, 200), (1000 + 2000, 250, 60)]
    with Image.open(tmp_path / "film.webp") as film:
        assert film.n_frames == len(expected)
        for number, (time, above, below) in enumerate(expected):
            film.seek(number)
            film.load()
            picture = film.convert("L")
            assert film.info["duration"] == time
            assert abs(picture.getpixel((5, 5)) - above) < 6 and abs(picture.getpixel((5, 36)) - below) < 6
