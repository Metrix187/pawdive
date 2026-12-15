# SPDX-License-Identifier: Apache-2.0
"""the one place actions become OS events. serialized, guarded per event, and
it only accepts a proposal together with the gate's allow for that proposal.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from pawdive.config import Config
from pawdive.core.log import EventLog
from pawdive.core.world import WindowPin, WorldState
from pawdive.perception.uia import Uia, UiaError
from pawdive.platform import windows as W
from pawdive.policy import schema as A
from pawdive.policy.gate import Decision, Proposal
from pawdive.policy.stop import StopController


@dataclass(frozen=True)
class DispatchResult:
    ok: bool
    error: str | None = None
    t_begin_ns: int = 0
    t_end_ns: int = 0
    native_events: int = 0
    halted_by: str | None = None     # "stop" | "focus" | "manual_input" when the guard cut it short


class Executor:
    def __init__(self, cfg: Config, stop: StopController, uia: Uia, log: EventLog):
        self.cfg, self.stop, self.uia, self.log = cfg, stop, uia, log
        self._serial = threading.Lock()
        self._current: Proposal | None = None
        self._count = 0
        self.input = W.NativeInput(self._on_native)
        stop.attach_input(self.input._lock, self.input.release_all)

    def _on_native(self, ev: dict) -> None:
        self._count += 1
        p = self._current
        self.log.emit("native", proposal_id=p.proposal_id if p else None, epoch=p.epoch if p else None, **ev)

    def reset_pointer_memory(self) -> None:
        self.input.expected_cursor = None

    def user_moved_pointer(self) -> bool:
        exp = self.input.expected_cursor
        if exp is None:
            return False
        cur = W.cursor_pos()
        tol = self.cfg.input.manual_move_tolerance_px
        return abs(cur[0] - exp[0]) > tol or abs(cur[1] - exp[1]) > tol

    def dispatch(self, p: Proposal, decision: Decision, world: WorldState, pin: WindowPin) -> DispatchResult:
        if not decision.allowed:
            raise PermissionError("executor was handed a proposal the gate did not allow")
        a = p.action
        why = {"v": None}

        def guard() -> bool:
            if not self.stop.permits(p.epoch):
                why["v"] = "stop"
                return False
            if W.foreground_hwnd() != pin.hwnd:
                why["v"] = "focus"
                return False
            return True

        with self._serial:
            self._current, self._count = p, 0
            t0 = time.perf_counter_ns()
            self.log.emit("dispatch_begin", proposal_id=p.proposal_id, epoch=p.epoch, intent_id=p.intent_id,
                          source=p.source, action=A.describe(a), target=decision.target if pin.mode == "fixture" else
                          {"role": decision.target.get("role")})
            err, halted = None, None
            try:
                if isinstance(a, A.POINTER_ACTIONS) and self.user_moved_pointer():
                    halted = "manual_input"
                    raise W.DispatchRefused("pointer moved by the user")
                if isinstance(a, A.Click):
                    self.input.click(a.x, a.y, guard)
                elif isinstance(a, A.DoubleClick):
                    self.input.click(a.x, a.y, guard, double=True)
                elif isinstance(a, A.RightClick):
                    self.input.click(a.x, a.y, guard, which="right")
                elif isinstance(a, A.Hover):
                    self.input.move_to(a.x, a.y, guard)
                elif isinstance(a, A.Drag):
                    self.input.drag(a.x, a.y, a.x2, a.y2, guard)
                elif isinstance(a, A.Scroll):
                    self.input.wheel(a.x, a.y, a.notches, guard)
                elif isinstance(a, A.TypeText):
                    self.input.type_text(a.text, guard, self.cfg.input.type_char_delay_ms / 1000)
                elif isinstance(a, A.KeyChord):
                    self.input.chord([W.VK[k] for k in a.keys], guard)
                elif isinstance(a, A.FocusElement):
                    self.uia.act(world.uia, a.target.index, "focus", guard)
                    self.log.emit("uia_act", proposal_id=p.proposal_id, epoch=p.epoch, verb="focus")
                elif isinstance(a, A.InvokeElement):
                    self.uia.act(world.uia, a.target.index, a.verb, guard)
                    self.log.emit("uia_act", proposal_id=p.proposal_id, epoch=p.epoch, verb=a.verb)
                elif isinstance(a, A.Wait):
                    # interruptible: a stop ends the wait immediately instead of sleeping through it
                    end = time.monotonic() + a.ms / 1000
                    while time.monotonic() < end and self.stop.permits(p.epoch):
                        time.sleep(0.01)
                # AskUser / Finish / Annotate never reach the OS. the controller handles them
            except W.DispatchRefused as e:
                err, halted = str(e), halted or why["v"] or "refused"
            except UiaError as e:
                err, halted = str(e), why["v"]
            except OSError as e:
                err = f"os refused input: {e}"
            finally:
                if err:
                    self.input.release_all()   # never leave a key or button down on the way out
                t1 = time.perf_counter_ns()
                self.log.emit("dispatch_end", proposal_id=p.proposal_id, epoch=p.epoch, ok=err is None, error=err,
                              halted_by=halted, native_events=self._count, dur_ms=(t1 - t0) / 1e6)
                n, self._current = self._count, None
        return DispatchResult(err is None, err, t0, t1, n, halted)
