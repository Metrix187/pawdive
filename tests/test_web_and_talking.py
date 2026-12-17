# SPDX-License-Identifier: Apache-2.0
"""web pages and normal speech. the pages here are hand-built snapshots, the real ones live in
scripts/experiments/web_spoken.py because a test suite shouldn't need wikipedia to be up."""
import time
from dataclasses import replace

import numpy as np
import pytest

from fixtures.spoken import CONTROLS, DEV, FRESH
from pawdive.core.intents import parse_intent
from pawdive.core.router import elsewhere, other_name, route
from pawdive.core.verify import Expect
from pawdive.core.world import WindowPin, WorldState
from pawdive.perception.uia import UiaElement, UiaSnapshot, _label_near
from pawdive.platform import windows as W
from pawdive.platform.windows import Rect, WindowInfo
from pawdive.policy import schema as A
from pawdive.policy.gate import ApprovalStore, Gate, Proposal
from pawdive.policy.stop import StopController
from pawdive.voice.asr import StreamingAsr, tidy_final


def el(i, role, name, rect=(100, 200, 200, 230), patterns=("invoke",), **kw):
    e = UiaElement(i, role, name, "", Rect(*rect), True, False, kw.pop("focused", False), True, None, None, None, kw.pop("value", None),
                   frozenset(patterns), 1, False, (i,))
    return replace(e, **kw)


def page(*els, exe="chrome.exe", scrolled=0.0, doc=None):
    wi = WindowInfo(1, 10, 11, "a page", "Chrome_WidgetWin_1", Rect(0, 0, 900, 800), Rect(0, 100, 900, 800), exe, 5, False, True, False, 96)
    snap = UiaSnapshot(7, time.perf_counter_ns(), (1,), tuple(els))
    if exe == "chrome.exe":
        snap = replace(snap, page=Rect(0, 100, 900, 800), page_index=doc, scrolled=scrolled)
    return WorldState(7, 1, time.perf_counter_ns(), wi, 1, (), (1920, 1080), 1, 1.0, snap, None)


def say(text):
    (s,) = parse_intent(text, spoken=True)
    return s


# ---- how people actually talk

@pytest.mark.parametrize("text,kind,target", [
    ("um, can you click cancel for me?", "click", "cancel"),
    ("okay, now click on help", "click", "help"),
    ("I need you to press finish", "click", "finish"),
    ("a click save a copy", "click", "save a copy"),        # "uh, click save a copy"
    ("clickman page", "click", "man page"),
    ("go to the bottom of the page", "jump", "bottom"),
    ("scroll back up to the top", "jump", "top"),
    ("go back", "nav", "back"),
    ("refresh the page please", "nav", "refresh"),
    ("where's the search box", "show", "search"),
])
def test_manners_and_mumbling(text, kind, target):
    s = say(text)
    assert s.kind == kind and s.target.lower().startswith(target)


def test_the_last_in_is_the_one_that_names_the_field():
    s = say("write back in five minutes in the note field")
    assert (s.kind, s.text, s.target.lower()) == ("type", "back in five minutes", "note")


def test_searching_for_thank_you_keeps_the_thank_you():
    assert say("search for thank you").text == "thank you"


def test_every_phrase_we_paid_a_voice_actor_for_parses():
    from scripts.experiments.spoken import became, pretend_world
    w = pretend_world()
    assert CONTROLS
    wrong = [(said, became(said, w)) for said, want in DEV + FRESH if became(said, w) != [tuple(x) for x in want]]
    assert wrong == []


# ---- picking the right link

def test_main_page_is_not_the_main_menu():
    r = route(say("click on main page"), page(el(0, "button", "Main menu"), el(1, "link", "Donate")))
    assert r.kind not in ("fast",)


def test_but_an_exact_name_minus_the_word_link_still_works():
    r = route(say("open the help page"), page(el(0, "link", "Help"), el(1, "link", "Donate")))
    assert r.kind == "fast" and r.action["target"]["index"] == 0


def test_something_further_down_gets_scrolled_to_first_and_never_pressed_blind():
    w = page(el(0, "link", "Privacy policy", rect=(10, 9000, 90, 9020), away=True))
    r = route(say("click privacy policy"), w)
    assert r.action["verb"] == "reveal" and not r.done


def test_half_a_match_off_screen_is_not_a_match():
    w = page(el(0, "link", "Mammal Species of the World", rect=(10, 9000, 90, 9020), away=True))
    assert route(say("click on mammal"), w).kind == "visual"


def test_we_only_go_looking_down_the_page_when_its_not_right_here():
    here = page(el(0, "link", "Talk"))
    assert elsewhere(say("click talk"), here) == () and elsewhere(say("click history"), here) == ("history",)
    assert elsewhere(say("click history"), page(el(0, "link", "Talk"), exe="notepad.exe")) == ()


def test_the_model_pointing_at_a_link_with_another_name_is_an_objection():
    w = page(el(0, "link", "Introduction", rect=(100, 200, 200, 230)))
    assert other_name(say("click on tutorial"), w, 150, 215) == "Introduction"
    assert other_name(say("click on the introduction link"), w, 150, 215) is None
    assert other_name(say("click the heart icon"), w, 150, 215) is None       # looks are the model's job


def test_already_at_the_bottom_means_nothing_to_do():
    doc = el(0, "other", "a page", rect=(0, 100, 900, 800), patterns=(), focused=True)
    assert route(say("go to the bottom"), page(doc, doc=0, scrolled=100.0)).kind == "noop"
    r = route(say("go to the bottom"), page(doc, doc=0, scrolled=0.0))
    assert r.action == {"type": "key_chord", "keys": ["ctrl", "end"]} and r.expect.kind == "scrolled"


def test_the_smallest_focused_thing_is_the_one_with_the_keyboard():
    w = page(el(0, "window", "w", rect=(0, 0, 900, 800), focused=True), el(1, "edit", "Address and search bar", rect=(50, 40, 500, 70), focused=True, nonclient=True))
    assert w.uia.focused().index == 1


def test_a_nameless_box_borrows_the_word_beside_it():
    words = [el(0, "text", "Card number:", rect=(10, 200, 95, 220)), el(1, "text", "Something else", rect=(10, 400, 95, 420))]
    assert _label_near(Rect(100, 198, 300, 224), words) == "Card number"


# ---- the gate

def gate(cfg, monkeypatch, exe="chrome.exe"):
    cfg = cfg.model_copy(update={"session": cfg.session.model_copy(update={"fixture_only": False, "primary_monitor_only": False})})
    monkeypatch.setattr(W, "foreground_hwnd", lambda: 1)
    monkeypatch.setattr(W, "input_desktop_ok", lambda: True)
    stop = StopController()
    g = Gate(cfg, stop, None, ApprovalStore(30))
    g.bind_session("s", WindowPin(1, 10, 11, 5, f"C:\\x\\{exe}", "a page", "app"), True)
    epoch = stop.arm()

    def ask(world, action, source="fast", remote=False):
        n = ask.n = getattr(ask, "n", 0) + 1
        return g.evaluate(Proposal(n, A.parse_action(action), "s", epoch, 7, 1, time.perf_counter_ns(), source, n, remote=remote), world)
    return ask


BACK = {"type": "key_chord", "keys": ["alt", "left"]}


def press(i, verb="invoke"):
    return {"type": "invoke_element", "target": {"observation_id": 7, "index": i}, "verb": verb}


def test_going_back_takes_the_users_words_and_a_browser(cfg, monkeypatch):
    ask, w = gate(cfg, monkeypatch), page(el(0, "link", "x"))
    assert ask(w, BACK).verdict == "allow"
    assert ask(w, BACK, source="model").verdict == "deny"
    assert ask(w, BACK, remote=True).verdict == "confirm"
    assert gate(cfg, monkeypatch, "notepad.exe")(page(el(0, "link", "x"), exe="notepad.exe"), BACK).verdict == "deny"


def test_keys_dont_go_to_the_address_bar(cfg, monkeypatch):
    ask = gate(cfg, monkeypatch)
    d = ask(page(el(0, "edit", "Address and search bar", focused=True, nonclient=True)), {"type": "key_chord", "keys": ["enter"]})
    assert (d.verdict, d.reason) == ("deny", "window_chrome")


def test_out_of_view_can_be_scrolled_to_but_not_pressed(cfg, monkeypatch):
    ask, w = gate(cfg, monkeypatch), page(el(0, "link", "Privacy policy", rect=(10, 9000, 90, 9020), away=True))
    assert ask(w, press(0)).reason == "target_out_of_view"
    assert ask(w, press(0, "reveal")).verdict == "allow"
    assert ask(w, press(0, "reveal"), remote=True).verdict == "confirm"      # another program asking still needs a yes


def test_risky_links_are_risky_on_the_web_too(cfg, monkeypatch):
    assert gate(cfg, monkeypatch)(page(el(0, "button", "Delete account")), press(0)).reason == "risky_target"


# ---- the second pair of ears

def test_tidying_what_the_second_model_wrote():
    assert tidy_final("Click apply.") == "click apply"


class _Rec:
    """stands in for the live recogniser. scripted, so we can end a sentence wherever we like."""
    def __init__(self, script):
        self.script, self.at = script, 0
    create_stream = lambda self: self
    accept_waveform = lambda self, *a: None
    is_ready = lambda self, s: False
    reset = lambda self, s: None

    def get_result(self, s):
        return self.script[self.at][0]

    def is_endpoint(self, s):
        return self.script[self.at][1]


def _ears(script, second):
    a = StreamingAsr.__new__(StreamingAsr)
    a._rec, a._stream, a._second, a.second_ms = _Rec(script), None, object(), []
    a._last, a._fed, a._heard, a._held = "", 0, [], ""
    said = iter(second)
    a._listen_again = lambda first: next(said)
    out = []
    for i in range(len(script)):
        a._rec.at = i
        a._stream = a._rec
        out += [e.text for e in a.feed(np.zeros(1600, np.float32)) if e.kind == "final"]
    return out


def test_a_sentence_left_hanging_keeps_the_mic_open():
    got = _ears([("CLICK ON THE", True), ("HELP LINK", True)], ["click on the", "click on the help link"])
    assert got == ["click on the help link"]


def test_but_not_forever():
    assert _ears([("CLICK ON THE", True), ("", True)], ["click on the"]) == ["click on the"]


def test_no_second_model_is_a_shrug_not_a_crash(cfg, tmp_path):
    a = StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s, final_dir=tmp_path)
    assert a._second is None and a.second_error.startswith("missing")


def test_expect_remembers_the_element_by_its_own_id():
    assert Expect("focus", rid=(1, 2)).rid == (1, 2)
