# SPDX-License-Identifier: Apache-2.0
"""ears.py again but in a bad room: a bit of echo, fan noise, and someone who isn't near the mic. dev clips only."""
import json
import sys
import time

import numpy as np

from fixtures.spoken import clips
from pawdive.config import ROOT
from pawdive.voice.audio import read_wav
from scripts.experiments.ears import WAV, load, words


def room(pcm, rng, snr_db, echo_s, gain):
    n = int(16000 * echo_s)
    ir = rng.standard_normal(n) * np.exp(-np.arange(n) / (n / 6.9)) * 0.06
    ir[0] = 1.0
    wet = np.convolve(pcm, ir)[:len(pcm) + n].astype(np.float32)
    pink = np.cumsum(rng.standard_normal(len(wet)))
    pink = pink - np.convolve(pink, np.ones(400) / 400, "same")       # rumbly, like a laptop fan
    rms = lambda x: float(np.sqrt(np.mean(x ** 2)) + 1e-9)            # noqa: E731
    wet = wet + pink / rms(pink) * rms(wet) / 10 ** (snr_db / 20)
    return (wet * gain).astype(np.float32)


if __name__ == "__main__":
    res = {}
    for label, snr, echo, gain in (("ok room", 15, 0.25, 0.5), ("bad room", 7, 0.45, 0.2)):
        for name in ("zipformer", "parakeet2", "moonshine"):
            rng = np.random.default_rng(7)
            if name == "zipformer":
                from pawdive.voice.asr import StreamingAsr
                from scripts.experiments.spoken import transcribe
                z = StreamingAsr(endpoint_silence_s=0.6)
            else:
                rec = load(name, 4)
            right, miss, t0 = 0, [], time.time()
            for c in clips("dev"):
                pcm = np.concatenate([np.zeros(4800, np.float32), read_wav(WAV / f"{c['id']}.wav"), np.zeros(9600, np.float32)])
                pcm = room(pcm, rng, snr, echo, gain)
                if name == "zipformer":
                    z.reset()
                    f = [e.text for i in range(0, len(pcm), 1600) for e in z.feed(pcm[i:i + 1600]) if e.kind == "final"]
                    f += [e.text for e in z.flush()]
                    text = f[0] if f else ""
                else:
                    s = rec.create_stream()
                    s.accept_waveform(16000, pcm)
                    rec.decode_stream(s)
                    text = s.result.text
                ok = words(text).replace("autosave", "auto save").replace(" 1", " one") == words(c["said"])
                right += ok
                if not ok:
                    miss.append((c["said"], text.strip(), c["voice"]))
            res[f"{label}/{name}"] = right
            print(f"{label:9} {name:10} {right}/128", [m[:2] for m in miss[:9]] if name != "zipformer" else "")
    (ROOT / "artifacts" / "spoken" / "ears_room_dev.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
