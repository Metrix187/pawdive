# SPDX-License-Identifier: Apache-2.0
"""cheap "did the screen meaningfully change" check.

frames get box-downscaled to a small grey grid and compared. the cursor isn't
in our captures and the overlay's rectangle is masked, so neither can fake a
change. costs well under a millisecond per frame at 1080p.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from pawdive.perception.capture import Frame
from pawdive.platform.windows import Rect


@dataclass(frozen=True)
class Change:
    changed: bool
    fraction: float              # share of grid cells that moved
    bbox: Rect | None            # screen-space box around what moved
    cost_ms: float


def _small(frame: Frame, grid: tuple[int, int]) -> np.ndarray:
    h, w = frame.bgra.shape[:2]
    gw, gh = min(grid[0], w), min(grid[1], h)
    sx, sy = max(1, w // gw), max(1, h // gh)
    # stride-sample the green channel. not a true box filter but stable, and 50x cheaper
    return frame.bgra[: gh * sy: sy, : gw * sx: sx, 1].astype(np.int16)


class ChangeDetector:
    def __init__(self, grid: tuple[int, int] = (192, 108), threshold: float = 0.004, pixel_delta: int = 12):
        self.grid, self.threshold, self.pixel_delta = grid, threshold, pixel_delta
        self._prev: np.ndarray | None = None
        self._prev_region: Rect | None = None
        self.mask_rects: list[Rect] = []     # screen rects to ignore (our own overlay)

    def reset(self) -> None:
        self._prev = None
        self._prev_region = None

    def feed(self, frame: Frame) -> Change:
        t0 = time.perf_counter()
        cur = _small(frame, self.grid)
        prev, self._prev = self._prev, cur
        region_changed = self._prev_region != frame.region
        self._prev_region = frame.region
        if prev is None or region_changed or prev.shape != cur.shape:
            return Change(True, 1.0, frame.region, (time.perf_counter() - t0) * 1000)
        diff = np.abs(cur - prev) > self.pixel_delta
        gh, gw = cur.shape
        sx, sy = frame.region.width / gw, frame.region.height / gh
        for m in self.mask_rects:
            hit = m.intersect(frame.region)
            if hit:
                x0 = int((hit.left - frame.region.left) / sx)
                y0 = int((hit.top - frame.region.top) / sy)
                x1 = int(np.ceil((hit.right - frame.region.left) / sx))
                y1 = int(np.ceil((hit.bottom - frame.region.top) / sy))
                diff[y0:y1, x0:x1] = False
        frac = float(diff.mean())
        bbox = None
        if frac > 0:
            ys, xs = np.nonzero(diff)
            bbox = Rect(frame.region.left + int(xs.min() * sx), frame.region.top + int(ys.min() * sy),
                        frame.region.left + int((xs.max() + 1) * sx), frame.region.top + int((ys.max() + 1) * sy))
        return Change(frac >= self.threshold, frac, bbox, (time.perf_counter() - t0) * 1000)


def region_changed(a: Frame, b: Frame, area: Rect, pixel_delta: int = 10, min_pixels: int = 12) -> bool:
    """full-resolution compare of one screen area between two frames. used to
    verify 'did my click do anything right there'."""
    if a.region != b.region:
        return True
    hit = area.intersect(a.region)
    if not hit:
        return False
    x0, y0 = hit.left - a.region.left, hit.top - a.region.top
    x1, y1 = hit.right - a.region.left, hit.bottom - a.region.top
    d = np.abs(a.bgra[y0:y1, x0:x1, :3].astype(np.int16) - b.bgra[y0:y1, x0:x1, :3].astype(np.int16)).max(axis=2)
    return int((d > pixel_delta).sum()) >= min_pixels
