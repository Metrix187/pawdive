# SPDX-License-Identifier: Apache-2.0
"""streaming speech recognition, fully local (sherpa-onnx, cpu).

audio goes in as small float chunks, words come out as they're recognised. partials are for
showing on screen and nothing else. only a *final* (endpoint reached, or the user let go of
push-to-talk) is ever allowed to become an intent, and that hand-off happens in pipeline.py.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from pawdive.config import ROOT

ASR_DIR = ROOT / "models" / "asr" / "zipformer-en-2023-06-26"
ASR_FILES = {
    "tokens": "tokens.txt",
    "encoder": "encoder-epoch-99-avg-1-chunk-16-left-128.int8.onnx",
    "decoder": "decoder-epoch-99-avg-1-chunk-16-left-128.onnx",
    "joiner": "joiner-epoch-99-avg-1-chunk-16-left-128.int8.onnx",
}
ASR_NAME = "sherpa-onnx streaming zipformer en 2023-06-26 (int8 encoder)"
SAMPLE_RATE = 16000


class AsrUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class AsrEvent:
    kind: str              # "partial" | "final"
    text: str
    t_wall_ns: int
    audio_s: float         # how much audio had been fed when this came out
    why: str = ""          # final only: "endpoint" or "flush"


# spoken forms the recogniser produces for things people say to a ui. boring on purpose.
_SPOKEN = [(r"\bp d f\b", "pdf"), (r"\bp n g\b", "png"), (r"\bc s v\b", "csv"), (r"\bx m l\b", "xml"), (r"\bj p g\b", "jpg"),
           (r"\bd o c\b", "doc"), (r"\bt x t\b", "txt"), (r"\bo k\b", "ok"), (r"\bokay\b", "ok"), (r"\bcheck box\b", "checkbox")]


def normalize(text: str) -> str:
    """recogniser output is shouty and unpunctuated. make it look like something a person typed."""
    t = re.sub(r"\s+", " ", text.strip().lower())
    for pat, rep in _SPOKEN:
        t = re.sub(pat, rep, t)
    return t


class StreamingAsr:
    def __init__(self, model_dir: Path = ASR_DIR, endpoint_silence_s: float = 0.8, threads: int = 2):
        try:
            import sherpa_onnx
        except ImportError as e:   # pragma: no cover - it's a pinned dependency
            raise AsrUnavailable(f"sherpa-onnx is not installed: {e}") from None
        paths = {k: Path(model_dir) / v for k, v in ASR_FILES.items()}
        missing = [p.name for p in paths.values() if not p.is_file()]
        if missing:
            raise AsrUnavailable("speech model files missing: " + ", ".join(missing) + ". run scripts/setup.ps1")
        self._rec = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(paths["tokens"]), encoder=str(paths["encoder"]), decoder=str(paths["decoder"]), joiner=str(paths["joiner"]),
            num_threads=threads, sample_rate=SAMPLE_RATE, feature_dim=80, enable_endpoint_detection=True,
            rule1_min_trailing_silence=2.4, rule2_min_trailing_silence=endpoint_silence_s, rule3_min_utterance_length=20.0,
            decoding_method="greedy_search", provider="cpu")
        self.endpoint_silence_s = endpoint_silence_s
        self._stream = self._rec.create_stream()
        self._last = ""
        self._fed = 0

    def reset(self) -> None:
        self._stream = self._rec.create_stream()
        self._last, self._fed = "", 0

    def _text(self) -> str:
        return normalize(self._rec.get_result(self._stream))

    def feed(self, samples: np.ndarray) -> list[AsrEvent]:
        """float32 mono at 16 kHz in, zero or more events out."""
        out: list[AsrEvent] = []
        self._stream.accept_waveform(SAMPLE_RATE, samples)
        self._fed += len(samples)
        while self._rec.is_ready(self._stream):
            self._rec.decode_stream(self._stream)
        text = self._text()
        now = time.perf_counter_ns()
        if text and text != self._last:
            self._last = text
            out.append(AsrEvent("partial", text, now, self._fed / SAMPLE_RATE))
        if self._rec.is_endpoint(self._stream):
            if text:
                out.append(AsrEvent("final", text, time.perf_counter_ns(), self._fed / SAMPLE_RATE, "endpoint"))
            self._rec.reset(self._stream)
            self._last = ""
        return out

    def flush(self) -> list[AsrEvent]:
        """the user let go of the button. whatever's been heard so far is the utterance."""
        tail = np.zeros(int(0.4 * SAMPLE_RATE), dtype=np.float32)   # lets the last word clear the model's lookahead
        self._stream.accept_waveform(SAMPLE_RATE, tail)
        self._stream.input_finished()
        while self._rec.is_ready(self._stream):
            self._rec.decode_stream(self._stream)
        text = self._text()
        ev = [AsrEvent("final", text, time.perf_counter_ns(), self._fed / SAMPLE_RATE, "flush")] if text else []
        self.reset()
        return ev
