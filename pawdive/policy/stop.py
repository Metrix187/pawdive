# SPDX-License-Identifier: Apache-2.0
"""emergency stop. lives outside the model loop and knows nothing about models.

the whole trick is one integer. every proposal carries the epoch it was made
under; stop bumps the epoch and flips an inhibit flag, so anything older is
dead on arrival and nothing new goes out until a human rearms.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class StopRecord:
    source: str
    t_receipt_ns: int      # when the app first heard about it
    t_inhibited_ns: int    # flag flipped, new dispatches refused from here
    t_done_ns: int         # in-flight send drained, held input released, hooks ran
    epoch_before: int
    epoch_after: int
    released: dict = field(default_factory=dict)

    @property
    def receipt_to_done_ms(self) -> float:
        return (self.t_done_ns - self.t_receipt_ns) / 1e6

    @property
    def receipt_to_inhibit_ms(self) -> float:
        return (self.t_inhibited_ns - self.t_receipt_ns) / 1e6


class StopController:
    def __init__(self) -> None:
        self._epoch = 0
        self._inhibited = True   # born disarmed
        self._lock = threading.Lock()
        self._release: Callable[[], dict] | None = None
        self._drain_lock: threading.Lock | None = None
        self._on_stop: list[Callable[[StopRecord], None]] = []
        self.history: list[StopRecord] = []

    # wiring
    def attach_input(self, drain_lock: threading.Lock, release_all: Callable[[], dict]) -> None:
        """drain_lock is the lock the input adapter holds around guard+SendInput.
        grabbing it during stop is how we know nothing is mid-flight."""
        self._drain_lock = drain_lock
        self._release = release_all

    def on_stop(self, fn: Callable[[StopRecord], None]) -> None:
        self._on_stop.append(fn)

    # reads. plain attribute reads, safe from any thread under the gil
    @property
    def epoch(self) -> int:
        return self._epoch

    @property
    def inhibited(self) -> bool:
        return self._inhibited

    def permits(self, epoch: int) -> bool:
        return (not self._inhibited) and epoch == self._epoch

    def guard_for(self, epoch: int) -> Callable[[], bool]:
        return lambda: self.permits(epoch)

    # writes
    def arm(self) -> int:
        """only ever called from an explicit user action. never from the agent."""
        with self._lock:
            self._epoch += 1
            self._inhibited = False
            return self._epoch

    def stop(self, source: str, t_receipt_ns: int | None = None) -> StopRecord:
        t0 = t_receipt_ns or time.perf_counter_ns()
        with self._lock:
            before = self._epoch
            self._inhibited = True
            self._epoch += 1
            t_inh = time.perf_counter_ns()
            released: dict = {}
            if self._drain_lock is not None:
                # wait out a SendInput that already passed its guard. it's microseconds.
                with self._drain_lock:
                    pass
            if self._release is not None:
                try:
                    released = self._release()
                except Exception as e:  # letting go must not be able to block the stop
                    released = {"error": repr(e)}
            rec = StopRecord(source, t0, t_inh, time.perf_counter_ns(), before, self._epoch, released)
            self.history.append(rec)
        for fn in self._on_stop:
            try:
                fn(rec)
            except Exception:
                pass
        return rec
