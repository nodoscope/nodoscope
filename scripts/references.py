"""Write the references that reports and methods texts can show, from the DOIs in the nodes, model cards and samples.

    uv run python scripts/references.py            # asks doi.org for those that are missing
    uv run python scripts/references.py --check    # exit 1 if one is missing or isn't needed any more

The texts are in packages/nodoscope/src/nodoscope/engine/references.json. Look at them after a change. What a publisher
has registered can be wrong, and then the right text belongs into BY_HAND.
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "packages" / "nodoscope" / "src" / "nodoscope"
OWN = ROOT / "training" / "cards"  # of the models that come with the zip for labs, because they have no address yet
TARGET = SOURCE / "engine" / "references.json"
STYLE = "text/x-bibliography; style=apa; locale=en-US"
BY_HAND = {
    "10.13031/2013.27838": "Woebbecke, D. M., Meyer, G. E., Von Bargen, K., & Mortensen, D. A. (1995). Color Indices "
    "for Weed Identification Under Various Soil, Residue, and Lighting Conditions. Transactions of the ASAE, 38(1), "
    "259–269.",
    "10.1101/2021.04.27.441631": "David, E., Daubige, G., Joudelat, F., Burger, P., Comar, A., de Solan, B., & Baret, "
    "F. (2021). Plant detection and counting from high-resolution RGB images acquired from UAVs: comparison between "
    "deep-learning and handcrafted methods with application to maize, sugar beet, and sunflower. bioRxiv.",
    "10.2307/2532051": "Lin, L. I.-K. (1989). A Concordance Correlation Coefficient to Evaluate Reproducibility. "
    "Biometrics, 45(1), 255–268.",
    "https://github.com/OpenDroneMap/ODM": "OpenDroneMap Authors. ODM: A command line toolkit to generate maps, point "
    "clouds, 3D models and DEMs from drone, balloon or kite images.",
}


def needed() -> list[str]:
    """Every DOI, or address of a page, that a node, a model or a sample wants to have cited."""
    nodes = json.loads((SOURCE / "core_nodes" / "nodes.json").read_text(encoding="utf-8"))["nodes"]
    texts = [each for node in nodes for each in node.get("cite", [])]
    others = [*SOURCE.glob("models/*.json"), *SOURCE.glob("samples/*/sample.json"), SOURCE / "engine/samples.py"]
    for path in [*others, *OWN.glob("*.json")]:
        texts += re.findall(r"10\.\d{4,9}/[^\s\"'\],]+", path.read_text(encoding="utf-8"))
    return sorted({text.rpartition("] ")[2] for text in texts}, key=str.casefold)


def fetch(doi: str) -> str:
    if doi in BY_HAND:
        return BY_HAND[doi]
    wanted = urllib.request.Request(f"https://doi.org/{quote(doi)}", headers={"Accept": STYLE})
    with urllib.request.urlopen(wanted, timeout=60) as answer:  # noqa: S310
        text = html.unescape(re.sub(r"<[^>]+>", "", answer.read().decode("utf-8")))
    text = " ".join(text.replace("&Amp;", "&").replace("\u2010", "-").split())
    return re.sub(r"( Portico\.)?( ?https?://(dx\.)?doi\.org/\S+)?$", "", text)  # the link is added when it is shown


def main() -> int:
    known = json.loads(TARGET.read_text(encoding="utf-8")) if TARGET.exists() else {}
    wanted = needed()
    if "--check" in sys.argv:
        for doi in sorted(set(wanted) ^ set(known)):
            print(f"{doi} {'is missing' if doi in wanted else 'is not cited any more'}")
        return int(set(wanted) != set(known))
    for doi in wanted:
        if doi not in known:
            known[doi] = fetch(doi)
            print(f"{doi}\n    {known[doi]}")
    text = json.dumps({doi: known[doi] for doi in wanted}, indent=2, ensure_ascii=False)
    TARGET.write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
