# SPDX-License-Identifier: Apache-2.0
import threading
import time

import pytest

from pawdive.core.state import ACTIVE, HALTED, S, TRANSITIONS, IllegalTransition, StateMachine
from pawdive.policy.stop import StopController


# ---- stop controller

def test_born_inhibited():
    s = StopController()
    assert s.inhibited and not s.permits(s.epoch)


def test_arm_permits_only_the_current_epoch():
    s = StopController()
    e = s.arm()
    assert s.permits(e) and not s.permits(e - 1) and not s.permits(e + 1)


def test_stop_kills_the_epoch_for_good():
    s = StopController()
    e = s.arm()
    guard = s.guard_for(e)
    assert guard()
    rec = s.stop("test")
    assert not guard() and s.inhibited
    assert rec.epoch_before == e and rec.epoch_after == e + 1
    e2 = s.arm()
    # rearming makes a new epoch. the old guard stays dead forever
    assert not guard() and s.permits(e2) and e2 > e


def test_stop_releases_held_input_and_waits_out_inflight_send():
    s = StopController()
    lock = threading.Lock()
    released = []
    s.attach_input(lock, lambda: released.append(1) or {"keys": [16]})
    s.arm()
    lock.acquire()
    done = []
    t = threading.Thread(target=lambda: done.append(s.stop("test")))
    t.start()
    time.sleep(0.05)
    assert s.inhibited and not done      # flag flips at once, but it waits for the in-flight send
    lock.release()
    t.join(1)
    assert done and released == [1] and done[0].released == {"keys": [16]}


def test_stop_survives_a_broken_release_hook_and_a_broken_listener():
    s = StopController()
    s.attach_input(threading.Lock(), lambda: 1 / 0)
    s.on_stop(lambda rec: 1 / 0)
    s.arm()
    rec = s.stop("test")
    assert s.inhibited and "error" in rec.released


def test_stop_timestamps_are_ordered_and_quick():
    s = StopController()
    s.arm()
    t0 = time.perf_counter_ns()
    rec = s.stop("test", t0)
    assert rec.t_receipt_ns == t0 <= rec.t_inhibited_ns <= rec.t_done_ns
    assert rec.receipt_to_done_ms < 50
    assert s.history[-1] is rec


def test_stop_when_already_stopped_is_harmless():
    s = StopController()
    s.stop("a")
    s.stop("b")
    assert s.inhibited and len(s.history) == 2


# ---- state machine

def test_starts_disarmed_with_nothing_allowed():
    sm = StateMachine()
    assert sm.state is S.DISARMED and not sm.capture_allowed() and not sm.mic_allowed() and not sm.is_armed()


def test_only_a_user_can_arm_or_rearm():
    sm = StateMachine()
    with pytest.raises(IllegalTransition):
        sm.to(S.READY, "agent tried")
    sm.to(S.READY, "user", by_user=True)
    sm.to(S.PAUSED, "stop")
    assert not sm.try_to(S.READY, "agent tried")
    assert sm.state is S.PAUSED
    sm.to(S.READY, "user", by_user=True)
    sm.to(S.ERROR, "boom")
    with pytest.raises(IllegalTransition):
        sm.to(S.READY, "agent tried")


def test_halted_states_have_no_exit_into_work():
    for h in HALTED:
        assert not (TRANSITIONS[h] & ACTIVE)
        assert S.LISTENING not in TRANSITIONS[h]


def test_every_armed_state_can_pause_disarm_or_error():
    for s, outs in TRANSITIONS.items():
        if s in (S.DISARMED, S.PAUSED, S.ERROR):
            continue
        assert {S.PAUSED, S.DISARMED, S.ERROR} <= outs, s


def test_mic_only_while_listening_and_capture_only_while_armed():
    sm = StateMachine()
    sm.to(S.READY, by_user=True)
    assert sm.capture_allowed() and not sm.mic_allowed()
    sm.to(S.LISTENING)
    assert sm.mic_allowed()
    sm.to(S.OBSERVING)
    assert not sm.mic_allowed() and sm.capture_allowed()
    sm.halt(S.PAUSED, "stop")
    assert not sm.capture_allowed() and not sm.mic_allowed()


def test_illegal_jumps_are_refused():
    sm = StateMachine()
    sm.to(S.READY, by_user=True)
    for bad in (S.EXECUTING, S.VERIFYING, S.PLANNING, S.AWAITING_CONFIRMATION):
        with pytest.raises(IllegalTransition):
            sm.to(bad)
    assert sm.state is S.READY


def test_listeners_hear_transitions_and_cannot_break_them():
    sm = StateMachine()
    seen = []
    sm.subscribe(lambda old, new, why: 1 / 0)
    sm.subscribe(lambda old, new, why: seen.append((old, new, why)))
    sm.to(S.READY, "armed", by_user=True)
    assert seen == [(S.DISARMED, S.READY, "armed")]


def test_halt_from_disarmed_does_nothing():
    sm = StateMachine()
    sm.halt(S.PAUSED, "stop while idle")
    assert sm.state is S.DISARMED
