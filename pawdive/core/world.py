# SPDX-License-Identifier: Apache-2.0
"""world state: what PawDive currently believes about the one window it was
allowed to look at. immutable snapshots with ids, so every proposal can say
exactly which observation it was made from and get refused when that's old.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, replace

from pawdive.perception.capture import CaptureLoop, Frame, grab_region
from pawdive.perception.change import Change, ChangeDetector
from pawdive.perception.uia import Uia, UiaSnapshot
from pawdive.platform import windows as W
from pawdive.platform.windows import Rect, WindowInfo


@dataclass(frozen=True)
class WindowPin:
    """the identity the user approved for this session. hwnd alone isn't enough
    (handles get recycled), so pid + process start time ride along."""
    hwnd: int
    pid: int
    tid: int
    create_time: int
    exe: str
    title: str
    mode: str                   # "fixture" or "app"
    trusted_fixture: bool = False

    @staticmethod
    def from_hwnd(hwnd: int, mode: str, trusted_fixture: bool = False) -> "WindowPin":
        wi = W.window_info(hwnd)
        if wi is None:
            raise ValueError("no such window")
        return WindowPin(wi.hwnd, wi.pid, wi.tid, wi.create_time, wi.exe, wi.title, mode, trusted_fixture)

    def matches(self, wi: WindowInfo | None) -> bool:
        return bool(wi and wi.hwnd == self.hwnd and wi.pid == self.pid and wi.create_time == self.create_time)

    @property
    def exe_name(self) -> str:
        return os.path.basename(self.exe).lower()


@dataclass(frozen=True)
class WorldState:
    observation_id: int
    generation: int
    t_ns: int
    window: WindowInfo | None
    foreground: int
    popups: tuple
    screen: tuple            # primary monitor size, physical px
    monitors: int
    scale: float             # physical px per logical px for the pinned window
    uia: UiaSnapshot | None
    frame: Frame | None

    def permitted_rects(self) -> list[Rect]:
        """where pointer actions may land: the pinned client area plus its live popups, on the primary monitor."""
        if self.window is None:
            return []
        screen = Rect(0, 0, self.screen[0], self.screen[1])
        out = []
        for r in [self.window.client] + [wi.rect for wi in (W.window_info(h) for h in self.popups) if wi]:
            hit = r.intersect(screen)
            if hit:
                out.append(hit)
        return out

    def age_ms(self) -> float:
        return (time.perf_counter_ns() - self.t_ns) / 1e6


class Perception:
    """owns the capture loop and change detector. generation goes up every time
    the pinned region meaningfully changes; waiters block on that instead of sleeping."""

    def __init__(self, fps: float, grid: tuple, threshold: float):
        self.capture = CaptureLoop(fps)
        self.detector = ChangeDetector(grid, threshold)
        self.generation = 0
        self._cond = threading.Condition()
        self._pump: threading.Thread | None = None
        self._run = threading.Event()
        self.change_costs_ms: list[float] = []      # bench reads these
        self.frame_times_ns: list[int] = []
        self.last_change: Change | None = None

    @property
    def active(self) -> bool:
        return self.capture.active

    def start(self, region: Rect) -> None:
        self.detector.reset()
        self.capture.start(region)
        if not (self._pump and self._pump.is_alive()):
            self._run.set()
            self._pump = threading.Thread(target=self._loop, name="pawdive-change", daemon=True)
            self._pump.start()

    def stop(self) -> None:
        """no sampling after this returns, and the retained frame is dropped."""
        self._run.clear()
        self.capture.stop()
        p = self._pump
        if p and p.is_alive() and p is not threading.current_thread():
            p.join(1.5)
        self._pump = None
        self.detector.reset()
        with self._cond:
            self._cond.notify_all()

    def _loop(self) -> None:
        last = 0
        while self._run.is_set():
            f = self.capture.wait_newer(last, 0.5)
            if f is None:
                continue
            last = f.frame_id
            ch = self.detector.feed(f)
            if len(self.change_costs_ms) < 200000:
                self.change_costs_ms.append(ch.cost_ms)
                self.frame_times_ns.append(f.t_ns)
            if ch.changed:
                with self._cond:
                    self.generation += 1
                    self.last_change = ch
                    self._cond.notify_all()

    def wait_change(self, since_generation: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        with self._cond:
            while self.generation <= since_generation:
                left = deadline - time.monotonic()
                if left <= 0 or not self._run.is_set():
                    return self.generation > since_generation
                self._cond.wait(left)
            return True


class Observer:
    def __init__(self, pin: WindowPin, uia: Uia, perception: Perception):
        self.pin, self.uia, self.perception = pin, uia, perception
        self._page: tuple[Rect, Rect] | None = None     # (window's client area, page area) from the last look

    def window(self) -> WindowInfo | None:
        wi = W.window_info(self.pin.hwnd)
        return wi if self.pin.matches(wi) else None

    def popups(self, wi: WindowInfo) -> tuple:
        return tuple(h for h in W.top_level_windows(self.pin.pid) if W.is_transient_popup(h, wi))

    def observe(self, want_frame: bool = True, want_uia: bool = True, also: tuple[str, ...] = ()) -> WorldState:
        wi = self.window()
        popups = self.popups(wi) if wi else ()
        snap = None
        if wi and want_uia:
            snap = self.uia.snapshot([wi.hwnd, *popups], also=also)
            if snap.page is not None:
                self._page = (wi.client, snap.page)
        if wi and self._page and self._page[0] == wi.client:
            # in a browser "the window" is the page. the tabs, the address bar and the close button are the user's,
            # so nothing in there is looked at, pointed at or pressed
            wi = replace(wi, client=self._page[1])
        obs_id = snap.observation_id if snap else self.uia.next_observation_id()
        frame = None
        if wi and want_frame and not wi.minimized:
            screen = Rect(0, 0, *W.primary_screen_size())
            region = wi.client.intersect(screen)
            if region:
                if self.perception.active:
                    self.perception.capture.set_region(region)
                    cur = self.perception.capture.latest()
                    # take a frame captured after this call started, so it can't predate the last action
                    frame = self.perception.capture.wait_newer(cur.frame_id if cur else 0, 0.6)
                    if frame is not None and frame.region != region:
                        frame = self.perception.capture.wait_newer(frame.frame_id, 0.6)
                if frame is None:
                    frame = grab_region(region)
        return WorldState(
            observation_id=obs_id, generation=self.perception.generation, t_ns=time.perf_counter_ns(),
            window=wi, foreground=W.foreground_hwnd(), popups=popups, screen=W.primary_screen_size(),
            monitors=W.monitor_count(), scale=(wi.dpi / 96.0) if wi else 1.0, uia=snap, frame=frame)
