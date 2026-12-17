# SPDX-License-Identifier: Apache-2.0
"""everyday spoken commands, in voices that sound like people.

    spoken.py make dev|fresh        elevenlabs -> artifacts/spoken/wav/*.wav (needs ELEVENLABS_API_KEY, costs characters)
    spoken.py hear dev|fresh [tag]  wav -> recogniser -> parser -> which control. no mouse, no window

only `make` touches the network, and all it sends is the phrases in fixtures/spoken.py. nothing in pawdive/ imports this.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
import wave
from collections import Counter
from pathlib import Path

import numpy as np

from fixtures.spoken import CONTROLS, clips
from pawdive.config import ROOT, load_config

OUT = ROOT / "artifacts" / "spoken"
WAV = OUT / "wav"
MODEL = "eleven_multilingual_v2"
CAP = 6000      # characters per `make`. a typo in the phrase list shouldn't be able to eat the month


def make(family: str) -> None:
    todo = [c for c in clips(family) if not (WAV / f"{c['id']}.wav").is_file()]
    chars = sum(len(c["said"]) for c in todo)
    print(f"{len(todo)} clips to make, {chars} characters")
    if chars > CAP:
        raise SystemExit(f"that's over the {CAP} cap")
    WAV.mkdir(parents=True, exist_ok=True)
    for c in todo:
        body = json.dumps({"text": c["said"], "model_id": MODEL}).encode()
        rq = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{c['voice_id']}?output_format=pcm_16000", data=body,
                                    headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"], "Content-Type": "application/json"})
        with urllib.request.urlopen(rq, timeout=60) as r:
            pcm = r.read()
        with wave.open(str(WAV / f"{c['id']}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm[:len(pcm) // 2 * 2])
    print("done")


# ---------------------------------------------------------------- a pretend window, just enough for the matcher

def pretend_world():
    from types import SimpleNamespace as NS

    from pawdive.perception.uia import UiaElement, UiaSnapshot
    from pawdive.platform.windows import Rect
    els = []
    for role, names in CONTROLS.items():
        for n in names:
            i = len(els)
            els.append(UiaElement(i, role, n, f"id{i}", Rect(10, 20 * i, 200, 20 * i + 18), True, False, False, True,
                                  0 if role == "checkbox" else None, None, None, "" if role == "edit" else None,
                                  frozenset({"invoke"}), 1, False, (i,)))
    return NS(uia=UiaSnapshot(1, 0, (1,), tuple(els)), popups=(), window=None, frame=None)


def became(text: str, world) -> list[tuple]:
    """what the transcript turns into, in the same shape as `want`."""
    from pawdive.core.intents import parse_intent
    from pawdive.core.router import _CLICKABLE, _POINTABLE, _find
    out = []
    for s in parse_intent(text, spoken=True):
        roles = {"type": {"edit"}, "menu": {"menuitem"}, "show": _POINTABLE | {"menuitem"}, "double_click": _POINTABLE}.get(s.kind, _CLICKABLE)
        if s.kind == "scroll":
            out.append(("scroll", "down" if s.amount < 0 else "up"))
            continue
        hits = _find(s, s.target, world, roles) if s.target and s.kind not in ("key", "jump", "nav", "search", "free", "drag") else []
        name = hits[0].name if len(hits) == 1 else (f"?{len(hits)}" if hits else s.target.lower())
        if s.kind == "menu":
            m = _find(s, s.menu, world, {"menuitem"})
            out.append(("menu", name, m[0].name if len(m) == 1 else s.menu))
        elif s.kind in ("type", "search"):
            out.append((s.kind, name, s.text.lower()))
        elif s.kind == "drag":
            out.append(("drag", name, s.dest))
        elif s.kind == "free":
            out.append(("free", s.raw))
        else:
            out.append((s.kind, name))
    return out


def transcribe(asr, path: Path) -> tuple[str, int]:
    """fed in 100 ms bites like the mic does it. the first final is the command, anything after it is lost, same as the app."""
    from pawdive.voice.audio import CHUNK, read_wav
    asr.reset()
    pcm = np.concatenate([np.zeros(4800, np.float32), read_wav(path), np.zeros(32000, np.float32)])
    finals = [ev.text for i in range(0, len(pcm), CHUNK) for ev in asr.feed(pcm[i:i + CHUNK]) if ev.kind == "final"]
    return (finals[0] if finals else ""), len(finals)


def hear(family: str, tag: str) -> None:
    from pawdive.voice.asr import ASR_NAME, StreamingAsr
    cfg = load_config()
    asr, world = StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s), pretend_world()
    rows, t0 = [], time.time()
    for c in clips(family):
        heard, n = transcribe(asr, WAV / f"{c['id']}.wav")
        got = became(heard, world)
        rows.append({"id": c["id"], "voice": c["voice"], "said": c["said"], "heard": heard, "finals": n, "got": got, "want": c["want"],
                     "ok": got == [tuple(w) for w in c["want"]],
                     # the same words typed perfectly. if this is wrong too it's the parser's fault, not the ears'
                     "ok_if_heard_right": became(c["said"], world) == [tuple(w) for w in c["want"]]})
    by_phrase: dict[str, list] = {}
    for r in rows:
        by_phrase.setdefault(r["said"], []).append(r)
    for said, rs in by_phrase.items():
        ok = sum(r["ok"] for r in rs)
        if ok == len(rs):
            continue
        print(f"{ok}/{len(rs)} {said!r}  (parser alone: {'ok' if rs[0]['ok_if_heard_right'] else 'NO ' + str(became(said, world))})")
        for r in rs:
            if not r["ok"]:
                print(f"      {r['voice']:<13} heard {r['heard']!r}{' +more' if r['finals'] > 1 else ''} -> {r['got']}")
    n = len(rows)
    print(f"\n{family} [{tag}]: {sum(r['ok'] for r in rows)}/{n} right, parser alone {sum(r['ok_if_heard_right'] for r in rows)}/{n}, "
          f"cut in two {sum(r['finals'] > 1 for r in rows)}, {time.time() - t0:.0f}s")
    print("by voice:", dict(Counter(r["voice"] for r in rows if not r["ok"])), "wrong")
    (OUT / f"hear_{family}_{tag}.json").write_text(json.dumps({
        "what": "synthetic ElevenLabs voices, wav straight into the recogniser. no microphone, no human",
        "asr": ASR_NAME, "tts": MODEL, "right": sum(r["ok"] for r in rows), "clips": n, "rows": rows}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    what, family = sys.argv[1], sys.argv[2]
    make(family) if what == "make" else hear(family, sys.argv[3] if len(sys.argv) > 3 else "now")
