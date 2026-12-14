# SPDX-License-Identifier: Apache-2.0
"""screen capture. only runs while a session is armed, keeps exactly one frame
(plus the previous one for diffing) in ram, and never writes pixels to disk.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import mss
import numpy as np

from pawdive.platform.windows import Rect


@dataclass(frozen=True)
class Frame:
    frame_id: int
    t_ns: int
    region: Rect            # where on the screen this came from, physical px
    bgra: np.ndarray        # (h, w, 4) uint8, mss native layout

    @property
    def rgb(self) -> np.ndarray:
        return self.bgra[:, :, 2::-1]


def grab_region(region: Rect, sct: "mss.base.MSSBase | None" = None, frame_id: int = 0) -> Frame:
    """one-shot grab. cursor is not included (mss default), which is what we want."""
    own = sct is None
    sct = sct or mss.MSS()
    try:
        shot = sct.grab({"left": region.left, "top": region.top, "width": region.width, "height": region.height})
        arr = np.frombuffer(shot.raw, dtype=np.uint8).reshape(shot.height, shot.width, 4)
        return Frame(frame_id, time.perf_counter_ns(), region, arr)
    finally:
        if own:
            sct.close()


class CaptureLoop:
    """background grabber with a latest-only slot. consumers never queue up
    behind old frames; if they're slow they just skip some."""

    def __init__(self, fps: float = 15.0):
        self.target_fps = fps
        self._region: Rect | None = None
        self._latest: Frame | None = None
        self._cond = threading.Condition()
        self._run = threading.Event()
        self._thread: threading.Thread | None = None
        self._n = 0
        self.frames_grabbed = 0
        self.last_error: str | None = None

    @property
    def active(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self, region: Rect) -> None:
        if self.active:
            self.set_region(region)
            return
        self._region = region
        self._run.set()
        self._thread = threading.Thread(target=self._loop, name="pawdive-capture", daemon=True)
        self._thread.start()

    def set_region(self, region: Rect) -> None:
        self._region = region

    def stop(self) -> None:
        """stops sampling and drops what we were holding."""
        self._run.clear()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(1.5)
        self._thread = None
        with self._cond:
            self._latest = None
            self._cond.notify_all()

    def _loop(self) -> None:
        period = 1.0 / max(1.0, self.target_fps)
        try:
            with mss.MSS() as sct:
                nxt = time.perf_counter()
                while self._run.is_set():
                    region = self._region
                    if region is not None and region.width > 0 and region.height > 0:
                        try:
                            self._n += 1
                            f = grab_region(region, sct, self._n)
                            self.frames_grabbed += 1
                            with self._cond:
                                self._latest = f
                                self._cond.notify_all()
                        except Exception as e:  # window moved off-screen, display mode change, ...
                            self.last_error = repr(e)
                    nxt += period
                    delay = nxt - time.perf_counter()
                    if delay > 0:
                        time.sleep(delay)
                    else:
                        nxt = time.perf_counter()  # we're behind, don't try to catch up in a burst
        except Exception as e:
            self.last_error = repr(e)

    def latest(self) -> Frame | None:
        return self._latest

    def wait_newer(self, than_id: int, timeout: float) -> Frame | None:
        """block until a frame newer than `than_id` shows up. no polling."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._run.is_set():
                f = self._latest
                if f is not None and f.frame_id > than_id:
                    return f
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                self._cond.wait(left)
        return None
