from __future__ import annotations

import http.server
import threading
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from tests import nodeodm
from tests.nodeodm import NodeODM, flight, photo, printed

from nodoscope.core_nodes import stitch_photos as module
from nodoscope.core_nodes.stitch_photos import stitch_photos
from nodoscope_sdk import Cancelled, Collection, File, Image, NodeError, PixelSize
from nodoscope_sdk.context import Program


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "PAUSE", 0.001)


@pytest.fixture
def service(call) -> Iterator[NodeODM]:
    with NodeODM() as service:
        call.program = Program(address=service.address)
        yield service


def test_photos_become_a_map_with_its_place(call, service, tmp_path) -> None:
    photos = flight(tmp_path / "flight")
    image = call(stitch_photos, photos, size=2.5)
    assert (image.name, image.width, image.height, image.info.band_names) == (
        "map.tif",
        40,
        30,
        ("red", "green", "blue"),
    )
    assert image.info.crs == "EPSG:32630" and str(image.pixel_size) == "2 cm"
    assert image.masked and image.info.valid_pixels == 40 * 30 - 5 * 10
    assert call.said == [("info", "Stitched by OpenDroneMap 3.6.2.")]
    assert not service.tasks  # nothing is left there, and only the map here
    assert [path.name for path in (tmp_path / "task 1").iterdir()] == ["map.tif"]


class Busy(list[str]):
    """What the stand-in was asked. While it answers one question, somebody else always asks another one."""

    def append(self, path: str) -> None:
        super().append(path)
        super().append("/info")


def test_the_stand_in_can_answer_two_at_once(call, service, tmp_path) -> None:
    """The editor asks whether OpenDroneMap is there, whenever it likes. Once, a task got the answer to that."""
    service.asked = Busy()
    assert call(stitch_photos, flight(tmp_path / "flight")).name == "map.tif"


def test_it_gets_the_files_of_the_camera_and_the_settings(call, service, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(module, "_forget", lambda *_: None)
    photos = flight(tmp_path / "flight")
    call(stitch_photos, photos, more="--rolling-shutter --feature-quality ultra, max-concurrency=4")
    (task,) = service.tasks.values()
    assert task.files == {
        f"DJI_000{n}.JPG": (tmp_path / "flight" / f"DJI_000{n}.JPG").read_bytes() for n in range(1, 5)
    }
    assert task.options == {
        "fast-orthophoto": True,
        "skip-3dmodel": True,
        "skip-report": True,
        "optimize-disk-space": True,
        "orthophoto-resolution": 0.1,  # as fine as the photos
        "rolling-shutter": True,
        "feature-quality": "ultra",
        "max-concurrency": "4",
    }
    call(stitch_photos, photos, method="exact", size=4)
    assert len(service.tasks) == 2  # other settings, so it is another task
    options = [*service.tasks.values()][1].options
    assert options["fast-orthophoto"] is False and options["orthophoto-resolution"] == 4


def test_it_says_what_is_going_on(call, service, tmp_path, monkeypatch) -> None:
    texts: list[str] = []
    monkeypatch.setattr(call, "hear", lambda kind, /, **values: texts.append(values["text"]))
    service.lines = 1  # each time somebody asks
    call(stitch_photos, flight(tmp_path / "flight"))
    seen = [*dict.fromkeys(texts)]
    assert seen[:3] == [
        "Reading the photos",
        "Giving the photos to OpenDroneMap",
        "Waiting for other tasks of OpenDroneMap",
    ]
    assert "Packing the map" in seen and "Fetching the map" in seen


def follow(said, lines: list[str]) -> list[tuple[str, float]]:
    """What the user sees after each line, and how far it is in %."""
    seen: list[tuple[str, float]] = []
    for line in lines:
        said.add([line])
        if not seen or said.text != seen[-1][0]:
            seen.append((said.text, round(said.percent, 1)))
    return seen


def test_the_steps_of_a_whole_flight() -> None:
    photos = ["a.JPG", "b.JPG", "c.JPG", "d.JPG"]
    assert follow(module._Said("fast", 4, ""), printed(photos)) == [
        ("Getting ready", 0),
        ("Reading the photos", 1),
        ("Looking for details in the photos", 2),
        *[
            (f"Looking for details in the photos: {n} of 4", pytest.approx(2 + 15 * n / 4, abs=0.1))
            for n in range(1, 5)
        ],
        ("Comparing pairs of photos", 17),
        *[(f"Comparing pairs of photos: {n} of 3", pytest.approx(17 + 11 * n / 3, abs=0.1)) for n in (1, 2, 3)],
        ("Finding out where each photo was taken", 28),
        *[(f"Finding out where each photo was taken: {n} of 4", 28 + 8 * n) for n in range(1, 5)],
        ("Straightening the photos", 60),
        *[(f"Straightening the photos: {n} of 4", pytest.approx(60 + 13 * n / 4, abs=0.1)) for n in range(1, 5)],
        ("Building the surface", 73),
        ("Laying the photos on the surface", 74),
        ("Finding the place on the ground", 92),
        ("Measuring how high everything is", 92),
        ("Drawing the map", 92),
        ("Packing the map", 99),
    ]
    exact = dict(follow(module._Said("exact", 4, ""), printed(photos)))
    assert (exact["Straightening the photos"], exact["Building the surface"], exact["Packing the map"]) == (28, 67, 99)


def test_the_steps_of_a_flight_in_groups() -> None:
    """Each group goes through the same steps, but the bar never goes back."""
    seen = follow(module._Said("fast", 6, ""), printed([f"{n}.JPG" for n in range(6)], groups=2))
    percent = [here for _, here in seen]
    assert percent == sorted(percent) and len(set(seen)) == len(seen)
    found = dict(seen)
    begin = "Finding out where each photo was taken"
    assert found["Comparing pairs of photos: 5 of 5"] == 28 and begin not in found
    assert found[f"Group 1 of 2: {begin[0].lower()}{begin[1:]}"] == 28
    assert found[f"Group 2 of 2: {begin[0].lower()}{begin[1:]}"] == 44  # it began with 28, and ends with 60
    assert found["Group 1 of 2: straightening the photos: 3 of 3"] == pytest.approx(60 + 33 / 2 * 13 / 40, abs=0.1)
    assert found["Group 2 of 2: straightening the photos"] == pytest.approx(60 + 33 / 2, abs=0.1)
    assert seen[-1] == ("Joining the groups", 93)


def test_a_step_that_says_nothing_goes_by_the_time(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    said = module._Said("fast", 4, "")
    now[0] = 740
    said.add(["[INFO]    Running mvs_texturing stage"])  # 74 % took 740 seconds
    now[0] = 830
    assert said.percent == pytest.approx(83)
    now[0] = 5000
    assert said.percent == pytest.approx(74 + 0.9 * 18)  # it is slower than usual, but it isn't ready


def test_the_next_run_takes_over_what_an_earlier_one_has_started(call, service, tmp_path, monkeypatch) -> None:
    photos = flight(tmp_path / "flight")
    monkeypatch.setattr(module, "_wait", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))  # the computer goes off
    with pytest.raises(KeyboardInterrupt):
        call(stitch_photos, photos)
    monkeypatch.undo()
    monkeypatch.setattr(module, "PAUSE", 0.001)
    service.asked.clear()
    assert call(stitch_photos, photos).width == 40
    assert "/task/new/upload" not in service.asked


def test_photos_from_an_interrupted_run_are_not_used_twice(call, service, tmp_path, monkeypatch) -> None:
    photos = flight(tmp_path / "flight")
    begin, add = module.Service.begin, module.Service.add

    def breaks(self, task, name, file, size) -> None:
        if name == "DJI_0003.JPG":
            raise KeyboardInterrupt
        add(self, task, name, file, size)

    monkeypatch.setattr(module.Service, "add", breaks)
    with pytest.raises(KeyboardInterrupt):
        call(stitch_photos, photos)
    assert [len(task.files) for task in service.tasks.values()] == [2]
    monkeypatch.setattr(module.Service, "add", add)
    kept: list[int] = []
    monkeypatch.setattr(module.Service, "begin", lambda self, *values: begin(self, *values))
    monkeypatch.setattr(module, "_bring", lambda *_: kept.extend(len(task.files) for task in service.tasks.values()))
    call(stitch_photos, photos)
    assert kept == [4]


@pytest.mark.parametrize("when", ["/task/new/upload", "/task/info"])
def test_stop_ends_the_task_as_well(call, service, tmp_path, monkeypatch, when: str) -> None:
    def cancelled() -> bool:
        return service.asked.count(when) >= 2

    monkeypatch.setattr(
        "nodoscope_sdk.Context.check", lambda self: (_ for _ in ()).throw(Cancelled) if cancelled() else None
    )
    with pytest.raises(Cancelled):
        call(stitch_photos, flight(tmp_path / "flight"))
    assert not service.tasks


def test_a_short_silence_does_not_matter(call, service, tmp_path, monkeypatch) -> None:
    state = module.Service.state

    def hides(self, task, line=0):
        if service.asked.count("/task/info") == 3:
            service.hidden = 2
        return state(self, task, line)

    monkeypatch.setattr(module.Service, "state", hides)
    assert call(stitch_photos, flight(tmp_path / "flight")).width == 40
    monkeypatch.setattr(module, "LOST", -1)
    service.asked.clear()
    with pytest.raises(NodeError, match="doesn't answer any more") as error:
        call(stitch_photos, flight(tmp_path / "flight"))
    assert "isn't lost" in error.value.hint and len(service.tasks) == 1


def test_photos_without_overlap(call, service, tmp_path) -> None:
    service.wrong = nodeodm.FAILS
    with pytest.raises(NodeError, match="can't make a map of these photos") as error:
        call(stitch_photos, flight(tmp_path / "flight"))
    assert "enough overlap." in error.value.hint and "will now exit" not in error.value.hint
    assert "Found 2905 points" in error.value.details
    assert not service.tasks  # the next run begins anew


def test_too_little_memory(call, service, tmp_path) -> None:
    service.wrong = "[ERROR]   Whoops! You ran out of memory! Add more RAM to your computer, if you're using docker"
    with pytest.raises(NodeError, match="needs more memory than there is") as error:
        call(stitch_photos, flight(tmp_path / "flight"))
    assert "Give Docker more memory" in error.value.hint
    service.wrong, service.why = "/code/run.sh: line 9:   539 Killed     python3 $RUNPATH/run.py", "Not enough memory"
    with pytest.raises(NodeError, match="needs more memory than there is"):
        call(stitch_photos, flight(tmp_path / "flight"))


def test_a_full_disk(call, service, tmp_path) -> None:
    service.wrong = "OSError: [Errno 28] No space left on device"
    with pytest.raises(NodeError, match="The disk is full"):
        call(stitch_photos, flight(tmp_path / "flight"))


def options(service: NodeODM) -> dict:
    """Those of the last task."""
    return [*service.tasks.values()][-1].options


def test_photos_are_stitched_in_groups_if_the_memory_is_small(call, service, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(module, "_forget", lambda *_: None)
    photos = flight(tmp_path / "flight", 45)
    call(stitch_photos, photos)
    assert options(service)["max-concurrency"] == 8 and "split" not in options(service) and not call.warnings
    service.memory = 300_000  # for 6 processes with 25 bytes for each of 1,200 pixels, and 290,000 are for the map
    call(stitch_photos, photos)
    found = options(service)
    assert (found["max-concurrency"], found["split"], call.warnings[0][:52]) == (
        6, 21, "The photos are stitched in groups of about 21, becau",
    )  # fmt: skip
    assert found["split-overlap"] == pytest.approx(4 * 3.09, abs=0.1)  # metres to the eighth photo, along one line
    assert len(service.tasks) == 2
    call(stitch_photos, photos, group=45)  # the user wants to try all at once, which is what the first task did
    assert len(service.tasks) == 2 and not call.warnings


def test_the_user_chooses_the_groups(call, service, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(module, "_forget", lambda *_: None)
    call(stitch_photos, flight(tmp_path / "flight", 21), group=20, more="--split-overlap 50")
    assert (options(service)["split"], options(service)["split-overlap"]) == (20, "50") and not call.warnings
    with pytest.raises(NodeError, match="Only photos that say where they were taken"):
        call(stitch_photos, flight(tmp_path / "nowhere", 21, place=False), group=20)


def test_nobody_is_there(call, tmp_path, monkeypatch) -> None:
    photos = flight(tmp_path / "flight")
    call.program = Program(address="http://127.0.0.1:9", missing="It isn't there.", hint="Click on Start.")
    with pytest.raises(NodeError, match=r"^It isn't there\. It makes the map\.$") as error:
        call(stitch_photos, photos)
    assert error.value.hint == "Click on Start."
    call.program = Program(address="https://127.0.0.1:19?token=secret")
    with pytest.raises(NodeError, match=r"doesn't answer at https://127\.0\.0\.1:19\. It makes the map"):
        call(stitch_photos, photos)
    call.program = None  # without the app
    monkeypatch.setattr(module, "USUAL", "http://127.0.0.1:9")
    with pytest.raises(NodeError, match=r"doesn't answer at http://127\.0\.0\.1:9\."):
        call(stitch_photos, photos)


def test_another_program_uses_its_place(call, tmp_path) -> None:
    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>Something else</html>")

        def log_message(self, *_: object) -> None:
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Page) as server:
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        call.program = Program(address=f"http://127.0.0.1:{server.server_port}")
        with pytest.raises(NodeError, match="Another program answers"):
            call(stitch_photos, flight(tmp_path / "flight"))
        server.shutdown()


def test_a_service_with_a_password(call, service, tmp_path) -> None:
    service.token = "secret"  # noqa: S105
    with pytest.raises(NodeError, match="Invalid authentication token") as error:
        call(stitch_photos, flight(tmp_path / "flight"))
    assert "secret" not in str(error.value)
    call.program = Program(address=f"{service.address}?token=secret")
    assert call(stitch_photos, flight(tmp_path / "flight")).width == 40


@pytest.mark.parametrize(
    ("more", "message", "hint"),
    [
        ("--rolling-shuter", 'no setting "rolling-shuter"', "Do you mean rolling-shutter?"),
        ("--zebra 3", 'no setting "zebra"', "docs.opendronemap.org"),
        ("--feature-quality", '"feature-quality" of OpenDroneMap needs a value', ""),
        ("--feature-quality best", "feature-quality: Invalid value best", ""),
        ("--feature-quality 'ultra", "can't be read", ""),
        (
            "--split 2 --sm-cluster http://example.org",
            'don\'t use "sm-cluster"',
            "set NODOSCOPE_NODEODM to its address",
        ),
        ("--boundary //example.org/field.json", 'can\'t be the value of "boundary"', "no files, addresses or JSON"),
        # OpenDroneMap would hand these to a shell
        ("""--primary-band '["&calc&"]'""", 'be the value of "primary-band"', ""),
        ("--primary-band '{$(id)}'", 'be the value of "primary-band"', ""),
        ("""--min-num-features='9" & calc & "'""", 'be the value of "min-num-features"', ""),
    ],
)
def test_wrong_settings(call, service, tmp_path, more: str, message: str, hint: str) -> None:
    with pytest.raises(NodeError, match=message) as error:
        call(stitch_photos, flight(tmp_path / "flight"), more=more)
    assert hint in error.value.hint


def test_settings_with_text(call, service, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(module, "_forget", lambda *_: None)
    call(stitch_photos, flight(tmp_path / "flight"), more="--primary-band NIR")
    (task,) = service.tasks.values()
    assert task.options["primary-band"] == "NIR"


def test_few_photos_are_left_out(call, service, tmp_path) -> None:
    service.left_out = 1
    call(stitch_photos, flight(tmp_path / "small"))
    assert call.warnings == [
        "1 photo has no part in the map, such as DJI_0001.JPG. So a part of the field may be missing."
    ]
    call(stitch_photos, flight(tmp_path / "large", 20))
    assert not call.warnings and ("info", "1 photo has no part in the map, such as DJI_0001.JPG.") in call.said


def test_photos_without_a_position(call, service, tmp_path) -> None:
    """OpenDroneMap says then that a pixel has 10 cm, and that the map is on the equator. Both is invented."""
    photos = flight(tmp_path / "flight", place=False)
    image = call(stitch_photos, photos)
    assert "no place on the ground, and no scale" in call.warnings[0]
    assert (image.pixel_size, image.info.crs, image.info.transform) == (None, None, None) and image.width == 40
    with pytest.raises(NodeError, match="nobody knows how large a pixel is") as error:
        call(stitch_photos, photos, size=2)
    assert "ground control points" in error.value.hint and not service.tasks


def test_some_photos_without_a_position(call, service, tmp_path) -> None:
    photos = flight(tmp_path / "flight")
    path = nodeodm.photo(tmp_path / "flight" / "DJI_0002.JPG", 2, place=False)
    image = call(stitch_photos, Collection({**photos, "DJI_0002": Image.open(path)}))
    assert call.warnings == ["1 photo has no position, such as DJI_0002.JPG."] and image.info.crs == "EPSG:32630"


def test_photos_that_can_not_be_stitched(call, service, tmp_path) -> None:
    photos = flight(tmp_path / "flight")
    with pytest.raises(NodeError, match="2 photos are not enough"):
        call(stitch_photos, Collection({name: photos[name] for name in [*photos][:2]}))
    for channels in (3, 7):  # Pillow can't open the second one
        changed = Image(np.zeros((30, 40, channels), "uint8"), name="DJI_0009.JPG")
        changed.save(tmp_path, f"changed_{channels}")
        with pytest.raises(NodeError, match=r"DJI_0009\.JPG isn't the file of a camera any more") as error:
            call(stitch_photos, Collection({**photos, "z": changed}))
        assert "Connect Load images directly" in error.value.hint
    assert not service.asked


def finished(name: str = "field.tif") -> Image:
    place = (0.05, 0, 341300, 0, -0.05, 4589900)
    size = PixelSize.of(5, "cm")
    return Image(np.ones((30, 40, 3), "uint8"), name=name, pixel_size=size, crs="EPSG:32630", transform=place)


def test_a_finished_map_goes_through(call, tmp_path) -> None:
    """So the same workflow works for photos and for a map, and without OpenDroneMap."""
    call.program = Program(address="http://127.0.0.1:9", missing="It isn't there.")
    image = finished()
    assert call(stitch_photos, Collection({"field": image}), size=2) is image
    assert call.said == [
        ("info", "field.tif is a finished map, so there was nothing to stitch. It keeps its pixels of 5 cm.")
    ]
    call(stitch_photos, Collection({"field": image}), points(tmp_path, POINTS))
    assert call.warnings == ["The ground control points weren't used, because field.tif is a finished map."]


def test_only_photos_can_be_stitched(call, service, tmp_path) -> None:
    photos = flight(tmp_path / "flight")
    for images in ({"june": finished("june.tif"), "july": finished()}, {**photos, "june": finished("june.tif")}):
        with pytest.raises(NodeError, match=r"june\.tif is a finished map\. Only photos can be stitched\.") as error:
            call(stitch_photos, Collection(images))
        assert '"Bypass" in the menu of this node' in error.value.hint
    alone = Image(np.ones((30, 40, 3), "uint8"), name="screenshot.png")
    with pytest.raises(NodeError, match="1 photo is not enough for a map") as error:
        call(stitch_photos, Collection({"a": alone}))
    assert "A finished map works as well if its file says where it is" in error.value.hint
    assert not service.asked


# --- ground control points ---


POINTS = """EPSG:32630
# x y height column row photo point
341346.1 4589824.2 780.5 10 12 DJI_0001.JPG corner 1
341346.1 4589824.2 780.5 20 14 dji_0002.jpg corner 1
341380.4\t4589830.0\t781\t5\t6\tDJI_0003.JPG
341399 4589811 779 5 6 DJI_0004.JPG
341399 4589811 779 5 6 DJI_0999.JPG
"""


def points(folder: Path, text: str) -> File:
    path = folder / "gcp_list.txt"
    path.write_text(text, encoding="utf-8")
    return File(path)


def test_ground_control_points(call, service, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(module, "_forget", lambda *_: None)
    photos = flight(tmp_path / "flight", place=False)
    call(stitch_photos, photos, points(tmp_path, POINTS))
    (task,) = service.tasks.values()
    assert task.files["gcp_list.txt"].decode().splitlines() == [
        "EPSG:32630",
        "341346.1\t4589824.2\t780.5\t10\t12\tDJI_0001.JPG\tcorner\t1",
        "341346.1\t4589824.2\t780.5\t20\t14\tDJI_0002.JPG\tcorner\t1",
        "341380.4\t4589830.0\t781\t5\t6\tDJI_0003.JPG",
        "341399\t4589811\t779\t5\t6\tDJI_0004.JPG",
    ]
    assert not call.warnings  # the points say where everything is


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "doesn't begin with a projection"),
        (POINTS.partition("\n")[2].partition("\n")[2], "doesn't begin with a projection"),
        ("EPSG:32630\n341346.1 4589824.2 780.5 10 DJI_0001.JPG\n", "Line 2 of gcp_list.txt isn't"),
        (POINTS.replace("DJI_0003", "DJI_0888"), "has 2 points on these photos, but 3 are needed.*DJI_0888"),
    ],
)
def test_wrong_ground_control_points(call, service, tmp_path, text: str, message: str) -> None:
    with pytest.raises(NodeError, match=message):
        call(stitch_photos, flight(tmp_path / "flight"), points(tmp_path, text))


def test_photos_from_two_folders_with_the_same_names(call, service, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(module, "_forget", lambda *_: None)
    paths = [photo(tmp_path / name / f"photo é {n}.JPG", n) for name in ("one", "two") for n in (1, 2)]
    photos = Collection({f"{path.parent.name}/{path.stem}": Image.open(path) for path in paths})
    call(stitch_photos, photos)
    (task,) = service.tasks.values()
    assert [*task.files] == ["one_photo___1_0.JPG", "one_photo___2_1.JPG", "two_photo___1_2.JPG", "two_photo___2_3.JPG"]
    text = POINTS.replace("DJI_0001.JPG", "photo_é_1.JPG")
    with pytest.raises(NodeError, match="there are 2 photos with this name"):
        call(stitch_photos, photos, points(tmp_path, text))
