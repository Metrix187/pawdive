# SPDX-License-Identifier: Apache-2.0
"""turns one parsed step + the current world into the next single action.

fast path: the step names a control UIA can see, uniquely. we act on that
element through accessibility (or a click on its rect where UIA can't do it,
like opening a Qt menu). if UIA can't find it, we say so and the controller
asks the vision model. two plausible matches means ask the user, not pick one.
"""
from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass, replace

from pawdive.core.intents import Step
from pawdive.core.verify import Expect
from pawdive.core.world import WorldState
from pawdive.perception.uia import UiaElement
from pawdive.platform.windows import Rect
from pawdive.policy.schema import BROWSERS


@dataclass(frozen=True)
class Route:
    kind: str                    # "fast" | "visual" | "ask" | "fail" | "noop"
    action: dict | None = None   # raw action dict, still has to pass the schema and the gate
    expect: Expect = Expect("none")
    done: bool = True            # false = this step needs another action after this one
    why: str = ""
    area: Rect | None = None


# a recogniser writes "Add 1" for a button that says "Add one". one spelling for both sides
_DIGITS = {w: str(i) for i, w in enumerate(("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"))}


def _norm(s: str) -> str:
    return " ".join(_DIGITS.get(w, w) for w in re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split())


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


# "the search BOX", "the help LINK". the last word often says what sort of thing it is
_SORTS = {"button": {"button"}, "link": {"link"}, "checkbox": {"checkbox"}, "box": {"edit", "checkbox"}, "field": {"edit"}, "bar": {"edit"},
          "input": {"edit"}, "tab": {"tabitem", "link"}, "item": {"menuitem", "listitem"}, "menu": {"menuitem", "button"}}
_WEBBY = re.compile(r"\s+(?:link|page|tab|section|article|bar|screen|menu)$", re.I)


def _other_sort(said: str, cut: str, name: str) -> bool:
    """"main page" with the "page" taken off is "main", and "Main menu" has a main in it. it's still not a page."""
    a, b = _WEBBY.search(said), _WEBBY.search(name)
    return bool(said != cut and a and b and a[0].strip().lower() != b[0].strip().lower())


_GLUED = re.compile(r"(?<=\w{3})(?:box|field|button|bar|tab|link)$", re.I)


def _same(a: str, b: str) -> bool:
    return _norm(a) == _norm(b)


def _plural(a: str, b: str) -> bool:
    return _norm(a).rstrip("s") == _norm(b).rstrip("s")


_LOOKS = re.compile(r"\b(?:icon|logo|picture|image|photo|symbol|arrow|thumbnail|avatar|cover|first|second|third|last|left|right|top|bottom|"
                    r"red|green|blue|yellow|orange|purple|pink|black|white|gr[ae]y|big|small|large|little)\b", re.I)


def other_name(step: Step, world: WorldState, x: int, y: int) -> str | None:
    """the model was asked for "tutorial" and is pointing at a link called "Introduction". on a web page everything has
    a name, so we can tell. returns that name, or None if there's nothing to object to. phrases about what a
    thing looks like ("the heart icon") are exactly what the model is for and get the benefit of the doubt."""
    if world.uia is None or world.uia.page is None or not step.target or _LOOKS.search(step.raw):
        return None
    under = [e for e in world.uia.elements if e.role in _CLICKABLE and e.role != "listitem" and e.name and not e.nonclient and not e.away and e.rect.contains(x, y)]
    if not under:
        return None
    el = min(under, key=lambda e: e.rect.width * e.rect.height)
    names = _tokens(el.name)

    def said(t: str) -> bool:
        return any(t == n or (min(len(t), len(n)) >= 3 and (t.startswith(n) or n.startswith(t))) or difflib.SequenceMatcher(None, t, n).ratio() >= 0.8 for n in names)
    return None if all(said(t) for t in _tokens(_WEBBY.sub("", step.target))) else el.name


def _one_each(hits: list[UiaElement]) -> list[UiaElement]:
    """a web page says everything twice: the link, and the bit of text inside the link. same name, same spot, one thing.
    same name and same address is one thing too, wherever it is."""
    if len(hits) < 2:
        return hits
    kept: list[UiaElement] = []
    seen: list[UiaElement] = []
    for e in sorted(hits, key=lambda e: (e.away, e.role not in _CLICKABLE, e.role == "listitem")):
        twin = any(_norm(k.name) == _norm(e.name) and (k.rect.contains(*e.rect.center()) or e.rect.contains(*k.rect.center())
                                                        or (k.role == e.role == "link" and k.value and k.value == e.value)) for k in seen)
        # a list row that contains the link you meant. the link's the thing
        wraps = e.role == "listitem" and any(e.rect.contains(*k.rect.center()) for k in seen)
        seen.append(e)
        if not twin and not wraps:
            kept.append(e)
    return kept


def _on_screen(hits: list[UiaElement], world: WorldState) -> list[UiaElement]:
    """if the same name is both in view and somewhere down the page, they mean the one they can see."""
    if len(hits) < 2 or world.window is None:
        return hits
    seen = [e for e in hits if not e.away and (e.hwnd in world.popups or world.window.client.contains(*e.rect.center()))]
    return seen or hits


def _find(step: Step, target: str, world: WorldState, roles: set[str], in_popups: bool | None = None) -> list[UiaElement]:
    """the words as said, then the words minus a trailing "link"/"page", each tried on the sort of control they
    named before on everything."""
    last = re.sub(r"\s+(?:is|are)$", "", step.raw.lower().rstrip(" .!?")).rsplit(" ", 1)[-1]
    sort = _SORTS.get(last, set()) & roles
    bare = _WEBBY.sub("", target)
    said = list(dict.fromkeys((target, bare) + ((_GLUED.sub("", target),) if step.spoken else ())))      # "notebox"
    # the full name anywhere beats part of a name somewhere. and part of a name only counts if it's on screen: nobody
    # says "click mammal" meaning a footnote they can't see called "Mammal Species of the World"
    # and if they said what sort of thing it is, anything of that sort beats everything that isn't
    for r, how, t in ((r, how, t) for r in ([sort] if sort and sort != roles else []) + [roles] for how in (_same, _plural, None) for t in said):
        hits = [e for e in match_elements(t, world, r, in_popups) if (how(e.name, t) if how else not e.away and not _other_sort(target, t, e.name))]
        if not hits and how is _plural:
            hits = [e for s in (t + "s", t[:-1] if t.endswith("s") else "") if s for e in match_elements(s, world, r, in_popups) if _same(e.name, s)]
        if hits:
            return _on_screen(_one_each(hits), world)
    return _sounds_like(step, target, world, roles, in_popups) or _sounds_like(step, bare, world, roles, in_popups)


def _sounds_like(step: Step, target: str, world: WorldState, roles: set[str], in_popups: bool | None = None) -> list[UiaElement]:
    """exact / all-words match first. for *spoken* commands only, fall back to the closest-sounding
    control name, because a recogniser hears "otto save" where the screen says "Auto-save".
    it has to be a clear winner; a near tie is an ask, same as two exact matches would be."""
    if not step.spoken or world.uia is None or world.uia.error or not target:
        return []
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
    # the same control listed twice isn't a tie
    scored = [s for i, s in enumerate(scored) if i == 0 or _norm(s[1].name) != _norm(scored[0][1].name)]
    if len(scored) > 1 and scored[0][0] - scored[1][0] < FUZZY_MARGIN:
        return [scored[0][1], scored[1][1]]     # too close to call -> the caller asks
    return [scored[0][1]]


def _expect(kind: str, el: UiaElement, want=None) -> Expect:
    """web pages mostly don't bother with automation ids, so the runtime id tags along."""
    return Expect(kind, el.automation_id, want, rid=el.runtime_id)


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


def in_browser(world: WorldState) -> bool:
    return bool(world.window) and os.path.basename(world.window.exe or "").lower() in BROWSERS


def _search_box(world: WorldState) -> list[UiaElement]:
    els = world.uia.elements if world.uia and not world.uia.error else ()
    boxes = [e for e in els if e.role == "edit" and e.enabled and not e.nonclient and not e.password
             and "search" in _tokens(f"{e.name} {e.short_id}")]
    return _on_screen(boxes, world)


def _type_route(el: UiaElement, text: str, world: WorldState, phase: int) -> Route:
    if not el.focused:
        if phase >= 2:
            return Route("fail", why="could not move keyboard focus to the field")
        return Route("fast", {"type": "focus_element", "target": _ref(world, el)}, _expect("focus", el), done=False, why="focus the field first")
    return Route("fast", {"type": "type_text", "text": text, "target": _ref(world, el)},
                 _expect("value", el, (el.value or "") + text), why="type into focused field")


def _search_route(el: UiaElement, text: str, world: WorldState, phase: int) -> Route:
    """focus, select whatever an earlier search left in there, type over it, enter. it always starts with the focus
    step, even if the box has it, so the phase number says exactly what's been done."""
    if el.focused and (el.value or "") == text:
        return Route("fast", {"type": "key_chord", "keys": ["enter"]}, Expect("changed"), why="search")
    if phase == 0:
        return Route("fast", {"type": "focus_element", "target": _ref(world, el)}, _expect("focus", el), done=False, why="focus the search box")
    if not el.focused or phase > 2:
        return Route("fail", why="the search box didn't take the text")
    if phase == 1 and el.value:
        return Route("fast", {"type": "key_chord", "keys": ["ctrl", "a"]}, _expect("focus", el), done=False, why="select the old search")
    return Route("fast", {"type": "type_text", "text": text, "target": _ref(world, el)}, _expect("value", el, text), done=False, why="type the search")


def elsewhere(step: Step, world: WorldState) -> tuple[str, ...]:
    """what to look for further down the page when it isn't in view."""
    if world.uia is None or world.uia.page is None:
        return ()
    if step.kind == "search":
        return () if _search_box(world) else ("search",)
    if step.kind in ("free", "drag", "key", "scroll", "jump", "nav") or not step.target:
        return ()
    names = {_norm(step.target), _norm(_WEBBY.sub("", step.target))}
    if any(_norm(e.name) in names for e in world.uia.elements if not e.nonclient):
        return ()       # it's right there
    return (_WEBBY.sub("", step.target),)


def route(step: Step, world: WorldState, phase: int = 0) -> Route:
    r = _route(step, world, phase)
    ref = r.action.get("target") if r.kind == "fast" and r.action else None
    el = None
    if ref is not None:
        el = world.uia.elements[ref["index"]]
    elif r.kind == "fast" and r.action and "x" in r.action and world.uia and any(e.away for e in world.uia.elements):
        x, y = r.action["x"], r.action["y"]
        el = next((e for e in world.uia.elements if e.away and (e.rect.center() == (x, y) or (e.rect.left, e.rect.top) == (x, y))), None)
    if el is None or not el.away:
        return r
    return Route("fast", {"type": "invoke_element", "target": _ref(world, el), "verb": "reveal"}, Expect("changed"), done=False, why="it's further down the page")


def _route(step: Step, world: WorldState, phase: int = 0) -> Route:
    k = step.kind
    if k == "nav":
        if in_browser(world):
            return Route("fast", {"type": "key_chord", "keys": {"back": ["alt", "left"], "forward": ["alt", "right"], "refresh": ["f5"]}[step.target]},
                         Expect("changed"), why=f"browser {step.target}")
        # plenty of ordinary windows have a button that says it
        hits = [e for n in (f"go {step.target}", step.target) for e in match_elements(n, world, _CLICKABLE) if _norm(e.name) == n]
        if len(hits) != 1:
            return Route("fail", why=f"there's no {step.target} button here, and this isn't a browser")
        return Route("fast", {"type": "click", "x": hits[0].rect.center()[0], "y": hits[0].rect.center()[1]}, Expect("changed"), why="a button by that name")

    if k == "jump":
        foc = world.uia.focused() if world.uia and not world.uia.error else None
        if in_browser(world) and world.uia.page_index is not None and phase <= 1:
            page = world.uia.elements[world.uia.page_index]
            edge = 0.0 if step.target == "top" else 100.0
            if world.uia.scrolled is not None and abs(world.uia.scrolled - edge) < 0.5:
                return Route("noop", why="already there")
            if foc is not None and foc.role != "edit" and not foc.nonclient:
                return Route("fast", {"type": "key_chord", "keys": ["ctrl", "home" if step.target == "top" else "end"]},
                             Expect("scrolled", want=edge), why="page edge by key")
            if phase == 0:      # the address bar or a text box has the keyboard, and the page wouldn't hear us
                return Route("fast", {"type": "focus_element", "target": _ref(world, page)}, Expect("focus", rid=page.runtime_id), done=False, why="give the page the keyboard")
        r = _route(replace(step, kind="scroll", target="", amount=10 if step.target == "top" else -10), world)
        # keep rolling until it stops moving. the controller knows that for this one, "nothing changed" means we've arrived
        return replace(r, done=phase >= 9, why="wheel to the edge") if r.kind == "fast" else r

    if k == "search":
        boxes = _search_box(world)
        if not boxes:
            # an unlabelled box further down. all we can find from here is the word next to it, so go there first
            near = [e for e in (world.uia.elements if world.uia else ()) if e.away and e.role == "text" and len(e.name) < 30 and _tokens(e.name)[:1] == ["search"]]
            if near:
                return Route("fast", {"type": "invoke_element", "target": _ref(world, near[0]), "verb": "reveal"}, Expect("changed"), done=False, why="go to the search box")
        if len(boxes) != 1:
            return Route("ask" if boxes else "fail", why="more than one search box, which one?" if boxes else "can't see a search box on here")
        return _search_route(boxes[0], step.text, world, phase)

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
        if step.target:
            hits = _find(step, step.target, world, {"edit"})
        else:
            foc = world.uia.focused() if world.uia and not world.uia.error else None
            hits = [foc] if foc is not None and foc.role == "edit" and not foc.nonclient else []
            if not hits:
                return Route("ask", why="type it where? click a field first, or say which one")
        if len(hits) > 1:
            return Route("ask", why="more than one field matches that name")
        if not hits:
            return Route("fail", why="no accessible text field by that name. typing needs a field UIA can vouch for")
        return _type_route(hits[0], step.text, world, phase)

    if k == "focus":
        hits = _find(step, step.target, world, {"edit", "button", "checkbox", "radio"})
        if len(hits) > 1:
            return Route("ask", why="more than one control matches that name")
        if not hits:
            return Route("visual", why="nothing accessible by that name")
        return Route("fast", {"type": "focus_element", "target": _ref(world, hits[0])}, _expect("focus", hits[0]), why="uia focus")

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
            return Route("noop", expect=_expect("toggle", el, el.toggle), why="already in that state")
        want = 1 if k == "toggle_on" else 0 if k == "toggle_off" else (0 if el.toggle == 1 else 1)
        return Route("fast", {"type": "invoke_element", "target": ref, "verb": "toggle"}, _expect("toggle", el, want), why="uia toggle")

    if k == "select":
        if el.role == "radio" or "select" in el.patterns:
            verb = "select" if "select" in el.patterns else "invoke"
            return Route("fast", {"type": "invoke_element", "target": ref, "verb": verb}, _expect("selected", el), why="uia select")
        # fall through: "select Apply" on a plain button is just a click

    if el.role == "checkbox" and "toggle" in el.patterns:
        want = 0 if el.toggle == 1 else 1
        return Route("fast", {"type": "invoke_element", "target": ref, "verb": "toggle"}, _expect("toggle", el, want), why="uia toggle")
    if el.role == "radio":
        verb = "select" if "select" in el.patterns else "invoke"
        return Route("fast", {"type": "invoke_element", "target": ref, "verb": verb}, _expect("selected", el), why="uia select")
    if el.role == "menuitem":
        x, y = el.rect.center()
        return Route("fast", {"type": "click", "x": x, "y": y}, Expect("changed"), why="menu entry by rect")
    if "invoke" in el.patterns:
        return Route("fast", {"type": "invoke_element", "target": ref, "verb": "invoke"}, Expect("changed"), why="uia invoke")
    x, y = el.rect.center()
    return Route("fast", {"type": "click", "x": x, "y": y}, Expect("changed"), why="click on uia rect")
