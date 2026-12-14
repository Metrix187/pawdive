# SPDX-License-Identifier: Apache-2.0
"""the state machine. small, explicit, and the only thing allowed to say what
mode PawDive is in.

three layers: IDLE (disarmed, nothing sampled), ARMED (ready/listening, or
ACTIVE while a task runs) and HALTED (paused or error, waiting for a human).
leaving HALTED always takes an explicit user rearm. nothing times out of it.
"""
from __future__ import annotations

import threading
import time
from enum import Enum
from typing import Callable


class S(str, Enum):
    DISARMED = "DISARMED"
    READY = "READY"
    LISTENING = "LISTENING"
    OBSERVING = "OBSERVING"
    PLANNING = "PLANNING"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    PAUSED = "PAUSED"
    ERROR = "ERROR"


ACTIVE = frozenset({S.OBSERVING, S.PLANNING, S.AWAITING_CONFIRMATION, S.EXECUTING, S.VERIFYING})
ARMED = frozenset({S.READY, S.LISTENING}) | ACTIVE
HALTED = frozenset({S.PAUSED, S.ERROR})
IDLE = frozenset({S.DISARMED})

_ANY_ARMED_EXIT = {S.PAUSED, S.DISARMED, S.ERROR}

TRANSITIONS: dict[S, frozenset[S]] = {
    S.DISARMED: frozenset({S.READY}),
    S.READY: frozenset({S.LISTENING, S.OBSERVING, S.PAUSED, S.DISARMED, S.ERROR}),
    S.LISTENING: frozenset({S.READY, S.OBSERVING} | _ANY_ARMED_EXIT),
    S.OBSERVING: frozenset({S.PLANNING, S.READY} | _ANY_ARMED_EXIT),
    S.PLANNING: frozenset({S.AWAITING_CONFIRMATION, S.EXECUTING, S.OBSERVING, S.READY} | _ANY_ARMED_EXIT),
    S.AWAITING_CONFIRMATION: frozenset({S.EXECUTING, S.READY} | _ANY_ARMED_EXIT),
    S.EXECUTING: frozenset({S.VERIFYING, S.OBSERVING, S.READY} | _ANY_ARMED_EXIT),
    S.VERIFYING: frozenset({S.OBSERVING, S.READY} | _ANY_ARMED_EXIT),
    S.PAUSED: frozenset({S.READY, S.DISARMED}),
    S.ERROR: frozenset({S.READY, S.DISARMED, S.PAUSED}),
}

# transitions that only a person may cause. the agent loop calling these is a bug
USER_ONLY = frozenset({(S.DISARMED, S.READY), (S.PAUSED, S.READY), (S.ERROR, S.READY)})


class IllegalTransition(RuntimeError):
    pass


class StateMachine:
    def __init__(self) -> None:
        self._state = S.DISARMED
        self._lock = threading.RLock()
        self._listeners: list[Callable[[S, S, str], None]] = []
        self.entered_ns = time.perf_counter_ns()
        self.reason = "boot"

    @property
    def state(self) -> S:
        return self._state

    def is_armed(self) -> bool:
        return self._state in ARMED

    def is_active(self) -> bool:
        return self._state in ACTIVE

    def capture_allowed(self) -> bool:
        return self._state in ARMED

    def mic_allowed(self) -> bool:
        return self._state is S.LISTENING

    def subscribe(self, fn: Callable[[S, S, str], None]) -> None:
        self._listeners.append(fn)

    def to(self, new: S, reason: str = "", by_user: bool = False) -> S:
        with self._lock:
            old = self._state
            if new is old:
                return old
            if new not in TRANSITIONS[old]:
                raise IllegalTransition(f"{old.value} -> {new.value} is not a thing ({reason})")
            if (old, new) in USER_ONLY and not by_user:
                raise IllegalTransition(f"{old.value} -> {new.value} needs the user, not the agent ({reason})")
            self._state = new
            self.entered_ns = time.perf_counter_ns()
            self.reason = reason
        for fn in list(self._listeners):
            try:
                fn(old, new, reason)
            except Exception:
                pass
        return old

    def try_to(self, new: S, reason: str = "") -> bool:
        try:
            self.to(new, reason)
            return True
        except IllegalTransition:
            return False

    def halt(self, new: S, reason: str) -> None:
        """PAUSED/ERROR/DISARMED from wherever we are. these are always legal for armed states."""
        with self._lock:
            if self._state is new:
                return
            if new in TRANSITIONS[self._state]:
                self.to(new, reason)
