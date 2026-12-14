# SPDX-License-Identifier: Apache-2.0
"""the policy gate. everything that wants to touch the desktop goes through
`Gate.evaluate` and the model gets no vote.

it only believes things it can check itself right now: the stop epoch, the
pinned window's identity, who is foreground, what UIA says is under the
pointer. it never reads screen text for permission and has no "the model
seemed confident" path. when it can't establish something, the answer is no.

known limit, stated plainly: this is a check-then-act design on a shared
desktop. the foreground can change between our last check and the OS
delivering the event. the executor re-checks right before each SendInput to
make that window tiny, but it isn't zero. see SECURITY.md.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from pawdive.config import Config
from pawdive.core.world import WindowPin, WorldState
from pawdive.perception.uia import Uia, UiaElement
from pawdive.platform import windows as W
from pawdive.policy import schema as A
from pawdive.policy.stop import StopController


@dataclass(frozen=True)
class Proposal:
    proposal_id: int
    action: object
    session_id: str
    epoch: int
    observation_id: int
    generation: int
    created_ns: int
    source: str            # "fast" | "vlm" | "direct"
    intent_id: int = 0
    step_index: int = 0


@dataclass(frozen=True)
class Decision:
    verdict: str           # "allow" | "deny" | "confirm"
    reason: str
    target: dict = field(default_factory=dict)   # what we worked out the action lands on
    approval_key: str | None = None

    @property
    def allowed(self) -> bool:
        return self.verdict == "allow"


@dataclass
class ApprovalRequest:
    request_id: str
    key: str
    summary: str
    expires_ns: int
    granted: bool = False
    used: bool = False


class ApprovalStore:
    """confirmations live here. the only way to grant one is `grant()` with the
    capability token, and the only code holding the token is the overlay's own
    button handler. nothing on screen, and nothing the model emits, can reach it."""

    def __init__(self, expiry_s: float):
        self.expiry_s = expiry_s
        self._reqs: dict[str, ApprovalRequest] = {}
        self._lock = threading.Lock()
        self._token = secrets.token_bytes(16)
        self._token_taken = False

    def take_ui_token(self) -> bytes:
        """handed out exactly once, to the trusted overlay at wiring time."""
        if self._token_taken:
            raise PermissionError("approval token already handed out")
        self._token_taken = True
        return self._token

    def request(self, key: str, summary: str) -> ApprovalRequest:
        with self._lock:
            r = ApprovalRequest(secrets.token_hex(6), key, summary, time.perf_counter_ns() + int(self.expiry_s * 1e9))
            self._reqs[r.request_id] = r
            return r

    def grant(self, request_id: str, token: bytes) -> bool:
        if not secrets.compare_digest(token, self._token):
            return False
        with self._lock:
            r = self._reqs.get(request_id)
            if not r or r.used or time.perf_counter_ns() > r.expires_ns:
                return False
            r.granted = True
            return True

    def consume(self, key: str) -> bool:
        """true once per granted, unexpired approval for exactly this action+target."""
        now = time.perf_counter_ns()
        with self._lock:
            for r in self._reqs.values():
                if r.key == key and r.granted and not r.used and now <= r.expires_ns:
                    r.used = True
                    return True
        return False

    def pending(self) -> list[ApprovalRequest]:
        now = time.perf_counter_ns()
        with self._lock:
            return [r for r in self._reqs.values() if not r.granted and not r.used and now <= r.expires_ns]

    def clear(self) -> None:
        with self._lock:
            self._reqs.clear()


def _words_re(words) -> re.Pattern | None:
    ws = [re.escape(w.strip().lower()) for w in words if w.strip()]
    return re.compile(r"(?<![a-z0-9])(" + "|".join(ws) + r")(?![a-z0-9])") if ws else None


class Gate:
    def __init__(self, cfg: Config, stop: StopController, uia: Uia, approvals: ApprovalStore):
        self.cfg, self.stop, self.uia, self.approvals = cfg, stop, uia, approvals
        self._risky = _words_re(cfg.policy.risky_words)
        self._sensitive = _words_re(cfg.policy.sensitive_field_words)
        self._recent: deque[int] = deque()
        self._steps: dict[int, int] = {}
        self.session_id: str | None = None
        self.pin: WindowPin | None = None
        self.app_opt_in = False        # set per session, by the user, for one specific window
        self.confirm_unidentified = True

    # session wiring. called by the controller on explicit user actions only
    def bind_session(self, session_id: str, pin: WindowPin, app_opt_in: bool) -> None:
        self.session_id, self.pin, self.app_opt_in = session_id, pin, app_opt_in
        self.confirm_unidentified = pin.mode != "fixture"
        self._steps.clear()
        self._recent.clear()
        self.approvals.clear()

    def unbind(self) -> None:
        self.session_id, self.pin, self.app_opt_in = None, None, False
        self.approvals.clear()

    # ---------------------------------------------------------------- helpers
    def _risky_name(self, name: str) -> bool:
        return bool(self._risky and name and self._risky.search(name.lower()))

    def _sensitive_field(self, el_name: str, auto_id: str) -> bool:
        blob = f"{el_name} {auto_id.rsplit('.', 1)[-1]}".lower().replace("_", " ")
        return bool(self._sensitive and self._sensitive.search(blob))

    def _resolve(self, ref: A.ElementRef, world: WorldState) -> UiaElement | None:
        snap = world.uia
        if snap is None or snap.error or ref.observation_id != snap.observation_id or ref.index >= len(snap.elements):
            return None
        return snap.elements[ref.index]

    @staticmethod
    def approval_key(p: Proposal, target: dict) -> str:
        blob = json.dumps({"s": p.session_id, "e": p.epoch, "a": p.action.model_dump(mode="json"), "t": target}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    # ---------------------------------------------------------------- the gate
    def evaluate(self, p: Proposal, world: WorldState) -> Decision:
        cfg, pin, a = self.cfg, self.pin, p.action
        deny = lambda why, **t: Decision("deny", why, t)  # noqa: E731

        # 1. stop / epoch. first, always
        if not self.stop.permits(p.epoch):
            return deny("stopped_or_stale_epoch")
        if pin is None or self.session_id is None or p.session_id != self.session_id:
            return deny("no_matching_session")

        # things with no effect on the desktop only need a live session
        if isinstance(a, (A.Wait, A.AskUser, A.Finish, A.Annotate)):
            return Decision("allow", "no_side_effect")
        if not isinstance(a, A.SIDE_EFFECTING):
            return deny("unknown_action_class")

        # 2. freshness
        if world.observation_id != p.observation_id:
            return deny("stale_observation")
        if (time.perf_counter_ns() - p.created_ns) / 1e6 > cfg.limits.proposal_max_age_ms:
            return deny("proposal_too_old")
        if world.age_ms() > cfg.limits.proposal_max_age_ms:
            return deny("world_too_old")

        # 3. window identity and mode
        wi = world.window
        if not pin.matches(wi):
            return deny("pinned_window_gone_or_replaced")
        if not wi.visible or wi.minimized:
            return deny("pinned_window_not_visible")
        if wi.elevated is not False:
            return deny("elevated_or_unknown_integrity")
        if not W.input_desktop_ok():
            return deny("secure_desktop_active")
        if pin.mode == "fixture":
            if not pin.trusted_fixture:
                return deny("fixture_not_launched_by_us")
        else:
            if cfg.session.fixture_only or not self.app_opt_in:
                return deny("app_mode_not_opted_in")
            if pin.exe_name in {n.lower() for n in cfg.policy.denied_process_names}:
                return deny("denied_process")
        if cfg.session.primary_monitor_only and world.monitors > 1:
            screen = W.Rect(0, 0, *world.screen)
            if screen.intersect(wi.client) != wi.client:
                return deny("window_not_fully_on_primary_monitor")
        if world.foreground != pin.hwnd or W.foreground_hwnd() != pin.hwnd:
            return deny("unexpected_foreground")

        # 4. budgets
        now = time.perf_counter_ns()
        while self._recent and now - self._recent[0] > 1e9:
            self._recent.popleft()
        if len(self._recent) >= cfg.limits.max_actions_per_second:
            return deny("rate_limited")
        if self._steps.get(p.intent_id, 0) >= cfg.limits.max_steps:
            return deny("step_budget_exhausted")

        # 5. per-action checks
        target: dict = {}
        needs_confirm = False
        if isinstance(a, A.POINTER_ACTIONS):
            rects = world.permitted_rects()
            if not any(r.contains(a.x, a.y) for r in rects):
                return deny("outside_permitted_region")
            root = W.root_window_at(a.x, a.y)
            if root != pin.hwnd and root not in world.popups:
                return deny("another_window_is_on_top_there")
            el = self.uia.element_at(a.x, a.y)
            if el is None:
                return deny("cannot_identify_target")
            target = {"role": el["role"], "id": el["automation_id"].rsplit(".", 1)[-1], "name": el["name"]}
            if el["password"] or self._sensitive_field(el["name"], el["automation_id"]):
                return deny("sensitive_field", **target)
            if el["role"] in ("titlebar", "window") or (root == pin.hwnd and not wi.client.contains(a.x, a.y)):
                return deny("window_chrome", **target)
            if self._risky_name(el["name"]):
                return deny("risky_target", **target)
            if not el["enabled"]:
                return deny("target_disabled", **target)
            if not el["name"] and el["role"] in ("group", "pane", "custom", "other") and self.confirm_unidentified:
                needs_confirm = True      # we can't tell what this does, a human has to say yes to this exact click
        elif isinstance(a, (A.TypeText, A.FocusElement, A.InvokeElement)):
            el = self._resolve(a.target, world)
            if el is None:
                return deny("element_ref_not_in_current_snapshot")
            target = {"role": el.role, "id": el.short_id, "name": el.name}
            if el.password or self._sensitive_field(el.name, el.automation_id):
                return deny("sensitive_field", **target)
            if el.nonclient:
                return deny("window_chrome", **target)
            if not el.enabled:
                return deny("target_disabled", **target)
            if el.hwnd != pin.hwnd and el.hwnd not in world.popups:
                return deny("element_outside_pinned_window", **target)
            if isinstance(a, A.TypeText):
                if el.role != "edit":
                    return deny("not_an_editable_control", **target)
                if not el.focused:
                    return deny("target_not_focused", **target)
            elif isinstance(a, A.InvokeElement):
                if self._risky_name(el.name):
                    return deny("risky_target", **target)
                need = {"invoke": "invoke", "toggle": "toggle", "select": "select", "expand": "expand"}[a.verb]
                if need not in el.patterns:
                    return deny("pattern_not_supported", **target)
        elif isinstance(a, A.KeyChord):
            foc = world.uia.focused() if (world.uia and not world.uia.error) else None
            if foc is None:
                return deny("no_known_focus_in_pinned_window")
            target = {"role": foc.role, "id": foc.short_id, "name": foc.name}
            passive = a.keys in (("tab",), ("shift", "tab"), ("escape",))
            if (foc.password or self._sensitive_field(foc.name, foc.automation_id)) and not passive:
                return deny("sensitive_field", **target)
            if a.keys in (("enter",), ("space",)) and self._risky_name(foc.name):
                return deny("risky_target", **target)

        # 6. confirmation, bound to this exact action + target
        if needs_confirm:
            key = self.approval_key(p, target)
            if not self.approvals.consume(key):
                return Decision("confirm", "unidentified_target_needs_confirmation", target, key)

        self._recent.append(now)
        self._steps[p.intent_id] = self._steps.get(p.intent_id, 0) + 1
        return Decision("allow", "ok", target)
