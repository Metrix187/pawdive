# SPDX-License-Identifier: Apache-2.0
"""the only file that talks to user32/kernel32 directly.

everything here is a thin, boring wrapper. no hooks, no injection into other
processes, nothing that needs admin. if windows says no, we take the no.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import threading
import time
from dataclasses import dataclass
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
shcore = ctypes.WinDLL("shcore", use_last_error=True)

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t

# marks events we generated ourselves. nothing reads it without a hook (and we
# don't install hooks) but it's free and makes traces from other tools legible.
PAWDIVE_EXTRA_INFO = 0x50415744  # "PAWD"

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
WHEEL_DELTA = 120

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_APP = 0x8000
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TokenElevation = 20
GA_ROOT = 2
SM_CXSCREEN, SM_CYSCREEN = 0, 1
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
SM_CMONITORS = 80


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.GetDpiForWindow.argtypes = [wt.HWND]
user32.GetDpiForWindow.restype = wt.UINT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.GetThreadDesktop.argtypes = [wt.DWORD]
user32.GetThreadDesktop.restype = wt.HANDLE
user32.OpenInputDesktop.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
user32.OpenInputDesktop.restype = wt.HANDLE
user32.CloseDesktop.argtypes = [wt.HANDLE]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.GetTickCount.restype = wt.DWORD
advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi32.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]


def enable_dpi_awareness() -> None:
    """per-monitor-v2 so every rect and cursor coord we see is in real pixels.
    harmless if qt (or anyone) already set it, that call just fails."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except OSError:
        pass


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def intersect(self, o: "Rect") -> "Rect | None":
        l, t = max(self.left, o.left), max(self.top, o.top)
        r, b = min(self.right, o.right), min(self.bottom, o.bottom)
        return Rect(l, t, r, b) if r > l and b > t else None

    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.right, self.bottom


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    tid: int
    title: str
    class_name: str
    rect: Rect          # whole window incl. frame, physical px
    client: Rect        # client area in screen coords, physical px
    exe: str
    create_time: int    # FILETIME ticks, lets us notice pid reuse
    elevated: bool | None
    visible: bool
    minimized: bool
    dpi: int


def _process_details(pid: int) -> tuple[str, int, bool | None]:
    exe, created, elevated = "", 0, None
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return exe, created, elevated
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wt.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            exe = buf.value
        c, e, k, u = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
        if kernel32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
            created = (c.dwHighDateTime << 32) | c.dwLowDateTime
        tok = wt.HANDLE()
        if advapi32.OpenProcessToken(h, TOKEN_QUERY, ctypes.byref(tok)):
            try:
                val, ln = wt.DWORD(0), wt.DWORD(0)
                if advapi32.GetTokenInformation(tok, TokenElevation, ctypes.byref(val), ctypes.sizeof(val), ctypes.byref(ln)):
                    elevated = bool(val.value)
            finally:
                kernel32.CloseHandle(tok)
    finally:
        kernel32.CloseHandle(h)
    return exe, created, elevated


def window_info(hwnd: int) -> WindowInfo | None:
    if not hwnd or not user32.IsWindow(hwnd):
        return None
    pid = wt.DWORD(0)
    tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    c = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(c))
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    tbuf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, tbuf, 512)
    cbuf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, cbuf, 256)
    exe, created, elevated = _process_details(pid.value)
    return WindowInfo(
        hwnd=int(hwnd), pid=pid.value, tid=tid, title=tbuf.value, class_name=cbuf.value,
        rect=Rect(r.left, r.top, r.right, r.bottom),
        client=Rect(pt.x, pt.y, pt.x + c.right, pt.y + c.bottom),
        exe=exe, create_time=created, elevated=elevated,
        visible=bool(user32.IsWindowVisible(hwnd)), minimized=bool(user32.IsIconic(hwnd)),
        dpi=int(user32.GetDpiForWindow(hwnd) or 96),
    )


user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wt.LONG
WS_POPUP, WS_CAPTION = 0x80000000, 0x00C00000


def is_transient_popup(hwnd: int, pinned: "WindowInfo") -> bool:
    """menus, dropdowns, tooltips: caption-less popup windows on the pinned
    window's own thread. a second real window of the same app is NOT this."""
    wi = window_info(hwnd)
    if wi is None or not wi.visible or hwnd == pinned.hwnd:
        return False
    style = user32.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF
    return (wi.pid == pinned.pid and wi.tid == pinned.tid and bool(style & WS_POPUP)
            and (style & WS_CAPTION) != WS_CAPTION and not wi.title.strip().lower().startswith("pawdive"))


def foreground_hwnd() -> int:
    return int(user32.GetForegroundWindow() or 0)


def top_level_windows(pid: int | None = None) -> list[int]:
    out: list[int] = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            if pid is None:
                out.append(int(hwnd))
            else:
                p = wt.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
                if p.value == pid:
                    out.append(int(hwnd))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def root_window_at(x: int, y: int) -> int:
    h = user32.WindowFromPoint(wt.POINT(int(x), int(y)))
    return int(user32.GetAncestor(h, GA_ROOT) or 0) if h else 0


def cursor_pos() -> tuple[int, int]:
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def primary_screen_size() -> tuple[int, int]:
    return user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN)


def monitor_count() -> int:
    return user32.GetSystemMetrics(SM_CMONITORS)


def input_desktop_ok() -> bool:
    """false when the secure desktop (uac, lock screen) owns input. we don't
    try to work there, we just notice and back off."""
    h = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not h:
        return False
    user32.CloseDesktop(h)
    return True


def last_input_age_ms() -> int:
    li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not user32.GetLastInputInfo(ctypes.byref(li)):
        return -1
    return (kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF


def bring_to_foreground(hwnd: int, timeout_s: float = 1.0) -> bool:
    """ask nicely for focus. windows only grants this in some situations and
    we don't fight it past the documented attach-input dance."""
    if not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    deadline = time.monotonic() + timeout_s
    while True:
        if foreground_hwnd() == hwnd:
            return True
        user32.SetForegroundWindow(hwnd)
        if foreground_hwnd() != hwnd:
            fg = foreground_hwnd()
            fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            me = kernel32.GetCurrentThreadId()
            if fg_tid and fg_tid != me and user32.AttachThreadInput(me, fg_tid, True):
                try:
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    user32.AttachThreadInput(me, fg_tid, False)
        if foreground_hwnd() == hwnd:
            return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.03)


# ---------------------------------------------------------------- native input

VK = {
    "enter": 0x0D, "tab": 0x09, "escape": 0x1B, "esc": 0x1B, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
    **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)},
    **{str(d): 0x30 + d for d in range(10)},
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}

Guard = Callable[[], bool]
DispatchSink = Callable[[dict], None]


class DispatchRefused(RuntimeError):
    """the guard said no right before an event went out."""


class NativeInput:
    """SendInput with a guard checked before *every* call and a record of what's
    held down, so a stop can let go of everything."""

    def __init__(self, sink: DispatchSink | None = None):
        self._sink = sink
        self._held_keys: list[int] = []
        self._held_buttons: set[str] = set()
        self._lock = threading.Lock()
        self.expected_cursor: tuple[int, int] | None = None

    # -- low level
    def _emit(self, inp: INPUT, guard: Guard, kind: str, **detail) -> None:
        with self._lock:
            if not guard():
                raise DispatchRefused(kind)
            t = time.perf_counter_ns()
            n = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
            if self._sink:
                self._sink({"t_ns": t, "kind": kind, "sent": int(n), **detail})
            if n != 1:
                raise OSError(ctypes.get_last_error(), f"SendInput refused {kind}")

    @staticmethod
    def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
        i = INPUT(type=INPUT_MOUSE)
        i.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, PAWDIVE_EXTRA_INFO)
        return i

    @staticmethod
    def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
        i = INPUT(type=INPUT_KEYBOARD)
        i.ki = KEYBDINPUT(vk, scan, flags, 0, PAWDIVE_EXTRA_INFO)
        return i

    # -- mouse
    def move_to(self, x: int, y: int, guard: Guard) -> None:
        vx, vy = user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw, vh = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN), user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        # windows turns the 0..65535 grid back into pixels by truncating (n * width >> 16), so round UP here.
        # rounding to nearest put about half of all targets one pixel left of where we aimed
        nx = -(-(x - vx) * 65536 // vw)
        ny = -(-(y - vy) * 65536 // vh)
        self._emit(self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny),
                   guard, "mouse_move", x=x, y=y)
        got = cursor_pos()
        if got != (x, y):
            # one settle retry, pointer ballistics can lag a frame
            time.sleep(0.005)
            got = cursor_pos()
            if abs(got[0] - x) > 1 or abs(got[1] - y) > 1:
                raise DispatchRefused(f"cursor landed at {got}, wanted {(x, y)}; not clicking blind")
        self.expected_cursor = (x, y)

    def button(self, down: bool, guard: Guard, which: str = "left") -> None:
        # releases skip the guard on purpose: letting go is always allowed
        g = guard if down else (lambda: True)
        flags = {"left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP), "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)}[which]
        self._emit(self._mouse(flags[0] if down else flags[1]), g, "mouse_down" if down else "mouse_up", button=which)
        (self._held_buttons.add if down else self._held_buttons.discard)(which)

    def click(self, x: int, y: int, guard: Guard, double: bool = False, which: str = "left") -> None:
        self.move_to(x, y, guard)
        for i in range(2 if double else 1):
            self.button(True, guard, which)
            self.button(False, guard, which)
            if double and i == 0:
                time.sleep(0.04)

    def drag(self, x: int, y: int, x2: int, y2: int, guard: Guard, step_px: int = 24, step_s: float = 0.008) -> None:
        """press at one spot, walk to the other, let go. the walk is in small hops because plenty of apps only
        start a drag after they've seen the pointer travel, and so a stop can land between any two of them.
        if anything refuses halfway the caller's cleanup lets go of the button. we never leave it held."""
        self.move_to(x, y, guard)
        self.button(True, guard)
        try:
            time.sleep(0.03)
            n = max(2, int(max(abs(x2 - x), abs(y2 - y)) / step_px) + 1)
            for i in range(1, n + 1):
                self.move_to(x + (x2 - x) * i // n, y + (y2 - y) * i // n, guard)
                time.sleep(step_s)
            time.sleep(0.03)
        finally:
            self.button(False, guard)

    def wheel(self, x: int, y: int, notches: int, guard: Guard) -> None:
        self.move_to(x, y, guard)
        step = 1 if notches > 0 else -1
        for _ in range(abs(notches)):
            self._emit(self._mouse(MOUSEEVENTF_WHEEL, data=step * WHEEL_DELTA), guard, "wheel", notches=step)
            time.sleep(0.012)

    # -- keyboard
    def key(self, vk: int, down: bool, guard: Guard) -> None:
        g = guard if down else (lambda: True)
        ext = KEYEVENTF_EXTENDEDKEY if 0x21 <= vk <= 0x28 or vk == 0x2E else 0      # the real arrows, not the numpad's. alt+numpad types symbols
        self._emit(self._key(vk=vk, flags=ext | (0 if down else KEYEVENTF_KEYUP)), g,
                   "key_down" if down else "key_up", vk=vk)
        if down:
            self._held_keys.append(vk)
        elif vk in self._held_keys:
            self._held_keys.remove(vk)

    def chord(self, vks: list[int], guard: Guard) -> None:
        pressed: list[int] = []
        try:
            for vk in vks:
                self.key(vk, True, guard)
                pressed.append(vk)
        finally:
            for vk in reversed(pressed):
                self.key(vk, False, guard)

    def type_text(self, text: str, guard: Guard, per_char_s: float = 0.004) -> int:
        """unicode keystrokes, one char at a time so a stop lands between chars.
        returns how many chars actually went out."""
        sent = 0
        data = text.encode("utf-16-le")
        units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
        for u in units:
            self._emit(self._key(scan=u, flags=KEYEVENTF_UNICODE), guard, "char_down")
            self._emit(self._key(scan=u, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP), lambda: True, "char_up")
            sent += 1
            if per_char_s:
                time.sleep(per_char_s)
        return sent

    # -- cleanup
    def held(self) -> dict:
        return {"keys": list(self._held_keys), "buttons": sorted(self._held_buttons)}

    def release_all(self) -> dict:
        """let go of anything we pressed. safe to call from the stop path at any time."""
        released = {"keys": [], "buttons": []}
        for vk in list(reversed(self._held_keys)):
            try:
                self.key(vk, False, lambda: True)
                released["keys"].append(vk)
            except OSError:
                pass
        for which in sorted(self._held_buttons):
            try:
                self.button(False, lambda: True, which)
                released["buttons"].append(which)
            except OSError:
                pass
        return released


def physical_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


# ---------------------------------------------------------------- global hotkey

_MODS = {"ctrl": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT}


def parse_hotkey(spec: str) -> tuple[int, int]:
    mods, vk = 0, 0
    for part in spec.lower().replace(" ", "").split("+"):
        if part in _MODS:
            mods |= _MODS[part]
        elif part in VK:
            vk = VK[part]
        else:
            raise ValueError(f"don't know key {part!r} in hotkey {spec!r}")
    if not vk or not mods:
        raise ValueError(f"hotkey {spec!r} needs at least one modifier and one key")
    return mods, vk


class GlobalHotkey:
    """RegisterHotKey on its own thread with its own message loop, so it keeps
    working no matter what the model/agent threads are stuck doing."""

    WM_PING = WM_APP + 7

    def __init__(self, spec: str, callback: Callable[[int], None]):
        self.spec = spec
        self._mods, self._vk = parse_hotkey(spec)
        self._cb = callback
        self._tid = 0
        self._ready = threading.Event()
        self.registered = False
        self.error: str | None = None
        self._thread = threading.Thread(target=self._run, name="pawdive-hotkey", daemon=True)

    def start(self, timeout: float = 2.0) -> bool:
        self._thread.start()
        self._ready.wait(timeout)
        return self.registered

    def _run(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # forces the queue to exist
        if user32.RegisterHotKey(None, 1, self._mods | MOD_NOREPEAT, self._vk):
            self.registered = True
        else:
            self.error = f"RegisterHotKey failed (winerr {ctypes.get_last_error()}), something else probably owns {self.spec}"
        self._ready.set()
        if not self.registered:
            return
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY or msg.message == self.WM_PING:
                    try:
                        self._cb(time.perf_counter_ns())
                    except Exception:
                        pass  # the stop path must never take the hotkey thread down with it
        finally:
            user32.UnregisterHotKey(None, 1)
            self.registered = False

    def post_test_event(self) -> bool:
        """shove a message through the same queue+callback the real hotkey uses.
        for benches where we can't physically press keys 30 times."""
        return bool(self._tid and user32.PostThreadMessageW(self._tid, self.WM_PING, 0, 0))

    def stop(self) -> None:
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._thread.is_alive():
            self._thread.join(1.0)


# ---------------------------------------------------------------- child processes

class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                ("Affinity", ULONG_PTR), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rt", "wt_", "ot")]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", _IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
kernel32.CreateJobObjectW.restype = wt.HANDLE
kernel32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
kernel32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]


class KillOnExitJob:
    """children put in here die when our process does, however it dies.
    that's how we promise no orphaned model server."""

    def __init__(self):
        self._h = kernel32.CreateJobObjectW(None, None)
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        kernel32.SetInformationJobObject(self._h, 9, ctypes.byref(info), ctypes.sizeof(info))

    def add(self, popen) -> bool:
        return bool(kernel32.AssignProcessToJobObject(self._h, wt.HANDLE(int(popen._handle))))
