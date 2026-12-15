# SPDX-License-Identifier: Apache-2.0
"""UI Automation snapshots of the pinned window (and popups it owns), nothing else.

one bulk cached query per window so a snapshot is a single cross-process round
trip, capped and with COM timeouts so a weird app can stall us for a bounded
time at worst. password fields are noticed and then left completely alone:
we never ask for their value.
"""
from __future__ import annotations

import atexit
import gc
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from dataclasses import dataclass, field

from pawdive.platform.windows import Rect, window_info

# property ids
P_RUNTIME_ID, P_RECT, P_CTYPE, P_NAME, P_FOCUSED, P_FOCUSABLE, P_ENABLED = 30000, 30001, 30003, 30005, 30008, 30009, 30010
P_AUTOID, P_CLASS, P_PASSWORD, P_OFFSCREEN = 30011, 30012, 30019, 30022
P_IS_EXPAND, P_IS_INVOKE, P_IS_SELITEM, P_IS_TOGGLE, P_IS_VALUE = 30028, 30031, 30036, 30041, 30043
P_VALUE, P_EXPAND_STATE, P_SELECTED, P_TOGGLE = 30045, 30070, 30079, 30086
PAT_VALUE, PAT_EXPAND, PAT_SELITEM, PAT_TOGGLE, PAT_INVOKE = 10002, 10005, 10010, 10015, 10000

ROLES = {50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link", 50007: "listitem",
         50008: "list", 50009: "menu", 50010: "menubar", 50011: "menuitem", 50013: "radio", 50014: "scrollbar",
         50015: "slider", 50018: "tab", 50019: "tabitem", 50020: "text", 50025: "custom", 50026: "group",
         50032: "window", 50033: "pane", 50037: "titlebar"}
ACTIONABLE = {"button", "checkbox", "edit", "link", "listitem", "menuitem", "radio", "tabitem", "combobox"}

_BULK = (P_RUNTIME_ID, P_RECT, P_CTYPE, P_NAME, P_FOCUSED, P_FOCUSABLE, P_ENABLED, P_AUTOID, P_CLASS, P_PASSWORD,
         P_OFFSCREEN, P_IS_EXPAND, P_IS_INVOKE, P_IS_SELITEM, P_IS_TOGGLE, P_IS_VALUE, P_EXPAND_STATE, P_SELECTED, P_TOGGLE)


@dataclass(frozen=True)
class UiaElement:
    index: int
    role: str
    name: str
    automation_id: str
    rect: Rect
    enabled: bool
    password: bool
    focused: bool
    focusable: bool
    toggle: int | None        # 0 off, 1 on, 2 indeterminate, None = not toggleable
    selected: bool | None
    expanded: int | None
    value: str | None         # only for non-password edits, and only if asked for
    patterns: frozenset
    hwnd: int
    nonclient: bool           # title bar, close button and friends
    runtime_id: tuple

    @property
    def short_id(self) -> str:
        return self.automation_id.rsplit(".", 1)[-1]


@dataclass
class UiaSnapshot:
    observation_id: int
    t_ns: int
    hwnds: tuple
    elements: tuple = ()
    truncated: bool = False
    error: str | None = None
    duration_ms: float = 0.0
    _live: list = field(default_factory=list, repr=False)

    def actionable(self) -> list[UiaElement]:
        return [e for e in self.elements if e.role in ACTIONABLE and e.enabled and not e.nonclient]

    def focused(self) -> UiaElement | None:
        return next((e for e in self.elements if e.focused), None)

    def fingerprint(self) -> tuple:
        """cheap 'did anything a user would notice change' summary."""
        return tuple((e.runtime_id, e.name, e.rect.as_tuple(), e.toggle, e.selected, e.enabled, e.focused, e.value)
                     for e in self.elements)


class UiaError(RuntimeError):
    pass


class Uia:
    """all COM work happens on one dedicated thread, which also sets COM up and tears it down again.
    callers get plain data back."""

    def __init__(self, max_elements: int = 400, timeout_s: float = 1.5):
        self.max_elements = max_elements
        self.timeout_s = timeout_s
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="pawdive-uia", initializer=self._init)
        self._ia = None
        self._core = None
        self._cache_req = None
        self._obs = 0
        self._obs_lock = threading.Lock()
        self._warm = None
        self._coinits = 0

    def warm(self, wait_s: float | None = None) -> bool:
        """get the COM thread started ahead of time. the first call imports a big generated module and sets up
        UI Automation, which can take a couple of seconds, and a task's first observation shouldn't be the one paying for it.
        with wait_s it blocks (bounded) until that's done."""
        if self._warm is None:
            self._warm = self._pool.submit(lambda: self._ia is not None)
        if wait_s is None:
            return self._warm.done()
        try:
            return bool(self._warm.result(wait_s))
        except Exception:
            return False

    def _init(self) -> None:
        first = "comtypes" not in sys.modules
        import comtypes
        import comtypes.client
        if first:
            # importing comtypes initialises COM on this thread and books a CoUninitialize for interpreter exit.
            # exit handlers run on the MAIN thread, which never got that init, so it would pull COM out from under
            # whoever does own the main thread (Qt, and the process then dies with an access violation on the way out).
            # we balance our own books in close() instead and only leave the "don't Release anything now" flag for exit
            self._coinits += 1
            atexit.unregister(comtypes._shutdown)
            atexit.register(_no_release_at_exit)
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            self._coinits += 1
        except OSError:
            pass        # already set up in the other mode by the import above. fine
        self._core = comtypes.client.GetModule("UIAutomationCore.dll")
        self._ia = comtypes.client.CreateObject(self._core.CUIAutomation8, interface=self._core.IUIAutomation2)
        ms = int(self.timeout_s * 1000)
        self._ia.ConnectionTimeout = ms
        self._ia.TransactionTimeout = ms
        cr = self._ia.CreateCacheRequest()
        for p in _BULK:
            cr.AddProperty(p)
        cr.TreeScope = self._core.TreeScope_Subtree
        self._cache_req = cr

    def _run(self, fn, *a):
        fut = self._pool.submit(fn, *a)
        try:
            return fut.result(self.timeout_s * 2 + 1.0)
        except FutTimeout:
            raise UiaError("uia call timed out") from None

    def next_observation_id(self) -> int:
        with self._obs_lock:
            self._obs += 1
            return self._obs

    # ------------------------------------------------------------ snapshot
    def snapshot(self, hwnds: list[int], read_values: bool = True) -> UiaSnapshot:
        obs = self.next_observation_id()
        try:
            return self._run(self._snapshot, obs, tuple(hwnds), read_values)
        except Exception as e:
            # fail safe: an empty snapshot that says it's broken. nothing routes on it
            return UiaSnapshot(obs, time.perf_counter_ns(), tuple(hwnds), error=repr(e))

    def _snapshot(self, obs: int, hwnds: tuple, read_values: bool) -> UiaSnapshot:
        t0 = time.perf_counter()
        snap = UiaSnapshot(obs, time.perf_counter_ns(), hwnds)
        els: list[UiaElement] = []
        for hwnd in hwnds:
            wi = window_info(hwnd)
            if wi is None:
                continue
            root = self._ia.ElementFromHandleBuildCache(hwnd, self._cache_req)
            arr = root.FindAllBuildCache(self._core.TreeScope_Subtree, self._ia.CreateTrueCondition(), self._cache_req)
            n = arr.Length
            for i in range(n):
                if len(els) >= self.max_elements:
                    snap.truncated = True
                    break
                e = arr.GetElement(i)
                g = e.GetCachedPropertyValue
                br = g(P_RECT) or (0, 0, 0, 0)
                rect = Rect(round(br[0]), round(br[1]), round(br[0] + br[2]), round(br[1] + br[3]))
                role = ROLES.get(g(P_CTYPE), "other")
                password = bool(g(P_PASSWORD))
                cx, cy = rect.center()
                pats = set()
                if g(P_IS_INVOKE):
                    pats.add("invoke")
                if g(P_IS_TOGGLE):
                    pats.add("toggle")
                if g(P_IS_SELITEM):
                    pats.add("select")
                if g(P_IS_EXPAND):
                    pats.add("expand")
                if g(P_IS_VALUE):
                    pats.add("value")
                value = None
                if read_values and role == "edit" and not password:
                    try:
                        v = e.GetCurrentPropertyValue(P_VALUE)
                        value = v if isinstance(v, str) else None
                    except Exception:
                        value = None
                els.append(UiaElement(
                    index=len(els), role=role, name=(g(P_NAME) or "")[:120], automation_id=(g(P_AUTOID) or "")[:200],
                    rect=rect, enabled=bool(g(P_ENABLED)), password=password, focused=bool(g(P_FOCUSED)),
                    focusable=bool(g(P_FOCUSABLE)),
                    toggle=int(g(P_TOGGLE)) if "toggle" in pats and role in ("checkbox", "radio", "menuitem", "button") and g(P_TOGGLE) in (0, 1, 2) else None,
                    selected=bool(g(P_SELECTED)) if "select" in pats else None,
                    expanded=int(g(P_EXPAND_STATE)) if "expand" in pats else None,
                    value=value, patterns=frozenset(pats), hwnd=hwnd,
                    nonclient=role in ("titlebar", "window") or not wi.client.contains(cx, cy),
                    runtime_id=tuple(g(P_RUNTIME_ID) or ()),
                ))
                snap._live.append(e)
        snap.elements = tuple(els)
        snap.duration_ms = (time.perf_counter() - t0) * 1000
        return snap

    # ------------------------------------------------------------ point query
    def element_at(self, x: int, y: int) -> dict | None:
        """what UIA thinks is under a pixel. used by policy to refuse clicks on password fields etc."""
        def q():
            import ctypes.wintypes as wt
            e = self._ia.ElementFromPointBuildCache(wt.POINT(int(x), int(y)), self._cache_req)
            g = e.GetCachedPropertyValue
            br = g(P_RECT) or (0, 0, 0, 0)
            return {"role": ROLES.get(g(P_CTYPE), "other"), "name": (g(P_NAME) or "")[:120],
                    "automation_id": (g(P_AUTOID) or "")[:200], "password": bool(g(P_PASSWORD)),
                    "enabled": bool(g(P_ENABLED)),
                    "rect": Rect(round(br[0]), round(br[1]), round(br[0] + br[2]), round(br[1] + br[3]))}
        try:
            return self._run(q)
        except Exception:
            return None

    # ------------------------------------------------------------ actions on live elements
    def _still_there(self, snap: UiaSnapshot, index: int):
        if index >= len(snap._live):
            raise UiaError("element index out of range for this snapshot")
        cached, live = snap.elements[index], snap._live[index]
        try:
            br = live.GetCurrentPropertyValue(P_RECT)
            now = Rect(round(br[0]), round(br[1]), round(br[0] + br[2]), round(br[1] + br[3]))
            enabled = bool(live.GetCurrentPropertyValue(P_ENABLED))
            pw = bool(live.GetCurrentPropertyValue(P_PASSWORD))
        except Exception as e:
            raise UiaError(f"element is gone: {e!r}") from None
        if now != cached.rect or not enabled or pw != cached.password:
            raise UiaError("element moved or changed since the snapshot")
        return cached, live

    def act(self, snap: UiaSnapshot, index: int, verb: str, guard) -> None:
        """invoke/toggle/select/expand/focus through accessibility. window-scoped by
        construction: the element came out of the pinned window's own tree."""
        def do():
            cached, live = self._still_there(snap, index)
            if not guard():
                raise UiaError("guard refused")
            core = self._core
            if verb == "focus":
                live.SetFocus()
            elif verb == "toggle":
                live.GetCurrentPattern(PAT_TOGGLE).QueryInterface(core.IUIAutomationTogglePattern).Toggle()
            elif verb == "select":
                live.GetCurrentPattern(PAT_SELITEM).QueryInterface(core.IUIAutomationSelectionItemPattern).Select()
            elif verb == "expand":
                live.GetCurrentPattern(PAT_EXPAND).QueryInterface(core.IUIAutomationExpandCollapsePattern).Expand()
            elif verb == "invoke":
                live.GetCurrentPattern(PAT_INVOKE).QueryInterface(core.IUIAutomationInvokePattern).Invoke()
            else:
                raise UiaError(f"unknown verb {verb}")
        self._run(do)

    def _teardown(self) -> None:
        import comtypes
        self._cache_req = self._ia = None
        gc.collect()        # let go of every COM pointer while COM is still up on this thread
        while self._coinits > 0:
            self._coinits -= 1
            comtypes.CoUninitialize()

    def close(self) -> None:
        try:
            self._pool.submit(self._teardown).result(3.0)
        except Exception:
            pass            # stuck or already shut down. the process is on its way out anyway
        self._pool.shutdown(wait=False, cancel_futures=True)


def _no_release_at_exit() -> None:
    from comtypes._post_coinit import unknwn
    if unknwn._cominterface_meta is not None:
        unknwn._cominterface_meta._com_shutting_down = True
