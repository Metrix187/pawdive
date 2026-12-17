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
from dataclasses import dataclass, field, replace

from pawdive.platform.windows import Rect, window_info

# property ids
P_RUNTIME_ID, P_RECT, P_CTYPE, P_NAME, P_FOCUSED, P_FOCUSABLE, P_ENABLED = 30000, 30001, 30003, 30005, 30008, 30009, 30010
P_AUTOID, P_CLASS, P_PASSWORD, P_OFFSCREEN = 30011, 30012, 30019, 30022
P_IS_EXPAND, P_IS_INVOKE, P_IS_SELITEM, P_IS_TOGGLE, P_IS_VALUE = 30028, 30031, 30036, 30041, 30043
P_VALUE, P_EXPAND_STATE, P_SELECTED, P_TOGGLE = 30045, 30070, 30079, 30086
P_VALUE_READONLY, P_IS_TEXT, P_VSCROLL = 30046, 30040, 30055
PAT_VALUE, PAT_EXPAND, PAT_SELITEM, PAT_TOGGLE, PAT_INVOKE, PAT_SCROLLITEM = 10002, 10005, 10010, 10015, 10000, 10017
CT_TEXT, CT_DOCUMENT = 50020, 50030
WEB_CLASSES = ("Chrome_WidgetWin_1", "MozillaWindowClass")      # chrome, edge, brave, and every electron app ever
WEB_MAX, WEB_BUDGET_S = 1500, 1.5       # a page in view is usually 200-400 things and 0.1 s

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
    value: str | None         # only for non-password edits, and only if asked for. for links that share a name: where they go
    patterns: frozenset
    hwnd: int
    nonclient: bool           # title bar, close button and friends
    runtime_id: tuple
    away: bool = False        # on the page but scrolled out of view. has to be brought into view before anything else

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
    page: Rect | None = None      # browsers only: where the web page itself is, without the tabs and the address bar
    page_index: int | None = None # and which element it is
    scrolled: float | None = None # how far down the page we are, 0 to 100. None if it doesn't scroll or won't say
    _live: list = field(default_factory=list, repr=False)

    def actionable(self) -> list[UiaElement]:
        return [e for e in self.elements if e.role in ACTIONABLE and e.enabled and not e.nonclient]

    def focused(self) -> UiaElement | None:
        # a browser says the window, the page and the address bar all have focus at once. the smallest one is telling the truth
        return min((e for e in self.elements if e.focused), key=lambda e: e.rect.width * e.rect.height, default=None)

    def fingerprint(self) -> tuple:
        """cheap 'did anything a user would notice change' summary."""
        return tuple((e.runtime_id, e.name, e.rect.as_tuple(), e.toggle, e.selected, e.enabled, e.focused, e.value)
                     for e in self.elements)


def _label_near(box: Rect, els: list[UiaElement]) -> str:
    best, said = 1e9, ""
    for t in els:
        if t.role != "text" or not t.name.strip() or len(t.name) > 60:
            continue
        mid = (t.rect.top + t.rect.bottom) / 2
        if box.top <= mid <= box.bottom and -4 <= box.left - t.rect.right <= 60:
            d = box.left - t.rect.right
        elif -4 <= box.top - t.rect.bottom <= 24 and abs(t.rect.left - box.left) <= 40:
            d = 100 + box.top - t.rect.bottom       # beside beats above
        else:
            continue
        if d < best:
            best, said = d, t.name
    return said.strip().rstrip(":*").strip()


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
        self._cache_req = self._one_req = None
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
        self._one_req = cr.Clone()
        self._one_req.TreeScope = self._core.TreeScope_Element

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
    def snapshot(self, hwnds: list[int], read_values: bool = True, also: tuple[str, ...] = ()) -> UiaSnapshot:
        """also: names to look for further down a web page, past what's in view. costs about 0.15 s each."""
        obs = self.next_observation_id()
        try:
            return self._run(self._snapshot, obs, tuple(hwnds), read_values, also)
        except Exception as e:
            # fail safe: an empty snapshot that says it's broken. nothing routes on it
            return UiaSnapshot(obs, time.perf_counter_ns(), tuple(hwnds), error=repr(e))

    def _element(self, e, index: int, hwnd: int, nonclient: bool | None, client: Rect, read_values: bool, away: bool = False) -> UiaElement:
        g = e.GetCachedPropertyValue
        br = g(P_RECT) or (0, 0, 0, 0)
        rect = Rect(round(br[0]), round(br[1]), round(br[0] + br[2]), round(br[1] + br[3]))
        role = ROLES.get(g(P_CTYPE), "other")
        password = bool(g(P_PASSWORD))
        pats = {n for p, n in ((P_IS_INVOKE, "invoke"), (P_IS_TOGGLE, "toggle"), (P_IS_SELITEM, "select"), (P_IS_EXPAND, "expand"), (P_IS_VALUE, "value")) if g(p)}
        value = None
        if role == "combobox" and not password and self._writable(e):
            role = "edit"       # a search box with suggestions calls itself a combobox. you type in it, so it's a text field
        if read_values and role == "edit" and not password:
            value = self._value(e)
        return UiaElement(
            index=index, role=role, name=(g(P_NAME) or "")[:120], automation_id=(g(P_AUTOID) or "")[:200],
            rect=rect, enabled=bool(g(P_ENABLED)), password=password, focused=bool(g(P_FOCUSED)), focusable=bool(g(P_FOCUSABLE)),
            toggle=int(g(P_TOGGLE)) if "toggle" in pats and role in ("checkbox", "radio", "menuitem", "button") and g(P_TOGGLE) in (0, 1, 2) else None,
            selected=bool(g(P_SELECTED)) if "select" in pats else None,
            expanded=int(g(P_EXPAND_STATE)) if "expand" in pats else None,
            value=value, patterns=frozenset(pats), hwnd=hwnd,
            nonclient=(role in ("titlebar", "window") or not client.contains(*rect.center())) if nonclient is None else nonclient,
            runtime_id=tuple(g(P_RUNTIME_ID) or ()), away=away)

    @staticmethod
    def _value(e) -> str | None:
        try:
            v = e.GetCurrentPropertyValue(P_VALUE)
            return v if isinstance(v, str) else None
        except Exception:
            return None

    @staticmethod
    def _writable(e) -> bool:
        """a plain drop-down says it's writable too. what it hasn't got is text with a cursor in it."""
        try:
            return bool(e.GetCachedPropertyValue(P_IS_VALUE) and e.GetCurrentPropertyValue(P_IS_TEXT)) and e.GetCurrentPropertyValue(P_VALUE_READONLY) is False
        except Exception:
            return False

    def _web_snapshot(self, hwnd: int, client: Rect, snap: UiaSnapshot, els: list[UiaElement], read_values: bool, also: tuple[str, ...]) -> None:
        """a browser window. asking for the whole tree in one go takes 5 s on a long article, because that's every
        footnote on the page. so walk it from the top and don't go into branches that are out of view."""
        c, every, t0 = self._core, self._ia.CreateTrueCondition(), time.perf_counter()
        deadline = t0 + WEB_BUDGET_S
        root = self._ia.ElementFromHandleBuildCache(hwnd, self._one_req)
        docs: list = []

        def add(e, nonclient: bool, away: bool = False) -> None:
            els.append(self._element(e, len(els), hwnd, nonclient, client, read_values, away))
            snap._live.append(e)

        add(root, True)
        stack = [(root, client, False)]
        while stack:
            node, view, inside = stack.pop()
            if len(els) >= WEB_MAX or time.perf_counter() > deadline:
                snap.truncated = True
                break
            try:
                kids = node.FindAllBuildCache(c.TreeScope_Children, every, self._one_req)
            except Exception:
                continue        # the page moved on while we were reading it
            deeper, gone = [], []
            for i in range(kids.Length):
                e = kids.GetElement(i)
                br = e.GetCachedPropertyValue(P_RECT) or (0, 0, 0, 0)
                r = Rect(round(br[0]), round(br[1]), round(br[0] + br[2]), round(br[1] + br[3]))
                if r.width > 0 and r.height > 0 and r.intersect(view) is None:
                    if e.GetCachedPropertyValue(P_CTYPE) != CT_TEXT:
                        # plenty of pages have a wrapper exactly one screen tall with the whole page spilling out of the
                        # bottom of it. scroll down and the wrapper's gone, but what's in it isn't
                        (deeper if r.width >= 0.8 * view.width and 0.8 <= r.height / max(1, view.height) <= 1.5 else gone).append((e, view, inside))
                    continue
                ct, now_inside, now_view = e.GetCachedPropertyValue(P_CTYPE), inside, view
                if ct == CT_DOCUMENT and not inside:
                    now_inside, now_view = True, r.intersect(client) or view
                    docs.append((now_view.width * now_view.height, now_view, e, len(els)))
                add(e, not now_inside)
                if ct != CT_TEXT:
                    deeper.append((e, now_view, now_inside))
            # we're looking at this thing and yet none of its insides are in view? same trick, one level down
            stack.extend(reversed(deeper or (gone[:40] if inside else [])))
        if not docs:
            return
        _, snap.page, doc, snap.page_index = max(docs, key=lambda d: d[0])
        try:
            at = doc.GetCurrentPropertyValue(P_VSCROLL)
            snap.scrolled = float(at) if at is not None and at >= 0 else None
        except Exception:
            pass
        have = {e.runtime_id for e in els}
        for name in also:
            cond = self._ia.CreatePropertyConditionEx(P_NAME, name, 3)      # ignore case, anywhere in the name
            found = doc.FindAllBuildCache(c.TreeScope_Subtree, cond, self._one_req)
            for i in range(min(found.Length, 40)):
                e = found.GetElement(i)
                br = e.GetCachedPropertyValue(P_RECT) or (0, 0, 0, 0)
                if tuple(e.GetCachedPropertyValue(P_RUNTIME_ID) or ()) not in have and br[2] > 0 and br[3] > 0:
                    add(e, False, away=True)
        # a text field nobody labelled properly. borrow the words just to its left, or just above, like a person would.
        # this also means a nameless box next to "Card number" gets treated as one
        for i, e in enumerate(els):
            if e.role == "edit" and not e.nonclient and not e.name and e.hwnd == hwnd:
                els[i] = replace(e, name=_label_near(e.rect, els))
        # two links called "Privacy policy" that go to the same place are one link as far as anyone's concerned
        names: dict[str, list[int]] = {}
        for i, e in enumerate(els):
            if e.role == "link" and e.hwnd == hwnd and e.name:
                names.setdefault(e.name.lower(), []).append(i)
        for idx in names.values():
            if 1 < len(idx) <= 8:
                for i in idx:
                    els[i] = replace(els[i], value=self._value(snap._live[i]))

    def _snapshot(self, obs: int, hwnds: tuple, read_values: bool, also: tuple[str, ...] = ()) -> UiaSnapshot:
        t0 = time.perf_counter()
        snap = UiaSnapshot(obs, time.perf_counter_ns(), hwnds)
        els: list[UiaElement] = []
        for hwnd in hwnds:
            wi = window_info(hwnd)
            if wi is None:
                continue
            if wi.class_name in WEB_CLASSES and hwnd == hwnds[0]:
                for _ in range(8):
                    self._web_snapshot(hwnd, wi.client, snap, els, read_values, also)
                    # chrome doesn't describe a page until someone asks. the asking is what wakes it up, so ask again
                    if sum(not e.nonclient for e in els) > 1:
                        break
                    time.sleep(0.15)
                    if _ < 7:
                        els.clear()
                        snap._live.clear()
                continue
            root = self._ia.ElementFromHandleBuildCache(hwnd, self._cache_req)
            arr = root.FindAllBuildCache(self._core.TreeScope_Subtree, self._ia.CreateTrueCondition(), self._cache_req)
            n = arr.Length
            for i in range(n):
                if len(els) >= self.max_elements:
                    snap.truncated = True
                    break
                e = arr.GetElement(i)
                els.append(self._element(e, len(els), hwnd, None, wi.client, read_values))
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
            elif verb == "reveal":
                live.GetCurrentPattern(PAT_SCROLLITEM).QueryInterface(core.IUIAutomationScrollItemPattern).ScrollIntoView()
            elif verb == "expand":
                live.GetCurrentPattern(PAT_EXPAND).QueryInterface(core.IUIAutomationExpandCollapsePattern).Expand()
            elif verb == "invoke":
                live.GetCurrentPattern(PAT_INVOKE).QueryInterface(core.IUIAutomationInvokePattern).Invoke()
            else:
                raise UiaError(f"unknown verb {verb}")
        self._run(do)

    def _teardown(self) -> None:
        import comtypes
        self._cache_req = self._one_req = self._ia = None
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
