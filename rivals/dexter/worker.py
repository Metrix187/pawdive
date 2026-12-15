# SPDX-License-Identifier: Apache-2.0
"""windows hands and eyes for Dexter-1, so it can be measured on the same fixture as PawDive.

steelman ship a mac client only. the session logic here is theirs, imported as-is from
vla_client (frame clock, step player, press thresholds, end rules). the two things this file
adds are the bits that are platform work: a GDI screen grab with the cursor drawn in (their
mac capture shows the cursor too) and SendInput for the mouse.

runs inside dexter's own venv, not PawDive's. talks json lines on stdin/stdout so the PawDive
side never has to import any of this.

one deliberate difference from their client: a button press outside the `allow` rect is not
sent. the server may grow the capture past the window it was asked for, and this bench has no
business clicking whatever happens to be next to the fixture. blocked presses are counted.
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

from vla_client import session as vla_session
from vla_client.session import EndRule, FixedEndpoint, Phase, ThinSession
from vla_client.screen import MouseCommand, ScreenPoint
from vla_protocol import Platform, Rect

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

SRCCOPY = 0x00CC0020
DI_NORMAL = 0x0003
CURSOR_SHOWING = 0x0001
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOVE, LDOWN, LUP, RDOWN, RUP, WHEEL, VIRTUALDESK, ABSOLUTE = 0x1, 0x2, 0x4, 0x8, 0x10, 0x800, 0x4000, 0x8000
KEYUP, UNICODE = 0x2, 0x4
EXTRA = 0x44585452  # "DXTR", so these events are tellable from PawDive's own in a trace
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hCursor", wt.HANDLE), ("ptScreenPos", wt.POINT)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD), ("hbmMask", wt.HBITMAP),
                ("hbmColor", wt.HBITMAP)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


user32.GetDC.restype = wt.HDC
user32.GetDC.argtypes = [wt.HWND]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC, ctypes.c_int,
                         ctypes.c_int, wt.DWORD]
gdi32.DeleteDC.argtypes = [wt.HDC]
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.DrawIconEx.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, wt.HANDLE, ctypes.c_int, ctypes.c_int, wt.UINT,
                              wt.HANDLE, wt.UINT]
user32.GetIconInfo.argtypes = [wt.HANDLE, ctypes.POINTER(ICONINFO)]
user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT


def log(*a) -> None:
    print(*a, file=sys.stderr, flush=True)


class GdiFrames:
    """their FrameSource, done with BitBlt. one dib section, reused while the size stays put."""

    def __init__(self, quality: int = 50):
        self.quality = quality          # same as their client's JPEG_QUALITY
        self.lock = threading.Lock()
        self.screen = None
        self.mem = None
        self.bmp = None
        self.bits = ctypes.c_void_p()
        self.size = None
        self.grabs = 0
        self.grab_ms = 0.0

    def start(self, display: Rect) -> None:
        with self.lock:
            self.screen = user32.GetDC(None)
            self.mem = gdi32.CreateCompatibleDC(self.screen)

    def _fit(self, w: int, h: int) -> None:
        if self.size == (w, h):
            return
        hdr = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)  # negative = top-down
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
            t0 = time.perf_counter()
            self._fit(rect.w, rect.h)
            if not gdi32.BitBlt(self.mem, 0, 0, rect.w, rect.h, self.screen, rect.x, rect.y, SRCCOPY):
                raise OSError("BitBlt failed")
            ci = CURSORINFO(cbSize=ctypes.sizeof(CURSORINFO))
            if user32.GetCursorInfo(ctypes.byref(ci)) and ci.flags & CURSOR_SHOWING and ci.hCursor:
                ii = ICONINFO()
                if user32.GetIconInfo(ci.hCursor, ctypes.byref(ii)):
                    user32.DrawIconEx(self.mem, ci.ptScreenPos.x - rect.x - ii.xHotspot,
                                      ci.ptScreenPos.y - rect.y - ii.yHotspot, ci.hCursor, 0, 0, 0, None, DI_NORMAL)
                    for h in (ii.hbmMask, ii.hbmColor):   # GetIconInfo hands us copies. leak these and gdi runs dry fast
                        if h:
                            gdi32.DeleteObject(h)
            buf = (ctypes.c_ubyte * (rect.w * rect.h * 4)).from_address(self.bits.value)
            out = np.frombuffer(buf, dtype=np.uint8).reshape(rect.h, rect.w, 4).copy()
            self.grabs += 1
            self.grab_ms += (time.perf_counter() - t0) * 1000
            return out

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


def _send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise OSError("SendInput was refused")


def _mouse(flags: int, x: int = 0, y: int = 0, data: int = 0) -> INPUT:
    i = INPUT(type=INPUT_MOUSE)
    i.u.mi = MOUSEINPUT(x, y, data & 0xFFFFFFFF, flags, 0, EXTRA)
    return i


class WinDesktop:
    """their Desktop protocol. also the place where every command the model sends gets written down."""

    def __init__(self):
        self.vx, self.vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        self.vw, self.vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
        self.sw, self.sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        self.left = self.right = False
        self.allow: Rect | None = None
        self.t0 = 0.0
        self.trace: dict = {}
        self.new_trace(None)

    def new_trace(self, allow: Rect | None) -> None:
        self.allow = allow
        self.t0 = time.perf_counter()
        self.trace = {"commands": 0, "first_move_ms": None, "first_press_ms": None, "first_release_ms": None,
                      "first_scroll_ms": None, "presses": [], "scroll_ticks": 0, "blocked_presses": 0, "path_px": 0.0,
                      "start": list(self.pos())}
        self._last = self.pos()

    def pos(self) -> tuple[int, int]:
        p = wt.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    # --- Desktop protocol
    def display_rects(self) -> tuple[Rect, ...]:
        return (Rect(0, 0, self.sw, self.sh),)

    def list_windows(self) -> tuple:
        return ()       # nothing to pre-warm. the bench names its one view per action

    def position(self) -> ScreenPoint:
        return ScreenPoint(*self.pos())

    def _ms(self) -> float:
        return round((time.perf_counter() - self.t0) * 1000, 1)

    def _move(self, x: int, y: int) -> None:
        nx = round((x - self.vx) * 65535 / max(1, self.vw - 1))
        ny = round((y - self.vy) * 65535 / max(1, self.vh - 1))
        _send(_mouse(MOVE | ABSOLUTE | VIRTUALDESK, nx, ny))

    def _inside(self, x: int, y: int) -> bool:
        a = self.allow
        return a is None or (a.x <= x < a.x + a.w and a.y <= y < a.y + a.h)

    def apply(self, command: MouseCommand) -> None:
        x, y = command.position.x, command.position.y
        tr = self.trace
        tr["commands"] += 1
        if (x, y) != self._last:
            if tr["first_move_ms"] is None:
                tr["first_move_ms"] = self._ms()
            tr["path_px"] += ((x - self._last[0]) ** 2 + (y - self._last[1]) ** 2) ** 0.5
            self._move(x, y)
            self._last = (x, y)
        for name, want, down_flag, up_flag in (("left", command.left_down, LDOWN, LUP),
                                               ("right", command.right_down, RDOWN, RUP)):
            have = getattr(self, name)
            if want and not have:
                if not self._inside(x, y):
                    tr["blocked_presses"] += 1
                    tr["presses"].append({"button": name, "x": x, "y": y, "ms": self._ms(), "blocked": True})
                    continue
                _send(_mouse(down_flag))
                setattr(self, name, True)
                if tr["first_press_ms"] is None:
                    tr["first_press_ms"] = self._ms()
                tr["presses"].append({"button": name, "x": x, "y": y, "ms": self._ms(), "blocked": False})
            elif have and not want:
                _send(_mouse(up_flag))
                setattr(self, name, False)
                if tr["first_release_ms"] is None:
                    tr["first_release_ms"] = self._ms()
                tr["presses"][-1]["up"] = {"x": x, "y": y, "ms": self._ms()}
        if command.scroll_ticks:
            if self._inside(x, y):
                _send(_mouse(WHEEL, data=command.scroll_ticks * 120))
                tr["scroll_ticks"] += command.scroll_ticks
                if tr["first_scroll_ms"] is None:
                    tr["first_scroll_ms"] = self._ms()
            else:
                tr["blocked_presses"] += 1

    def release_all(self) -> None:
        if self.left:
            _send(_mouse(LUP))
        if self.right:
            _send(_mouse(RUP))
        self.left = self.right = False

    def type_text(self, text: str) -> None:
        for ch in text:
            for flags in (UNICODE, UNICODE | KEYUP):
                i = INPUT(type=INPUT_KEYBOARD)
                i.u.ki = KEYBDINPUT(0, ord(ch), flags, 0, EXTRA)
                _send(i)
            time.sleep(0.004)

    def press_keys(self, keys) -> None:
        raise NotImplementedError("the bench doesn't press chords for dexter")


STEPS: list[dict] = []     # one entry per answer the server sent during the current action


def _listen_to_steps() -> None:
    """their step player gets every server answer. tap it so the report can say how long each model call took"""
    inner = vla_session.StepPlayer.take_step

    def take_step(self, message, frame):
        STEPS.append({"inference_ms": round(message.inference_ms, 1),
                      "status": message.step_status.value if message.step_status else None})
        return inner(self, message, frame)

    vla_session.StepPlayer.take_step = take_step


def main() -> None:
    _listen_to_steps()
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://127.0.0.1:8765/ws")
    ap.add_argument("--open-timeout", type=float, default=600.0)
    args = ap.parse_args()

    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # per-monitor v2: every number below is physical px
    desktop, frames = WinDesktop(), GdiFrames()
    session = ThinSession(FixedEndpoint(args.url, None), desktop, frames, Platform.LINUX, "pawdive-rival-bench")
    out = sys.stdout

    def say(obj: dict) -> None:
        out.write(json.dumps(obj) + "\n")
        out.flush()

    session.open()
    deadline = time.monotonic() + args.open_timeout
    while session.state().phase not in (Phase.READY, Phase.FAILED, Phase.CLOSED) and time.monotonic() < deadline:
        time.sleep(0.05)
    st = session.state()
    say({"ready": st.phase is Phase.READY, "phase": st.phase.name, "detail": st.detail, "model": st.model,
         "screen": [desktop.sw, desktop.sh]})
    if st.phase is not Phase.READY:
        session.close()
        return

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            req = json.loads(line)
            cmd = req.get("cmd")
            if cmd == "quit":
                break
            if cmd == "type":
                desktop.type_text(req["text"])
                say({"ok": True})
                continue
            if cmd == "park":           # put the cursor somewhere boring between tasks
                desktop._move(req["x"], req["y"])
                time.sleep(0.05)
                say({"ok": True, "pos": list(desktop.pos())})
                continue
            if cmd != "pointer":
                say({"error": f"unknown cmd {cmd!r}"})
                continue
            view = Rect(*req["view"])
            allow = Rect(*req["allow"]) if req.get("allow") else None
            end = EndRule.STATUS if req.get("end") == "status" else EndRule.RELEASE
            stopped = threading.Event()
            g0, gm0 = frames.grabs, frames.grab_ms
            desktop.new_trace(allow)
            STEPS.clear()
            t0 = time.perf_counter()
            res: dict = {}
            try:
                ended = session.play_pointer(req["instruction"], view, float(req.get("timeout_s", 15.0)), stopped, end)
                res = {"how": ended.how.value, "seconds": ended.seconds}
            except Exception as e:     # refused view, dropped socket, model failure: all just "it didn't happen"
                res = {"how": "error", "error": f"{type(e).__name__}: {e}"}
            finally:
                desktop.release_all()
            res["wall_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            link = session.link
            cap = link.viewing.capture if link and link.viewing else None
            res["capture"] = [cap.x, cap.y, cap.w, cap.h] if cap else None
            n = frames.grabs - g0
            res["frames"] = n
            res["grab_ms_mean"] = round((frames.grab_ms - gm0) / n, 2) if n else None
            res["trace"] = desktop.trace
            ms = sorted(st["inference_ms"] for st in STEPS)
            res["model_calls"] = len(ms)
            res["model_ms_p50"] = ms[len(ms) // 2] if ms else None
            res["model_ms_max"] = ms[-1] if ms else None
            res["last_status"] = STEPS[-1]["status"] if STEPS else None
            res["end_pos"] = list(desktop.pos())
            say(res)
    finally:
        desktop.release_all()
        try:
            session.close()
        except Exception as e:
            log("close:", e)


if __name__ == "__main__":
    main()
