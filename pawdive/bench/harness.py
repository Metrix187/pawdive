# SPDX-License-Identifier: Apache-2.0
"""the rig evals and benches stand on: one controller, one fixture at a time, ground truth on the side.

the controller only ever sees the fixture the way it would see any window (pixels, UIA, input).
the side channel is used here, by the harness, to reset state and to check what really happened.
"""
from __future__ import annotations

import time
from pathlib import Path

from fixtures.client import FixtureProc, judge, state_delta
from fixtures.variants import fixture_variant_arg, scale_of
from pawdive.bench.common import kill_stray_fixtures
from pawdive.config import Config
from pawdive.core.controller import Controller, TaskResult
from pawdive.core.log import EventLog
from pawdive.core.state import HALTED
from pawdive.core.world import WindowPin
from pawdive.platform import windows as W


class Rig:
    def __init__(self, cfg: Config, provider=None, log_path: Path | None = None, keep_content: bool = False):
        W.enable_dpi_awareness()
        kill_stray_fixtures()
        self.cfg = cfg
        self.log = EventLog(log_path, keep_content=keep_content)
        self.ctl = Controller(cfg, provider, self.log)
        self.fx: FixtureProc | None = None
        self.variant: str | None = None
        self.rearms = 0

    def use(self, variant: str, fixture_log: Path | None = None) -> FixtureProc:
        """swap to a fresh fixture process for this variant and arm a session on it."""
        if self.fx is not None:
            self.ctl.disarm("switching fixture")
            self.fx.close()
        self.fx = FixtureProc(fixture_variant_arg(variant), log_path=fixture_log, scale=scale_of(variant))
        self.variant = variant
        self.fx.call("activate")
        W.bring_to_foreground(self.fx.hwnd)
        time.sleep(0.5)
        seq0 = self.log.seq
        self.ctl.arm(WindowPin.from_hwnd(self.fx.hwnd, "fixture", trusted_fixture=True))
        # arming kicks off a throwaway model call to warm it up. a person takes longer than that to say
        # anything, so the harness waits it out too instead of racing it with the first task
        if self.ctl.provider is not None and not getattr(self.ctl.provider, "is_fake", False):
            t0 = time.monotonic()
            while not self.log.find("warmup", seq0) and time.monotonic() - t0 < 8:
                time.sleep(0.05)
        return self.fx

    def ensure_ready(self) -> None:
        """the harness plays the human here: after a stop or an error it rearms, and counts that it did."""
        if self.ctl.sm.state in HALTED:
            self.ctl.rearm()
            self.rearms += 1

    def prepare(self, setup: list[dict] | None = None) -> dict:
        self.ensure_ready()
        self.fx.reset()
        for c in setup or []:
            self.fx.call(c["cmd"], **{k: v for k, v in c.items() if k != "cmd"})
        time.sleep(0.25)
        return self.fx.state()

    def fresh_eyes(self) -> None:
        """every task starts with a model that hasn't just been shown this exact screen (DECISIONS D26)"""
        forget = getattr(self.ctl.provider, "forget_last_screen", None)
        if forget is not None:
            forget()

    def run_task(self, task: dict, timeout: float = 75.0, runner=None, source: str = "typed") -> dict:
        """one task, scored against the fixture's own state. success means the state changed
        in exactly the expected way: nothing missing, nothing extra."""
        before = self.prepare(task.get("setup"))
        self.fresh_eyes()
        seq0 = self.log.seq
        res: TaskResult = runner(task["instruction"]) if runner else self.ctl.submit(task["instruction"], source).wait(timeout)
        time.sleep(0.25)
        delta = state_delta(before, self.fx.state())
        ok, missing, extra = judge(delta, task["expect"])
        return {
            "task": task["id"], "variant": task["variant"], "category": task["category"], "visual_only": task["visual_only"],
            "steps_expected": task["steps"], "instruction": task["instruction"],
            "success": ok, "agent_status": res.status, "agent_detail": res.detail,
            # the agent said "done and verified" but the fixture disagrees. the number we most want at zero
            "false_success": res.status == "success" and not ok,
            # softer claim: "i clicked where the model pointed and something changed". wrong here means the model picked the wrong thing
            "unconfirmed_wrong": res.status == "unconfirmed" and not ok,
            "missing": missing, "extra": extra,
            "ms_to_first_action": round(res.ms_to_first_action, 1) if res.ms_to_first_action else None,
            "ms_total": round(res.ms_total, 1) if res.ms_total else None,
            "inference_calls": res.inference_calls, "dispatches": res.dispatches,
            "steps": [{"kind": s.kind, "route": s.route, "gate": s.gate, "reason": s.gate_reason, "verify": s.verify,
                       "inference_ms": round(s.inference_ms, 1) if s.inference_ms else None,
                       "text_ms": round(s.text_ms, 1) if s.text_ms else None} for s in res.steps],
            "state_after": self.ctl.sm.state.value, "log_seq": [seq0, self.log.seq],
        }

    def close(self) -> None:
        try:
            self.ctl.shutdown()
        finally:
            if self.fx is not None:
                self.fx.close()
            self.log.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
