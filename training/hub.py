"""Put together what belongs to a model on Hugging Face: its file, card and page, and what its licence wants.

    uv run python training/hub.py young-crops             # or deepforest-tree
    uvx --from huggingface-hub hf upload nodoscope/young-crops .cache/hub/young-crops

The first command makes the folder `.cache/hub/<model>` from `.cache/exports/<model>` and `cards/`. The second one makes
it public. Then the card gets the address of the file, with the commit in it, so that it always means this file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).parents[1]
CARDS, CACHE = ROOT / "training" / "cards", ROOT / ".cache"
KNOWN = ROOT / "packages" / "nodoscope" / "src" / "nodoscope" / "models"
APACHE = "Apache-2.0.txt"


def card_of(name: str) -> Path:
    """The card of a model that everybody can download is part of the package."""
    known = KNOWN / f"{name}.json"
    return known if known.is_file() else CARDS / f"{name}.json"


def texts(name: str) -> dict[str, str]:
    """All but the model itself. The card doesn't say where the file is: it lies next to it."""
    card = json.loads(card_of(name).read_text(encoding="utf-8"))
    card["file"].pop("url", None)
    rights = (CARDS / f"{name}.txt").read_text(encoding="utf-8")
    apache = {"LICENSE": (CARDS / APACHE).read_text(encoding="utf-8"), "NOTICE": rights.replace(APACHE, "LICENSE")}
    return {
        "README.md": (CARDS / f"{name}.md").read_text(encoding="utf-8"),
        f"{name}.json": json.dumps(card, indent=2, ensure_ascii=False) + "\n",
        **(apache if card["licence"] == "Apache-2.0" else {"LICENSE": rights}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("model", choices=sorted(path.stem for path in CARDS.glob("*.md")))
    name = parser.parse_args().model
    file, out = CACHE / "exports" / name / f"{name}.onnx", CACHE / "hub" / name
    about = json.loads(card_of(name).read_text(encoding="utf-8"))["file"]
    if hashlib.sha256(file.read_bytes()).hexdigest() != about["sha256"]:
        raise SystemExit(f"{file} isn't the file on the card.")
    out.mkdir(parents=True, exist_ok=True)
    for title, text in texts(name).items():
        (out / title).write_text(text, encoding="utf-8", newline="\n")
    shutil.copyfile(file, out / file.name)
    if strange := {path.name for path in out.iterdir()} - {*texts(name), file.name}:
        raise SystemExit(f"{out} also has {', '.join(sorted(strange))}. Everything in it would become public.")
    print(out)


if __name__ == "__main__":
    main()
