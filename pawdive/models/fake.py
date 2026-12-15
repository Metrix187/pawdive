# SPDX-License-Identifier: Apache-2.0
"""TEST-ONLY stand-in for a vision model. it answers from a script, sees
nothing, and says so in every log line (`is_fake = True`). the demo, the
benches and verify-release all refuse to count anything it produced.
"""
from __future__ import annotations

import threading
import time

from pawdive.models.base import ModelReply, ModelRequest
from pawdive.models.templates import parse_reply


class FakeProvider:
    is_fake = True
    second_look = False     # scripted replies are tied to the full frame, re-asking on a crop would just replay them wrong
    focused_look = False    # same reason: a script written in whole-window coordinates means nothing on a crop
    name = "FAKE-test-only"

    def __init__(self, replies=None, delay_s: float = 0.0, family: str = "gui_owl"):
        self.replies = list(replies or [])
        self.delay_s, self.family = delay_s, family
        self.calls: list[ModelRequest] = []
        self.dead = False

    def healthy(self) -> bool:
        return not self.dead

    def close(self) -> None:
        pass

    def cancel_inflight(self) -> None:
        pass

    def infer(self, req: ModelRequest, cancel: threading.Event | None = None) -> ModelReply:
        self.calls.append(req)
        t0 = time.perf_counter()
        end = t0 + self.delay_s
        while time.perf_counter() < end:
            if cancel is not None and cancel.is_set():
                return ModelReply(ok=False, cancelled=True, error="cancelled")
            time.sleep(0.005)
        if self.dead:
            return ModelReply(ok=False, error="model server went away")
        nxt = self.replies.pop(0) if self.replies else ""
        if callable(nxt):
            nxt = nxt(req)
        if isinstance(nxt, ModelReply):
            return nxt
        rep = parse_reply(self.family, req.mode, nxt)
        ms = (time.perf_counter() - t0) * 1000
        return ModelReply(**{**rep.__dict__, "total_ms": ms, "first_token_ms": ms})
