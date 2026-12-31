"""Pixels without data don't count. Otherwise the edge of a map would become dark, and the objects there with it."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np


def where_data(pixels: np.ndarray, valid: np.ndarray | None) -> np.ndarray | None:
    """Which values hold data? None if all of them do.

    In decimals, a single channel can be missing. In whole numbers there is one answer for all channels.
    """
    if pixels.dtype.kind == "f":
        there = np.isfinite(pixels)
        return None if there.all() else there
    if valid is None or valid.all():
        return None
    return valid if pixels.ndim == 2 else valid[..., None]


def averaged(
    mean: Callable[[np.ndarray], np.ndarray], values: np.ndarray, there: np.ndarray | None
) -> tuple[np.ndarray, np.ndarray | None]:
    """For everything that makes a weighted mean of pixels, such as a blur: those without data have no weight.

    Also gives the share of the weight that was there. None if all of it was.
    """
    if there is None:
        return mean(values), None
    share = mean(there.astype(values.dtype))
    found = mean(np.where(there, values, values.dtype.type(0)))
    if share.ndim < found.ndim:  # OpenCV drops a single channel
        share = share[..., None]
    return np.divide(found, share, out=np.full_like(found, np.nan), where=share > 1e-6), share
