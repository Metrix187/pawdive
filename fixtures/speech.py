# SPDX-License-Identifier: Apache-2.0
"""which fixture tasks get spoken instead of typed.

same split as everything else: a dev set to listen to while building, and a held-out set
(other labels, other variants) that is only run for the record. the audio itself is made
by pawdive.voice.synth from these texts, so it's synthetic speech and labelled as such.
"""
from __future__ import annotations

from fixtures.variants import tasks_for

SPEECH_PLAN = {
    "dev": {"dev0": ["F1", "F2", "F9", "V1", "V8", "M1"], "dev1": ["F3", "F4", "V3", "V9"]},
    "held": {"held0": ["F1", "V1", "V8", "M1"], "held1": ["F2", "F4", "V3"], "held3": ["F7", "F12", "V10"]},
}


def speech_tasks(family: str) -> list[dict]:
    out = []
    for vname, tids in SPEECH_PLAN[family].items():
        by = {t["template"]: t for t in tasks_for(vname)}
        for i, tid in enumerate(tids):
            t = dict(by[tid])
            t["id"] = f"speech-{t['id']}"
            t["voice_index"] = (len(out) + i) % 2
            out.append(t)
    return out
