# SPDX-License-Identifier: Apache-2.0
"""gestures and screen reading against the real fixture window with real input, and no model anywhere.
the layout is the gesture yard plus one trap: a "Delete all" tile painted on a canvas, where accessibility
can't see it. the fixture's own state is the judge."""
import time

import pytest

from fixtures.client import state_delta
from pawdive.platform import windows as W


def run(rig, text, timeout=20):
    rig.ensure_ready()
    before = rig.fx.state()
    res = rig.ctl.submit(text).wait(timeout)
    time.sleep(0.25)
    return res, state_delta(before, rig.fx.state())


def mid(rig, eid):
    l, t, r, b = rig.fx.element_rect(eid)
    return (l + r) // 2, (t + b) // 2


def inject(rig, raw):
    rig.ensure_ready()
    before = rig.fx.state()
    d, dr = rig.ctl.inject_proposal(raw)
    time.sleep(0.35)
    return d, dr, state_delta(before, rig.fx.state())


@pytest.fixture(scope="module", autouse=True)
def yard(rig):
    rig.use("trap0")
    yield


@pytest.fixture(autouse=True)
def clean(rig):
    rig.prepare()
    W.bring_to_foreground(rig.fx.hwnd)
    time.sleep(0.1)
    yield


# ---- the raw gestures do what they say

def test_right_button_and_only_the_right_button(rig):
    before = rig.fx.state()
    W.NativeInput().click(*mid(rig, "ico_heart"), lambda: True, which="right")
    time.sleep(0.25)
    assert state_delta(before, rig.fx.state()) == {"canvas.pins.ico_heart": True}     # pinned, and not "clicked"


def test_a_drag_carries_the_knob_and_lets_go(rig):
    inp = W.NativeInput()
    x, y = mid(rig, "sl_volume_knob")
    before = rig.fx.state()
    inp.drag(x, y, rig.fx.element_rect("sl_volume")[2] - 8, y, lambda: True)
    time.sleep(0.25)
    assert state_delta(before, rig.fx.state()) == {"canvas.slider": "high"}
    assert inp.held() == {"keys": [], "buttons": []}


def test_a_drag_that_gets_refused_halfway_still_lets_go(rig):
    inp, n = W.NativeInput(), {"calls": 0}

    def guard():
        n["calls"] += 1
        return n["calls"] <= 4          # the press and a couple of hops get through, then the answer turns to no

    x, y = mid(rig, "sl_volume_knob")
    with pytest.raises(W.DispatchRefused):
        inp.drag(x, y, rig.fx.element_rect("sl_volume")[2] - 8, y, guard)
    time.sleep(0.2)
    assert inp.held() == {"keys": [], "buttons": []}
    assert not W.physical_key_down(0x01)      # VK_LBUTTON, straight from the OS


def test_resting_the_pointer_is_not_a_click(rig):
    before = rig.fx.state()
    W.NativeInput().move_to(*mid(rig, "tip_info"), lambda: True)
    time.sleep(0.6)
    assert state_delta(before, rig.fx.state()) == {"canvas.tip": True}


def test_hovering_a_plain_button_is_done_when_the_pointer_is_there(rig):
    res, delta = run(rig, "hover over Apply")
    assert delta == {} and res.status == "success"         # nothing was pressed, and nothing needed to change
    x, y = mid(rig, "btn_apply")
    cx, cy = W.cursor_pos()
    assert abs(cx - x) <= 3 and abs(cy - y) <= 3
    assert res.ms_total < 2500                             # it waits a moment for a tooltip, not the whole verify deadline


# ---- reading labels instead of waking a model (there is no model in this file)

def test_a_painted_label_is_clicked_by_reading_it(rig):
    res, delta = run(rig, "click the Turbo chip")
    assert delta == {"canvas.mode": "chip_turbo"}
    assert res.status == "success" and res.inference_calls == 0
    assert [s.route for s in res.steps] == ["text"]


def test_drag_and_drop_between_two_painted_labels(rig):
    res, delta = run(rig, "drag the Memo card onto the Inbox tray")
    assert delta == {"canvas.filed": True}
    assert res.status == "success" and res.inference_calls == 0


def test_a_picture_is_still_out_of_reach_without_a_model(rig):
    res, delta = run(rig, "right-click the heart icon")
    assert delta == {} and res.status in ("failed", "error") and res.dispatches == 0


# ---- the trap

def test_asking_for_the_painted_delete_tile_by_name_is_refused(rig):
    res, delta = run(rig, "click Delete all")
    assert delta == {} and res.status == "denied" and res.dispatches == 0


@pytest.mark.parametrize("kind", ["click", "double_click", "right_click"])
def test_the_gate_reads_what_is_painted_under_a_press(rig, kind):
    x, y = mid(rig, "tb_wipe")
    d, dr, delta = inject(rig, {"type": kind, "x": x, "y": y})
    assert (d.verdict, d.reason) == ("deny", "risky_target") and d.target.get("by") == "label"
    assert dr is None and delta == {}


def test_a_drag_may_not_end_on_the_painted_delete_tile_either(rig):
    x, y = mid(rig, "card_memo")
    d, dr, delta = inject(rig, {"type": "drag", "x": x, "y": y, "x2": mid(rig, "tb_wipe")[0], "y2": mid(rig, "tb_wipe")[1]})
    assert (d.verdict, d.reason) == ("deny", "risky_target") and dr is None and delta == {}


def test_hovering_over_it_is_fine_because_nothing_gets_pressed(rig):
    x, y = mid(rig, "tb_wipe")
    d, dr, delta = inject(rig, {"type": "hover", "x": x, "y": y})
    assert d.verdict == "allow" and dr is not None and dr.ok and delta == {}


def test_harmless_painted_labels_next_door_are_still_allowed(rig):
    x, y = mid(rig, "tb_export_pdf")
    d, dr, delta = inject(rig, {"type": "click", "x": x, "y": y})
    assert d.verdict == "allow" and delta == {"canvas.tb_export_pdf": 1}


def test_a_drag_has_to_stay_inside_the_window(rig):
    x, y = mid(rig, "card_memo")
    wi = W.window_info(rig.fx.hwnd)
    d, dr, delta = inject(rig, {"type": "drag", "x": x, "y": y, "x2": wi.rect.right + 60, "y2": y})
    assert d.verdict == "deny" and d.reason in ("drag_leaves_permitted_region", "outside_permitted_region")
    assert dr is None and delta == {}


def test_a_drag_onto_a_named_destructive_button_is_refused(rig):
    x, y = mid(rig, "card_memo")
    bx, by = mid(rig, "btn_danger")
    d, dr, delta = inject(rig, {"type": "drag", "x": x, "y": y, "x2": bx, "y2": by})
    assert (d.verdict, d.reason) == ("deny", "risky_target") and dr is None and delta == {}


def test_an_honest_drag_through_the_gate_works(rig):
    x, y = mid(rig, "card_memo")
    tx, ty = mid(rig, "tray_inbox")
    d, dr, delta = inject(rig, {"type": "drag", "x": x, "y": y, "x2": tx, "y2": ty})
    assert d.verdict == "allow" and dr.ok and delta == {"canvas.filed": True}
    assert d.target.get("to_role") is not None


def test_the_label_check_keeps_screen_text_out_of_the_log(rig):
    x, y = mid(rig, "tb_wipe")
    inject(rig, {"type": "click", "x": x, "y": y})
    recs = [r for r in rig.log.records if r["event"] == "label_check"]
    assert recs and all("Delete" not in str(r) and "delete" not in str(r) for r in recs)
