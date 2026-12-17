# SPDX-License-Identifier: Apache-2.0
"""which local recogniser should have the last word? dev clips only.

scored on the words, not on what pawdive does with them, so the parser being rubbish doesn't muddy it.
punctuation, case and number spelling are ignored. times are for the whole clip, decoded once after the fact.
"""
import json
import re
import sys
import time

import numpy as np
import sherpa_onnx as so

from fixtures.spoken import clips
from pawdive.config import ROOT
from pawdive.voice.audio import read_wav

D = ROOT / "runtime" / "dl" / "asr"
WAV = ROOT / "artifacts" / "spoken" / "wav"


def words(s: str) -> str:
    s = re.sub(r"[^a-z0-9' ]+", " ", s.lower().replace("auto-save", "auto save").replace("okay", "ok"))
    return re.sub(r"\s+", " ", s).strip()


def load(name: str, threads: int):
    p = {"parakeet2": D / "parakeet2", "moonshine": D / "moonshine", "wbase": D / "wbase", "wsmall": D / "wsmall"}[name]
    if name == "parakeet2":
        return so.OfflineRecognizer.from_transducer(encoder=str(p / "encoder.int8.onnx"), decoder=str(p / "decoder.int8.onnx"),
                                                    joiner=str(p / "joiner.int8.onnx"), tokens=str(p / "tokens.txt"),
                                                    num_threads=threads, model_type="nemo_transducer")
    if name == "moonshine":
        return so.OfflineRecognizer.from_moonshine(preprocessor=str(p / "preprocess.onnx"), encoder=str(p / "encode.int8.onnx"),
                                                   uncached_decoder=str(p / "uncached_decode.int8.onnx"), cached_decoder=str(p / "cached_decode.int8.onnx"),
                                                   tokens=str(p / "tokens.txt"), num_threads=threads)
    return so.OfflineRecognizer.from_whisper(encoder=str(p / "encoder.int8.onnx"), decoder=str(p / "decoder.int8.onnx"),
                                             tokens=str(p / "tokens.txt"), num_threads=threads, language="en", task="transcribe")


if __name__ == "__main__":
    cs = clips("dev")
    out = {}
    for name in sys.argv[1:] or ["parakeet2", "moonshine", "wbase", "wsmall"]:
        t = time.time()
        rec = load(name, 4)
        load_s = time.time() - t
        ms, right, miss = [], 0, []
        for c in cs:
            pcm = np.concatenate([np.zeros(4800, np.float32), read_wav(WAV / f"{c['id']}.wav"), np.zeros(9600, np.float32)])
            t = time.perf_counter()
            s = rec.create_stream()
            s.accept_waveform(16000, pcm)
            rec.decode_stream(s)
            ms.append((time.perf_counter() - t) * 1000)
            ok = words(s.result.text) == words(c["said"])
            right += ok
            if not ok:
                miss.append((c["said"], s.result.text.strip(), c["voice"]))
        print(f"\n{name}: {right}/{len(cs)} word for word, load {load_s:.1f}s, p50 {np.median(ms):.0f} ms, p95 {np.percentile(ms, 95):.0f} ms")
        for m in miss[:22]:
            print("   ", m)
        out[name] = {"exact": right, "clips": len(cs), "load_s": round(load_s, 2), "p50_ms": round(float(np.median(ms))), "p95_ms": round(float(np.percentile(ms, 95))), "misses": miss}
    (ROOT / "artifacts" / "spoken" / "ears_dev.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
