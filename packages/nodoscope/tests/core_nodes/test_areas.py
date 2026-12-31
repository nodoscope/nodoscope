"""Connected areas, compared with scikit-image, which needs the whole image in memory."""

from __future__ import annotations

import threading
import time
from contextlib import closing
from pathlib import Path

import numpy as np
import pytest
import tifffile
from skimage.measure import label

from nodoscope.core_nodes import _areas
from nodoscope.core_nodes._areas import Areas, areas_of_classes, in_threads, windows
from nodoscope_sdk import Context, Image, Labels
from nodoscope_sdk.context import Cancelled


@pytest.mark.parametrize("corners", [True, False])
@pytest.mark.parametrize("size", [5, 16, 1000])
def test_like_the_whole_image_at_once(size: int, corners: bool, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    random = np.random.default_rng(size + corners)
    for _ in range(40):
        shape = random.integers(1, 60, 2)
        colours = random.choice([2, 2, 4])  # a mask, or several colours of which equal ones belong together
        pixels = random.integers(0, colours, shape) * (random.random(shape) < random.choice([0.4, 0.7, 1.0]))
        raster = Labels(pixels)
        context = Context(tmp_path, send=lambda *_, **__: None)
        areas = Areas(context, raster, Labels.read, corners=corners)
        expected = label(pixels, connectivity=2 if corners else 1, background=0)
        found = np.zeros(shape, int)
        for (left, top, width, height), numbers in areas:
            found[top : top + height, left : left + width] = numbers
        np.testing.assert_array_equal(found, expected)
        assert areas.count == expected.max()
        edge = {*expected[0], *expected[-1], *expected[:, 0], *expected[:, -1]} - {0}
        assert set(np.flatnonzero(areas.at_edge)) == edge


@pytest.mark.parametrize("size", [5, 1000])
def test_areas_of_classes_are_numbered_class_by_class(size: int, call, monkeypatch) -> None:
    monkeypatch.setattr(_areas, "SIZE", size)
    random = np.random.default_rng(size)
    for _ in range(20):
        pixels = np.kron(random.integers(0, 4, random.integers(1, 12, 2)), np.ones((3, 2))).astype("uint8")
        found = call(areas_of_classes, Labels(pixels, name="a.tif"), ["crop", "weed", "soil", "stone"])
        assert found.classes == ("crop", "weed", "soil", "stone") and found.name == "a.tif"
        np.testing.assert_array_equal(found.class_of(found.read()), pixels)
        before = 0
        for number, (_, count) in enumerate(found.info.classes, start=1):
            own = label(pixels == number, connectivity=2)
            np.testing.assert_array_equal(found.read() * (pixels == number), own + before * (own > 0))
            assert count == own.max()
            before += count
        assert found.info.objects == before
        backwards = call(lambda ctx, of: Areas(ctx, of, Labels.read), Labels(pixels))
        backwards.sort(-np.arange(backwards.count + 1))
        numbers = backwards.labels().read()
        np.testing.assert_array_equal(numbers, np.where(pixels, backwards.count + 1 - label(pixels, connectivity=2), 0))
        edge = {*numbers[0], *numbers[-1], *numbers[:, 0], *numbers[:, -1]} - {0}
        assert set(np.flatnonzero(backwards.at_edge)) == edge
        one = call(areas_of_classes, Labels(pixels > 1), ["plant"])
        np.testing.assert_array_equal(one.read(), label(pixels > 1, connectivity=2))
        assert one.info.classes == (("plant", one.info.objects),)


class TestThreads:
    """Windows of an image are read at the same time."""

    @pytest.fixture
    def file(self, tmp_path: Path, monkeypatch) -> Path:
        monkeypatch.setattr(_areas, "SIZE", 32)
        file = tmp_path / "large.tif"
        tifffile.imwrite(file, np.arange(200 * 300, dtype="uint16").reshape(200, 300), tile=(32, 32))
        return file

    def quiet(self, folder: Path, cancelled=lambda: False) -> Context:
        return Context(folder, threads=4, send=lambda *_, **__: None, cancelled=cancelled)

    def moves(self, file: Path) -> None:
        """Windows does that only if no program has the file open."""
        file.rename(file.with_name("moved.tif"))

    def test_results_come_in_order(self, file: Path, tmp_path: Path) -> None:
        with closing(Image.open(file)) as image:
            order, most, busy, lock = windows(image), 0, set(), threading.Lock()

            def work(part: Image, window) -> tuple:
                nonlocal most
                with lock:
                    busy.add(window)
                    most = max(most, len(busy))
                time.sleep(0.002 * (window[0] % 3))  # the first ones aren't always the first to be ready
                with lock:
                    busy.discard(window)
                return window, part.read(window)[0, 0]

            found = list(in_threads(self.quiet(tmp_path), image, work))
            assert [window for window, _ in found] == order and len(order) == 70
            assert [first for _, first in found] == [top * 300 + left for left, top, _, _ in order]
            assert 2 <= most <= 4
            some = list(in_threads(self.quiet(tmp_path), image, work, over=order[5:7]))
            assert some == found[5:7]
        self.moves(file)

    def test_a_mistake_reaches_the_node(self, file: Path, tmp_path: Path) -> None:
        def work(part: Image, window) -> None:
            part.read(window)
            if window[0] == 64:
                raise ZeroDivisionError

        with closing(Image.open(file)) as image, pytest.raises(ZeroDivisionError):
            list(in_threads(self.quiet(tmp_path), image, work))
        self.moves(file)

    def test_the_user_can_stop_it(self, file: Path, tmp_path: Path) -> None:
        done = []
        context = self.quiet(tmp_path, cancelled=lambda: len(done) >= 3)
        with closing(Image.open(file)) as image, pytest.raises(Cancelled):
            for each in in_threads(context, image, Image.read):
                done.append(each)
        assert len(done) == 3
        self.moves(file)


def test_colours_of_64_bits(tmp_path) -> None:
    """Three channels of 16 bits make one number. Two that differ only in the highest bits are different colours."""
    pixels = np.array([[1, 1 + 2**62, 0, 2**63 + 5, 2**63 + 5]], "uint64")
    context = Context(tmp_path, send=lambda *_, **__: None)
    areas = Areas(context, Labels(np.ones((1, 5), "uint8")), lambda *_: pixels)
    ((_, numbers),) = areas
    assert numbers.tolist() == [[1, 2, 0, 3, 3]]


def test_large_images_are_written_in_parts(monkeypatch, call) -> None:
    monkeypatch.setattr(_areas, "SIZE", 700)
    pixels = np.zeros((1500, 1800), "uint8")
    pixels[100:1400, 300:1700] = 1
    pixels[200:1300, 400:1600] = 0
    pixels[600:700, 600:900] = 1
    raster = Labels(pixels)
    found = call(lambda ctx: Areas(ctx, raster, Labels.read).labels())
    assert found.dtype == "uint8" and found.path.is_file() and found.info.objects == 2
    np.testing.assert_array_equal(found.read(), label(pixels, connectivity=2))
