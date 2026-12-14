# SPDX-License-Identifier: Apache-2.0
import pytest

from pawdive.policy import schema as A

REF = {"observation_id": 3, "index": 1}

GOOD = [
    {"type": "click", "x": 10, "y": 20},
    {"type": "double_click", "x": 0, "y": 0},
    {"type": "scroll", "x": 5, "y": 5, "notches": -3},
    {"type": "type_text", "text": "hello there", "target": REF},
    {"type": "key_chord", "keys": ["Enter"]},
    {"type": "key_chord", "keys": ["shift", "tab"]},
    {"type": "key_chord", "keys": ["esc"]},
    {"type": "focus_element", "target": REF},
    {"type": "invoke_element", "target": REF, "verb": "toggle"},
    {"type": "wait", "ms": 250},
    {"type": "ask_user", "question": "which one?"},
    {"type": "finish", "status": "success"},
    {"type": "annotate", "x": 1, "y": 2, "w": 30, "h": 40, "label": "here"},
]

BAD = [
    {"type": "click", "x": float("nan"), "y": 1},
    {"type": "click", "x": float("inf"), "y": 1},
    {"type": "click", "x": 1.5, "y": 1},
    {"type": "click", "x": "1", "y": 1},
    {"type": "click", "x": True, "y": 1},
    {"type": "click", "x": 1},
    {"type": "click", "x": 40000, "y": 1},
    {"type": "click", "x": 1, "y": 1, "button": "right"},
    {"type": "click", "x": 1, "y": 1, "then": {"type": "click", "x": 2, "y": 2}},
    {"type": "scroll", "x": 1, "y": 1, "notches": 0},
    {"type": "scroll", "x": 1, "y": 1, "notches": 11},
    {"type": "type_text", "text": "", "target": REF},
    {"type": "type_text", "text": "x" * 201, "target": REF},
    {"type": "type_text", "text": "a\nb", "target": REF},
    {"type": "type_text", "text": "a\x1bb", "target": REF},
    {"type": "type_text", "text": "no target"},
    {"type": "type_text", "text": "hi", "target": {"observation_id": -1, "index": 0}},
    {"type": "key_chord", "keys": ["win", "r"]},
    {"type": "key_chord", "keys": ["alt", "f4"]},
    {"type": "key_chord", "keys": ["ctrl", "alt", "delete"]},
    {"type": "key_chord", "keys": ["ctrl", "v"]},
    {"type": "key_chord", "keys": ["ctrl", "c"]},
    {"type": "key_chord", "keys": []},
    {"type": "key_chord", "keys": "enter"},
    {"type": "invoke_element", "target": REF, "verb": "destroy"},
    {"type": "wait", "ms": 0},
    {"type": "wait", "ms": 999999},
    {"type": "finish", "status": "probably"},
    {"type": "run", "cmd": "calc"},
    {"type": "shell", "command": "whoami"},
    {"type": "drag", "x": 1, "y": 1},
    {"type": None},
    {},
]


@pytest.mark.parametrize("raw", GOOD, ids=lambda r: r["type"])
def test_valid_actions_parse(raw):
    a = A.parse_action(raw)
    assert a.type == raw["type"]


@pytest.mark.parametrize("raw", BAD, ids=lambda r: str(r)[:48])
def test_invalid_actions_are_rejected(raw):
    with pytest.raises(A.ActionRejected):
        A.parse_action(raw)


@pytest.mark.parametrize("raw", ["click", None, 42, [1, 2], b"click"])
def test_non_objects_are_rejected(raw):
    with pytest.raises(A.ActionRejected):
        A.parse_action(raw)


def test_actions_are_frozen():
    a = A.parse_action({"type": "click", "x": 1, "y": 2})
    with pytest.raises(Exception):
        a.x = 99


def test_key_aliases_normalise():
    assert A.parse_action({"type": "key_chord", "keys": ["ESC"]}).keys == ("escape",)
    assert A.parse_action({"type": "key_chord", "keys": ["Return"]}).keys == ("enter",)


def test_describe_never_carries_typed_text():
    a = A.parse_action({"type": "type_text", "text": "my secret words", "target": REF})
    d = A.describe(a)
    assert "secret" not in str(d) and d["text"] == "<15 chars>"


def test_only_some_actions_reach_the_os():
    assert isinstance(A.parse_action({"type": "click", "x": 1, "y": 1}), A.SIDE_EFFECTING)
    assert not isinstance(A.parse_action({"type": "wait", "ms": 5}), A.SIDE_EFFECTING)
    assert not isinstance(A.parse_action({"type": "finish", "status": "success"}), A.SIDE_EFFECTING)
