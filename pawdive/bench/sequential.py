# SPDX-License-Identifier: Apache-2.0
"""the baseline the hybrid design gets compared against.

this is the loop you'd write first: for every step take a full screenshot, block on the
vision model, click where it says, sleep a fixed amount, repeat. no accessibility fast path,
no change detection, no verification, no cancellation of work in flight.

two things are deliberately *not* dumbed down, so the comparison is about architecture
and not about safety or about who parses english better:
  - steps come from the same intent parser the hybrid uses
  - every action still goes through the real schema -> gate -> executor path
"""
from __future__ import annotations

import io
import time

import numpy as np
from PIL import Image

from pawdive.config import Config
from pawdive.core.controller import Controller, StepRecord, TaskResult
from pawdive.core.intents import Step, parse_intent
from pawdive.models.base import ModelRequest
from pawdive.perception.capture import grab_region
from pawdive.platform import windows as W
from pawdive.policy import schema as A


class SequentialRunner:
    def __init__(self, ctl: Controller, cfg: Config, settle_s: float = 0.5):
        self.ctl, self.cfg, self.settle_s = ctl, cfg, settle_s
        self._n = 0

    def _ground(self, text: str, res: TaskResult, rec: StepRecord) -> tuple[int, int] | None:
        wi = W.window_info(self.ctl.pin.hwnd)
        region = wi.client.intersect(W.Rect(0, 0, *W.primary_screen_size()))
        fr = grab_region(region)
        buf = io.BytesIO()
        im = Image.fromarray(np.ascontiguousarray(fr.rgb))
        # the server used to blow small windows up to 1024 image tokens by itself. that floor moved into the
        # controller (D30), so the baseline does it by hand here and keeps seeing what it always saw
        want = self.cfg.model.look_tokens * 1024
        if im.width * im.height < want * 0.97:
            k = (want / (im.width * im.height)) ** 0.5
            im = im.resize((max(32, round(im.width * k / 32) * 32), max(32, round(im.height * k / 32) * 32)), Image.BICUBIC)
        im.save(buf, "PNG", compress_level=1)
        res.inference_calls += 1
        r = self.ctl.provider.infer(ModelRequest(text, buf.getvalue(), im.size, "ground", (),
                                                 self.cfg.model.max_output_tokens))
        rec.inference_ms = (rec.inference_ms or 0) + (r.total_ms or 0)
        if not r.ok or r.point is None:
            return None
        return (region.left + min(region.width - 1, round(r.point[0] * region.width)),
                region.top + min(region.height - 1, round(r.point[1] * region.height)))

    def _act(self, raw: dict, res: TaskResult, rec: StepRecord) -> bool:
        try:
            decision, dr = self.ctl.inject_proposal(raw, intent_id=-res.intent_id - 1000)
        except A.ActionRejected:
            rec.gate, rec.gate_reason = "deny", "schema"
            return False
        rec.gate, rec.gate_reason = decision.verdict, decision.reason
        if dr is None or not dr.ok:
            return False
        if not res.t_first_dispatch_ns:
            res.t_first_dispatch_ns = dr.t_begin_ns
        res.dispatches += 1
        rec.dispatched = True
        time.sleep(self.settle_s)      # the fixed "wait for the ui" every naive loop has
        return True

    def _step(self, step: Step, res: TaskResult, rec: StepRecord) -> bool:
        k = step.kind
        if k == "key":
            return self._act({"type": "key_chord", "keys": [{"return": "enter", "esc": "escape"}.get(step.target, step.target)]}, res, rec)
        if k == "menu":
            pt = self._ground(f"open the {step.menu} menu", res, rec)
            if pt is None or not self._act({"type": "click", "x": pt[0], "y": pt[1]}, res, rec):
                return False
            pt = self._ground(f"click {step.target}", res, rec)
            return pt is not None and self._act({"type": "click", "x": pt[0], "y": pt[1]}, res, rec)
        if k == "type":
            pt = self._ground(f"click the {step.target} text field", res, rec)
            if pt is None or not self._act({"type": "click", "x": pt[0], "y": pt[1]}, res, rec):
                return False
            # the schema wants typing tied to a focused accessible field, baseline or not
            world = self.ctl.observer.observe(want_frame=False)
            foc = world.uia.focused() if world.uia and not world.uia.error else None
            if foc is None:
                return False
            return self._act({"type": "type_text", "text": step.text, "target": {"observation_id": world.uia.observation_id, "index": foc.index}}, res, rec)
        gesture = k in ("right_click", "double_click", "hover", "drag")
        pt = self._ground(f"click {step.text}" if gesture and step.text else step.raw, res, rec)
        if pt is None:
            return False
        if k == "scroll":
            return self._act({"type": "scroll", "x": pt[0], "y": pt[1], "notches": step.amount}, res, rec)
        if k == "drag":
            # the naive version of a drag: wherever the model points for the thing, to wherever it points for
            # the destination, or to the edge of the window for "all the way"
            if step.dest.startswith("@"):
                cl = W.window_info(self.ctl.pin.hwnd).client
                to = {"@right": (cl.right - 12, pt[1]), "@left": (cl.left + 12, pt[1]),
                      "@top": (pt[0], cl.top + 12), "@bottom": (pt[0], cl.bottom - 12)}[step.dest]
            else:
                to = self._ground(f"click {step.dest}", res, rec)
                if to is None:
                    return False
            return self._act({"type": "drag", "x": pt[0], "y": pt[1], "x2": to[0], "y2": to[1]}, res, rec)
        return self._act({"type": k if gesture else "click", "x": pt[0], "y": pt[1]}, res, rec)

    def __call__(self, text: str) -> TaskResult:
        self._n += 1
        res = TaskResult(self._n, "typed-sequential", t_intent_ns=time.perf_counter_ns())
        ok = True
        for i, step in enumerate(parse_intent(text, self.cfg.limits.max_steps)):
            rec = StepRecord(i, step.kind, route="sequential")
            res.steps.append(rec)
            if not self._step(step, res, rec):
                ok = False
                break
        res.t_done_ns = time.perf_counter_ns()
        # it never checks its own work, so the most it can honestly claim is "sent"
        res.status, res.detail = ("unknown", "actions sent, nothing verified") if ok else ("failed", "a step could not be carried out")
        return res
