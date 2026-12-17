# SPDX-License-Identifier: Apache-2.0
"""streaming speech recognition, fully local (sherpa-onnx, cpu).

audio goes in as small float chunks, words come out as they're recognised. partials are for
showing on screen and nothing else. only a *final* (endpoint reached, or the user let go of
push-to-talk) is ever allowed to become an intent, and that hand-off happens in pipeline.py.

two sets of ears (D46). the small streaming one is quick, so it does the live captions and notices when you've
stopped talking. it's also hopeless with a normal voice in a normal room, so it doesn't get the last word: a bigger
model listens to the whole utterance once more and *that* is the final.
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
FINAL_DIR = ROOT / "models" / "asr" / "parakeet-tdt-0.6b-v2"
FINAL_FILES = {"tokens": "tokens.txt", "encoder": "encoder.int8.onnx", "decoder": "decoder.int8.onnx", "joiner": "joiner.int8.onnx"}
ASR_NAME = "sherpa-onnx streaming zipformer en 2023-06-26 (int8 encoder) for captions, parakeet-tdt-0.6b-v2 (int8) for finals"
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


# nobody ends a command on one of these. if a pause lands right after one, they're still thinking
_DANGLING = {"and", "then", "the", "a", "an", "to", "into", "for", "of", "from", "with", "my"}


def tidy_final(text: str) -> str:
    """the second listener writes proper sentences: capitals, commas, a full stop. nice, but a command isn't a
    sentence, so the first capital and the last full stop go. capitals further in stay, they're usually names."""
    t = re.sub(r"\s+", " ", text.strip()).rstrip(".!?, ")
    if t and not t.split()[0][1:].isupper():
        t = t[0].lower() + t[1:]
    for pat, rep in _SPOKEN:
        t = re.sub(pat, rep, t, flags=re.I)
    return t


class StreamingAsr:
    def __init__(self, model_dir: Path = ASR_DIR, endpoint_silence_s: float = 0.8, threads: int = 2,
                 final_dir: Path | None = FINAL_DIR):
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
        self._heard: list[np.ndarray] = []      # this utterance's audio, for the second listen. in memory only, gone after the final
        self._held = ""                         # a final that stopped mid-sentence, waiting for the rest of it
        self.second_error: str | None = None
        self.second_ms: list[float] = []
        self._second = self._load_second(sherpa_onnx, final_dir, threads * 2)

    def _load_second(self, so, d: Path | None, threads: int):
        """without it voice still works, just the way it used to. so a missing file is a shrug, not a crash."""
        if d is None:
            self.second_error = "off"
            return None
        paths = {k: Path(d) / v for k, v in FINAL_FILES.items()}
        missing = [p.name for p in paths.values() if not p.is_file()]
        if missing:
            self.second_error = "missing: " + ", ".join(missing)
            return None
        try:
            return so.OfflineRecognizer.from_transducer(**{k: str(p) for k, p in paths.items()}, num_threads=threads,
                                                        model_type="nemo_transducer", provider="cpu")
        except Exception as e:
            self.second_error = f"{type(e).__name__}: {e}"[:200]
            return None

    def _listen_again(self, first: str) -> str:
        if self._second is None or not self._heard:
            return first
        t0 = time.perf_counter()
        s = self._second.create_stream()
        s.accept_waveform(SAMPLE_RATE, np.concatenate(self._heard))
        self._second.decode_stream(s)
        self.second_ms.append((time.perf_counter() - t0) * 1000)
        return tidy_final(s.result.text) or first

    def reset(self) -> None:
        self._stream = self._rec.create_stream()
        self._last, self._fed, self._heard, self._held = "", 0, [], ""

    def _text(self) -> str:
        return normalize(self._rec.get_result(self._stream))

    def feed(self, samples: np.ndarray) -> list[AsrEvent]:
        """float32 mono at 16 kHz in, zero or more events out."""
        out: list[AsrEvent] = []
        self._stream.accept_waveform(SAMPLE_RATE, samples)
        self._fed += len(samples)
        if self._second is not None:
            self._heard.append(np.asarray(samples, dtype=np.float32))
        while self._rec.is_ready(self._stream):
            self._rec.decode_stream(self._stream)
        text = self._text()
        now = time.perf_counter_ns()
        if text and text != self._last:
            self._last = text
            out.append(AsrEvent("partial", text, now, self._fed / SAMPLE_RATE))
        if self._rec.is_endpoint(self._stream):
            if text or self._held:
                final = self._listen_again(text) if text else self._held
                if text and self._second is not None and final.split()[-1].lower().strip(",.") in _DANGLING:
                    self._held = final      # "click on the..." keep the mic open. silence from here on gives up and sends it
                else:
                    out.append(AsrEvent("final", final, time.perf_counter_ns(), self._fed / SAMPLE_RATE, "endpoint"))
                    self._heard, self._held = [], ""
            else:
                self._heard = self._heard[-5:]      # nothing said yet. don't hoard silence, do keep half a second of run-up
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
        if text:
            self._heard.append(tail)
            text = self._listen_again(text)
        text = text or self._held
        ev = [AsrEvent("final", text, time.perf_counter_ns(), self._fed / SAMPLE_RATE, "flush")] if text else []
        self.reset()
        return ev
