"""Files on a server of which only a part is needed."""

from __future__ import annotations

import io
import urllib.request


class Remote(io.RawIOBase):
    """A file on a server. Only what somebody reads of it is downloaded."""

    def __init__(self, address: str) -> None:
        self._address, self._at, self._size = address, 0, 0
        self._size = int(self._get(0, 0)[1].split("/")[1])

    def _get(self, first: int, last: int) -> tuple[bytes, str]:
        wanted = urllib.request.Request(self._address, headers={"Range": f"bytes={first}-{last}"})  # noqa: S310
        with urllib.request.urlopen(wanted, timeout=60) as answer:  # noqa: S310
            if answer.status != 206:
                raise SystemExit(f"{self._address} can only be downloaded as a whole.")
            return answer.read(), answer.headers["Content-Range"]

    def seekable(self) -> bool:
        return True

    def seek(self, to: int, whence: int = 0) -> int:
        self._at = to + (0, self._at, self._size)[whence]
        return self._at

    def tell(self) -> int:
        return self._at

    def read(self, count: int = -1) -> bytes:
        last = self._size if count < 0 else min(self._size, self._at + count)
        if last <= self._at:
            return b""
        found = self._get(self._at, last - 1)[0]
        self._at = last
        return found
