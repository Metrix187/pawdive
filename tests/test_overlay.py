# SPDX-License-Identifier: Apache-2.0
"""the overlay, driven the way a person would: clicks and key presses on its own widgets, with the
real controller and the real fixture window behind it. the one scripted thing is the model reply in
the confirmation tests (marked there), because those are about the confirm UI, not about the model."""
import ctypes
import json
import time

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from fixtures.client import FixtureProc, state_delta
from fixtures.variants import fixture_variant_arg
from pawdive.core.controller import Controller
from pawdive.core.log import EventLog
from pawdive.core.state import S
from pawdive.core.world import WindowPin
from pawdive.models.fake import FakeProvider
from pawdive.perception.capture import grab_region
from pawdive.platform import windows as W
from pawdive.ui.overlay import Overlay, place_top_right
from pawdive.voice import synth
from pawdive.voice.asr import StreamingAsr
from pawdive.voice.audio import WavSource
from pawdive.voice.pipeline import VoicePipeline


def pump(ms):
    """let Qt process events for a while. NOT QTest.qWait: that one sits on the GIL while it waits, which starves
    every worker thread in the process (capture, uia, the task loop) and makes the app look frozen. the real app
    runs app.exec(), which lets go of the GIL properly, so this is purely a test-harness thing."""
    t_end = time.monotonic() + ms / 1000
    while True:
        QApplication.processEvents()
        if time.monotonic() >= t_end:
            return
        time.sleep(0.004)


def wait(cond, ms=6000):
    t_end = time.monotonic() + ms / 1000
    while time.monotonic() < t_end:
        pump(20)
        if cond():
            return True
    return bool(cond())


class Ui:
    pass


@pytest.fixture(scope="module")
def ui(cfg, tmp_path_factory):
    W.enable_dpi_awareness()
    tmp = tmp_path_factory.mktemp("overlay")
    u = Ui()
    u.app = QApplication.instance() or QApplication([])
    u.log = EventLog(tmp / "events.jsonl")
    u.ctl = Controller(cfg, None, u.log)
    u.fx = FixtureProc(fixture_variant_arg("dev0"))
    try:
        u.wav = tmp / "cancel.wav"
        synth.synth_wav("click cancel", u.wav)
        u.voice = VoicePipeline(u.ctl, StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s), make_source=lambda: WavSource(u.wav, realtime=True))
    except Exception:
        # no teardown runs for a fixture that never reached its yield, so clean up here
        u.ctl.shutdown()
        u.fx.close()
        u.log.close()
        raise
    u.state_file = tmp / "state.json"
    u.ov = Overlay(u.ctl, cfg, lambda: WindowPin.from_hwnd(u.fx.hwnd, "fixture", trusted_fixture=True), u.voice,
                   model_label="test", state_file=u.state_file)
    place_top_right(u.ov)
    u.ov.show()
    pump(300)
    yield u
    u.voice.close()
    u.ov.close()
    u.ctl.shutdown()
    u.fx.close()
    u.log.close()
    pump(100)


def click(w):
    QTest.mouseClick(w, Qt.LeftButton)
    pump(60)


def ready(u):
    """get to READY from wherever the previous test left things, using only the overlay's own buttons."""
    if u.ov.panel_notice.isVisible():
        click(u.ov.btn_understand)
    if u.ctl.sm.state is not S.READY:
        if u.ctl.sm.state not in (S.DISARMED, S.PAUSED, S.ERROR):
            click(u.ov.btn_stop)
        click(u.ov.btn_arm)
    assert wait(lambda: u.ctl.sm.state is S.READY)
    u.ctl.provider = None
    u.ctl.gate.confirm_unidentified = False
    u.fx.reset()
    pump(150)


def test_starts_disarmed_with_nothing_sampled(ui):
    assert ui.ov.lbl_state.text() == "DISARMED" and ui.ov.btn_arm.text() == "Start session"
    assert "screen: off" in ui.ov.lbl_sense.text() and "mic: off" in ui.ov.lbl_sense.text()
    assert not ui.ov.txt_command.isEnabled() and not ui.ov.btn_mic.isEnabled()
    assert not ui.ctl.perception.active


def test_first_run_notice_must_be_acknowledged_before_a_session_can_start(ui):
    assert ui.ov.panel_notice.isVisible()
    assert "Ctrl + Alt + Esc" in ui.ov.lbl_notice.text()
    click(ui.ov.btn_arm)
    assert ui.ctl.sm.state is S.DISARMED and "I understand" in ui.ov.lbl_hint.text()
    click(ui.ov.btn_understand)
    assert not ui.ov.panel_notice.isVisible()
    assert json.loads(ui.state_file.read_text(encoding="utf-8"))["first_run_ack"] is True


def test_start_session_arms_and_says_what_it_is_watching(ui):
    if ui.ov.panel_notice.isVisible():
        click(ui.ov.btn_understand)
    if ui.ctl.sm.state is S.DISARMED:
        click(ui.ov.btn_arm)
    assert wait(lambda: ui.ov.lbl_state.text() == "READY")
    assert "PawDive Fixture" in ui.ov.lbl_window.text() and "fixture" in ui.ov.lbl_window.text()
    assert ui.ov.btn_arm.text() == "End session" and ui.ov.txt_command.isEnabled()
    assert wait(lambda: "screen: on" in ui.ov.lbl_sense.text(), 1500)


def test_typed_command_runs_and_reports_back(ui):
    ready(ui)
    before = ui.fx.state()
    QTest.keyClicks(ui.ov.txt_command, "click Apply")
    QTest.keyClick(ui.ov.txt_command, Qt.Key_Return)
    assert wait(lambda: ui.ov.lbl_action.text().startswith("done"))
    assert state_delta(before, ui.fx.state()) == {"buttons.btn_apply": 1}
    assert ui.ov.txt_command.text() == "" and ui.ov.lbl_transcript.text() == "you: click Apply"
    assert "total" in ui.ov.lbl_latency.text()


def test_policy_refusal_is_shown_as_a_refusal(ui):
    ready(ui)
    QTest.keyClicks(ui.ov.txt_command, "click Delete everything")
    click(ui.ov.btn_send)
    assert wait(lambda: "refused by policy" in ui.ov.lbl_action.text())
    assert ui.fx.state()["danger"] == 0


def test_stop_button_pauses_and_only_rearm_resumes(ui):
    ready(ui)
    click(ui.ov.btn_stop)
    assert wait(lambda: ui.ov.lbl_state.text() == "PAUSED")
    assert ui.ov.btn_arm.text() == "Rearm" and not ui.ov.txt_command.isEnabled() and not ui.ov.btn_mic.isEnabled()
    assert "stopped (button)" in ui.ov.lbl_hint.text()
    assert wait(lambda: "screen: off" in ui.ov.lbl_sense.text(), 1500)
    pump(700)
    assert ui.ctl.sm.state is S.PAUSED       # it doesn't drift back by itself
    click(ui.ov.btn_arm)
    assert wait(lambda: ui.ov.lbl_state.text() == "READY")


def test_escape_in_the_overlay_is_stop(ui):
    ready(ui)
    W.bring_to_foreground(int(ui.ov.winId()))
    ui.ov.activateWindow()
    ui.ov.btn_stop.setFocus()
    assert wait(lambda: ui.ov.isActiveWindow(), 2000)
    QTest.keyClick(ui.ov, Qt.Key_Escape)
    assert wait(lambda: ui.ctl.sm.state is S.PAUSED, 2000)
    assert ui.ctl.stop_ctl.history[-1].source == "button"


def test_everything_is_reachable_from_the_keyboard(ui):
    ready(ui)
    chain, w = [], ui.ov.btn_arm
    for _ in range(40):
        chain.append(w.objectName())
        w = w.nextInFocusChain()
    for name in ("btn_arm", "btn_mic", "txt_command", "btn_send", "btn_stop"):
        assert name in chain, name
    assert ui.ov.btn_stop.focusPolicy() != Qt.NoFocus and ui.ov.txt_command.accessibleName() == "Command"
    assert "ctrl+alt+esc" in ui.ov.btn_stop.toolTip().lower()


def test_overlay_is_invisible_to_our_own_capture(ui):
    ready(ui)
    assert ui.ov.capture_excluded
    old = ui.ov.pos()
    wi = W.window_info(ui.fx.hwnd)
    dpr = ui.ov.devicePixelRatioF()
    # park the overlay on top of the fixture, where we know what's underneath
    ui.ov.move(round((wi.client.left + 60) / dpr), round((wi.client.top + 60) / dpr))
    pump(400)
    g = ui.ov.frameGeometry()
    region = W.Rect(round(g.left() * dpr), round(g.top() * dpr), round((g.right() + 1) * dpr), round((g.bottom() + 1) * dpr))
    with_overlay = grab_region(region).bgra[:, :, :3].astype(np.int16)
    assert ui.ctl.mask_rects and abs(ui.ctl.mask_rects[0].left - region.left) <= 2 and abs(ui.ctl.mask_rects[0].width - region.width) <= 4
    ui.ov.hide()
    pump(400)
    without = grab_region(region).bgra[:, :, :3].astype(np.int16)
    ui.ov.show()
    ui.ov.move(old)
    pump(300)
    assert without.std() > 3                                   # there is a real picture under there
    assert float(np.abs(with_overlay - without).mean()) < 1.0  # and the overlay didn't show up in it


def test_highlight_ring_shows_where_the_click_goes_and_is_click_through(ui):
    ready(ui)
    l, t, r, b = ui.fx.element_rect("btn_apply")
    x, y = (l + r) // 2, (t + b) // 2
    ui.ov.highlight.flash(x, y, ms=600)
    pump(150)
    h = ui.ov.highlight
    assert h.isVisible() and h.capture_excluded
    ex = ctypes.windll.user32.GetWindowLongW(int(h.winId()), -20)
    assert ex & 0x20 and ex & 0x08000000        # WS_EX_TRANSPARENT and WS_EX_NOACTIVATE: it can't eat a click or take focus
    dpr = h.devicePixelRatioF()
    c = h.frameGeometry().center()
    assert abs(c.x() * dpr - x) <= 4 and abs(c.y() * dpr - y) <= 4
    # the click still reaches the button underneath the ring
    before = ui.fx.state()
    W.bring_to_foreground(ui.fx.hwnd)
    pump(100)
    W.NativeInput().click(x, y, lambda: True)
    pump(250)
    assert state_delta(before, ui.fx.state()) == {"buttons.btn_apply": 1}
    assert wait(lambda: not h.isVisible(), 1500)


def test_a_task_flashes_the_highlight_at_its_target(ui):
    ready(ui)
    seen = []
    ui.ov.bridge.event.connect(lambda k, d: seen.append(d) if k == "highlight" else None)
    QTest.keyClicks(ui.ov.txt_command, "open the View menu and choose Compact mode")
    QTest.keyClick(ui.ov.txt_command, Qt.Key_Return)
    assert wait(lambda: ui.ov.lbl_action.text().startswith("done"))
    assert len([d for d in seen if d.get("x") is not None]) >= 2 and ui.fx.state()["compact"] is True


def _star_reply(ui):
    """SCRIPTED model reply (test-only FakeProvider) pointing at the star tile."""
    l, t, r, b = ui.fx.element_rect("ico_star")
    wi = W.window_info(ui.fx.hwnd)
    nx = round(((l + r) / 2 - wi.client.left) / wi.client.width * 1000)
    ny = round(((t + b) / 2 - wi.client.top) / wi.client.height * 1000)
    return ('<tool_call>\n{"name": "computer_use", "arguments": {"action": "left_click", "coordinate": [%d, %d]}}\n</tool_call>' % (nx, ny))


def _ask_for_confirmation(ui):
    ready(ui)
    ui.ctl.provider = FakeProvider([_star_reply(ui)] * 3)
    ui.ctl.gate.confirm_unidentified = True       # what real-app mode does for targets UIA can't name
    QTest.keyClicks(ui.ov.txt_command, "click the star icon")
    QTest.keyClick(ui.ov.txt_command, Qt.Key_Return)
    assert wait(lambda: ui.ov.panel_confirm.isVisible(), 8000)
    assert ui.ctl.sm.state is S.AWAITING_CONFIRMATION


def test_confirmation_waits_for_the_user_and_decline_is_the_default(ui):
    _ask_for_confirmation(ui)
    assert "Allow this once?" in ui.ov.lbl_confirm.text()
    assert ui.ov.focusWidget() is ui.ov.btn_decline
    pump(600)
    assert not ui.fx.state()["canvas"]["icons"]["ico_star"]      # nothing happens while it waits
    click(ui.ov.btn_decline)
    assert wait(lambda: not ui.ov.panel_confirm.isVisible() and ui.ctl.sm.state is not S.AWAITING_CONFIRMATION)
    pump(400)
    assert not ui.fx.state()["canvas"]["icons"]["ico_star"]
    assert not [r for r in ui.log.find("confirm_grant")]


def test_approve_lets_exactly_that_one_action_through(ui):
    seq0 = ui.log.seq
    _ask_for_confirmation(ui)
    click(ui.ov.btn_approve)
    assert wait(lambda: ui.fx.state()["canvas"]["icons"]["ico_star"] is True, 6000)
    assert wait(lambda: ui.ctl.sm.state is S.READY, 6000)
    grants = ui.log.find("confirm_grant", seq0)
    assert len(grants) == 1 and grants[0]["ok"] is True
    assert len(ui.log.find("dispatch_begin", seq0)) == 1


def test_stop_cancels_a_pending_confirmation(ui):
    _ask_for_confirmation(ui)
    click(ui.ov.btn_stop)
    assert wait(lambda: ui.ctl.sm.state is S.PAUSED and not ui.ov.panel_confirm.isVisible())
    pump(400)
    assert not ui.fx.state()["canvas"]["icons"]["ico_star"]


def test_mic_button_runs_a_spoken_command_and_shows_what_it_heard(ui):
    ready(ui)
    before = ui.fx.state()
    seen = []
    ui.ov.bridge.event.connect(lambda k, d: seen.append(k))
    click(ui.ov.btn_mic)
    assert wait(lambda: ui.voice.listening, 2000)
    assert "mic: ON" in ui.ov.lbl_sense.text() or wait(lambda: "mic: ON" in ui.ov.lbl_sense.text(), 1000)
    assert ui.ov.btn_mic.text() == "Mic ON (stop)"
    assert wait(lambda: "final" in seen, 12000)
    assert "partial" in seen
    assert wait(lambda: state_delta(before, ui.fx.state()) == {"buttons.btn_cancel": 1}, 8000)
    # it has to show what the recogniser really produced, typos and all ("cansel" is what it makes of this voice)
    heard = ui.voice.finals[-1].text
    assert heard.startswith("click ") and ui.ov.lbl_transcript.text() == f"heard: {heard}"
    assert wait(lambda: not ui.voice.listening and "mic: off" in ui.ov.lbl_sense.text(), 4000)   # push to talk: one utterance, then the mic closes


def test_dry_run_button_shows_the_plan_and_presses_nothing(ui):
    ready(ui)
    would, before = [], ui.fx.state()
    ui.ov.bridge.event.connect(lambda k, d: would.append(d) if k == "would" else None)
    click(ui.ov.btn_dry)
    assert ui.ctl.dry_run is True and "nothing is sent" in ui.ov.lbl_hint.text()
    QTest.keyClicks(ui.ov.txt_command, "click Apply")
    QTest.keyClick(ui.ov.txt_command, Qt.Key_Return)
    assert wait(lambda: ui.ov.lbl_action.text().startswith("dry run:"), 6000)
    assert would and ui.ov.highlight.color == "#7fe0a0" and ui.ov.highlight.isVisible()
    l, t, r, b = ui.fx.element_rect("btn_apply")
    assert l <= would[-1]["x"] < r and t <= would[-1]["y"] < b
    pump(300)
    assert state_delta(before, ui.fx.state()) == {}
    click(ui.ov.btn_dry)
    assert ui.ctl.dry_run is False
    QTest.keyClicks(ui.ov.txt_command, "click Apply")
    QTest.keyClick(ui.ov.txt_command, Qt.Key_Return)
    assert wait(lambda: state_delta(before, ui.fx.state()) == {"buttons.btn_apply": 1}, 6000)


def test_show_me_draws_a_ring_and_leaves_it_alone(ui):
    ready(ui)
    pts, before = [], ui.fx.state()
    ui.ov.bridge.event.connect(lambda k, d: pts.append(d) if k == "point" else None)
    QTest.keyClicks(ui.ov.txt_command, "show me the Cancel button")
    QTest.keyClick(ui.ov.txt_command, Qt.Key_Return)
    assert wait(lambda: ui.ov.lbl_action.text().startswith("there it is"), 6000)
    assert len(pts) == 1 and ui.ov.highlight.isVisible() and ui.ov.highlight.capture_excluded
    l, t, r, b = ui.fx.element_rect("btn_cancel")
    assert l <= pts[0]["x"] < r and t <= pts[0]["y"] < b
    pump(300)
    assert state_delta(before, ui.fx.state()) == {}


def test_end_session_disarms(ui):
    ready(ui)
    click(ui.ov.btn_arm)
    assert wait(lambda: ui.ov.lbl_state.text() == "DISARMED")
    assert ui.ov.btn_arm.text() == "Start session" and not ui.ctl.perception.active
