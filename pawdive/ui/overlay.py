# SPDX-License-Identifier: Apache-2.0
"""the floating overlay: status, a place to type, the mic, confirmations, and a big Stop.

it's a trusted surface, so a few things are deliberate:
  - it holds the one approval token. a "yes" can only come from a click or key press in here,
    never from anything the model saw or said
  - it's excluded from screen capture (and masked as a fallback), so the model never reads
    its own ui back and can't be nudged by it
  - everything works from the keyboard, and Esc in here means stop
"""
from __future__ import annotations

import ctypes
import json
import time
from typing import Callable

from PySide6.QtCore import QObject, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from pawdive import __version__
from pawdive.config import Config, resolve
from pawdive.core.controller import Controller
from pawdive.core.state import HALTED, S
from pawdive.core.world import WindowPin
from pawdive.platform.windows import Rect

PINK, PINK_DIM, BG, PANEL, FG, MUTED, WARN, OK_GREEN = "#ff7eb6", "#b8517f", "#17151c", "#221f29", "#f3eef7", "#9a93a6", "#ffb347", "#7fe0a0"
WDA_EXCLUDEFROMCAPTURE = 0x11

STYLE = f"""
QWidget#overlay {{ background: {BG}; border: 1px solid {PINK_DIM}; border-radius: 12px; }}
QLabel {{ color: {FG}; font-size: 12px; }}
QLabel#lbl_title {{ font-size: 14px; font-weight: 600; color: {PINK}; }}
QLabel#lbl_state {{ font-weight: 700; padding: 2px 8px; border-radius: 8px; background: {PANEL}; }}
QLabel[muted="true"] {{ color: {MUTED}; font-size: 11px; }}
QLineEdit {{ background: {PANEL}; color: {FG}; border: 1px solid #3a3546; border-radius: 6px; padding: 5px 7px; selection-background-color: {PINK_DIM}; }}
QLineEdit:focus {{ border: 1px solid {PINK}; }}
QPushButton {{ background: {PANEL}; color: {FG}; border: 1px solid #3a3546; border-radius: 6px; padding: 5px 10px; }}
QPushButton:hover {{ border-color: {PINK}; }}
QPushButton:focus {{ border: 2px solid {PINK}; }}
QPushButton:disabled {{ color: #5f596b; }}
QPushButton#btn_stop {{ background: #c2264b; color: white; font-weight: 700; font-size: 14px; padding: 8px 10px; border: 1px solid #ff6b8d; }}
QPushButton#btn_stop:focus {{ border: 2px solid white; }}
QPushButton#btn_approve {{ border-color: {OK_GREEN}; }}
QFrame#panel_confirm, QFrame#panel_notice {{ background: {PANEL}; border: 1px solid {WARN}; border-radius: 8px; }}
"""

NOTICE = (
    "Before you start a session, here's what PawDive does on this PC:\n\n"
    "• Screen: while a session is armed it captures only the one window you pinned. "
    "Nothing is captured when disarmed or paused. Frames stay in memory and are not saved.\n"
    "• Microphone: off until you press the mic button. Audio is recognised locally and never stored.\n"
    "• Mouse and keyboard: it can click and type in the pinned window only. Risky-looking buttons, "
    "password fields and other windows are refused.\n"
    "• Models run locally. Nothing is uploaded.\n\n"
    "Stop: the red button, Esc in this panel, or {hotkey} from anywhere. After a stop it stays "
    "paused until you rearm it yourself.")


class Bridge(QObject):
    """controller and voice threads talk, the gui thread listens."""
    event = Signal(str, dict)


class PawMark(QWidget):
    """the little paw. drawn here, not shipped as an image."""

    def __init__(self, size: int = 22):
        super().__init__()
        self.setFixedSize(size, size)
        self.color = QColor(PINK)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        s = self.width()
        p.drawEllipse(QRectF(s * 0.26, s * 0.46, s * 0.48, s * 0.42))
        for cx, cy in ((0.20, 0.38), (0.39, 0.20), (0.61, 0.20), (0.80, 0.38)):
            p.drawEllipse(QRectF(s * (cx - 0.10), s * (cy - 0.12), s * 0.20, s * 0.24))


class Highlight(QWidget):
    """a ring where the next click is going. click-through, never takes focus, hidden from capture."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(56, 56)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.capture_excluded = False
        self.color = PINK

    def flash(self, x_phys: int, y_phys: int, ms: int = 700, color: str = PINK) -> None:
        self.color = color
        dpr = self.screen().devicePixelRatio() if self.screen() else 1.0
        self.move(round(x_phys / dpr) - self.width() // 2, round(y_phys / dpr) - self.height() // 2)
        self.show()
        if not self.capture_excluded:
            self.capture_excluded = bool(ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), WDA_EXCLUDEFROMCAPTURE))
        self._timer.start(ms)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(self.color), 3))
        p.drawEllipse(QRectF(5, 5, self.width() - 10, self.height() - 10))
        p.setPen(QPen(QColor(255, 255, 255, 200), 1))
        p.drawEllipse(QRectF(9, 9, self.width() - 18, self.height() - 18))


class Overlay(QWidget):
    def __init__(self, ctl: Controller, cfg: Config, pick_window: Callable[[], WindowPin | None], voice=None,
                 model_label: str = "no model", app_opt_in: bool = False, state_file=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.ctl, self.cfg, self.voice, self.pick_window, self.app_opt_in = ctl, cfg, voice, pick_window, app_opt_in
        self.setObjectName("overlay")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self.setFixedWidth(340)
        self._token = ctl.approvals.take_ui_token()      # one-time handout. nobody else can approve anything
        self._confirm_id: str | None = None
        self._confirm_deadline = 0.0
        self._drag: QPoint | None = None
        self._state_file = state_file or resolve("config/state.json")
        self.capture_excluded = False
        self.highlight = Highlight()
        self.bridge = Bridge()
        self.bridge.event.connect(self._on_event)
        ctl.subscribe(lambda k, d: self.bridge.event.emit(k, dict(d)))
        if voice is not None:
            voice.subscribe(lambda k, d: self.bridge.event.emit(k, dict(d)))
        self._build(model_label)
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start(250)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.on_stop)
        QShortcut(QKeySequence("Alt+M"), self, activated=self.on_mic)
        QShortcut(QKeySequence("Alt+A"), self, activated=self.on_arm)
        QShortcut(QKeySequence("Alt+D"), self, activated=lambda: self.btn_dry.click())
        self._refresh()

    # ------------------------------------------------------------ layout
    def _lbl(self, name: str, text: str = "", muted: bool = False, wrap: bool = True) -> QLabel:
        w = QLabel(text)
        w.setObjectName(name)
        w.setWordWrap(wrap)
        if muted:
            w.setProperty("muted", "true")
        return w

    def _btn(self, name: str, text: str, slot, tip: str = "") -> QPushButton:
        b = QPushButton(text)
        b.setObjectName(name)
        b.setAccessibleName(text)
        b.setToolTip(tip)
        b.clicked.connect(slot)
        b.setFocusPolicy(Qt.StrongFocus)
        return b

    def _build(self, model_label: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(7)

        head = QHBoxLayout()
        head.addWidget(PawMark())
        head.addWidget(self._lbl("lbl_title", "PawDive", wrap=False))
        head.addWidget(self._lbl("lbl_version", f"v{__version__} preview", muted=True, wrap=False))
        head.addStretch(1)
        self.lbl_state = self._lbl("lbl_state", "DISARMED", wrap=False)
        head.addWidget(self.lbl_state)
        root.addLayout(head)

        self.lbl_window = self._lbl("lbl_window", "window: none pinned", muted=True)
        self.lbl_model = self._lbl("lbl_model", f"model: {model_label}", muted=True)
        self.lbl_sense = self._lbl("lbl_sense", "screen: off · mic: off", muted=True)
        for w in (self.lbl_window, self.lbl_model, self.lbl_sense):
            root.addWidget(w)

        # first-run notice. you have to actually acknowledge it before a session can start
        self.panel_notice = QFrame()
        self.panel_notice.setObjectName("panel_notice")
        nl = QVBoxLayout(self.panel_notice)
        self.lbl_notice = self._lbl("lbl_notice", NOTICE.format(hotkey=self.cfg.session.stop_hotkey.replace("+", " + ").title()))
        nl.addWidget(self.lbl_notice)
        self.btn_understand = self._btn("btn_understand", "I understand", self.on_ack)
        nl.addWidget(self.btn_understand)
        root.addWidget(self.panel_notice)
        self.panel_notice.setVisible(not self._acked())

        row = QHBoxLayout()
        self.btn_arm = self._btn("btn_arm", "Start session", self.on_arm, "Alt+A")
        self.btn_mic = self._btn("btn_mic", "Mic", self.on_mic, "Alt+M. push to talk: press, speak, press again")
        row.addWidget(self.btn_arm, 2)
        row.addWidget(self.btn_mic, 1)
        # look, don't touch. everything gets worked out and shown, nothing gets sent
        self.btn_dry = self._btn("btn_dry", "Dry run", self.on_dry, "Alt+D. plan and show where it would act, send nothing")
        self.btn_dry.setCheckable(True)
        self.btn_dry.setChecked(self.ctl.dry_run)
        row.addWidget(self.btn_dry, 1)
        root.addLayout(row)

        self.lbl_transcript = self._lbl("lbl_transcript", "", muted=True)
        root.addWidget(self.lbl_transcript)

        cmd = QHBoxLayout()
        self.txt_command = QLineEdit()
        self.txt_command.setObjectName("txt_command")
        self.txt_command.setAccessibleName("Command")
        self.txt_command.setPlaceholderText("type a command, Enter to send")
        self.txt_command.returnPressed.connect(self.on_send)
        self.btn_send = self._btn("btn_send", "Send", self.on_send)
        cmd.addWidget(self.txt_command, 1)
        cmd.addWidget(self.btn_send)
        root.addLayout(cmd)

        self.lbl_action = self._lbl("lbl_action", "last action: none yet")
        self.lbl_latency = self._lbl("lbl_latency", "", muted=True)
        root.addWidget(self.lbl_action)
        root.addWidget(self.lbl_latency)

        self.panel_confirm = QFrame()
        self.panel_confirm.setObjectName("panel_confirm")
        cl = QVBoxLayout(self.panel_confirm)
        self.lbl_confirm = self._lbl("lbl_confirm", "")
        cl.addWidget(self.lbl_confirm)
        crow = QHBoxLayout()
        self.btn_decline = self._btn("btn_decline", "Decline", self.on_decline)
        self.btn_approve = self._btn("btn_approve", "Approve once", self.on_approve)
        crow.addWidget(self.btn_decline)
        crow.addWidget(self.btn_approve)
        cl.addLayout(crow)
        root.addWidget(self.panel_confirm)
        self.panel_confirm.hide()

        self.btn_stop = self._btn("btn_stop", "STOP", self.on_stop, f"Esc here, or {self.cfg.session.stop_hotkey} anywhere")
        self.btn_stop.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        root.addWidget(self.btn_stop)
        self.lbl_hint = self._lbl("lbl_hint", "", muted=True)
        root.addWidget(self.lbl_hint)

    # ------------------------------------------------------------ window plumbing
    def showEvent(self, e):
        super().showEvent(e)
        if not self.capture_excluded:
            # keeps the overlay out of anything we capture, so the model never sees its own controls
            self.capture_excluded = bool(ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), WDA_EXCLUDEFROMCAPTURE))
            self.ctl.log.emit("overlay_shown", capture_excluded=self.capture_excluded)
        self._sync_mask()

    def moveEvent(self, e):
        super().moveEvent(e)
        self._sync_mask()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_mask()

    def _sync_mask(self) -> None:
        """fallback for the capture exclusion: tell perception which rectangle is us."""
        dpr = self.devicePixelRatioF()
        g = self.frameGeometry()
        r = Rect(round(g.left() * dpr), round(g.top() * dpr), round((g.right() + 1) * dpr), round((g.bottom() + 1) * dpr))
        self.ctl.mask_rects = [r]
        self.ctl.perception.detector.mask_rects = [r]

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None

    def closeEvent(self, e):
        self.highlight.close()
        super().closeEvent(e)

    # ------------------------------------------------------------ first run
    def _acked(self) -> bool:
        try:
            return bool(json.loads(self._state_file.read_text(encoding="utf-8")).get("first_run_ack"))
        except (OSError, ValueError):
            return False

    def on_ack(self) -> None:
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            self._state_file.write_text(json.dumps({"first_run_ack": True, "version": __version__}), encoding="utf-8")
        except OSError:
            pass
        self.panel_notice.hide()
        self.adjustSize()
        self._refresh()
        self.btn_arm.setFocus()

    # ------------------------------------------------------------ user actions
    def on_stop(self) -> None:
        t = time.perf_counter_ns()
        self.ctl.stop("button", t)

    def on_arm(self) -> None:
        st = self.ctl.sm.state
        try:
            if st is S.DISARMED:
                if self.panel_notice.isVisible():
                    self._hint("read the notice and press “I understand” first")
                    return
                pin = self.pick_window()
                if pin is None:
                    self._hint("no window to pin")
                    return
                self.ctl.arm(pin, app_opt_in=self.app_opt_in)
            elif st in HALTED:
                self.ctl.rearm()
            else:
                self.ctl.disarm("user")
        except Exception as e:
            self._hint(str(e)[:160])
        self._refresh()

    def on_send(self) -> None:
        text = self.txt_command.text().strip()
        if not text:
            return
        h = self.ctl.submit(text, "typed")
        if h.done and h.result.status == "rejected":
            self._hint(h.result.detail)
            return
        self.txt_command.clear()
        self.lbl_transcript.setText(f"you: {text}")

    def on_mic(self) -> None:
        if self.voice is None:
            self._hint("voice isn't set up (speech model missing or voice disabled)")
            return
        if self.voice.listening:
            self.voice.stop_listening(flush=True)
        else:
            self.voice.start_listening()
        self._refresh()

    def on_dry(self) -> None:
        self.ctl.dry_run = self.btn_dry.isChecked()
        self.ctl.log.emit("dry_run_set", on=self.ctl.dry_run)
        self._hint("dry run is on: commands are planned and shown, nothing is sent" if self.ctl.dry_run else "")

    def on_approve(self) -> None:
        if self._confirm_id:
            self.ctl.grant(self._confirm_id, self._token)
        self._end_confirm()

    def on_decline(self) -> None:
        if self._confirm_id:
            self.ctl.decline()
        self._end_confirm()

    def _end_confirm(self) -> None:
        self._confirm_id = None
        self.panel_confirm.hide()
        self.adjustSize()

    def _hint(self, text: str) -> None:
        self.lbl_hint.setText(text)

    # ------------------------------------------------------------ events from the engine
    def _on_event(self, kind: str, d: dict) -> None:
        if kind == "state":
            if d.get("new") not in ("AWAITING_CONFIRMATION",) and self._confirm_id and d.get("new") in ("PAUSED", "ERROR", "DISARMED", "READY"):
                self._end_confirm()
            self._refresh()
        elif kind == "intent":
            who = "heard" if d.get("source") == "voice" else "you"
            self.lbl_transcript.setText(f"{who}: {d.get('text', '')}")
        elif kind == "partial":
            self.lbl_transcript.setText(f"hearing: {d.get('text', '')} …")
        elif kind == "final":
            self.lbl_transcript.setText(f"heard: {d.get('text', '')}")
        elif kind == "voice":
            self._refresh()
        elif kind == "voice_error":
            self._hint(d.get("message", "voice problem"))
            self._refresh()
        elif kind == "highlight":
            if d.get("x") is not None and d.get("y") is not None:
                self.highlight.flash(int(d["x"]), int(d["y"]))
        elif kind == "point":
            # "show me": a ring that stays put long enough to find with your eyes. amber when the model is only fairly sure
            if d.get("x") is not None and d.get("y") is not None:
                self.highlight.flash(int(d["x"]), int(d["y"]), 4000, PINK if d.get("sure") else WARN)
        elif kind == "would":
            if d.get("x") is not None and d.get("y") is not None:
                self.highlight.flash(int(d["x"]), int(d["y"]), 2500, OK_GREEN)
            ask = " (after asking you)" if d.get("verdict") == "confirm" else ""
            self.lbl_action.setText(f"dry run: would {str(d.get('action', '?')).replace('_', ' ')}{ask}")
        elif kind == "action":
            a = d.get("action") or {}
            mark = {"verified": "✓ verified", "failed": "✗ not verified", "unknown": "? unverified"}.get(d.get("verify"), d.get("verify", ""))
            self.lbl_action.setText(f"last action: {a.get('type', '?')} {mark}")
        elif kind == "confirm":
            self._confirm_id = d.get("request_id")
            self._confirm_deadline = time.monotonic() + float(d.get("expires_s", 30))
            self.lbl_confirm.setText(f"Allow this once?\n{d.get('summary', '')}")
            self.panel_confirm.show()
            self.adjustSize()
            self.raise_()
            self.activateWindow()
            self.btn_decline.setFocus()      # the safe answer is the one under your finger
        elif kind == "stopped":
            self._hint(f"stopped ({d.get('source')}) in {d.get('ms', 0):.1f} ms. press Rearm to continue")
        elif kind == "task_done":
            st = d.get("status")
            msg = {"success": "done ✓", "unknown": "done, couldn't verify", "unconfirmed": "clicked where the model pointed (can't confirm it was the right thing)", "denied": "refused by policy", "asked": "need more info",
                   "stopped": "stopped", "failed": "couldn't do that", "superseded": "replaced by newer command",
                   "rejected": "not accepted", "error": "error", "timeout": "timed out",
                   "shown": "there it is", "dry_run": "dry run", "declined": "left alone"}.get(st, st)
            detail = d.get("question") or d.get("detail") or ""
            self.lbl_action.setText(f"{msg}{': ' + detail if detail and st not in ('success', 'unconfirmed') else ''}"[:200])
            fa, tot = d.get("ms_to_first_action"), d.get("ms_total")
            self.lbl_latency.setText(" · ".join(x for x in (f"first action {fa:.0f} ms" if fa else "", f"total {tot:.0f} ms" if tot else "") if x))
            if self.cfg.voice.tts and st in ("success", "unconfirmed", "denied", "asked", "failed"):
                try:
                    from pawdive.voice.synth import say
                    say(msg)
                except Exception:
                    pass

    def set_model_label(self, text: str) -> None:
        self.lbl_model.setText(f"model: {text}")

    def _on_tick(self) -> None:
        if self._confirm_id:
            left = self._confirm_deadline - time.monotonic()
            if left <= 0:
                self._end_confirm()
            else:
                self.btn_approve.setText(f"Approve once ({left:.0f}s)")
        self._refresh_sense()

    def _refresh_sense(self) -> None:
        cap = "on (pinned window only)" if self.ctl.perception.active else "off"
        mic = "ON" if (self.voice is not None and self.voice.listening) else "off"
        self.lbl_sense.setText(f"screen: {cap} · mic: {mic}")

    def _refresh(self) -> None:
        st = self.ctl.sm.state
        colors = {S.DISARMED: MUTED, S.READY: OK_GREEN, S.LISTENING: PINK, S.PAUSED: WARN, S.ERROR: "#ff5c7a"}
        self.lbl_state.setText(st.value.replace("_", " "))
        self.lbl_state.setStyleSheet(f"color: {colors.get(st, PINK)};")
        pin = self.ctl.pin
        self.lbl_window.setText(f"window: {pin.title[:40]} ({pin.exe_name}, {pin.mode})" if pin else "window: none pinned")
        self.btn_arm.setText("Start session" if st is S.DISARMED else "Rearm" if st in HALTED else "End session")
        armed = st in (S.READY, S.LISTENING) or self.ctl.sm.is_active()
        self.txt_command.setEnabled(armed)
        self.btn_send.setEnabled(armed)
        self.btn_mic.setEnabled(self.voice is not None and st in (S.READY, S.LISTENING))
        self.btn_mic.setText("Mic ON (stop)" if (self.voice is not None and self.voice.listening) else "Mic")
        if not self.ctl.hotkey_ok:
            self._hint(f"stop hotkey {self.cfg.session.stop_hotkey} could not be registered, so sessions can't start")
        self._refresh_sense()


def place_top_right(w: QWidget, margin: int = 16) -> None:
    scr = QApplication.primaryScreen().availableGeometry()
    w.adjustSize()
    w.move(scr.right() - w.width() - margin, scr.top() + margin)
