# SPDX-License-Identifier: Apache-2.0
"""the deterministic front half of the fast path.

this understands a small, explicit command grammar ("click X", "turn on X",
"type T into X", "scroll down", "open the M menu and choose I", chained with
"then"). that's all it claims. anything that doesn't fit comes out as a
`free` step and goes to the vision model instead of being guessed at here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

_VERBS = ("click", "press", "tap", "hit", "push", "turn", "enable", "disable", "check", "uncheck", "tick", "untick",
          "toggle", "select", "choose", "pick", "set", "type", "enter", "write", "focus", "scroll", "open", "dismiss",
          "close", "switch", "drag", "hover", "double", "right", "point", "show", "find", "highlight",
          r"go\s+(?:to|back|forward)", r"search\s+for", r"look\s+up", "refresh", "reload")
_SPLIT = re.compile(r"\s*(?:[;.]\s+|,?\s+(?:and\s+)?then\s+|,?\s+and\s+(?=(?:" + "|".join(_VERBS) + r")\b))", re.I)
_KIND_WORDS = r"(?:button|icon|check\s?box|option|chip|tile|field|box|input|radio|setting|toggle|switch|control|menu item|item|tab|slider|knob)"
_NUM = {"one": 1, "once": 1, "two": 2, "twice": 2, "three": 3, "four": 4, "five": 5}
# how far "a bit" is, in wheel notches. a browser moves about 100 px a notch
_FAR = {"a bit": 3, "a little": 3, "a little bit": 3, "slightly": 2, "some": 4, "more": 5, "some more": 5, "a bit more": 3, "a little more": 3,
        "further": 5, "again": 5, "a lot": 10, "a page": 8, "one page": 8, "a screen": 8, "page": 8}


@dataclass(frozen=True)
class Step:
    # click double_click right_click hover drag toggle_on toggle_off toggle select type focus scroll menu key show free
    # jump (target top|bottom), nav (target back|forward|refresh), search (text = what for)
    kind: str
    target: str = ""
    text: str = ""       # what to type. for the pointer gestures: the target as the user said it, kind words and all
    dest: str = ""       # drag only. where it goes: the user's words for the drop target, or "@left" "@right" "@top" "@bottom"
    amount: int = 0      # wheel notches, negative = down
    menu: str = ""
    raw: str = ""        # the user's own words for this step, untouched
    spoken: bool = False # came from speech recognition, so names may be misheard


def _tidy_target(t: str) -> str:
    t = t.strip().strip("\"'“”‘’.,!? ")
    t = re.sub(r"^(?:on|at|the|a|an|that|to)\s+", "", t, flags=re.I)
    t = re.sub(r"^(?:on|at|the|a|an|that|to)\s+", "", t, flags=re.I)
    t = re.sub(r"\s+" + _KIND_WORDS + r"$", "", t, flags=re.I)
    return t.strip()


def _unquote(t: str) -> str:
    t = t.strip()
    if len(t) >= 2 and t[0] in "\"'“‘" and t[-1] in "\"'”’":
        t = t[1:-1]
    return t


_RULES: list[tuple[re.Pattern, object]] = []


def _rule(pattern: str):
    def deco(fn):
        _RULES.append((re.compile(pattern, re.I), fn))
        return fn
    return deco


@_rule(r"^(?:open|click|go to)\s+(?:the\s+)?(?P<menu>[\w -]+?)\s+menu\s*(?:,|and|then|->|>)?\s*(?:and\s+)?(?:then\s+)?(?:choose|select|click|pick|press|hit)\s+(?P<item>.+)$")
def _menu_a(m, raw):
    return Step("menu", target=_tidy_target(m["item"]), menu=m["menu"].strip(), raw=raw)


@_rule(r"^(?:from|in|under)\s+(?:the\s+)?(?P<menu>[\w -]+?)\s+menu\s*,?\s*(?:and\s+)?(?:then\s+)?(?:choose|select|click|pick|press|hit)\s+(?P<item>.+)$")
def _menu_b(m, raw):
    return Step("menu", target=_tidy_target(m["item"]), menu=m["menu"].strip(), raw=raw)


@_rule(r"^(?:choose|select|click|pick)\s+(?P<item>.+?)\s+(?:from|in|under)\s+(?:the\s+)?(?P<menu>[\w -]+?)\s+menu$")
def _menu_c(m, raw):
    return Step("menu", target=_tidy_target(m["item"]), menu=m["menu"].strip(), raw=raw)


@_rule(r"^(?:type|enter|write|input)\s+(?P<text>.+)\s+(?:in\s?to|in|inside)\s+(?:the\s+)?(?P<target>.+)$")
def _type(m, raw):      # the *last* "in" is the one that names the field. "back in five minutes in the note field"
    return Step("type", target=_tidy_target(m["target"]), text=_unquote(m["text"]), raw=raw)


_PAGEISH = r"(?:page|list|window|screen|article|document|site|menu)"
_BACKISH = r"(?:(?:all\s+the\s+way|back|right|straight|up|down)\s+)*"


@_rule(r"^(?:scroll|go|jump|take\s+me|get)\s+" + _BACKISH + r"(?:to\s+)?(?:the\s+)?(?:very\s+)?(?P<edge>top|bottom|start|beginning|end)"
       r"(?:\s+(?:of|in|on)\s+(?:the\s+|this\s+)?" + _PAGEISH + r")?$")
def _jump(m, raw):
    return Step("jump", target="top" if m["edge"].lower() in ("top", "start", "beginning") else "bottom", raw=raw)


@_rule(r"^scroll\s+(?:back\s+)?(?:all\s+the\s+way\s+(?:back\s+)?(?P<a>up|down)|(?P<b>up|down)\s+all\s+the\s+way)$")
def _jump2(m, raw):
    return Step("jump", target="top" if (m["a"] or m["b"]).lower() == "up" else "bottom", raw=raw)


@_rule(r"^(?:go|navigate|take\s+me)\s+(?P<way>back|forwards?)(?:\s+(?:a|one)(?:\s+page)?|\s+to\s+the\s+(?:last|previous|next)(?:\s+page)?)?$")
def _nav(m, raw):
    return Step("nav", target="back" if m["way"].lower() == "back" else "forward", raw=raw)


@_rule(r"^(?:refresh|reload)(?:\s+(?:the\s+|this\s+)?(?:page|site|tab|window))?$")
def _refresh(m, raw):
    return Step("nav", target="refresh", raw=raw)


_PLACE = r"(?:\s+(?:on|in)\s+(?:wikipedia|google|here|(?:this|the)\s+(?:page|site|website|web|internet)))?"


# "search for X", "look up X", "search wikipedia for X". finding the box, typing and enter are the router's job
@_rule(r"^(?:search|do\s+a\s+search)(?:\s+(?:on\s+|in\s+)?(?:wikipedia|google|here|(?:this|the)\s+(?:page|site|website|web|internet)))?\s+for\s+(?P<q>.+?)" + _PLACE + "$")
def _search(m, raw):
    return Step("search", text=_unquote(m["q"]), raw=raw)


@_rule(r"^(?:look\s+up|google|search(?:\s+up)?)\s+(?P<q>.+?)" + _PLACE + "$")
def _search2(m, raw):
    return Step("search", text=_unquote(m["q"]), raw=raw)


@_rule(r"^scroll\s+(?:back\s+)?(?P<dir>up|down)(?:\s+(?P<n>(?!(?:in|on|inside|to|until|till)\b).+?))?(?:\s+(?:in|on|inside)\s+(?:the\s+)?(?P<target>.+))?$")
def _scroll(m, raw):
    n = 3
    if m["n"]:
        w = re.sub(r"\s+times?$", "", m["n"].lower())
        if w in _NUM:
            n = _NUM[w] * 3
        elif w in _FAR:
            n = _FAR[w]
        elif w.isdigit():
            n = int(w)
        else:
            return None         # "scroll down the thing on the left". not ours
        n = max(1, min(10, n))
    return Step("scroll", target=_tidy_target(m["target"] or ""), amount=n if m["dir"].lower() == "up" else -n, raw=raw)


@_rule(r"^(?:turn\s+on|switch\s+on|enable|check|tick)\s+(?P<target>.+)$")
def _on(m, raw):
    return Step("toggle_on", target=_tidy_target(m["target"]), raw=raw)


@_rule(r"^(?:turn|switch)\s+(?P<target>.+?)\s+on$")
def _on2(m, raw):
    return Step("toggle_on", target=_tidy_target(m["target"]), raw=raw)


@_rule(r"^(?:turn\s+off|switch\s+off|disable|uncheck|untick)\s+(?P<target>.+)$")
def _off(m, raw):
    return Step("toggle_off", target=_tidy_target(m["target"]), raw=raw)


@_rule(r"^(?:turn|switch)\s+(?P<target>.+?)\s+off$")
def _off2(m, raw):
    return Step("toggle_off", target=_tidy_target(m["target"]), raw=raw)


@_rule(r"^toggle\s+(?P<target>.+)$")
def _toggle(m, raw):
    return Step("toggle", target=_tidy_target(m["target"]), raw=raw)


@_rule(r"^set\s+(?:the\s+)?(?:\w+\s+)?to\s+(?P<target>.+)$")
def _set(m, raw):
    return Step("select", target=_tidy_target(m["target"]), raw=raw)


@_rule(r"^(?:select|choose|pick)\s+(?P<target>.+)$")
def _select(m, raw):
    return Step("select", target=_tidy_target(m["target"]), raw=raw)


@_rule(r"^focus\s+(?:on\s+)?(?P<target>.+)$")
def _focus(m, raw):
    return Step("focus", target=_tidy_target(m["target"]), raw=raw)


@_rule(r"^(?:press|hit|tap)\s+(?:the\s+)?(?P<key>enter|return|tab|escape|esc|space|backspace)(?:\s+key)?$")
def _key(m, raw):
    return Step("key", target=m["key"].lower(), raw=raw)


@_rule(r"^(?:dismiss|close)\s+(?:the\s+)?(?:dialog|popup|pop-up|message|alert|notice)$")
def _dismiss(m, raw):
    return Step("click", target="dismiss", raw=raw)


@_rule(r"^double[- ]?(?:click|tap)\s+(?:on\s+)?(?P<target>.+)$")
def _double(m, raw):
    return Step("double_click", target=_tidy_target(m["target"]), text=m["target"].strip(), raw=raw)


@_rule(r"^(?:right[- ]?click|secondary[- ]click|context[- ]click)\s+(?:on\s+)?(?P<target>.+)$")
def _right(m, raw):
    return Step("right_click", target=_tidy_target(m["target"]), text=m["target"].strip(), raw=raw)


@_rule(r"^open\s+the\s+(?:context|right[- ]click)\s+menu\s+(?:for|of|on)\s+(?P<target>.+)$")
def _right2(m, raw):
    return Step("right_click", target=_tidy_target(m["target"]), text=m["target"].strip(), raw=raw)


@_rule(r"^(?:hover|mouse|point)\s+(?:over|on|at)\s+(?P<target>.+)$")
def _hover(m, raw):
    return Step("hover", target=_tidy_target(m["target"]), text=m["target"].strip(), raw=raw)


@_rule(r"^(?:move|put|rest)\s+the\s+(?:mouse|pointer|cursor)\s+(?:over|on|onto|to)\s+(?P<target>.+)$")
def _hover2(m, raw):
    return Step("hover", target=_tidy_target(m["target"]), text=m["target"].strip(), raw=raw)


_EDGE = {"left": "@left", "right": "@right", "top": "@top", "bottom": "@bottom", "up": "@top", "down": "@bottom",
         "start": "@left", "beginning": "@left", "end": "@right", "minimum": "@left", "min": "@left", "maximum": "@right", "max": "@right"}


# "drag the volume slider all the way to the right", "drag the knob to the left end", "slide brightness to max"
@_rule(r"^(?:drag|slide|pull|move)\s+(?P<src>.+?)\s+(?:all\s+the\s+way\s+)?(?:(?:to|towards?)\s+)?(?:the\s+|its\s+)?(?:far\s+)?"
       r"(?P<dir>left|right|top|bottom|up|down|start|beginning|end|minimum|min|maximum|max)(?:[- ]?(?:most|hand))?(?:\s+(?:end|edge|side))?$")
def _drag_edge(m, raw):
    return Step("drag", target=_tidy_target(m["src"]), text=m["src"].strip(), dest=_EDGE[m["dir"].lower()], raw=raw)


@_rule(r"^(?:drag|move|pull)\s+(?P<src>.+?)\s+(?:and\s+drop\s+it\s+)?(?:on\s?to|into|onto|over\s+to|on\s+top\s+of|to|on|in)\s+(?P<dst>.+)$")
def _drag(m, raw):
    return Step("drag", target=_tidy_target(m["src"]), text=m["src"].strip(), dest=m["dst"].strip(), raw=raw)


# "show me the export button", "where is the yellow star", "find the Apply button". pointing, never pressing
@_rule(r"^(?:show\s+me|show|where\s+is|where's|where\s+are|find|look\s+for|locate|highlight|point\s+out)\s+(?:where\s+)?(?P<target>.+?)(?:\s+(?:is|are))?$")
def _show(m, raw):
    return Step("show", target=_tidy_target(m["target"]), text=m["target"].strip(), raw=raw)


@_rule(r"^(?:click|press|tap|hit|push)\s+(?:on\s+)?(?P<target>.+)$")
def _click(m, raw):
    return Step("click", target=_tidy_target(m["target"]), raw=raw)


# "open current events", "go to the contents page". on a screen full of links that just means press it
@_rule(r"^(?:open(?:\s+up)?|go\s+to|switch\s+to|navigate\s+to|take\s+me\s+to|visit)\s+(?P<target>.+)$")
def _open(m, raw):
    t = _tidy_target(m["target"])
    return Step("click", target=re.sub(r"\s+menu$", "", t, flags=re.I), raw=raw)


# no field named, so it goes wherever the cursor already is
@_rule(r"^(?:type|write)\s+(?P<text>.+)$")
def _type_here(m, raw):
    return Step("type", text=_unquote(m["text"]), raw=raw)


# how people start a sentence before they get to the point
_LEAD = re.compile(r"^(?:(?:um+|uh+|uhm+|er+|erm+|hm+|ah+|oh|so|well|now|ok|okay|alright|all\s+right|and|then|hey|hi|please|just|pawdive|paw\s+dive"
                   r"|(?:can|could|would|will)\s+you|go\s+ahead\s+and|i\s+(?:want|need)\s+(?:you\s+)?to|(?:i'd|i\s+would)\s+like\s+(?:you\s+)?to)"
                   r"\b[,.]?\s+)+", re.I)
# "thanks" only counts after a comma, or "search for thank you" loses its point
_TAIL = re.compile(r"(?:,?\s+please|,\s*(?:thanks|thank\s+you)|,?\s+for\s+me)[.!?]*$", re.I)


def _point(t: str) -> str:
    """strip the manners off."""
    t = _LEAD.sub("", t)
    for _ in range(2):
        t = _TAIL.sub("", t)
    return t


def normalise(text: str) -> str:
    t = text.strip()
    t = t.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    t = re.sub(r"\s+", " ", t)
    return _point(t).strip().rstrip(".!?").strip()


_VERBS = ("open", "click", "select", "choose", "pick", "press", "type", "enter", "write", "scroll", "turn", "switch", "enable",
          "disable", "check", "uncheck", "tick", "untick", "toggle", "set", "focus", "dismiss", "close", "tap", "hit", "push",
          "drag", "hover", "slide", "move")
_INFLECTED = re.compile(r"^(?P<w>[a-z]+)(?=\s|$)", re.I)


def _base_verb(word: str) -> str | None:
    w = word.lower()
    if w == "chose":
        return "choose"
    for suffix in ("ing", "ed", "es", "d", "s"):
        if w.endswith(suffix):
            stem = w[:-len(suffix)]
            for cand in (stem, stem + "e", stem[:-1] if len(stem) > 2 and stem[-1] == stem[-2] else stem):
                if cand in _VERBS:
                    return cand
    return None


_STUCK = re.compile(r"^(click|press|open|type|select|scroll|search)(?!(?:s|ed|es|er|ing)\b)([a-z]{2,})\b", re.I)
_ARTICLE = re.compile(r"^(?:a|i|the)\s+(?=(?:click|press|tap|open|type|select|scroll|search|turn|go)\b)", re.I)


def _heard(part: str) -> str:
    """speech only. recognisers love turning "open the view menu" into "opened the view menu". if a piece starts
    with a bent form of a command verb, straighten it. the meaning of the command doesn't change, and typed text never comes through here."""
    part = _ARTICLE.sub("", part)       # "uh, click" comes out as "a click"
    m = _INFLECTED.match(part)
    if m and not _base_verb(m["w"]) and m["w"].lower() not in ("opening", "typewriter", "selection"):
        part = _STUCK.sub(r"\1 \2", part)      # "clickman page". the verbs are never the first half of something else here
        m = _INFLECTED.match(part)
    base = _base_verb(m["w"]) if m else None
    return base + part[m.end():] if base else part


def parse_intent(text: str, max_steps: int = 12, spoken: bool = False) -> list[Step]:
    steps = _parse(text, max_steps, spoken)
    return [replace(s, spoken=True) for s in steps] if spoken else steps


def _parse(text: str, max_steps: int, spoken: bool = False) -> list[Step]:
    t = normalise(text)
    if not t:
        return []
    # split on every joiner first, then glue back the one case where the joiner belongs to the command:
    # "open the view menu" means nothing alone, but with "and choose compact mode" after it, it's a menu step.
    # splitting first matters. the other way round, "choose wide mode then click cancel" gets eaten as a menu item name.
    seps = [m.group(0) for m in _SPLIT.finditer(t)]
    parts = _SPLIT.split(t)
    pieces = [(p.strip(), (seps[i].strip(" ,;.") or "then") if i < len(seps) else "") for i, p in enumerate(parts) if p and p.strip()]
    pieces = [(_point(p) or p, sep) for p, sep in pieces]
    if spoken:
        pieces = [(_heard(p), sep) for p, sep in pieces]
    steps: list[Step] = []
    i = 0
    while i < len(pieces):
        one = _parse_one(pieces[i][0])
        if i + 1 < len(pieces) and (one.kind == "free" or _JUST_A_MENU.match(pieces[i][0])):
            joined = _parse_one(f"{pieces[i][0]} {pieces[i][1]} {pieces[i + 1][0]}")
            if joined.kind == "menu":
                steps.append(joined)
                i += 2
                continue
        steps.append(one)
        i += 1
    steps = steps[:max_steps]
    # if any piece of a chain is free-form, the split itself was a guess. hand the whole thing to the model instead
    if len(steps) > 1 and any(s.kind == "free" for s in steps):
        return [Step("free", raw=t)]
    return steps


_JUST_A_MENU = re.compile(r"^(?:open|click|go\s+to|from|in|under)\b.*\bmenu$", re.I)


def _parse_one(part: str) -> Step:
    for rx, fn in _RULES:
        m = rx.match(part)
        step = fn(m, part) if m else None
        if step is not None:
            return step
    return Step("free", raw=part)
