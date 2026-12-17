# SPDX-License-Identifier: Apache-2.0
"""round two's new parts, without a window or a gpu: the gesture schema, the new parser rules, where
accessibility is blind, matching words read off a screen, and the answer prefill."""
import time

import numpy as np
import pytest

from pawdive.core.intents import Step, parse_intent
from pawdive.core.router import blind_rects, focus_rect, route, second_look_box
from pawdive.core.world import WorldState
from pawdive.models import templates as T
from pawdive.models.base import ModelRequest
from pawdive.perception.capture import Frame
from pawdive.perception.text import TextRead, Word, find_text
from pawdive.perception.uia import UiaElement, UiaSnapshot
from pawdive.platform.windows import Rect, WindowInfo
from pawdive.policy import schema as A


# ---- schema

@pytest.mark.parametrize("raw", [
    {"type": "right_click", "x": 10, "y": 20},
    {"type": "hover", "x": 10, "y": 20},
    {"type": "drag", "x": 10, "y": 20, "x2": 200, "y2": 20},
    {"type": "drag", "x": 10, "y": 20, "x2": 10, "y2": 24},
], ids=lambda r: r["type"])
def test_gestures_parse_and_all_count_as_touching_the_desktop(raw):
    a = A.parse_action(raw)
    assert isinstance(a, A.SIDE_EFFECTING) and isinstance(a, A.POINTER_ACTIONS)


@pytest.mark.parametrize("raw", [
    {"type": "drag", "x": 10, "y": 20},                                   # goes nowhere
    {"type": "drag", "x": 10, "y": 20, "x2": 12, "y2": 21},               # a twitch, not a drag
    {"type": "drag", "x": 10, "y": 20, "x2": 200, "y2": 20, "via": [[50, 50]]},
    {"type": "drag", "x": 10, "y": 20, "x2": 40000, "y2": 20},
    {"type": "drag", "x": 10, "y": 20, "x2": 1.5, "y2": 20},
    {"type": "right_click", "x": 10, "y": 20, "times": 2},
    {"type": "hover", "x": 10, "y": 20, "ms": 60000},
    {"type": "middle_click", "x": 10, "y": 20},
], ids=lambda r: str(r)[:50])
def test_sloppy_gestures_are_rejected(raw):
    with pytest.raises(A.ActionRejected):
        A.parse_action(raw)


# ---- parser

@pytest.mark.parametrize("text,kind,target,dest", [
    ("right-click the heart icon", "right_click", "heart", ""),
    ("right click on the bell icon", "right_click", "bell", ""),
    ("double-click the folder icon", "double_click", "folder", ""),
    ("double click Apply", "double_click", "Apply", ""),
    ("hover over the info icon", "hover", "info", ""),
    ("drag the Volume slider all the way to the right", "drag", "Volume", "@right"),
    ("drag the Loudness slider all the way to the left", "drag", "Loudness", "@left"),
    ("drag the Memo card onto the Inbox tray", "drag", "Memo card", "the Inbox tray"),
])
def test_gesture_commands(text, kind, target, dest):
    (s,) = parse_intent(text)
    assert (s.kind, s.target.lower(), s.dest) == (kind, target.lower(), dest)
    assert s.raw == text


def test_gesture_keeps_the_users_own_words_for_the_model():
    (s,) = parse_intent("right-click the heart icon")
    assert s.text == "the heart icon"          # "icon" matters to a model, even if the name matcher drops it


def test_a_gesture_can_be_one_step_of_a_chain():
    a, b = parse_intent("drag the Memo card onto the Inbox tray then click Apply")
    assert (a.kind, a.dest, b.kind, b.target) == ("drag", "the Inbox tray", "click", "Apply")


def test_plain_clicks_still_parse_the_way_they_did():
    (s,) = parse_intent("click Apply")
    assert (s.kind, s.target, s.dest) == ("click", "Apply", "")


# ---- where accessibility can't see

def _el(i, role, name, rect, patterns=("invoke",)):
    return UiaElement(i, role, name, f"Fixture.e{i}", Rect(*rect), True, False, False, True, None, None, None, None,
                      frozenset(patterns), 1, False, (i,))


def _world(*els, client=(0, 0, 800, 600), error=None, truncated=False, frame=True):
    wi = WindowInfo(1, 10, 11, "PawDive Fixture", "Qt", Rect(*client), Rect(*client), "python.exe", 0, False, True, False, 96)
    snap = UiaSnapshot(7, time.perf_counter_ns(), (1,), tuple(els), error=error, truncated=truncated)
    fr = Frame(1, time.perf_counter_ns(), Rect(*client), np.zeros((client[3] - client[1], client[2] - client[0], 4), np.uint8)) if frame else None
    return WorldState(7, 1, time.perf_counter_ns(), wi, 1, (), (1920, 1080), 1, 1.0, snap, fr)


CANVAS = (20, 300, 420, 560)


def test_an_unnamed_leaf_pane_is_a_blind_spot_and_named_things_are_not():
    w = _world(_el(0, "button", "Apply", (20, 20, 120, 50)), _el(1, "group", "", CANVAS), _el(2, "group", "Options", (20, 60, 400, 280)))
    assert blind_rects(w) == [Rect(*CANVAS)]


def test_a_pane_with_children_is_not_blind():
    w = _world(_el(0, "group", "", CANVAS), _el(1, "button", "Inside", (40, 320, 140, 350)))
    assert blind_rects(w) == []


def test_tiny_unnamed_panes_are_ignored_but_small_icon_buttons_count():
    w = _world(_el(0, "pane", "", (0, 0, 30, 30)), _el(1, "button", "", (700, 10, 724, 34)))
    assert blind_rects(w) == [Rect(700, 10, 724, 34)]


def test_a_broken_or_cut_off_tree_claims_nothing():
    assert blind_rects(_world(_el(0, "group", "", CANVAS), error="timeout")) == []
    assert blind_rects(_world(_el(0, "group", "", CANVAS), truncated=True)) == []


def test_focus_is_the_blind_spot_with_a_little_margin():
    w = _world(_el(0, "button", "Apply", (20, 20, 120, 50)), _el(1, "group", "", CANVAS))
    assert focus_rect(w, 0.6) == Rect(14, 294, 426, 566)


def test_no_focus_when_the_blind_spot_is_most_of_the_window_or_there_is_none():
    assert focus_rect(_world(_el(0, "group", "", (0, 0, 800, 560))), 0.6) is None
    assert focus_rect(_world(_el(0, "button", "Apply", (20, 20, 120, 50))), 0.6) is None


def test_second_look_halves_a_wide_window_both_ways():
    assert second_look_box(960, 800, 480, 400, 0.5) == (240, 200, 480, 400)
    assert second_look_box(800, 800, 400, 400, 0.5) == (200, 200, 400, 400)     # square counts as wide


def test_second_look_keeps_whole_rows_in_a_tall_window():
    # the switch is at the right edge and its label at the left. both have to make it into the crop
    assert second_look_box(540, 1120, 475, 560, 0.5) == (0, 398, 540, 324)
    assert second_look_box(960, 1030, 900, 1000, 0.5) == (0, 454, 960, 576)


@pytest.mark.parametrize("w,h", [(960, 800), (540, 1120), (300, 120), (100, 400)])
@pytest.mark.parametrize("fx,fy", [(0, 0), (1, 1), (0.02, 0.97), (0.5, 0.5)])
def test_second_look_never_leaves_the_window_and_always_has_the_first_answer_in_it(w, h, fx, fy):
    x, y, cw, ch = second_look_box(w, h, fx * w, fy * h, 0.5)
    assert x >= 0 and y >= 0 and x + cw <= w and y + ch <= h
    assert x <= fx * w <= x + cw and y <= fy * h <= y + ch


def test_a_window_too_small_to_zoom_into_gets_no_second_look():
    assert second_look_box(90, 80, 40, 40, 0.5) is None


def test_gestures_on_a_named_control_go_straight_to_its_middle():
    w = _world(_el(0, "button", "Apply", (100, 100, 200, 130)))
    for kind in ("right_click", "double_click", "hover"):
        r = route(Step(kind, "Apply"), w)
        assert r.kind == "fast" and r.action == {"type": kind, "x": 150, "y": 115}
        A.parse_action(r.action)
        # a hover is judged by where the pointer ends up. the others by whether anything happened
        assert r.expect.kind == ("pointer" if kind == "hover" else "changed")


def test_a_drag_is_never_routed_blind():
    assert route(Step("drag", "Volume", dest="@right"), _world(_el(0, "button", "Apply", (100, 100, 200, 130)))).kind == "visual"


# ---- matching words read off the screen

def _line(*words, y=100, x=50):
    out = []
    for w in words:
        out.append(Word(w, Rect(x, y, x + 10 * len(w), y + 16)))
        x += 10 * len(w) + 6
    return tuple(out)


def _read(*lines):
    return TextRead(tuple(lines), 1.0)


def test_exact_label_is_found_at_its_middle():
    hit, why = find_text(_read(_line("Turbo", y=40), _line("Quiet", y=80)), "turbo")
    assert why == "exact" and hit.exact and hit.text == "Turbo" and (hit.x, hit.y) == (75, 48)


def test_a_label_spanning_words_is_one_hit():
    hit, why = find_text(_read(_line("Export", "PDF"), _line("Export", "PNG", y=140)), "Export PDF")
    assert why == "exact" and hit.text == "Export PDF" and hit.rect == Rect(50, 100, 146, 116)


def test_two_places_saying_the_same_thing_is_ambiguous_not_a_coin_flip():
    hit, why = find_text(_read(_line("Save", y=40), _line("Save", y=200)), "Save")
    assert hit is None and why == "ambiguous"


def test_a_label_on_its_own_line_beats_the_same_word_inside_a_sentence():
    hit, why = find_text(_read(_line("Turbo", "mode", "is", "faster", y=40), _line("Turbo", y=200)), "Turbo")
    assert why == "exact" and hit.whole_line and hit.y == 208


def test_one_misread_letter_in_a_long_word_is_a_near_match():
    hit, why = find_text(_read(_line("Notifcations")), "Notifications")
    assert why == "fuzzy" and hit is not None and not hit.exact


@pytest.mark.parametrize("seen,asked", [("Eco", "Echo"), ("Save", "Send"), ("PNG", "PDF"), ("Export PNG", "Export PDF")])
def test_short_or_different_words_never_near_match(seen, asked):
    hit, why = find_text(_read(_line(*seen.split())), asked)
    assert hit is None and why == "none"


def test_nothing_to_look_for_finds_nothing():
    assert find_text(_read(_line("Apply")), "") == (None, "none")
    assert find_text(_read(), "Apply") == (None, "none")


# ---- answer prefill

def _req(mode="ground", prefill=True):
    return ModelRequest("click the star", b"", (640, 480), mode, (), 96, prefill=prefill)


def test_prefill_only_for_pointing_questions_on_families_that_have_one():
    assert T.prefill_for("qwen3vl", _req()) is not None
    assert T.prefill_for("qwen3vl", _req(prefill=False)) is None
    assert T.prefill_for("qwen3vl", _req(mode="agent")) is None
    assert T.prefill_for("mai_ui", _req()) is None


@pytest.mark.parametrize("said", ["512, 300", "512, 300]}}\n</tool_call>", "512, 300] and then some rambling"])
def test_a_prefilled_answer_is_stitched_back_into_something_the_parser_reads(said):
    head, _ = T.GROUND_PREFILL["qwen3vl"]
    for text in (said, head + said):          # servers differ on whether they echo the head back
        full = T.complete_prefilled("qwen3vl", text)
        assert full.startswith(head) and full.count("<tool_call>") == 1 and '"coordinate": [512, 300]}}' in full


def test_report_numbers_keep_their_zeros():
    from pawdive.report import _num
    assert _num(209.8, " ms", 0) == "210 ms" and _num(1200.0, " ms", 0) == "1200 ms"
    assert _num(1.50, " ms") == "1.5 ms" and _num(20.0) == "20" and _num(0.0, digits=0) == "0" and _num(40) == "40"
