# SPDX-License-Identifier: Apache-2.0
import time

import pytest

from pawdive.core.intents import Step, parse_intent
from pawdive.core.router import route
from pawdive.core.world import WorldState
from pawdive.perception.uia import UiaElement, UiaSnapshot
from pawdive.platform.windows import Rect, WindowInfo
from pawdive.policy import schema as A


def kinds(text, **kw):
    return [s.kind for s in parse_intent(text, **kw)]


@pytest.mark.parametrize("text,kind,target", [
    ("click Apply", "click", "Apply"),
    ("Please click the Apply button.", "click", "Apply"),
    ("press Save draft", "click", "Save draft"),
    ("turn on Enable notifications", "toggle_on", "Enable notifications"),
    ("turn Auto-save off", "toggle_off", "Auto-save"),
    ("uncheck Auto-save", "toggle_off", "Auto-save"),
    ("toggle Dark mode", "toggle", "Dark mode"),
    ("select High", "select", "High"),
    ("set priority to Low", "select", "Low"),
    ("focus the Note field", "focus", "Note"),
])
def test_single_commands(text, kind, target):
    steps = parse_intent(text)
    assert len(steps) == 1 and steps[0].kind == kind and steps[0].target == target


def test_type_keeps_the_text_verbatim():
    (s,) = parse_intent('type "Hello, World" into the Note field')
    assert s.kind == "type" and s.text == "Hello, World" and s.target == "Note"


def test_scroll_direction_and_amount():
    (down,) = parse_intent("scroll down in the list")
    (up,) = parse_intent("scroll up twice")
    assert down.kind == "scroll" and down.amount < 0
    assert up.amount == 6


def test_key_presses_are_their_own_kind():
    (s,) = parse_intent("press enter")
    assert s.kind == "key" and s.target == "enter"


@pytest.mark.parametrize("text", [
    "open the View menu and choose Compact mode",
    "from the View menu choose Compact mode",
    "in the view menu and choose compact mode",
    "choose Compact mode from the View menu",
])
def test_menu_forms(text):
    (s,) = parse_intent(text)
    assert s.kind == "menu" and s.menu.lower() == "view" and s.target.lower() == "compact mode"


def test_chains_split_into_steps():
    assert kinds("click Apply then click Cancel") == ["click", "click"]
    assert kinds("turn on Auto-save, then select High and press Add one") == ["toggle_on", "select", "click"]


def test_a_menu_step_does_not_swallow_what_follows():
    steps = parse_intent("open the View menu and choose Wide mode then click Cancel")
    assert [s.kind for s in steps] == ["menu", "click"]
    assert steps[0].target == "Wide mode" and steps[1].target == "Cancel"


def test_anything_unclear_goes_to_the_model_whole():
    assert kinds("make the settings look sensible") == ["free"]
    steps = parse_intent("click Apply then do whatever seems right")
    assert len(steps) == 1 and steps[0].kind == "free" and "whatever" in steps[0].raw


def test_step_budget_caps_a_chain():
    assert len(parse_intent(" then ".join(["click Apply"] * 30), max_steps=5)) == 5


def test_empty_input_is_no_steps():
    assert parse_intent("") == [] and parse_intent("   ...  ") == []


def test_spoken_flag_only_when_asked():
    assert not parse_intent("click Apply")[0].spoken
    assert parse_intent("click apply", spoken=True)[0].spoken


# ---- router, against a hand-built world

def _el(i, role, name, rect=(100, 100, 200, 130), patterns=("invoke",), toggle=None, focused=False, hwnd=1, value=None, enabled=True):
    return UiaElement(i, role, name, f"Fixture.{name.lower().replace(' ', '_')}", Rect(*rect), enabled, False, focused, True, toggle, None, None,
                      value, frozenset(patterns), hwnd, False, (i,))


def _world(*els, popups=()):
    wi = WindowInfo(1, 10, 11, "PawDive Fixture", "Qt", Rect(0, 0, 800, 600), Rect(8, 40, 792, 592), "python.exe", 0, False, True, False, 96)
    snap = UiaSnapshot(7, time.perf_counter_ns(), (1,), tuple(els))
    return WorldState(7, 1, time.perf_counter_ns(), wi, 1, tuple(popups), (1920, 1080), 1, 1.0, snap, None)


def test_named_button_goes_the_fast_way_and_the_action_is_schema_valid():
    w = _world(_el(0, "button", "Apply"), _el(1, "button", "Cancel"))
    r = route(Step("click", "Apply"), w)
    assert r.kind == "fast" and r.action == {"type": "invoke_element", "target": {"observation_id": 7, "index": 0}, "verb": "invoke"}
    A.parse_action(r.action)


def test_unknown_name_falls_to_the_model():
    assert route(Step("click", "star icon"), _world(_el(0, "button", "Apply"))).kind == "visual"


def test_ambiguous_name_asks_instead_of_guessing():
    w = _world(_el(0, "button", "Save draft"), _el(1, "button", "Save copy"))
    assert route(Step("click", "Save"), w).kind == "ask"
    assert route(Step("click", "Save copy"), w).kind == "fast"


def test_toggle_that_is_already_right_is_a_noop():
    w = _world(_el(0, "checkbox", "Auto-save", patterns=("toggle",), toggle=1))
    assert route(Step("toggle_on", "Auto-save"), w).kind == "noop"
    r = route(Step("toggle_off", "Auto-save"), w)
    assert r.kind == "fast" and r.action["verb"] == "toggle" and r.expect.kind == "toggle"


def test_toggling_a_plain_button_fails_cleanly():
    assert route(Step("toggle_on", "Apply"), _world(_el(0, "button", "Apply"))).kind == "fail"


def test_typing_focuses_first_then_types():
    w = _world(_el(0, "edit", "Note", patterns=("value",)))
    first = route(Step("type", "Note", text="hi"), w)
    assert first.action["type"] == "focus_element" and first.done is False
    w2 = _world(_el(0, "edit", "Note", patterns=("value",), focused=True, value="oh "))
    second = route(Step("type", "Note", text="hi"), w2)
    assert second.action["type"] == "type_text" and second.action["text"] == "hi" and second.expect.want == "oh hi"


def test_typing_never_goes_to_the_model():
    assert route(Step("type", "Mystery field", text="hi"), _world(_el(0, "button", "Apply"))).kind == "fail"


def test_disabled_controls_do_not_match():
    assert route(Step("click", "Apply"), _world(_el(0, "button", "Apply", enabled=False))).kind == "visual"


def test_free_steps_always_need_the_model():
    assert route(Step("free", raw="tidy up"), _world()).kind == "visual"


def test_menu_is_two_phases():
    bar = _el(0, "menuitem", "View", rect=(10, 40, 60, 60))
    w = _world(bar)
    r0 = route(Step("menu", "Compact mode", menu="View"), w, phase=0)
    assert r0.kind == "fast" and r0.action["type"] == "click" and r0.done is False
    item = _el(1, "menuitem", "Compact mode", rect=(10, 60, 160, 84), hwnd=99)
    r1 = route(Step("menu", "Compact mode", menu="View"), _world(bar, item, popups=(99,)), phase=1)
    assert r1.kind == "fast" and (r1.action["x"], r1.action["y"]) == item.rect.center()


def test_misheard_names_only_match_for_speech():
    w = _world(_el(0, "checkbox", "Enable notifications", patterns=("toggle",), toggle=0), _el(1, "button", "Apply"))
    assert route(Step("toggle_on", "an able notifications"), w).kind == "visual"
    assert route(Step("toggle_on", "an able notifications", spoken=True), w).kind == "fast"
    # nothing remotely like it: speech doesn't get to guess either
    assert route(Step("click", "purple elephant", spoken=True), w).kind == "visual"


# speech only: a bent command verb gets straightened, typed text is left exactly as written
@pytest.mark.parametrize("heard, kind", [
    ("opened the view menu and choose compact mode", "menu"),
    ("clicked apply", "click"),
    ("selects high", "select"),
    ("typed hello into the note field", "type"),
    ("turning on auto-save", "toggle_on"),
])
def test_spoken_verb_forms(heard, kind):
    assert parse_intent(heard, spoken=True)[0].kind == kind


def test_typed_text_is_never_reinterpreted():
    assert parse_intent("opened the view menu and choose compact mode")[0].kind == "free"
    assert parse_intent("clicked apply")[0].kind == "free"


def test_spoken_fix_leaves_other_words_alone():
    steps = parse_intent("click the closed button", spoken=True)
    assert steps[0].kind == "click" and steps[0].target.startswith("closed")
    assert parse_intent("this is fine", spoken=True)[0].kind == "free"


@pytest.mark.parametrize("text,target", [
    ("show me the yellow star icon", "yellow star"), ("where is the Apply button", "Apply"), ("find Export PDF", "Export PDF"),
    ("show me where the Save copy button is", "Save copy"), ("highlight the bell icon", "bell"), ("where's the heart icon?", "heart"),
    ("locate the Note field", "Note"), ("point out the Cancel button", "Cancel"),
])
def test_asking_where_something_is_never_parses_as_pressing_it(text, target):
    steps = parse_intent(text)
    assert [s.kind for s in steps] == ["show"] and steps[0].target == target


def test_show_and_do_can_share_a_sentence():
    assert [(s.kind, s.target) for s in parse_intent("click Apply then show me the moon icon")] == [("click", "Apply"), ("show", "moon")]
    assert [s.kind for s in parse_intent("hover over the info icon")] == ["hover"]          # "point at" still means the pointer
