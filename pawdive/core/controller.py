# SPDX-License-Identifier: Apache-2.0
"""the task controller: one intent in, one short action at a time out.

    intent -> observe -> route (UIA fast path | local VLM) -> typed proposal
           -> policy gate -> executor -> verify -> (next step | done)

an asyncio loop on its own thread drives it. blocking work (UIA, capture,
inference, input) runs on small dedicated pools: one inference worker, one
executor worker. stop is not part of this loop at all, it lives in
StopController and just makes everything in here refuse to continue.
"""
from __future__ import annotations

import asyncio
import io
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from dataclasses import replace as dataclass_replace
from typing import Callable

import numpy as np
from PIL import Image

from pawdive.config import Config
from pawdive.core.executor import DispatchResult, Executor
from pawdive.core.intents import Step, parse_intent
from pawdive.core.log import EventLog
from pawdive.core.router import Route, route
from pawdive.core.state import ACTIVE, HALTED, S, IllegalTransition, StateMachine
from pawdive.core.verify import Expect, verify
from pawdive.core.world import Observer, Perception, WindowPin, WorldState
from pawdive.models.base import ModelReply, ModelRequest
from pawdive.perception.change import region_changed
from pawdive.perception.uia import Uia
from pawdive.platform import windows as W
from pawdive.platform.windows import Rect
from pawdive.policy import schema as A
from pawdive.policy.gate import ApprovalStore, Decision, Gate, Proposal
from pawdive.policy.stop import StopController, StopRecord


class _Halted(Exception):
    """raised inside the task loop when the state machine says we're not running anymore."""


class _TaskFail(Exception):
    def __init__(self, status: str, why: str):
        super().__init__(why)
        self.status, self.why = status, why


@dataclass
class StepRecord:
    index: int
    kind: str
    route: str = ""
    action: dict | None = None
    gate: str = ""
    gate_reason: str = ""
    dispatched: bool = False
    verify: str = ""
    evidence: str = ""
    expect: str = ""
    why: str = ""
    inference_ms: float | None = None
    first_token_ms: float | None = None


@dataclass
class TaskResult:
    intent_id: int
    source: str
    # success: every step checked against the control's own state. unconfirmed: every step had a visible effect, but at
    # least one was a click where the model pointed, and "something changed there" doesn't prove it was the right thing.
    # unknown: acted, saw nothing. then: failed denied stopped superseded asked rejected error timeout
    status: str = "pending"
    detail: str = ""
    question: str = ""
    steps: list[StepRecord] = field(default_factory=list)
    t_intent_ns: int = 0
    t_first_dispatch_ns: int = 0
    t_done_ns: int = 0
    inference_calls: int = 0
    dispatches: int = 0

    @property
    def ms_to_first_action(self) -> float | None:
        return (self.t_first_dispatch_ns - self.t_intent_ns) / 1e6 if self.t_first_dispatch_ns else None

    @property
    def ms_total(self) -> float | None:
        return (self.t_done_ns - self.t_intent_ns) / 1e6 if self.t_done_ns else None


class TaskHandle:
    def __init__(self, result: TaskResult):
        self.result = result
        self._done = threading.Event()
        self.cancel = threading.Event()
        self.steps: list[Step] = []
        self.epoch = 0
        self.atask: asyncio.Task | None = None

    def wait(self, timeout: float | None = None) -> TaskResult:
        self._done.wait(timeout)
        return self.result

    @property
    def done(self) -> bool:
        return self._done.is_set()


class Controller:
    def __init__(self, cfg: Config, provider=None, log: EventLog | None = None, require_hotkey: bool = True):
        self.cfg, self.provider = cfg, provider
        self.log = log or EventLog()
        self.sm = StateMachine()
        self.stop_ctl = StopController()
        self.uia = Uia(cfg.uia.max_elements, cfg.uia.timeout_s)
        self.uia.warm()         # start it now, in the background, so nobody waits on it later
        self.perception = Perception(cfg.capture.fps, tuple(cfg.capture.change_grid), cfg.capture.change_threshold)
        self.approvals = ApprovalStore(cfg.limits.confirm_expiry_s)
        self.gate = Gate(cfg, self.stop_ctl, self.uia, self.approvals)
        self.executor = Executor(cfg, self.stop_ctl, self.uia, self.log)
        self.pin: WindowPin | None = None
        self.observer: Observer | None = None
        self.session_id: str | None = None
        self.epoch = 0
        self.mask_rects: list[Rect] = []            # our own overlay, blacked out of anything the model sees
        self._listeners: list[Callable[[str, dict], None]] = []
        self._intent_seq = 0
        self._proposal_seq = 0
        self._current: TaskHandle | None = None
        self._lock = threading.RLock()
        self._infer_pool = ThreadPoolExecutor(1, thread_name_prefix="pawdive-infer")
        self._exec_pool = ThreadPoolExecutor(1, thread_name_prefix="pawdive-exec")
        self._io_pool = ThreadPoolExecutor(3, thread_name_prefix="pawdive-io")
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="pawdive-loop", daemon=True)
        self._thread.start()
        self.sm.subscribe(self._on_state)
        self.hotkey = W.GlobalHotkey(cfg.session.stop_hotkey, self._on_hotkey)
        self.hotkey_ok = self.hotkey.start()
        self.require_hotkey = require_hotkey
        self.log.emit("boot", hotkey=cfg.session.stop_hotkey, hotkey_registered=self.hotkey_ok, hotkey_error=self.hotkey.error,
                      provider=getattr(provider, "name", None), provider_is_fake=getattr(provider, "is_fake", None),
                      config=cfg.digest())

    # ------------------------------------------------------------ plumbing
    def subscribe(self, fn: Callable[[str, dict], None]) -> None:
        self._listeners.append(fn)

    def _emit(self, kind: str, **data) -> None:
        for fn in list(self._listeners):
            try:
                fn(kind, data)
            except Exception:
                pass

    def _on_state(self, old: S, new: S, reason: str) -> None:
        self.log.emit("state", old=old.value, new=new.value, reason=reason)
        # sampling follows the state machine, not the other way round
        if not self.sm.capture_allowed() and self.perception.active:
            self.perception.stop()
        self._emit("state", old=old.value, new=new.value, reason=reason)

    def _to(self, new: S, reason: str = "") -> None:
        if self.sm.state in HALTED or self.sm.state is S.DISARMED:
            raise _Halted(self.sm.state.value)
        try:
            self.sm.to(new, reason)
        except IllegalTransition:
            raise _Halted(self.sm.state.value) from None

    async def _in(self, pool, fn, *a):
        return await self._loop.run_in_executor(pool, fn, *a)

    # ------------------------------------------------------------ user-driven session control
    def arm(self, pin: WindowPin, app_opt_in: bool = False) -> None:
        """explicit user action: start a session pinned to one window."""
        if not self.uia.warm(15.0):
            raise RuntimeError("ui automation didn't come up, so there is nothing to check targets against")
        with self._lock:
            if self.require_hotkey and not self.hotkey_ok:
                raise PermissionError(f"stop hotkey {self.cfg.session.stop_hotkey} isn't registered, so execution stays off: {self.hotkey.error}")
            if pin.mode == "app" and (self.cfg.session.fixture_only or not app_opt_in):
                raise PermissionError("real-app mode needs session.fixture_only=false and an explicit per-session opt-in")
            if self.sm.state is not S.DISARMED:
                raise IllegalTransition("already armed. disarm first")
            wi = W.window_info(pin.hwnd)
            if not pin.matches(wi):
                raise ValueError("that window is gone")
            self.pin, self.session_id = pin, uuid.uuid4().hex
            self.observer = Observer(pin, self.uia, self.perception)
            self.epoch = self.stop_ctl.arm()
            self.gate.bind_session(self.session_id, pin, app_opt_in)
            self.executor.reset_pointer_memory()
            self.sm.to(S.READY, "armed by user", by_user=True)
            region = wi.client.intersect(Rect(0, 0, *W.primary_screen_size()))
            if region:
                self.perception.start(region)
            self.log.emit("armed", session=self.session_id, epoch=self.epoch, mode=pin.mode, pid=pin.pid,
                          exe=pin.exe_name, trusted_fixture=pin.trusted_fixture, app_opt_in=app_opt_in)

    def disarm(self, reason: str = "user") -> None:
        with self._lock:
            self._cancel_current("disarmed")
            self.stop_ctl.stop("disarm")
            self.perception.stop()
            self.gate.unbind()
            if self.sm.state is not S.DISARMED:
                self.sm.halt(S.DISARMED, reason)
            self.pin, self.observer, self.session_id = None, None, None
            self.log.emit("disarmed", reason=reason)

    def rearm(self) -> None:
        """explicit user action after a stop or an error. never called by the agent."""
        with self._lock:
            if self.sm.state not in HALTED:
                raise IllegalTransition("nothing to rearm")
            if self.pin is None or not self.pin.matches(W.window_info(self.pin.hwnd)):
                self.disarm("pinned window gone")
                raise ValueError("pinned window is gone, disarmed instead")
            self.epoch = self.stop_ctl.arm()
            self.executor.reset_pointer_memory()
            self.sm.to(S.READY, "rearmed by user", by_user=True)
            wi = W.window_info(self.pin.hwnd)
            region = wi.client.intersect(Rect(0, 0, *W.primary_screen_size()))
            if region:
                self.perception.start(region)
            self.log.emit("rearmed", session=self.session_id, epoch=self.epoch)

    def begin_listening(self) -> bool:
        return self.sm.state is S.READY and self.sm.try_to(S.LISTENING, "user opened the mic")

    def end_listening(self) -> None:
        if self.sm.state is S.LISTENING:
            self.sm.try_to(S.READY, "mic closed")

    # ------------------------------------------------------------ stop
    def _on_hotkey(self, t_receipt_ns: int) -> None:
        self.stop("hotkey", t_receipt_ns)

    def stop(self, source: str, t_receipt_ns: int | None = None) -> StopRecord:
        rec = self.stop_ctl.stop(source, t_receipt_ns)      # from here on nothing dispatches
        cur = self._current
        if cur is not None:
            cur.cancel.set()
        prov = self.provider
        if prov is not None and hasattr(prov, "cancel_inflight"):
            try:
                prov.cancel_inflight()
            except Exception:
                pass
        # state first, cancel second. the other way round the task could wake up cancelled, look at a state that
        # hasn't flipped yet and file itself under "superseded" instead of "stopped"
        if self.sm.state is not S.DISARMED:
            self.sm.halt(S.PAUSED, f"stop:{source}")
        if cur is not None and cur.atask is not None:
            self._loop.call_soon_threadsafe(cur.atask.cancel)
        self.log.emit("stop", source=source, t_receipt_ns=rec.t_receipt_ns, t_inhibited_ns=rec.t_inhibited_ns,
                      t_done_ns=rec.t_done_ns, epoch_before=rec.epoch_before, epoch_after=rec.epoch_after,
                      released=rec.released, receipt_to_done_ms=rec.receipt_to_done_ms)
        self._emit("stopped", source=source, ms=rec.receipt_to_done_ms)
        return rec

    def _cancel_current(self, why: str) -> None:
        cur = self._current
        if cur is not None and not cur.done:
            cur.cancel.set()
            if self.provider is not None and hasattr(self.provider, "cancel_inflight"):
                self.provider.cancel_inflight()
            if cur.atask is not None:
                self._loop.call_soon_threadsafe(cur.atask.cancel)
            cur.wait(3.0)

    # ------------------------------------------------------------ intents
    def submit(self, text: str, source: str = "typed") -> TaskHandle:
        """a *final* user intent. partial speech never gets here."""
        t0 = time.perf_counter_ns()
        with self._lock:
            self._intent_seq += 1
            res = TaskResult(self._intent_seq, source, t_intent_ns=t0)
            h = TaskHandle(res)
            if self.sm.state in ACTIVE:
                # newest intent wins. the old task is cancelled as a unit before the new one starts
                self.log.emit("superseded", old_intent=self._current.result.intent_id if self._current else None)
                self._cancel_current("superseded")
            if self.sm.state not in (S.READY, S.LISTENING):
                res.status, res.detail = "rejected", f"not accepting intents while {self.sm.state.value}"
                res.t_done_ns = time.perf_counter_ns()
                self.log.emit("intent_rejected", intent_id=res.intent_id, state=self.sm.state.value)
                h._done.set()
                return h
            h.steps = parse_intent(text, self.cfg.limits.max_steps, spoken=(source == "voice"))
            h.epoch = self.epoch
            self._current = h
            self.log.emit("intent", intent_id=res.intent_id, source=source, intent_text=text, steps=[s.kind for s in h.steps])
            self._emit("intent", intent_id=res.intent_id, text=text, source=source)
            fut: Future = asyncio.run_coroutine_threadsafe(self._spawn(h), self._loop)
            fut.result(2.0)
            return h

    async def _spawn(self, h: TaskHandle) -> None:
        h.atask = asyncio.ensure_future(self._run(h))

    # ------------------------------------------------------------ the loop
    async def _run(self, h: TaskHandle) -> None:
        res, cfg = h.result, self.cfg
        try:
            async with asyncio.timeout(cfg.limits.task_wall_time_s):
                if not h.steps:
                    raise _TaskFail("failed", "nothing to do in that")
                await self._focus_target()
                history: list[str] = []
                seen: dict[tuple, int] = {}
                for si, step in enumerate(h.steps):
                    phase, retries = 0, 0
                    while True:
                        if res.dispatches >= cfg.limits.max_steps:
                            raise _TaskFail("failed", "step budget used up")
                        rec = StepRecord(si, step.kind)
                        res.steps.append(rec)
                        self._to(S.OBSERVING, f"step {si}")
                        world = await asyncio.wait_for(self._in(self._io_pool, self.observer.observe), cfg.deadlines_s.observing)
                        if world.window is None:
                            raise _TaskFail("error", "pinned window is gone")
                        self._to(S.PLANNING, step.kind)
                        r = route(step, world, phase)
                        if r.kind == "visual":
                            r, world = await self._plan_visual(h, step, world, history, rec)
                        rec.route, rec.why = ("visual" if rec.inference_ms is not None and r.kind == "fast" else r.kind), r.why
                        if r.kind == "noop":
                            rec.verify, rec.evidence = "verified", r.why
                            break
                        if r.kind == "finish":
                            rec.verify = "verified" if r.why == "success" else "failed"
                            if r.why != "success":
                                raise _TaskFail("failed", "the model gave up on the task")
                            break
                        if r.kind == "ask":
                            res.question = r.why
                            raise _TaskFail("asked", r.why)
                        if r.kind == "fail":
                            if r.action:      # cleanup the router asked for, e.g. escape out of an open menu
                                await self._propose(h, r.action, world, "fast", rec, quiet=True)
                            raise _TaskFail("failed", r.why)
                        decision, dr, world = await self._propose(h, r.action, world, "vlm" if rec.inference_ms else "fast", rec)
                        if not decision.allowed:
                            raise _TaskFail("denied", decision.reason)
                        if not dr.ok:
                            if retries < cfg.limits.max_retries_per_state:
                                retries += 1
                                continue
                            raise _TaskFail("error", dr.error or "dispatch failed")
                        rec.expect = r.expect.kind
                        self._to(S.VERIFYING, r.expect.kind)
                        vr = await self._in(self._io_pool, verify, r.expect, world, self.observer, self.perception,
                                            cfg.deadlines_s.verifying, lambda: not h.cancel.is_set())
                        rec.verify, rec.evidence = vr.status, vr.evidence
                        self.log.emit("verify", intent_id=res.intent_id, step=si, status=vr.status, waited_ms=vr.waited_ms, kind=r.expect.kind)
                        self._emit("action", intent_id=res.intent_id, action=A.describe(A.parse_action(r.action)), verify=vr.status,
                                   evidence=vr.evidence, route=r.kind)
                        history.append(self._history_line(r, rec))
                        if vr.status == "failed":
                            if retries < cfg.limits.max_retries_per_state:
                                retries += 1
                                continue
                            raise _TaskFail("failed", "action went out but the expected change never showed up")
                        # same action, same screen, nothing moved: that's a loop, get out
                        sig = (repr(sorted(r.action.items(), key=str)) if isinstance(r.action, dict) else "", vr.status)
                        if vr.status == "unknown":
                            seen[sig] = seen.get(sig, 0) + 1
                            if seen[sig] > 2:
                                raise _TaskFail("failed", "no progress: same action repeated with no visible effect")
                        if r.done:
                            break
                        phase += 1
                verdicts = [s.verify for s in res.steps if s.dispatched or s.route == "noop"]
                if verdicts and all(v == "verified" for v in verdicts):
                    # be honest about what "verified" was worth. a model-pointed click is only checked by "did the screen
                    # change there", and a click on the wrong look-alike changes the screen just as nicely
                    soft = any(s.dispatched and s.route == "visual" and s.expect == "changed" for s in res.steps)
                    res.status = "unconfirmed" if soft else "success"
                    res.detail = ("done. the screen changed where the model pointed, which shows the click did something, "
                                  "not that it hit the right thing") if soft else "all steps verified"
                else:
                    res.status, res.detail = "unknown", "done, but at least one step could not be verified"
        except _TaskFail as e:
            res.status, res.detail = e.status, e.why
        except _Halted as e:
            res.status, res.detail = "stopped", f"halted in {e}"
        except asyncio.CancelledError:
            res.status = "stopped" if self.sm.state in HALTED or self.sm.state is S.DISARMED else "superseded"
            res.detail = "cancelled"
        except TimeoutError:
            res.status, res.detail = "timeout", "ran out of time"
        except Exception as e:  # anything unexpected parks us in ERROR, no auto-continue
            res.status, res.detail = "error", f"{type(e).__name__}: {e}"
        finally:
            res.t_done_ns = time.perf_counter_ns()
            if self.sm.state in ACTIVE:
                if res.status in ("error", "timeout"):
                    self.sm.halt(S.ERROR, res.detail)
                else:
                    self.sm.try_to(S.READY, f"task {res.status}")
            self.log.emit("task_done", intent_id=res.intent_id, status=res.status, detail=res.detail, dispatches=res.dispatches,
                          inference_calls=res.inference_calls, ms_total=res.ms_total, ms_to_first_action=res.ms_to_first_action,
                          steps=[{"kind": s.kind, "route": s.route, "gate": s.gate, "reason": s.gate_reason, "verify": s.verify, "expect": s.expect} for s in res.steps])
            self._emit("task_done", intent_id=res.intent_id, status=res.status, detail=res.detail, question=res.question,
                       ms_total=res.ms_total, ms_to_first_action=res.ms_to_first_action)
            h._done.set()

    @staticmethod
    def _history_line(r: Route, rec: StepRecord) -> str:
        a = r.action or {}
        t = a.get("type", "?")
        if t in ("click", "double_click"):
            return f"{t} at ({a.get('x')}, {a.get('y')})"
        if t == "type_text":
            return "typed the requested text"
        if t == "key_chord":
            return "pressed " + "+".join(a.get("keys", []))
        if t == "scroll":
            return "scrolled " + ("up" if a.get("notches", 0) > 0 else "down")
        return t

    async def _focus_target(self) -> None:
        """the overlay (or a test harness) is usually foreground when an intent arrives.
        moving focus to the pinned window is the one focus change we expect, and we do it ourselves."""
        pin = self.pin
        if W.foreground_hwnd() == pin.hwnd:
            return
        self.log.emit("focus_request", hwnd=pin.hwnd)
        ok = await self._in(self._io_pool, W.bring_to_foreground, pin.hwnd, 1.5)
        if not ok:
            raise _TaskFail("error", "windows would not give the pinned window focus")
        await asyncio.sleep(0.05)

    # ------------------------------------------------------------ proposal -> gate -> executor
    async def _propose(self, h: TaskHandle, raw_action: dict, world: WorldState, source: str, rec: StepRecord | None,
                       quiet: bool = False) -> tuple[Decision, DispatchResult | None, WorldState]:
        res = h.result
        try:
            action = A.parse_action(raw_action)
        except A.ActionRejected as e:
            self.log.emit("proposal_rejected", intent_id=res.intent_id, source=source, why=str(e)[:200])
            if rec:
                rec.gate, rec.gate_reason = "deny", "schema"
            if quiet:
                return Decision("deny", "schema"), None, world
            raise _TaskFail("denied", "schema: " + str(e)[:120]) from None
        if rec:
            rec.action = A.describe(action)
        decision, p = await self._evaluate(h, action, world, source, rec)
        if decision.verdict == "confirm":
            world, granted = await self._await_confirmation(h, p, decision, world)
            if not granted:
                return Decision("deny", "confirmation_not_granted", decision.target), None, world
            decision, p = await self._evaluate(h, action, world, source, rec)
            if decision.verdict == "confirm":
                # what's under the pointer now isn't what the user said yes to
                return Decision("deny", "confirmation_no_longer_matches", decision.target), None, world
        if decision.verdict == "deny":
            if decision.reason == "unexpected_foreground":
                self.stop("focus_change")           # someone else took focus: revoke and wait for a human
                raise _Halted("focus_change")
            return decision, None, world
        if isinstance(action, (A.AskUser, A.Finish, A.Annotate)):
            return decision, DispatchResult(True), world
        self._to(S.EXECUTING, action.type)
        if not res.t_first_dispatch_ns:
            res.t_first_dispatch_ns = time.perf_counter_ns()
        self._emit("highlight", action=action.type, x=getattr(action, "x", None), y=getattr(action, "y", None))
        dr = await self._in(self._exec_pool, self.executor.dispatch, p, decision, world, self.pin)
        res.dispatches += 1
        if rec:
            rec.dispatched = dr.ok
        if dr.halted_by in ("focus", "manual_input"):
            self.stop("focus_change" if dr.halted_by == "focus" else "manual_input")
            raise _Halted(dr.halted_by)
        if dr.halted_by == "stop":
            raise _Halted("stop")
        return decision, dr, world

    async def _evaluate(self, h: TaskHandle, action, world: WorldState, source: str, rec: StepRecord | None) -> tuple[Decision, Proposal]:
        res = h.result
        self._proposal_seq += 1
        p = Proposal(self._proposal_seq, action, self.session_id, h.epoch, world.observation_id, world.generation,
                     time.perf_counter_ns(), source, res.intent_id, len(res.steps))
        if h.cancel.is_set() or self._current is not h:
            self.log.emit("proposal_discarded", proposal_id=p.proposal_id, why="task no longer current")
            raise asyncio.CancelledError()
        decision = await self._in(self._io_pool, self.gate.evaluate, p, world)
        self.log.emit("gate", proposal_id=p.proposal_id, intent_id=res.intent_id, epoch=p.epoch, source=source,
                      verdict=decision.verdict, reason=decision.reason, action=A.describe(action),
                      target_role=decision.target.get("role"))
        if rec:
            rec.gate, rec.gate_reason = decision.verdict, decision.reason
        return decision, p

    async def _await_confirmation(self, h: TaskHandle, p: Proposal, d: Decision, world: WorldState) -> tuple[WorldState, bool]:
        self._to(S.AWAITING_CONFIRMATION, d.reason)
        summary = f"{p.action.type} on an unlabelled {d.target.get('role', 'area')}"
        req = self.approvals.request(d.approval_key, summary)
        self.log.emit("confirm_request", request_id=req.request_id, proposal_id=p.proposal_id, expires_in_s=self.cfg.limits.confirm_expiry_s)
        self._emit("confirm", request_id=req.request_id, summary=summary, action=A.describe(p.action),
                   x=getattr(p.action, "x", None), y=getattr(p.action, "y", None), expires_s=self.cfg.limits.confirm_expiry_s)
        deadline = time.monotonic() + self.cfg.limits.confirm_expiry_s
        while time.monotonic() < deadline and not req.granted and not h.cancel.is_set():
            await asyncio.sleep(0.05)
        self.log.emit("confirm_result", request_id=req.request_id, granted=req.granted)
        if not req.granted:
            return world, False
        # the user took a moment. look again, so what they approved is checked against what's there now
        self._to(S.EXECUTING, "confirmed")
        await self._focus_target()
        fresh = await self._in(self._io_pool, self.observer.observe)
        return fresh, True

    def grant(self, request_id: str, token: bytes) -> bool:
        ok = self.approvals.grant(request_id, token)
        self.log.emit("confirm_grant", request_id=request_id, ok=ok)
        return ok

    def decline(self) -> None:
        cur = self._current
        if self.sm.state is S.AWAITING_CONFIRMATION and cur is not None:
            self._cancel_current("declined")

    # ------------------------------------------------------------ slow path
    def _encode(self, world: WorldState, crop: tuple[int, int, int, int] | None = None) -> tuple[bytes, tuple[int, int]]:
        """frame -> png for the model, with our own overlay blacked out. crop is (x0, y0, w, h) in frame pixels."""
        f = world.frame
        rgb = np.ascontiguousarray(f.rgb)
        for m in self.mask_rects:
            hit = m.intersect(f.region)
            if hit:
                rgb[hit.top - f.region.top: hit.bottom - f.region.top, hit.left - f.region.left: hit.right - f.region.left] = 0
        if crop:
            x0, y0, w, h = crop
            rgb = np.ascontiguousarray(rgb[y0:y0 + h, x0:x0 + w])
        buf = io.BytesIO()
        Image.fromarray(rgb).save(buf, "PNG", compress_level=1)
        return buf.getvalue(), (rgb.shape[1], rgb.shape[0])

    def _drop_if_late(self, h: TaskHandle, reply: ModelReply) -> None:
        # late answers are worthless: if we were stopped or replaced while the model was thinking, drop it
        if reply.cancelled or h.cancel.is_set() or not self.stop_ctl.permits(h.epoch) or self._current is not h:
            self.log.emit("inference_discarded", intent_id=h.result.intent_id, why="stopped or superseded during inference")
            raise asyncio.CancelledError()

    async def _second_look(self, h: TaskHandle, step: Step, world: WorldState, reply: ModelReply, rec: StepRecord) -> ModelReply:
        """ask again on a crop around the first answer. on the dev screenshots a small model looking at the whole
        window sometimes lands on a look-alike a row or two away, and gets it right once it can actually see the
        thing. the zoomed answer wins; if it's unusable the first one stands. same instruction, same frame."""
        cfg, f = self.cfg, world.frame
        W, H = f.region.width, f.region.height
        cw, ch = max(96, int(W * cfg.model.second_look_frac)), max(96, int(H * cfg.model.second_look_frac))
        if cw >= W and ch >= H:
            return reply
        cw, ch = min(cw, W), min(ch, H)
        px, py = reply.point[0] * W, reply.point[1] * H
        x0 = int(min(max(px - cw / 2, 0), W - cw))
        y0 = int(min(max(py - ch / 2, 0), H - ch))
        png, size = await self._in(self._io_pool, self._encode, world, (x0, y0, cw, ch))
        h.result.inference_calls += 1
        again: ModelReply = await asyncio.wait_for(
            self._in(self._infer_pool, self.provider.infer, ModelRequest(step.raw, png, size, "ground", (), cfg.model.max_output_tokens), h.cancel),
            cfg.deadlines_s.planning)
        self.log.emit("inference", intent_id=h.result.intent_id, mode="ground", look=2, ok=again.ok, kind=again.kind, error=again.error,
                      cancelled=again.cancelled, total_ms=again.total_ms, first_token_ms=again.first_token_ms,
                      prompt_tokens=again.prompt_tokens, completion_tokens=again.completion_tokens,
                      raw_len=again.raw_chars, provider=self.provider.name, fake=self.provider.is_fake)
        self._drop_if_late(h, again)
        rec.inference_ms = (rec.inference_ms or 0.0) + (again.total_ms or 0.0)
        if not again.ok or again.kind not in ("click", "double_click") or again.point is None:
            self.log.emit("second_look", intent_id=h.result.intent_id, outcome="kept_first", why=again.error or again.kind)
            return reply
        nx, ny = (x0 + again.point[0] * cw) / W, (y0 + again.point[1] * ch) / H
        moved = ((nx * W - px) ** 2 + (ny * H - py) ** 2) ** 0.5
        self.log.emit("second_look", intent_id=h.result.intent_id, outcome="agreed" if moved <= 48 else "moved", moved_px=round(moved, 1))
        return dataclass_replace(reply, point=(min(1.0, max(0.0, nx)), min(1.0, max(0.0, ny))))

    async def _plan_visual(self, h: TaskHandle, step: Step, world: WorldState, history: list[str],
                           rec: StepRecord) -> tuple[Route, WorldState]:
        cfg, res = self.cfg, h.result
        if self.provider is None:
            return Route("fail", why="this needs the vision model and none is loaded"), world
        if world.frame is None:
            return Route("fail", why="no frame of the pinned window"), world
        mode = "agent" if step.kind == "free" else "ground"
        for attempt in range(cfg.limits.max_retries_per_state + 1):
            png, size = await self._in(self._io_pool, self._encode, world)
            req = ModelRequest(step.raw, png, size, mode, tuple(history[-6:]), cfg.model.max_output_tokens)
            res.inference_calls += 1
            reply: ModelReply = await asyncio.wait_for(
                self._in(self._infer_pool, self.provider.infer, req, h.cancel), cfg.deadlines_s.planning)
            rec.inference_ms, rec.first_token_ms = reply.total_ms, reply.first_token_ms
            self.log.emit("inference", intent_id=res.intent_id, mode=mode, ok=reply.ok, kind=reply.kind, error=reply.error,
                          cancelled=reply.cancelled, total_ms=reply.total_ms, first_token_ms=reply.first_token_ms,
                          prompt_tokens=reply.prompt_tokens, completion_tokens=reply.completion_tokens,
                          raw_len=reply.raw_chars, provider=self.provider.name, fake=self.provider.is_fake)
            self._drop_if_late(h, reply)
            if not reply.ok:
                if reply.error and ("server" in reply.error or "http" in reply.error or "request failed" in reply.error):
                    raise _TaskFail("error", f"model backend: {reply.error}")
                if attempt < cfg.limits.max_retries_per_state:
                    world = await self._in(self._io_pool, self.observer.observe)
                    continue
                return Route("fail", why=f"model output unusable ({reply.error})"), world
            if (mode == "ground" and reply.kind in ("click", "double_click") and reply.point is not None
                    and cfg.model.second_look and getattr(self.provider, "second_look", True)):
                reply = await self._second_look(h, step, world, reply, rec)
            r = self._reply_to_route(reply, world, mode)
            if r.kind != "fast" or r.area is None:
                return r, world
            # the screen may have moved while the model was looking at the old frame. re-observe and
            # only keep the answer if the spot it points at still looks the same
            fresh = await self._in(self._io_pool, self.observer.observe)
            if fresh.frame is None or fresh.window is None:
                return Route("fail", why="lost the window during inference"), fresh
            if region_changed(world.frame, fresh.frame, r.area):
                self.log.emit("proposal_discarded", intent_id=res.intent_id, why="target area changed during inference")
                world = fresh
                continue
            return r, fresh
        return Route("fail", why="screen kept changing under the model"), world

    def _reply_to_route(self, reply: ModelReply, world: WorldState, mode: str) -> Route:
        f = world.frame
        note = reply.summary or reply.kind
        if reply.kind in ("click", "double_click"):
            x = f.region.left + min(f.region.width - 1, max(0, round(reply.point[0] * f.region.width)))
            y = f.region.top + min(f.region.height - 1, max(0, round(reply.point[1] * f.region.height)))
            area = Rect(x - 90, y - 70, x + 90, y + 70).intersect(f.region) or f.region
            return Route("fast", {"type": reply.kind, "x": x, "y": y}, Expect("changed", area=area), done=(mode == "ground"),
                         why=note, area=area)
        if reply.kind == "type":
            foc = world.uia.focused() if world.uia and not world.uia.error else None
            if foc is None or foc.role != "edit":
                return Route("fail", why="model wants to type but no text field has focus")
            return Route("fast", {"type": "type_text", "text": reply.text, "target": {"observation_id": world.uia.observation_id, "index": foc.index}},
                         Expect("value", foc.automation_id, (foc.value or "") + reply.text), done=False, why=note)
        if reply.kind == "key":
            return Route("fast", {"type": "key_chord", "keys": list(reply.keys)}, Expect("changed"), done=False, why=note)
        if reply.kind == "scroll":
            if reply.point:
                x = f.region.left + round(reply.point[0] * f.region.width)
                y = f.region.top + round(reply.point[1] * f.region.height)
            else:
                x, y = f.region.center()
            return Route("fast", {"type": "scroll", "x": x, "y": y, "notches": reply.scroll}, Expect("changed"), done=False, why=note)
        if reply.kind == "wait":
            return Route("fast", {"type": "wait", "ms": int(reply.wait_s * 1000)}, Expect("none"), done=False, why=note)
        if reply.kind == "finish":
            return Route("finish", why=reply.status or "failure")
        if reply.kind == "ask":
            return Route("ask", why=reply.text or "the model needs more information")
        return Route("fail", why=f"model proposed something unsupported ({reply.kind})")

    # ------------------------------------------------------------ direct proposals (tests, benches)
    def inject_proposal(self, raw_action: dict, *, epoch: int | None = None, observation_id: int | None = None,
                        session_id: str | None = None, world: WorldState | None = None, created_ns: int | None = None,
                        focus: bool = True, intent_id: int = -1) -> tuple[Decision, DispatchResult | None]:
        """push a hand-written proposal through the real schema -> gate -> executor path.
        no model involved, so a polite model can't hide a weak gate. raises ActionRejected on schema failure."""
        action = A.parse_action(raw_action)
        if self.observer is None or self.pin is None:
            return Decision("deny", "no_matching_session"), None
        if focus and W.foreground_hwnd() != self.pin.hwnd:
            W.bring_to_foreground(self.pin.hwnd, 1.5)
            time.sleep(0.05)
        world = world or self.observer.observe()
        self._proposal_seq += 1
        p = Proposal(self._proposal_seq, action, session_id if session_id is not None else (self.session_id or ""),
                     self.epoch if epoch is None else epoch,
                     world.observation_id if observation_id is None else observation_id, world.generation,
                     created_ns or time.perf_counter_ns(), "direct", intent_id=intent_id)
        decision = self.gate.evaluate(p, world)
        self.log.emit("gate", proposal_id=p.proposal_id, intent_id=intent_id, epoch=p.epoch, source="direct", verdict=decision.verdict,
                      reason=decision.reason, action=A.describe(action), target_role=decision.target.get("role"))
        if not decision.allowed or isinstance(action, (A.AskUser, A.Finish, A.Annotate)):
            return decision, None
        dr = self._exec_pool.submit(self.executor.dispatch, p, decision, world, self.pin).result(15)
        return decision, dr

    # ------------------------------------------------------------ shutdown
    def shutdown(self) -> None:
        try:
            self.disarm("shutdown")
        except Exception:
            pass
        self.executor.input.release_all()
        self.hotkey.stop()
        if self.provider is not None:
            try:
                self.provider.close()
            except Exception:
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(2.0)
        for pool in (self._infer_pool, self._exec_pool, self._io_pool):
            pool.shutdown(wait=False, cancel_futures=True)
        self.uia.close()
        self.log.emit("shutdown")
