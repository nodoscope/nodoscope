"""What somebody leaves behind who tries a node outside the app, for example in a notebook."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def after(tmp_path: Path, program: str) -> list[str]:
    """The files that are in the temporary folder of the computer when this program has ended."""
    env = {**os.environ, "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path)}
    head = "import numpy as np\nfrom nodoscope_sdk import Context, File, Image, Labels\n"
    subprocess.run([sys.executable, "-c", head + program], env=env, check=True, timeout=60)
    return sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*"))


def test_a_context_alone_makes_no_folder(tmp_path: Path) -> None:
    assert after(tmp_path, "ctx = Context()\nctx.progress(1, 2)") == []


def test_temporary_files_go_away_with_the_program(tmp_path: Path) -> None:
    program = """
image = Image(np.zeros((40, 50), "uint8"))
with Labels.writer(like=image, dtype="uint16") as out:
    out.write((0, 0), np.ones((40, 50), "uint16"))
assert out.result.read().sum() == 2000  # its file stays open, and Windows can't delete such files
File.new("table.csv").path.write_text("a")
assert Context().folder.is_dir()
"""
    assert after(tmp_path, program) == []


def test_files_of_the_user_stay(tmp_path: Path) -> None:
    program = f"ctx = Context({str(tmp_path / 'mine')!r})\nctx.folder.mkdir()\n(ctx.folder / 'a.txt').write_text('a')"
    assert after(tmp_path, program) == ["mine", "mine/a.txt"]
