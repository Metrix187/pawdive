# SPDX-License-Identifier: Apache-2.0
"""turns one parsed step + the current world into the next single action.

fast path: the step names a control UIA can see, uniquely. we act on that
element through accessibility (or a click on its rect where UIA can't do it,
like opening a Qt menu). if UIA can't find it, we say so and the controller
asks the vision model. two plausible matches means ask the user, not pick one.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from pawdive.core.intents import Step
from pawdive.core.verify import Expect
from pawdive.core.world import WorldState
from pawdive.perception.uia import UiaElement
from pawdive.platform.windows import Rect


@dataclass(frozen=True)
class Route:
    kind: str                    # "fast" | "visual" | "ask" | "fail" | "noop"
    action: dict | None = None   # raw action dict, still has to pass the schema and the gate
    expect: Expect = Expect("none")
    done: bool = True            # false = this step needs another action after this one
    why: str = ""
    area: Rect | None = None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


def _tokens(s: str) -> list[str]:
    return [t for t in _norm(s).split() if t]


def match_elements(target: str, world: WorldState, roles: set[str], in_popups: bool | None = None) -> list[UiaElement]:
    if world.uia is None or world.uia.error or not target:
        return []
    want = _norm(target)
    wt = set(_tokens(target))
    pool = [e for e in world.uia.elements if e.role in roles and e.enabled and not e.nonclient and e.name]
    if in_popups is True:
        pool = [e for e in pool if e.hwnd in world.popups]
    elif in_popups is False:
        pool = [e for e in pool if e.hwnd not in world.popups]
    exact = [e for e in pool if _norm(e.name) == want]
    if exact:
        return exact
    return [e for e in pool if wt and wt <= set(_tokens(e.name))]


def _find(step: Step, target: str, world: WorldState, roles: set[str], in_popups: bool | None = None) -> list[UiaElement]:
    """exact / all-words match first. for *spoken* commands only, fall back to the closest-sounding
    control name, because a recogniser hears "otto save" where the screen says "Auto-save".
    it has to be a clear winner; a near tie is an ask, same as two exact matches would be."""
    hits = match_elements(target, world, roles, in_popups)
    if hits or not step.spoken or world.uia is None or world.uia.error or not target:
        return hits
    want = _norm(target).replace(" ", "")
    if len(want) < 4:
        return []
    pool = [e for e in world.uia.elements if e.role in roles and e.enabled and not e.nonclient and e.name]
    if in_popups is True:
        pool = [e for e in pool if e.hwnd in world.popups]
    elif in_popups is False:
        pool = [e for e in pool if e.hwnd not in world.popups]
    scored = sorted(((difflib.SequenceMatcher(None, want, _norm(e.name).replace(" ", "")).ratio(), e) for e in pool),
                    key=lambda t: -t[0])
    if not scored or scored[0][0] < FUZZY_MIN:
        return []
    if len(scored) > 1 and scored[0][0] - scored[1][0] < FUZZY_MARGIN:
        return [scored[0][1], scored[1][1]]     # too close to call -> the caller asks
    return [scored[0][1]]


def _ref(world: WorldState, el: UiaElement) -> dict:
    return {"observation_id": world.uia.observation_id, "index": el.index}


FUZZY_MIN, FUZZY_MARGIN = 0.78, 0.08

_CLICKABLE = {"button", "checkbox", "radio", "link", "listitem", "tabitem", "menuitem"}
# for the pointer gestures anything with a name and a place will do: you can hover a label or right-click a field
_POINTABLE = _CLICKABLE | {"edit", "text", "combobox", "slider", "list", "group", "pane", "custom"}
_OPAQUE = {"group", "pane", "custom", "other"}


def blind_rects(world: WorldState, min_side: int = 64, min_button: int = 12) -> list[Rect]:
    """the parts of the pinned window accessibility can't tell us anything about: unnamed leaf panes big enough
    to be hiding a ui (a canvas, a game view, a web page with no a11y tree), and unnamed leaf buttons, the
    icon-only kind. if the user names something UIA doesn't know, these are the places it can be."""
    snap, wi = world.uia, world.window
    if snap is None or snap.error or snap.truncated or wi is None:
        return []
    els = [e for e in snap.elements if not e.nonclient and e.rect.width > 0 and e.rect.height > 0]
    out: list[Rect] = []
    for e in els:
        if e.name:
            continue
        if e.role in _OPAQUE:
            need = min_side
        elif e.role in ("button", "listitem", "tabitem", "link"):
            need = min_button
        else:
            continue
        r = e.rect.intersect(wi.client)
        if not r or r.width < need or r.height < need:
            continue
        # something else living inside it means uia can see in there after all
        if any(o is not e and r.contains(*o.rect.center()) and (o.rect.width < r.width or o.rect.height < r.height) for o in els):
            continue
        out.append(r)
    return out


def focus_rect(world: WorldState, max_frac: float, pad: int = 6) -> Rect | None:
    """one box around every blind spot, if that's meaningfully smaller than the window. this is what the model
    gets shown when the thing we're after can only be in there."""
    f = world.frame
    spots = blind_rects(world)
    if f is None or not spots:
        return None
    box = Rect(min(r.left for r in spots) - pad, min(r.top for r in spots) - pad,
               max(r.right for r in spots) + pad, max(r.bottom for r in spots) + pad).intersect(f.region)
    if box is None or box.width * box.height > max_frac * f.region.width * f.region.height:
        return None
    return box


TALL_STRIP = 0.6        # strip height, as a share of the window's width


def second_look_box(w: int, h: int, px: float, py: float, frac: float) -> tuple[int, int, int, int] | None:
    """(x, y, width, height) of the crop for a second look, centred on the first answer and pushed back inside the
    window. a window taller than it is wide gets a full-width strip instead: half of a narrow list is either all
    labels or all buttons, and then "the switch for Roaming" is a coin toss (D44). None means nothing to zoom into."""
    if h > w:
        cw, ch = w, min(h, max(96, int(w * TALL_STRIP)))
    else:
        cw, ch = min(w, max(96, int(w * frac))), min(h, max(96, int(h * frac)))
    if cw >= w and ch >= h:
        return None
    return int(min(max(px - cw / 2, 0), w - cw)), int(min(max(py - ch / 2, 0), h - ch)), cw, ch


def route(step: Step, world: WorldState, phase: int = 0) -> Route:
    k = step.kind
    if k == "free":
        return Route("visual", why="free-form request, needs the model")

    if k == "key":
        key = {"return": "enter", "esc": "escape"}.get(step.target, step.target)
        return Route("fast", {"type": "key_chord", "keys": [key]}, Expect("changed"), why="explicit key")

    if k == "scroll":
        bars = [e for e in (world.uia.elements if world.uia and not world.uia.error else []) if e.role == "scrollbar"
                and e.rect.height > e.rect.width and e.hwnd not in world.popups]
        if len(bars) > 1 and step.target:
            return Route("ask", why="more than one scrollable area, which one?")
        if bars:
            b = bars[0]
            x, y = max(world.window.client.left + 5, b.rect.left - 40), (b.rect.top + b.rect.bottom) // 2
            area = Rect(b.rect.left - 400, b.rect.top, b.rect.right, b.rect.bottom)
        elif world.window:
            x, y = world.window.client.center()
            area = world.window.client
        else:
            return Route("fail", why="no window to scroll")
        return Route("fast", {"type": "scroll", "x": x, "y": y, "notches": step.amount}, Expect("changed", area=area),
                     why="scroll at the scrollable area", area=area)

    if k == "menu":
        if phase == 0:
            hits = _find(step, step.menu, world, {"menuitem"}, in_popups=False)
            if len(hits) != 1:
                return Route("visual" if not hits else "ask", why=f"menu bar entry matched {len(hits)} things")
            x, y = hits[0].rect.center()
            # qt menus don't open through UIA invoke, so this one is a real click on the UIA-located rect
            return Route("fast", {"type": "click", "x": x, "y": y}, Expect("popup_open"), done=False, why="open menu")
        hits = _find(step, step.target, world, {"menuitem"}, in_popups=True)
        if len(hits) != 1:
            return Route("fail", {"type": "key_chord", "keys": ["escape"]}, why=f"menu item matched {len(hits)} things")
        x, y = hits[0].rect.center()
        return Route("fast", {"type": "click", "x": x, "y": y}, Expect("popup_closed"), why="choose menu item")

    if k == "type":
        hits = _find(step, step.target, world, {"edit"})
        if len(hits) > 1:
            return Route("ask", why="more than one field matches that name")
        if not hits:
            return Route("fail", why="no accessible text field by that name. typing needs a field UIA can vouch for")
        el = hits[0]
        if not el.focused:
            if phase >= 2:
                return Route("fail", why="could not move keyboard focus to the field")
            return Route("fast", {"type": "focus_element", "target": _ref(world, el)}, Expect("focus", el.automation_id),
                         done=False, why="focus the field first")
        return Route("fast", {"type": "type_text", "text": step.text, "target": _ref(world, el)},
                     Expect("value", el.automation_id, (el.value or "") + step.text), why="type into focused field")

    if k == "focus":
        hits = _find(step, step.target, world, {"edit", "button", "checkbox", "radio"})
        if len(hits) > 1:
            return Route("ask", why="more than one control matches that name")
        if not hits:
            return Route("visual", why="nothing accessible by that name")
        return Route("fast", {"type": "focus_element", "target": _ref(world, hits[0])}, Expect("focus", hits[0].automation_id), why="uia focus")

    if k in ("double_click", "right_click", "hover"):
        hits = _find(step, step.target, world, _POINTABLE)
        if len(hits) > 1:
            return Route("ask", why=f"{len(hits)} things match “{step.target}”")
        if not hits:
            return Route("visual", why="UIA has nothing by that name")
        x, y = hits[0].rect.center()
        ex = Expect("pointer", want=(x, y)) if k == "hover" else Expect("changed")
        return Route("fast", {"type": k, "x": x, "y": y}, ex, why=f"{k.replace('_', ' ')} on uia rect")

    if k == "show":
        hits = _find(step, step.target, world, _POINTABLE | {"menuitem"})
        if len(hits) > 1:
            return Route("ask", why=f"{len(hits)} things match “{step.target}”")
        if not hits:
            return Route("visual", why="UIA has nothing by that name")
        r = hits[0].rect
        return Route("fast", {"type": "annotate", "x": r.left, "y": r.top, "w": max(1, r.width), "h": max(1, r.height)},
                     Expect("none"), why="accessibility knows where that is")

    if k == "drag":
        # needs two places, and the controller is the one that can ask the reader or the model for them
        return Route("visual", why="a drag has two ends to find")

    # click / toggle / select all start by finding the thing
    hits = _find(step, step.target, world, _CLICKABLE)
    if len(hits) > 1:
        return Route("ask", why=f"{len(hits)} controls match “{step.target}”")
    if not hits:
        return Route("visual", why="UIA has nothing by that name")
    el = hits[0]
    ref = _ref(world, el)

    if k in ("toggle_on", "toggle_off", "toggle"):
        if el.toggle is None or "toggle" not in el.patterns:
            return Route("fail", why="that control isn't a toggle")
        if k != "toggle" and el.toggle == (1 if k == "toggle_on" else 0):
            return Route("noop", expect=Expect("toggle", el.automation_id, el.toggle), why="already in that state")
        want = 1 if k == "toggle_on" else 0 if k == "toggle_off" else (0 if el.toggle == 1 else 1)
        return Route("fast", {"type": "invoke_element", "target": ref, "verb": "toggle"}, Expect("toggle", el.automation_id, want), why="uia toggle")

    if k == "select":
        if el.role == "radio" or "select" in el.patterns:
            verb = "select" if "select" in el.patterns else "invoke"
            return Route("fast", {"type": "invoke_element", "target": ref, "verb": verb}, Expect("selected", el.automation_id), why="uia select")
        # fall through: "select Apply" on a plain button is just a click

    if el.role == "checkbox" and "toggle" in el.patterns:
        want = 0 if el.toggle == 1 else 1
        return Route("fast", {"type": "invoke_element", "target": ref, "verb": "toggle"}, Expect("toggle", el.automation_id, want), why="uia toggle")
    if el.role == "radio":
        verb = "select" if "select" in el.patterns else "invoke"
        return Route("fast", {"type": "invoke_element", "target": ref, "verb": verb}, Expect("selected", el.automation_id), why="uia select")
    if el.role == "menuitem":
        x, y = el.rect.center()
        return Route("fast", {"type": "click", "x": x, "y": y}, Expect("changed"), why="menu entry by rect")
    if "invoke" in el.patterns:
        return Route("fast", {"type": "invoke_element", "target": ref, "verb": "invoke"}, Expect("changed"), why="uia invoke")
    x, y = el.rect.center()
    return Route("fast", {"type": "click", "x": x, "y": y}, Expect("changed"), why="click on uia rect")
