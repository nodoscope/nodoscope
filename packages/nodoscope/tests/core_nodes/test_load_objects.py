"""Objects that people marked, in the files of many programs. The same objects have to come out of all of them."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import numpy as np
import pyogrio
import pytest
import shapely
from affine import Affine

from nodoscope.core_nodes.compare_objects import compare_objects
from nodoscope.core_nodes.export_objects import export_objects
from nodoscope.core_nodes.export_table import export_table
from nodoscope.core_nodes.load_objects import load_objects
from nodoscope_sdk import Collection, File, Image, NodeError, PixelSize

WIDTH, HEIGHT = 200, 100
#: Left, top, right, bottom and class, on each of two photos. Nothing is on the third one
MARKED = {
    "photo_1": [(10, 20, 50, 60, "cow"), (100, 5, 130, 45, "sheep")],
    "photo_2": [(0, 0, 200, 100, "cow")],
    "photo_3": [],
}
NAMES = ["cow", "sheep"]


def photo(name: str, width: int = WIDTH, height: int = HEIGHT, **more: Any) -> Image:
    return Image(np.zeros((height, width, 3), "uint8"), name=name, **more)


PHOTOS = Collection({name: photo(f"{name}.jpg") for name in MARKED})


def files(*paths: Path) -> Collection[File]:
    return Collection({path.stem: File(path) for path in sorted(paths)})


def write(path: Path, content: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return path


def coco(folder: Path, marked: dict = MARKED, size: tuple = (WIDTH, HEIGHT), **more: Any) -> dict[str, Any]:
    things = [
        {
            "id": number,
            "image_id": at,
            "category_id": NAMES.index(kind) + 1,
            "bbox": [left, top, right - left, bottom - top],
        }
        for number, (at, (left, top, right, bottom, kind)) in enumerate(
            ((at, box) for at, boxes in enumerate(marked.values()) for box in boxes), 1
        )
    ]
    return {
        "images": [
            {"id": at, "file_name": f"train/{name}.jpg", "width": size[0], "height": size[1]}
            for at, name in enumerate(marked)
        ],
        "categories": [{"id": number, "name": name} for number, name in enumerate(NAMES, 1)],
        "annotations": [thing | more for thing in things],
    }


def as_coco(folder: Path) -> list[Path]:
    return [write(folder / "labels.json", coco(folder))]


def as_yolo(folder: Path) -> list[Path]:
    paths = [write(folder / "classes.txt", "\n".join(NAMES))]
    for name, boxes in MARKED.items():
        lines = [
            f"{NAMES.index(kind)} {(left + right) / 2 / WIDTH} {(top + bottom) / 2 / HEIGHT} {(right - left) / WIDTH} "
            f"{(bottom - top) / HEIGHT}"
            for left, top, right, bottom, kind in boxes
        ]
        paths.append(write(folder / f"{name}.txt", "\n".join(lines)))
    return paths


def as_voc(folder: Path) -> list[Path]:
    box = "<xmin>{0}</xmin><ymin>{1}</ymin><xmax>{2}</xmax><ymax>{3}</ymax>"
    thing = f"<object><name>{{4}}</name><bndbox>{box}</bndbox></object>"
    size = f"<size><width>{WIDTH}</width><height>{HEIGHT}</height><depth>3</depth></size>"
    return [
        # Whoever renames a photo later forgets what is written inside.
        write(
            folder / f"{name}.xml",
            f"<annotation><filename>a.jpg</filename>{size}{''.join(thing.format(*one) for one in boxes)}</annotation>",
        )
        for name, boxes in MARKED.items()
    ]


def as_labelme(folder: Path) -> list[Path]:
    return [
        write(
            folder / f"{name}.json",
            {
                "shapes": [
                    {"label": kind, "points": [[right, top], [left, bottom]], "shape_type": "rectangle"}
                    for left, top, right, bottom, kind in boxes
                ],
                "imagePath": f"..\\photos\\{name}.jpg",
                "imageWidth": WIDTH,
                "imageHeight": HEIGHT,
            },
        )
        for name, boxes in MARKED.items()
    ]


def as_table(folder: Path) -> list[Path]:
    """As DeepForest wants it. A row of zeros says that there is nothing."""
    rows = [(f"{name}.jpg", *box) for name, boxes in MARKED.items() for box in boxes or [(0, 0, 0, 0, "")]]
    path = folder / "boxes.csv"
    with path.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows([("image_path", "xmin", "ymin", "xmax", "ymax", "label"), *rows])
    return [path]


@pytest.mark.parametrize("kind", [as_coco, as_yolo, as_voc, as_labelme, as_table])
def test_the_same_from_every_program(kind, tmp_path, call) -> None:
    found = call(load_objects, PHOTOS, files(*kind(tmp_path)))
    assert list(found) == list(MARKED) and not call.said
    for name, boxes in MARKED.items():
        rows = found[name].table.to_pylist()
        assert [(row["left"], row["top"], row["right"], row["bottom"], row["class"]) for row in rows] == [
            (*map(pytest.approx, box[:4]), box[4]) for box in boxes
        ]
        assert "shape" not in found[name] and "area_px" not in found[name]  # nobody knows more than the boxes
    row = found["photo_1"].table.to_pylist()[1]
    names = ("object", "x", "y", "box_width_px", "box_height_px")
    assert [row[name] for name in names] == pytest.approx([2, 115, 25, 30, 40])


@pytest.mark.parametrize("kind", ["xlsx", "csv"])
def test_what_nodoscope_wrote_itself(tmp_path, call, kind) -> None:
    found = call(load_objects, PHOTOS, files(*as_coco(tmp_path)))
    table = call(export_table, found, kind=kind)
    again = call(load_objects, PHOTOS, Collection({"objects": table}))
    # Nobody can see in a table with objects that there was a photo without any.
    assert list(again) == ["photo_1", "photo_2"] and "photo_3" in call.said[0][1]
    shapes = {name: call(export_objects, found[name], key=name) for name in again}
    for other in (again, call(load_objects, PHOTOS, Collection(shapes))):
        for name in again:
            for column in ("left", "top", "right", "bottom", "class", "box_width_px"):
                assert other[name][column].tolist() == found[name][column].tolist()


def test_outlines(tmp_path, call) -> None:
    """The triangle is half of its box. A crowd is one area around many things, so it is no object."""
    content = coco(tmp_path, {"photo_1": [(0, 0, 40, 40, "cow"), (50, 0, 60, 10, "cow"), (0, 50, 200, 100, "sheep")]})
    first, second, crowd = content["annotations"]
    first["segmentation"] = [[0, 0, 40, 0, 0, 40]]
    second["segmentation"] = [[50, 0, 54, 0, 54, 10, 50, 10], [56, 0, 60, 0, 60, 10, 56, 10]]  # behind a post
    crowd |= {"iscrowd": 1, "segmentation": {"counts": [1, 2], "size": [HEIGHT, WIDTH]}}
    image = Collection({"photo_1": photo("photo_1.jpg", pixel_size=PixelSize.of(2, "cm"))})
    objects = call(load_objects, image, files(write(tmp_path / "all.json", content)))["photo_1"]
    assert objects["area_cm2"].tolist() == [800 * 4, 80 * 4] and objects["box_width_cm"].tolist() == [80, 20]
    assert objects["x"].tolist() == pytest.approx([40 / 3, 55])
    assert call.said == [("info", "Left out: 1 mark that is a line, or an area around many objects at once.")]
    metres = call(load_objects, image, files(tmp_path / "all.json"), unit="m")["photo_1"]
    assert metres["area_m2"].tolist() == pytest.approx([0.32, 0.032])

    lines = "0 0 0 0.2 0 0 0.4\n0 0.25 0 0.3 0 0.3 0.1 0.25 0.1"  # in YOLO, an outline has more than two points
    objects = call(load_objects, PHOTOS, files(write(tmp_path / "photo_1.txt", lines)), classes=" calf , ewe")[
        "photo_1"
    ]
    assert objects["area_px"].tolist() == [800, 100] and set(objects["class"]) == {"calf"}
    shapes = [
        {"label": "cow", "points": [[0, 0], [40, 0], [0, 40]]},
        {"label": "a", "points": [[0, 0], [1, 1]], "shape_type": "line"},
    ]
    shapes += [{"label": "cow", "points": [[50, 50], [50, 60]], "shape_type": "circle"}]
    path = write(tmp_path / "x.json", {"shapes": shapes, "imagePath": "photo_1.jpg"})
    objects = call(load_objects, PHOTOS, files(path))["photo_1"]
    assert objects["area_px"].tolist() == pytest.approx([800, 100 * np.pi], rel=0.01)
    assert objects["box_height_px"].tolist() == [40, 20] and "1 mark that is a line" in call.said[-1][1]


def test_names(tmp_path, call) -> None:
    """What programs make of the name of a photo: folders, several endings, and additions of their own."""
    images = Collection({"DJI_0014_806.JPG": photo("DJI_0014_806.JPG.tif"), "7": photo("7.png")})
    one = {"DJI_0014_806.JPG.tif": MARKED["photo_1"]}
    content = coco(tmp_path, one)
    content["images"][0]["file_name"] = "DJI_0014_806.JPG.tif"
    path = write(tmp_path / "DJI_0014_806.JPG.tif_annotations.json", content)
    found = call(load_objects, images, files(path))
    assert list(found) == ["DJI_0014_806.JPG"] and len(found["DJI_0014_806.JPG"]) == 2
    assert call.said == [("info", "No file says what is on 7, so nothing is loaded there.")]
    content["images"][0]["file_name"] = "C:\\flight 3\\dji-14-806.jpg"
    assert list(call(load_objects, images, files(write(path, content)))) == ["DJI_0014_806.JPG"]

    twice = Collection({"north/1": photo("1.jpg"), "south/1": photo("1.jpg")})
    table = write(tmp_path / "boxes.csv", "file,x,y,w,h\nflight/south/1.jpg,1,2,3,4\n")
    found = call(load_objects, twice, files(table))
    assert list(found) == ["south/1"] and found["south/1"]["right"].tolist() == [4] and "class" not in found["south/1"]
    table = write(tmp_path / "boxes.csv", "file,x,y,w,h\n1.jpg,1,2,3,4\n")
    with pytest.raises(NodeError, match=r"Several images are called 1.jpg"):
        call(load_objects, twice, files(table))


def test_nobody_guesses(tmp_path, call) -> None:
    table = write(tmp_path / "boxes.csv", "left,top,right,bottom\n1,2,3,4\n")
    with pytest.raises(NodeError, match="No file says what is on photo_1") as error:
        call(load_objects, Collection({"photo_1": photo("photo_1.jpg")}), files(table))
    assert "boxes.csv" in error.value.hint
    path = write(tmp_path / "photo_1.csv", "left,top,right,bottom\n1,2,3,4\n")
    assert len(call(load_objects, PHOTOS, files(path))["photo_1"]) == 1
    with pytest.raises(NodeError, match=r"photo_1 is in more than one file: labels.json and photo_1.csv"):
        call(load_objects, PHOTOS, files(path, *as_coco(tmp_path)))
    with pytest.raises(NodeError, match="names of the classes"):
        call(load_objects, PHOTOS, files(write(tmp_path / "classes.txt", "cow")))
    path = write(tmp_path / "photo_2.txt", "1 0.5 0.5 0.1 0.1 0.75")
    objects = call(load_objects, PHOTOS, files(path))["photo_2"]
    assert objects["class"].tolist() == ["class 1"] and objects["score"].tolist() == [0.75]
    (tmp_path / "obj.names").write_bytes("blé\nmaïs\n".encode("cp1252"))
    assert call(load_objects, PHOTOS, files(path, tmp_path / "obj.names"))["photo_2"]["class"].tolist() == ["maïs"]


def test_copies_of_another_size(tmp_path, call) -> None:
    small = coco(tmp_path, {"photo_1": [(5, 10, 25, 30, "cow")]}, (WIDTH / 2, HEIGHT / 2))
    path = write(tmp_path / "a.json", small)
    objects = call(load_objects, PHOTOS, files(path))["photo_1"]
    assert [objects[side][0] for side in ("left", "top", "right", "bottom")] == [10, 20, 50, 60]
    assert "copy of another size" in call.said[-1][1]
    small["images"][0]["height"] = 90
    with pytest.raises(NodeError, match=r"photo_1.jpg has 200 x 100 pixels, but .* 100 x 90"):
        call(load_objects, PHOTOS, files(write(path, small)))
    table = write(tmp_path / "photo_1.csv", "left,top,right,bottom\n1,2,3,4\n250,10,260,20\n")
    call(load_objects, PHOTOS, files(table))
    assert call.warnings == ["Some objects are beyond the edge of photo_1.jpg. Were they marked on this image?"]


def test_only_some_classes(tmp_path, call) -> None:
    path = files(*as_coco(tmp_path))
    found = call(load_objects, PHOTOS, path, kinds="Sheep, goat")
    assert {name: len(objects) for name, objects in found.items()} == {"photo_1": 1, "photo_2": 0, "photo_3": 0}
    assert call.warnings == ["Nothing is marked as goat. The files hold cow, sheep."]
    assert found["photo_2"].names == found["photo_1"].names  # so that tables of all images fit together


def test_points(tmp_path, call) -> None:
    table = write(tmp_path / "plants.csv", "Photo;X;Y;Species\nphoto_1.JPG;12,5;30;maize\nphoto_1.JPG;0;0;weed\n")
    objects = call(load_objects, PHOTOS, files(table))["photo_1"]
    assert objects.names == ["object", "x", "y", "class", "shape"] and objects["x"].tolist() == [12.5, 0]
    assert shapely.get_type_id(objects.shapes).tolist() == [0, 0]
    shapes = [{"label": "leaf", "points": [[0, 0], [9, 9]], "shape_type": "rectangle"}]
    shapes += [{"label": "stem", "points": [[5, 5]], "shape_type": "point"}]
    path = write(tmp_path / "photo_2.json", {"shapes": shapes, "imagePath": "photo_2.jpg"})
    with pytest.raises(NodeError, match="only points"):
        call(load_objects, PHOTOS, files(path))
    assert len(call(load_objects, PHOTOS, files(path), kinds="stem")["photo_2"]) == 1


PLACE = Affine(0.05, 0, 500000, 0, -0.05, 4600000)


def test_a_map_file_for_two_maps(tmp_path, call) -> None:
    """Two parts of a flight side by side. A tree on the border belongs to one of them."""
    parts = {
        "west": PLACE,
        "east": PLACE @ Affine.translation(WIDTH, 0),
        "north": PLACE @ Affine.translation(0, -HEIGHT),
    }
    maps = Collection(
        {name: photo(f"{name}.tif", crs="EPSG:32630", transform=tuple(place)[:6]) for name, place in parts.items()}
    )
    trees = [shapely.box(10, 10, 30, 30), shapely.box(190, 40, 204, 60), shapely.Point(300, 50).buffer(10)]
    ground = shapely.transform(np.array(trees), lambda xy: np.column_stack(PLACE @ (xy[:, 0], xy[:, 1])))
    for ending, points in (("gpkg", False), ("geojson", False), ("gpkg", True)):
        path = tmp_path / f"trees {points}.{ending}"
        there = shapely.centroid(ground) if points else ground
        if points:
            there = [shapely.MultiPoint([there[0], there[1]]), there[2]]
        about = [np.array(values[: len(there)], object) for values in (["oak", "elm", "oak"], ["a", "b", "c"])]
        pyogrio.raw.write(
            path, geometry=shapely.to_wkb(np.array(there, object)), field_data=about, fields=["Species", "name"],
            crs="EPSG:32630", geometry_type="Unknown",
        )  # fmt: skip
        found = call(load_objects, maps, files(path))
        assert list(found) == ["west", "east"] and "north" in call.said[-1][1]
        assert found["west"]["x"].tolist() == pytest.approx([20, 197], abs=0.01)
        assert found["east"]["x"].tolist() == pytest.approx([100], abs=0.01)
        assert found["west"]["class"].tolist() == (["oak", "oak"] if points else ["oak", "elm"])
        if ending == "geojson":  # it holds longitude and latitude
            assert found["east"]["area_px"][0] == pytest.approx(shapely.area(trees[2]), rel=0.001)
    # The name of the file decides before its places do.
    with pytest.raises(NodeError, match=r"north.gpkg has 3 objects, but none on north.tif"):
        path.replace(tmp_path / "north.gpkg")
        call(load_objects, maps, files(tmp_path / "north.gpkg"))


def test_other_tables(tmp_path, call) -> None:
    """Boxes in one column as in a well-known set of wheat photos, and shares of the image instead of pixels."""
    box = write(tmp_path / "a.csv", 'image_id,width,height,bbox,source\nphoto_1,200,100,"[10.0, 20, 30, 40.5]",x\n')
    assert call(load_objects, PHOTOS, files(box))["photo_1"]["bottom"].tolist() == [60.5]
    shares = write(tmp_path / "b.csv", "Image,XMin,XMax,YMin,YMax\nphoto_1,0.05,0.25,0.2,0.6\n")
    objects = call(load_objects, PHOTOS, files(shares))["photo_1"]
    assert [objects[side][0] for side in ("left", "top", "right", "bottom")] == pytest.approx([10, 20, 50, 60])
    middle = write(tmp_path / "c.csv", "image,center_x,center_y,width,height,confidence\nphoto_1,30,40,40,40,0.9\n")
    objects = call(load_objects, PHOTOS, files(middle))["photo_1"]
    assert objects["left"].tolist() == [10] and objects["score"].tolist() == [0.9]
    with pytest.raises(NodeError, match=r"d.csv doesn't say where the objects are"):
        call(load_objects, PHOTOS, files(write(tmp_path / "d.csv", "image,plants\nphoto_1,30\n")))


@pytest.mark.parametrize("ending", ["json", "xml", "txt", "csv", "geojson", "gpkg", "names"])
@pytest.mark.parametrize(
    "content", [b"", b"\x00\xff\x10 not a text", b"[1, 2]", b"<a><b/></a>", b'{"images": 3, "annotations": [4]}']
)
def test_damaged_files(ending, content, tmp_path, call) -> None:
    """Whatever is inside, the message says which file it is, or that nothing is marked in it."""
    path = tmp_path / f"photo_1.{ending}"
    path.write_bytes(content)
    if ending == "txt" and not content:
        assert len(call(load_objects, PHOTOS, files(path))["photo_1"]) == 0
        return
    with pytest.raises(NodeError):
        call(load_objects, PHOTOS, files(path))


def test_nothing_without_a_size(tmp_path, call) -> None:
    path = write(tmp_path / "photo_1.csv", "left,top,right,bottom\n1,2,3,4\n5,5,5,9\n")
    assert len(call(load_objects, PHOTOS, files(path))["photo_1"]) == 1
    assert call.warnings == ["Left out: 1 object without an area, perhaps from a wrong click."]


def test_as_ground_truth(tmp_path, call) -> None:
    truth = call(load_objects, PHOTOS, files(*as_voc(tmp_path)))
    _, images, summary = call(compare_objects, truth, truth)[:3]
    assert images["item"].tolist() == list(MARKED) and summary["f1"].tolist() == [1]
