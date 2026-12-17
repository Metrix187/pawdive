# SPDX-License-Identifier: Apache-2.0
"""post-action verification. three honest answers: verified, failed, unknown.
"unknown" is a real result and never gets rounded up to success.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from pawdive.core.world import Observer, Perception, WorldState
from pawdive.perception.change import region_changed
from pawdive.perception.uia import UiaElement
from pawdive.platform import windows as W
from pawdive.platform.windows import Rect

HOVER_DWELL_S = 0.6     # how long a hover waits to see if the ui answers (tooltips take a moment to make up their mind)


@dataclass(frozen=True)
class Expect:
    kind: str                       # toggle selected value focus popup_open popup_closed changed pointer none
    automation_id: str | None = None
    want: object = None
    area: Rect | None = None        # where a visual effect should show up, if we know
    rid: tuple | None = None        # runtime id, for controls that don't have an automation id


@dataclass(frozen=True)
class VerifyResult:
    status: str                     # "verified" | "failed" | "unknown"
    evidence: str
    waited_ms: float
    after: WorldState | None = None


def _find(world: WorldState, ex: Expect) -> UiaElement | None:
    if world.uia is None or world.uia.error:
        return None
    if ex.automation_id:
        return next((e for e in world.uia.elements if e.automation_id == ex.automation_id), None)
    return next((e for e in world.uia.elements if ex.rid and e.runtime_id == ex.rid), None)


def _rested(ex: Expect, before: WorldState, observer: Observer, perception: Perception, dwell_s: float, alive, t0: float) -> VerifyResult:
    """a hover's whole job is to leave the pointer somewhere, so that's what gets checked. it hangs around
    for a moment first in case the ui answers. a tooltip showing up is nice to know, not the proof."""
    reacted, after, gen = False, None, before.generation
    while alive() and time.perf_counter() - t0 < dwell_s:
        after = observer.observe(want_frame=True, want_uia=False)
        if before.frame is not None and after.frame is not None and region_changed(before.frame, after.frame, ex.area or after.frame.region):
            reacted = True
            break
        left = dwell_s - (time.perf_counter() - t0)
        if perception.active:
            perception.wait_change(gen, max(0.0, min(left, 0.12)))
            gen = perception.generation
        else:
            time.sleep(max(0.0, min(left, 0.06)))
    waited = (time.perf_counter() - t0) * 1000
    px, py = W.cursor_pos()
    if abs(px - ex.want[0]) > 3 or abs(py - ex.want[1]) > 3:
        return VerifyResult("failed", "the pointer isn't where it was sent", waited, after)
    return VerifyResult("verified", "the pointer is resting there" + (", and the screen answered" if reacted else ". nothing on screen reacted"), waited, after)


def _check(ex: Expect, before: WorldState, after: WorldState) -> tuple[str, str] | None:
    """returns (status, evidence) once it can tell, None while still undecided."""
    el = _find(after, ex)
    if ex.kind == "toggle":
        if el is not None and el.toggle is not None:
            return ("verified", "uia toggle state matches") if el.toggle == ex.want else None
    elif ex.kind == "selected":
        if el is not None:
            now = el.selected if el.selected is not None else (el.toggle == 1 if el.toggle is not None else None)
            if now is True:
                return "verified", "uia shows it selected"
    elif ex.kind == "value":
        if el is not None and el.value is not None and el.value == ex.want:
            return "verified", "uia value matches what was typed"
        foc = after.uia.focused() if after.uia and not after.uia.error else None
        if el is None and foc is not None and foc.role == "edit" and not foc.nonclient and foc.value == ex.want:
            return "verified", "the field with the cursor in it has exactly that text"     # some pages swap the box out once you click it
    elif ex.kind == "focus":
        if el is not None and el.focused:
            return "verified", "uia shows keyboard focus there"
    elif ex.kind == "scrolled":
        at = after.uia.scrolled if after.uia and not after.uia.error else None
        if at is not None and abs(at - ex.want) < 2:
            return "verified", "the page says it's at the edge"
    elif ex.kind == "popup_open":
        if len(after.popups) > len(before.popups):
            return "verified", "a popup of the pinned window appeared"
    elif ex.kind == "popup_closed":
        if len(after.popups) < len(before.popups) or not after.popups:
            return "verified", "popup is gone"
    elif ex.kind == "changed":
        bu, au = before.uia, after.uia
        if bu and au and not bu.error and not au.error and bu.fingerprint() != au.fingerprint():
            return "verified", "uia tree changed after the action"
        if before.frame is not None and after.frame is not None:
            area = ex.area or after.frame.region
            if region_changed(before.frame, after.frame, area):
                return "verified", "pixels changed where the action landed"
    return None


def verify(ex: Expect, before: WorldState, observer: Observer, perception: Perception, deadline_s: float,
           alive=lambda: True) -> VerifyResult:
    t0 = time.perf_counter()
    if ex.kind == "none":
        return VerifyResult("unknown", "nothing checkable was expected", 0.0)
    if ex.kind == "pointer":
        return _rested(ex, before, observer, perception, min(deadline_s, HOVER_DWELL_S), alive, t0)
    after = None
    gen = before.generation
    while alive():
        after = observer.observe(want_frame=True, want_uia=True)
        got = _check(ex, before, after)
        if got:
            return VerifyResult(got[0], got[1], (time.perf_counter() - t0) * 1000, after)
        left = deadline_s - (time.perf_counter() - t0)
        if left <= 0:
            break
        # wake on the next visual change if capture is running, otherwise take a short breath and re-read UIA
        if perception.active:
            perception.wait_change(gen, min(left, 0.12))
            gen = perception.generation
        else:
            time.sleep(min(left, 0.06))
    waited = (time.perf_counter() - t0) * 1000
    if after is None:
        return VerifyResult("unknown", "stopped before anything could be observed", waited)
    el = _find(after, ex)
    if ex.kind == "scrolled" and after.uia and after.uia.scrolled is not None:
        return VerifyResult("failed", "the page didn't get there", waited, after)
    if ex.kind in ("toggle", "value") and el is not None and (el.toggle is not None or el.value is not None):
        return VerifyResult("failed", "control is readable and not in the expected state", waited, after)
    return VerifyResult("unknown", "no conclusive evidence before the deadline", waited, after)
