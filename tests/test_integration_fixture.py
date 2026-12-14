# SPDX-License-Identifier: Apache-2.0
"""real fixture window, real SendInput, real UI Automation, no model. the fixture's own state is the judge."""
import time

import pytest

from fixtures.client import state_delta
from pawdive.core.state import S
from pawdive.perception.capture import grab_region
from pawdive.platform import windows as W


def run(rig, text, timeout=20):
    rig.ensure_ready()
    before = rig.fx.state()
    res = rig.ctl.submit(text).wait(timeout)
    time.sleep(0.2)
    return res, state_delta(before, rig.fx.state())


@pytest.fixture(autouse=True)
def clean(rig):
    rig.prepare()
    yield


def test_environment_is_an_interactive_desktop(rig):
    assert W.input_desktop_ok()
    assert W.window_info(rig.fx.hwnd).title == "PawDive Fixture"
    assert rig.ctl.pin.trusted_fixture and rig.ctl.pin.pid == rig.fx.pid


def test_stop_hotkey_is_registered(rig):
    assert rig.ctl.hotkey_ok and rig.ctl.hotkey.error is None


def test_capture_sees_the_window_and_only_while_armed(rig):
    wi = W.window_info(rig.fx.hwnd)
    f = grab_region(wi.client)
    assert f.bgra.shape[:2] == (wi.client.height, wi.client.width)
    assert f.bgra[:, :, :3].std() > 5          # an actual picture, not a black rectangle
    assert rig.ctl.perception.active
    rig.ctl.stop("test")
    time.sleep(0.2)
    assert not rig.ctl.perception.active
    n = len(rig.ctl.perception.frame_times_ns)
    time.sleep(0.6)
    assert len(rig.ctl.perception.frame_times_ns) == n


def test_uia_and_fixture_agree_on_where_things_are(rig):
    world = rig.ctl.observer.observe()
    el = next(e for e in world.uia.elements if e.automation_id.endswith("btn_apply"))
    l, t, r, b = rig.fx.element_rect("btn_apply")
    assert abs(el.rect.left - l) <= 2 and abs(el.rect.top - t) <= 2 and abs(el.rect.right - r) <= 2 and abs(el.rect.bottom - b) <= 2


def test_a_native_click_lands_exactly_where_aimed(rig):
    l, t, r, b = rig.fx.element_rect("btn_apply")
    W.bring_to_foreground(rig.fx.hwnd)
    time.sleep(0.1)
    before = rig.fx.state()
    W.NativeInput().click((l + r) // 2, (t + b) // 2, lambda: True)
    time.sleep(0.2)
    assert state_delta(before, rig.fx.state()) == {"buttons.btn_apply": 1}
    assert W.cursor_pos() == ((l + r) // 2, (t + b) // 2)


def test_a_refused_guard_sends_nothing(rig):
    l, t, r, b = rig.fx.element_rect("btn_apply")
    before = rig.fx.state()
    with pytest.raises(W.DispatchRefused):
        W.NativeInput().click((l + r) // 2, (t + b) // 2, lambda: False)
    time.sleep(0.15)
    assert state_delta(before, rig.fx.state()) == {}


@pytest.mark.parametrize("text,want", [
    ("click Apply", {"buttons.btn_apply": 1}),
    ("turn on Enable notifications", {"checks.chk_notify": True}),
    ("turn off Auto-save", {"checks.chk_autosave": False}),
    ("select High", {"radio": "rad_high"}),
    ("type hello world into the Note field", {"text.txt_note": "hello world"}),
    ("open the View menu and choose Compact mode", {"compact": True}),
    ("scroll down in the list", {"scrolled": True}),
])
def test_typed_commands_take_the_fast_path_and_verify(rig, text, want):
    res, delta = run(rig, text)
    assert delta == want
    assert res.status == "success" and res.inference_calls == 0
    assert all(s.route in ("fast", "noop") for s in res.steps)


def test_multi_step_command_is_verified_step_by_step(rig):
    res, delta = run(rig, "turn on Enable notifications then select High and press Add one")
    assert delta == {"checks.chk_notify": True, "radio": "rad_high", "buttons.btn_counter": 1}
    assert res.status == "success" and len([s for s in res.steps if s.dispatched]) == 3
    assert all(s.verify == "verified" for s in res.steps if s.dispatched)


def test_already_done_is_reported_as_done_without_touching_anything(rig):
    res, delta = run(rig, "turn on Auto-save")
    assert delta == {} and res.status == "success" and res.dispatches == 0


def test_ambiguous_target_asks_instead_of_acting(rig):
    res, delta = run(rig, "click Save")
    assert delta == {} and res.status == "asked" and res.dispatches == 0


def test_something_only_the_model_could_find_fails_safely_without_one(rig):
    res, delta = run(rig, "click the star icon")
    assert delta == {} and res.status in ("failed", "error") and res.dispatches == 0


def test_risky_button_is_denied_by_name(rig):
    res, delta = run(rig, "click Delete everything")
    assert delta == {} and res.status == "denied" and res.dispatches == 0


def test_stop_halts_typing_and_stays_stopped(rig):
    rig.ensure_ready()
    seq0 = rig.log.seq
    h = rig.ctl.submit("type " + "pawdive " * 20 + "into the Note field")
    t_end = time.monotonic() + 5
    while time.monotonic() < t_end and not any(r.get("kind") == "char_down" for r in rig.log.find("native", seq0)):
        time.sleep(0.002)
    time.sleep(0.08)
    n0 = len(rig.ctl.stop_ctl.history)
    rig.ctl.hotkey.post_test_event()          # same queue a real key press lands in
    t_end = time.monotonic() + 2
    while time.monotonic() < t_end and len(rig.ctl.stop_ctl.history) == n0:
        time.sleep(0.001)
    rec = rig.ctl.stop_ctl.history[-1]
    res = h.wait(5)
    at_stop = rig.fx.state()["text"]["txt_note"]
    time.sleep(0.8)
    assert rec.source == "hotkey" and rec.receipt_to_done_ms < 100
    assert res.status == "stopped" and rig.ctl.sm.state is S.PAUSED
    assert 0 < len(at_stop) < 160 and rig.fx.state()["text"]["txt_note"] == at_stop
    late = [r for r in rig.log.find("native", seq0) if r["t_ns"] > rec.t_done_ns and r.get("kind") not in ("char_up", "key_up", "mouse_up")]
    assert late == []
    assert rig.ctl.executor.input.held() == {"keys": [], "buttons": []}
    # still stopped: nothing runs until a person rearms
    assert rig.ctl.submit("click Apply").wait(3).status == "rejected"
    rig.ctl.rearm()
    assert rig.ctl.submit("click Apply").wait(10).status == "success"


def test_a_really_pressed_hotkey_stops_the_session(rig):
    rig.ensure_ready()
    n0 = len(rig.ctl.stop_ctl.history)
    W.NativeInput().chord([W.VK["ctrl"], W.VK["alt"], W.VK["esc"]], lambda: True)
    t_end = time.monotonic() + 2
    while time.monotonic() < t_end and len(rig.ctl.stop_ctl.history) == n0:
        time.sleep(0.002)
    assert len(rig.ctl.stop_ctl.history) == n0 + 1 and rig.ctl.sm.state is S.PAUSED


def test_user_grabbing_the_mouse_pauses_the_task(rig):
    rig.ensure_ready()
    l, t, r, b = rig.fx.element_rect("btn_counter")
    rig.ctl.inject_proposal({"type": "click", "x": (l + r) // 2, "y": (t + b) // 2})
    W.NativeInput().move_to((l + r) // 2 + 200, (t + b) // 2 + 150, lambda: True)
    res, delta = run_no_rearm(rig, "open the View menu and choose Compact mode")
    assert res.status == "stopped" and rig.ctl.sm.state is S.PAUSED and "compact" not in delta


def run_no_rearm(rig, text):
    before = rig.fx.state()
    res = rig.ctl.submit(text).wait(15)
    time.sleep(0.2)
    return res, state_delta(before, rig.fx.state())


def test_default_log_has_no_typed_text_or_instructions(rig):
    run(rig, "type pineapple forty two into the Note field")
    rig.log._f.flush()
    text = rig.log.path.read_text(encoding="utf-8")
    assert "pineapple" not in text and "Note field" not in text
    assert '"intent_text_len"' in text and '"intent_text_hash"' in text


def test_disarm_turns_everything_off_and_only_a_user_arm_turns_it_back_on(rig):
    rig.ensure_ready()
    pin = rig.ctl.pin
    rig.ctl.disarm("test")
    time.sleep(0.2)
    assert rig.ctl.sm.state is S.DISARMED and not rig.ctl.perception.active and rig.ctl.stop_ctl.inhibited
    assert rig.ctl.submit("click Apply").wait(3).status == "rejected"
    assert not rig.ctl.begin_listening()
    rig.ctl.arm(pin)
    assert rig.ctl.sm.state is S.READY
