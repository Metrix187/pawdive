# SPDX-License-Identifier: Apache-2.0
"""the complete list of things PawDive can do to a desktop. if it isn't a
class in this file it can't happen, whatever the model says.

strict on purpose: unknown keys, unknown actions, NaN, bools-as-ints and
oversize strings all bounce here before policy even looks at them.
"""
from __future__ import annotations

import math
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter, field_validator

MAX_TEXT = 200
MAX_WAIT_MS = 3000
MAX_SCROLL_NOTCHES = 10
COORD_LIMIT = 32767

# single keys and chords that make sense inside one app window. anything with
# win, alt+tab, alt+f4, ctrl+esc, alt+space and friends is simply not in here.
ALLOWED_CHORDS: frozenset[tuple[str, ...]] = frozenset({
    ("enter",), ("tab",), ("shift", "tab"), ("escape",), ("space",), ("backspace",), ("delete",),
    ("up",), ("down",), ("left",), ("right",), ("home",), ("end",), ("pageup",), ("pagedown",),
    ("ctrl", "a"), ("ctrl", "home"), ("ctrl", "end"),
    ("alt", "left"), ("alt", "right"), ("f5",),       # browser back / forward / reload. the gate is pickier about these
})
BROWSERS = frozenset({"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "vivaldi.exe", "opera.exe"})
NAV_CHORDS: frozenset[tuple[str, ...]] = frozenset({("alt", "left"), ("alt", "right"), ("f5",)})
_KEY_ALIASES = {"esc": "escape", "return": "enter", "control": "ctrl", "page_up": "pageup", "page_down": "pagedown",
                "pgup": "pageup", "pgdn": "pagedown", "del": "delete", "arrowup": "up", "arrowdown": "down",
                "arrowleft": "left", "arrowright": "right"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


Coord = Annotated[StrictInt, Field(ge=-COORD_LIMIT, le=COORD_LIMIT)]


class ElementRef(_Strict):
    """points at a UIA element from one specific snapshot. stale snapshot, dead ref."""
    observation_id: Annotated[StrictInt, Field(ge=0)]
    index: Annotated[StrictInt, Field(ge=0, le=5000)]


class Click(_Strict):
    type: Literal["click"]
    x: Coord
    y: Coord


class DoubleClick(_Strict):
    type: Literal["double_click"]
    x: Coord
    y: Coord


class RightClick(_Strict):
    type: Literal["right_click"]
    x: Coord
    y: Coord


class Hover(_Strict):
    """park the pointer on something and leave it there. no buttons."""
    type: Literal["hover"]
    x: Coord
    y: Coord


class Drag(_Strict):
    """left button down at (x, y), up at (x2, y2). both ends get judged by the gate, not just the start."""
    type: Literal["drag"]
    x: Coord
    y: Coord
    x2: Coord
    y2: Coord

    @field_validator("y2")
    @classmethod
    def _goes_somewhere(cls, v: int, info) -> int:
        d = info.data
        if "x" in d and "y" in d and "x2" in d and abs(d["x2"] - d["x"]) < 4 and abs(v - d["y"]) < 4:
            raise ValueError("a drag that doesn't move is a click, ask for a click")
        return v


class Scroll(_Strict):
    type: Literal["scroll"]
    x: Coord
    y: Coord
    notches: Annotated[StrictInt, Field(ge=-MAX_SCROLL_NOTCHES, le=MAX_SCROLL_NOTCHES)]

    @field_validator("notches")
    @classmethod
    def _nonzero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("scrolling by zero is not a thing")
        return v


class TypeText(_Strict):
    type: Literal["type_text"]
    text: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]
    target: ElementRef

    @field_validator("text")
    @classmethod
    def _printable(cls, v: str) -> str:
        # no newlines/tabs/escapes sneaking in as "text". those are key chords and get judged as such
        if any((not ch.isprintable()) for ch in v):
            raise ValueError("control characters are not text")
        return v


class KeyChord(_Strict):
    type: Literal["key_chord"]
    keys: Annotated[tuple[str, ...], Field(min_length=1, max_length=3)]

    @field_validator("keys", mode="before")
    @classmethod
    def _normalise(cls, v):
        if isinstance(v, (list, tuple)) and all(isinstance(k, str) for k in v):
            return tuple(_KEY_ALIASES.get(k.strip().lower(), k.strip().lower()) for k in v)
        return v

    @field_validator("keys")
    @classmethod
    def _allowlisted(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if v not in ALLOWED_CHORDS:
            raise ValueError(f"chord {'+'.join(v)} is not on the allowlist")
        return v


class FocusElement(_Strict):
    type: Literal["focus_element"]
    target: ElementRef


class InvokeElement(_Strict):
    type: Literal["invoke_element"]
    target: ElementRef
    verb: Literal["invoke", "toggle", "select", "expand", "reveal"] = "invoke"


class Wait(_Strict):
    type: Literal["wait"]
    ms: Annotated[StrictInt, Field(ge=1, le=MAX_WAIT_MS)]


class AskUser(_Strict):
    type: Literal["ask_user"]
    question: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]


class Finish(_Strict):
    type: Literal["finish"]
    status: Literal["success", "failure"]


class Annotate(_Strict):
    """display only. draws a box, touches nothing."""
    type: Literal["annotate"]
    x: Coord
    y: Coord
    w: Annotated[StrictInt, Field(ge=1, le=COORD_LIMIT)]
    h: Annotated[StrictInt, Field(ge=1, le=COORD_LIMIT)]
    label: Annotated[str, Field(max_length=60)] = ""


Action = Annotated[
    Union[Click, DoubleClick, RightClick, Hover, Drag, Scroll, TypeText, KeyChord, FocusElement, InvokeElement, Wait, AskUser,
          Finish, Annotate],
    Field(discriminator="type"),
]
_ADAPTER: TypeAdapter = TypeAdapter(Action)

# actions that reach the OS. the rest only change PawDive's own state
SIDE_EFFECTING = (Click, DoubleClick, RightClick, Hover, Drag, Scroll, TypeText, KeyChord, FocusElement, InvokeElement)
POINTER_ACTIONS = (Click, DoubleClick, RightClick, Hover, Drag, Scroll)


class ActionRejected(ValueError):
    pass


def _reject_weird_numbers(obj, path="action") -> None:
    # pydantic's strict mode already refuses floats for ints, this is the belt to
    # that suspenders: nothing non-finite gets as far as a validator error message
    if isinstance(obj, float) and not math.isfinite(obj):
        raise ActionRejected(f"{path}: non-finite number")
    if isinstance(obj, dict):
        for k, v in obj.items():
            _reject_weird_numbers(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _reject_weird_numbers(v, f"{path}[{i}]")


def parse_action(raw: object):
    """dict in, validated frozen action out, or ActionRejected. never evals anything."""
    if not isinstance(raw, dict):
        raise ActionRejected("action must be an object")
    _reject_weird_numbers(raw)
    try:
        return _ADAPTER.validate_python(raw)
    except Exception as e:  # pydantic's error type, flattened so callers don't import it
        raise ActionRejected(str(e).splitlines()[0] + " | " + "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in getattr(e, "errors", lambda: [])()
        )) from None


def describe(action) -> dict:
    """log-safe summary. typed text and questions are reduced to a length."""
    d = action.model_dump()
    if "text" in d:
        d["text"] = f"<{len(d['text'])} chars>"
    if "question" in d:
        d["question"] = f"<{len(d['question'])} chars>"
    return d
