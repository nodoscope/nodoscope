"""Download a file once, continue after an interruption, and accept only the expected content.

A server learns which file is wanted, and not which program wants it.
"""

from __future__ import annotations

import hashlib
import http.client
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from nodoscope.errors import Trouble

CHUNK = 2**20
PAUSE = 2  # seconds, after the line was broken


class DownloadError(Trouble):
    pass


def fetch(
    url: str,
    path: Path,
    sha256: str,
    size: int,
    progress: Callable[[int], None] = lambda done: None,
    timeout: float = 30,
) -> Path:
    """`progress` gets the number of bytes that are there. The file has its final name only if its hash is right.

    If the line breaks, it goes on by itself, as long as every try brings something.
    """
    if path.is_file() and _hash(path) == sha256:
        progress(size)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    have = part.stat().st_size if part.is_file() else 0
    if have > size:
        have = 0
    while have < size:
        before, problem = have, None
        try:
            have = _go_on(url, part, have, size, progress, timeout)
        except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
            problem, have = error, part.stat().st_size if part.is_file() else 0
        if have <= before:
            if problem is None:
                raise DownloadError(f"The download of {url} stopped early.", "Try again. It goes on where it stopped.")
            raise DownloadError(
                f"Couldn't download {url}: {getattr(problem, 'reason', None) or problem}.",
                "Check the internet connection and try again. It goes on where it stopped.",
            ) from None
        if have < size:
            time.sleep(PAUSE)
    if have > size or _hash(part) != sha256:
        part.unlink()
        raise DownloadError(
            f"{url} doesn't have the expected content, so it was deleted.",
            "The file on the server may have changed. Please report it.",
        )
    part.replace(path)
    return path


def _go_on(url: str, part: Path, have: int, size: int, progress: Callable[[int], None], timeout: float) -> int:
    """Until the end, or until the line breaks. Returns how many bytes are there."""
    headers = {"Range": f"bytes={have}-"} if have else {}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as answer:  # noqa: S310
        if answer.status != 206:  # the server starts from the beginning
            have = 0
        with part.open("ab" if have else "wb") as stream:
            progress(have)
            while chunk := answer.read(CHUNK):
                stream.write(chunk)
                have += len(chunk)
                if have > size:
                    break
                progress(have)
    return have


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
