# SPDX-License-Identifier: Apache-2.0
"""Dexter-1 on a still picture, for the ScreenSpot run (DECISIONS D43).

dexter doesn't answer "where is it", it drives a mouse while watching the screen. so it gets a pretend
desk: the screenshot is the whole display, the cursor is drawn into every frame wherever the model has
moved it so far, and nothing here ever calls SendInput. where it first presses is its answer.

the session logic is still theirs (vla_client), same as worker.py. the cursor drawn in is the real
windows arrow, the same one their model saw in the fixture runs.

runs inside dexter's own venv. json lines on stdin/stdout.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import io
import json
import sys
import threading
import time

import numpy as np
from PIL import Image

import worker as live                      # the gdi structs and the step tap. nothing in there runs on import
from vla_client.session import EndRule, FixedEndpoint, Phase, ThinSession
from vla_client.screen import MouseCommand, ScreenPoint
from vla_protocol import Platform, Rect

user32, gdi32 = live.user32, live.gdi32
user32.LoadCursorW.restype = wt.HANDLE
user32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
IDC_ARROW = 32512


class StillFrames:
    """their FrameSource, except the 'screen' is a picture we were handed"""

    def __init__(self, desk: "PretendDesk", quality: int = 50):
        self.desk, self.quality = desk, quality
        self.lock = threading.Lock()
        self.image = np.zeros((1080, 1920, 4), np.uint8)       # bgra, like a screen grab
        self.screen = self.mem = self.bmp = None
        self.bits = ctypes.c_void_p()
        self.size = None
        self.grabs = 0
        self.arrow = user32.LoadCursorW(None, IDC_ARROW)
        ii = live.ICONINFO()
        self.hot = (0, 0)
        if user32.GetIconInfo(self.arrow, ctypes.byref(ii)):
            self.hot = (ii.xHotspot, ii.yHotspot)
            for h in (ii.hbmMask, ii.hbmColor):
                if h:
                    gdi32.DeleteObject(h)

    def start(self, display: Rect) -> None:
        with self.lock:
            self.screen = user32.GetDC(None)        # only to make a compatible dc. no pixel is ever read from it
            self.mem = gdi32.CreateCompatibleDC(self.screen)

    def _fit(self, w: int, h: int) -> None:
        if self.size == (w, h):
            return
        hdr = live.BITMAPINFOHEADER(ctypes.sizeof(live.BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.mem, ctypes.byref(hdr), 0, ctypes.byref(bits), None, 0)
        if not bmp:
            raise OSError(f"CreateDIBSection failed for {w}x{h}")
        gdi32.SelectObject(self.mem, bmp)
        if self.bmp:
            gdi32.DeleteObject(self.bmp)
        self.bmp, self.bits, self.size = bmp, bits, (w, h)

    def pixels(self, rect: Rect) -> np.ndarray:
        with self.lock:
            if self.mem is None:
                raise RuntimeError("capture is not started")
            H, W = self.image.shape[:2]
            crop = np.zeros((rect.h, rect.w, 4), np.uint8)      # anything past the picture's edge is black
            x0, y0, x1, y1 = max(0, rect.x), max(0, rect.y), min(W, rect.x + rect.w), min(H, rect.y + rect.h)
            if x1 > x0 and y1 > y0:
                crop[y0 - rect.y:y1 - rect.y, x0 - rect.x:x1 - rect.x] = self.image[y0:y1, x0:x1]
            self._fit(rect.w, rect.h)
            ctypes.memmove(self.bits.value, crop.ctypes.data, crop.nbytes)
            cx, cy = self.desk.pos()
            user32.DrawIconEx(self.mem, cx - rect.x - self.hot[0], cy - rect.y - self.hot[1], self.arrow, 0, 0, 0, None,
                              live.DI_NORMAL)
            buf = (ctypes.c_ubyte * crop.nbytes).from_address(self.bits.value)
            self.grabs += 1
            return np.frombuffer(buf, dtype=np.uint8).reshape(rect.h, rect.w, 4).copy()

    def newest(self, rect: Rect) -> bytes:
        bgra = self.pixels(rect)
        out = io.BytesIO()
        Image.fromarray(bgra[:, :, [2, 1, 0]]).save(out, format="JPEG", quality=self.quality)
        return out.getvalue()

    def check(self) -> None:
        if self.mem is None:
            raise RuntimeError("capture is not started")

    def stop(self) -> None:
        with self.lock:
            if self.bmp:
                gdi32.DeleteObject(self.bmp)
            if self.mem:
                gdi32.DeleteDC(self.mem)
            if self.screen:
                user32.ReleaseDC(None, self.screen)
            self.screen = self.mem = self.bmp = self.size = None

    def restarts(self) -> tuple:
        return ()


class PretendDesk:
    """their Desktop protocol with no desktop behind it. the cursor is two numbers"""

    def __init__(self):
        self.w, self.h = 1920, 1080
        self.x, self.y = 960, 540
        self.left = self.right = False
        self.t0 = 0.0
        self.trace: dict = {}
        self.new_trace()

    def resize(self, w: int, h: int, start: tuple[int, int]) -> None:
        self.w, self.h = w, h
        self.x, self.y = start
        self.left = self.right = False

    def new_trace(self) -> None:
        self.t0 = time.perf_counter()
        self.trace = {"commands": 0, "first_move_ms": None, "presses": [], "scroll_ticks": 0, "path_px": 0.0,
                      "start": [self.x, self.y]}

    def pos(self) -> tuple[int, int]:
        return self.x, self.y

    def display_rects(self) -> tuple[Rect, ...]:
        return (Rect(0, 0, self.w, self.h),)

    def list_windows(self) -> tuple:
        return ()

    def position(self) -> ScreenPoint:
        return ScreenPoint(self.x, self.y)

    def _ms(self) -> float:
        return round((time.perf_counter() - self.t0) * 1000, 1)

    def apply(self, command: MouseCommand) -> None:
        x = min(self.w - 1, max(0, command.position.x))
        y = min(self.h - 1, max(0, command.position.y))
        tr = self.trace
        tr["commands"] += 1
        if (x, y) != (self.x, self.y):
            if tr["first_move_ms"] is None:
                tr["first_move_ms"] = self._ms()
            tr["path_px"] += ((x - self.x) ** 2 + (y - self.y) ** 2) ** 0.5
            self.x, self.y = x, y
        for name, want in (("left", command.left_down), ("right", command.right_down)):
            have = getattr(self, name)
            if want and not have:
                setattr(self, name, True)
                tr["presses"].append({"button": name, "x": x, "y": y, "ms": self._ms()})
            elif have and not want:
                setattr(self, name, False)
                tr["presses"][-1]["up"] = {"x": x, "y": y, "ms": self._ms()}
        if command.scroll_ticks:
            tr["scroll_ticks"] += command.scroll_ticks

    def release_all(self) -> None:
        self.left = self.right = False

    def type_text(self, text: str) -> None:
        raise NotImplementedError("nothing gets typed at a picture")

    def press_keys(self, keys) -> None:
        raise NotImplementedError("nothing gets typed at a picture")


def main() -> None:
    live._listen_to_steps()
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://127.0.0.1:8765/ws")
    ap.add_argument("--open-timeout", type=float, default=600.0)
    args = ap.parse_args()

    desk = PretendDesk()
    frames = StillFrames(desk)
    session = ThinSession(FixedEndpoint(args.url, None), desk, frames, Platform.LINUX, "pawdive-rival-stills")
    out = sys.stdout

    def say(obj: dict) -> None:
        out.write(json.dumps(obj) + "\n")
        out.flush()

    session.open()
    deadline = time.monotonic() + args.open_timeout
    while session.state().phase not in (Phase.READY, Phase.FAILED, Phase.CLOSED) and time.monotonic() < deadline:
        time.sleep(0.05)
    st = session.state()
    say({"ready": st.phase is Phase.READY, "phase": st.phase.name, "detail": st.detail, "model": st.model})
    if st.phase is not Phase.READY:
        session.close()
        return

    shown = None
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            req = json.loads(line)
            if req.get("cmd") == "quit":
                break
            if req.get("cmd") != "item":
                say({"error": f"unknown cmd {req.get('cmd')!r}"})
                continue
            if req["image"] != shown:
                rgb = np.asarray(Image.open(req["image"]).convert("RGB"))
                frames.image = np.ascontiguousarray(np.dstack([rgb[:, :, ::-1], np.full(rgb.shape[:2], 255, np.uint8)]))
                shown = req["image"]
            H, W = frames.image.shape[:2]
            desk.resize(W, H, tuple(req["start"]))
            # the session read its display once, at open. the "display" is whatever picture is up now
            session.display = Rect(0, 0, W, H)
            desk.new_trace()
            live.STEPS.clear()
            g0 = frames.grabs
            t0 = time.perf_counter()
            res: dict = {}
            try:
                ended = session.play_pointer(req["instruction"], Rect(0, 0, W, H), float(req.get("timeout_s", 15.0)),
                                             threading.Event(), EndRule.RELEASE)
                res = {"how": ended.how.value, "seconds": ended.seconds}
            except Exception as e:
                res = {"how": "error", "error": f"{type(e).__name__}: {e}"[:300]}
            finally:
                desk.release_all()
            res["wall_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            link = session.link
            cap = link.viewing.capture if link and link.viewing else None
            res["capture"] = [cap.x, cap.y, cap.w, cap.h] if cap else None
            res["size"] = [W, H]
            res["frames"] = frames.grabs - g0
            res["trace"] = desk.trace
            ms = sorted(s["inference_ms"] for s in live.STEPS)
            res["model_calls"] = len(ms)
            res["model_ms_p50"] = ms[len(ms) // 2] if ms else None
            res["end_pos"] = list(desk.pos())
            say(res)
    finally:
        try:
            session.close()
        except Exception as e:
            live.log("close:", e)


if __name__ == "__main__":
    main()
