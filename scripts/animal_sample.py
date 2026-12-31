"""Make the sample with animals that is part of the package: twelve test photos of COCO (https://cocodataset.org).

    uv run python scripts/animal_sample.py <folder>

`folder` is where benchmarks/photos.py keeps its files, or an empty one. Downloads 241 MB once for the marks.

Nobody chose the photos because a model does well on them. They are all test photos for which this is true: three or
more things are marked, all of them are animals, no crowd is marked as one area, and everybody may use the photo. COCO
has a list of licences from 2014, in which 16 photos look free. But photographers have changed their minds since then,
so this script asks Flickr. In December 2026, two of them may not be used commercially, and two are gone or don't say
who made them. The files are unchanged, but their new names say what is on them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

from nodoscope.engine.download import fetch
from nodoscope.engine.samples import BUNDLED, DONE

NAME = "animals-12"
SITE = "https://s3.amazonaws.com/images.cocodataset.org"
MARKS = "annotations_trainval2017.zip"
MARKS_HASH, MARKS_SIZE = "113a836d90195ee1f884e704da6304dfaaecff1f023f49b6ca93c4aaae470268", 252907541
FREE = "Attribution License", "CC BY 2.0"  # as COCO and as Flickr call it
LICENCE = "https://creativecommons.org/licenses/by/2.0/"
LETTERS = "123456789abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ"  # of a short address of Flickr
ABOUT = {
    "title": "Twelve photos with 67 animals that people have marked",
    "page": "https://cocodataset.org",
    "licence": "CC BY 2.0 (photos), CC BY 4.0 (marks)",
    "cite": "Lin et al. (2014), Microsoft COCO: Common Objects in Context, https://doi.org/10.1007/978-3-319-10602-1_48",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    fetch(f"{SITE}/annotations/{MARKS}", folder / MARKS, MARKS_HASH, MARKS_SIZE)
    with zipfile.ZipFile(folder / MARKS) as archive:
        coco = json.loads(archive.read("annotations/instances_val2017.json"))

    animals = {each["id"]: each["name"] for each in coco["categories"] if each["supercategory"] == "animal"}
    free = {each["id"] for each in coco["licenses"] if each["name"] == FREE[0]}
    marks: dict[int, list[dict]] = {photo["id"]: [] for photo in coco["images"] if photo["license"] in free}
    for mark in coco["annotations"]:
        marks.get(mark["image_id"], []).append(mark)

    target = BUNDLED / NAME
    (target / "images").mkdir(parents=True, exist_ok=True)
    photos, kept, credits = [], [], {}
    for photo in sorted(coco["images"], key=lambda each: each["id"]):
        own = marks.get(photo["id"], [])
        if len(own) < 3 or any(mark["iscrowd"] or mark["category_id"] not in animals for mark in own):
            continue
        area = Counter()
        for mark in own:
            area[animals[mark["category_id"]]] += mark["area"]
        name = f"{'-and-'.join(f'{kind}s' for kind, _ in area.most_common())}-{photo['id']}.jpg"
        about = ask_flickr(photo["flickr_url"])
        if about.get("license") != FREE[1] or not about.get("author_name"):
            print(f"{name}: left out, {about.get('license') or 'nobody knows its licence'}")
            continue
        (target / "images" / name).write_bytes(get(f"{SITE}/val2017/{photo['file_name']}"))
        credits[name] = {"title": about["title"], "by": about["author_name"], "page": about["web_page"]}
        photos.append({"id": photo["id"], "file_name": name, "width": photo["width"], "height": photo["height"]})
        kept += [plain(mark) for mark in own]
        print(f"{name}: {len(own)} animals, by {about['author_name']}")

    names = [{"id": number, "name": name} for number, name in animals.items()]
    write(target / "marks.json", {"images": photos, "annotations": kept, "categories": names})
    write(target / DONE, ABOUT | {"licence_page": LICENCE, "photos": credits}, indent=2)
    print(f"{len(photos)} photos with {len(kept)} animals")


def ask_flickr(address: str) -> dict[str, str]:
    """What Flickr says about a photo today."""
    number, short = int(re.search(r"/(\d+)_[0-9a-f]+", address)[1]), ""
    while number:
        number, rest = divmod(number, len(LETTERS))
        short = LETTERS[rest] + short
    query = urllib.parse.urlencode({"url": f"https://flic.kr/p/{short}", "format": "json"})
    try:
        return json.loads(get(f"https://www.flickr.com/services/oembed/?{query}"))
    except urllib.error.HTTPError as problem:
        if problem.code != 404:
            raise
        return {}


def get(address: str) -> bytes:
    request = urllib.request.Request(address, headers={"User-Agent": "generic-client/1.0"})  # noqa: S310
    with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
        return answer.read()


def plain(mark: dict) -> dict:
    """Tenths of a pixel are exact enough for outlines that were drawn by hand."""
    outlines = [[round(number, 1) for number in outline] for outline in mark["segmentation"]]
    return {key: mark[key] for key in ("id", "image_id", "category_id", "bbox", "area", "iscrowd")} | {
        "segmentation": outlines
    }


def write(path: Path, content: dict, indent: int | None = None) -> None:
    text = json.dumps(content, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":"))
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
