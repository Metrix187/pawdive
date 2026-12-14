# SPDX-License-Identifier: Apache-2.0
"""where audio comes from: the microphone, or a wav file pretending to be one.

both push float32 16 kHz mono chunks into a small bounded queue. if the consumer falls behind,
the oldest chunk is dropped and counted. audio is never written to disk here or anywhere else.
"""
from __future__ import annotations

import queue
import threading
import time
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
CHUNK = 1600            # 100 ms


class AudioError(RuntimeError):
    pass


class _Source:
    def __init__(self, max_chunks: int = 50):
        self.q: queue.Queue[np.ndarray | None] = queue.Queue(max_chunks)
        self.dropped = 0
        self.error: str | None = None
        self.active = False

    def _push(self, chunk: np.ndarray | None) -> None:
        try:
            self.q.put_nowait(chunk)
        except queue.Full:
            try:
                self.q.get_nowait()          # drop the oldest 100 ms rather than block the audio thread
                self.dropped += 1
            except queue.Empty:
                pass
            try:
                self.q.put_nowait(chunk)
            except queue.Full:
                self.dropped += 1

    def read(self, timeout: float = 0.2) -> np.ndarray | None | bool:
        """a chunk, None for end-of-stream, or False if nothing arrived in time."""
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return False

    def stop(self) -> None:
        self.active = False


def list_input_devices() -> list[dict]:
    """names only. nothing is opened."""
    try:
        import sounddevice as sd
        out = []
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_input_channels", 0) > 0:
                out.append({"index": i, "name": d["name"], "default": i == sd.default.device[0]})
        return out
    except Exception as e:
        raise AudioError(f"could not list audio devices: {type(e).__name__}") from None


class MicSource(_Source):
    """the real microphone. only exists while the user has the mic switched on."""

    def __init__(self, device: str | int | None = None, max_chunks: int = 50):
        super().__init__(max_chunks)
        self.device = device if device not in ("", None) else None
        self._stream = None
        self._lost = threading.Event()

    def start(self) -> None:
        try:
            import sounddevice as sd
            self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=CHUNK,
                                          device=self.device, callback=self._cb, finished_callback=self._finished)
            self._stream.start()
            self.active = True
        except Exception as e:
            # no device, no permission (windows privacy toggle), device busy: all the same to the user
            self.error = f"microphone unavailable ({type(e).__name__})"
            self.active = False
            raise AudioError(self.error) from None

    def _cb(self, indata, frames, t, status) -> None:
        if status and getattr(status, "input_overflow", False):
            self.dropped += 1
        self._push(indata[:, 0].copy())

    def _finished(self) -> None:
        # portaudio calls this when the stream ends for any reason, including the device being unplugged
        if self.active:
            self.error = "microphone disconnected"
            self._lost.set()
            self.active = False
            self._push(None)

    @property
    def lost(self) -> bool:
        return self._lost.is_set()

    def stop(self) -> None:
        self.active = False
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        while True:        # anything still queued is audio the user no longer wants heard
            try:
                self.q.get_nowait()
            except queue.Empty:
                break


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise AudioError("only 16-bit pcm wav is supported")
        rate, ch = w.getframerate(), w.getnchannels()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)
    if rate != SAMPLE_RATE:
        # plain linear resample. fine for speech test clips, not a mastering tool
        n = int(len(pcm) * SAMPLE_RATE / rate)
        pcm = np.interp(np.linspace(0, len(pcm) - 1, n), np.arange(len(pcm)), pcm).astype(np.float32)
    return pcm


def speech_end_s(pcm: np.ndarray, floor: float = 0.01) -> float:
    """time of the last sample that isn't silence. the benches measure 'end of speech -> final' from here."""
    loud = np.flatnonzero(np.abs(pcm) > floor)
    return float(loud[-1] + 1) / SAMPLE_RATE if len(loud) else 0.0


class WavSource(_Source):
    """replays a wav through the same queue the mic uses, at real-time pace by default,
    then keeps feeding silence so the endpointer can do its job."""

    def __init__(self, path: Path, realtime: bool = True, tail_silence_s: float = 2.0, max_chunks: int = 50):
        super().__init__(max_chunks)
        self.pcm = read_wav(Path(path))
        self.realtime, self.tail_silence_s = realtime, tail_silence_s
        self.t_start_ns = 0
        self.speech_end_s = speech_end_s(self.pcm)
        self._t: threading.Thread | None = None

    def start(self) -> None:
        self.active = True
        self.t_start_ns = time.perf_counter_ns()
        self._t = threading.Thread(target=self._run, name="pawdive-wav", daemon=True)
        self._t.start()

    def _run(self) -> None:
        data = np.concatenate([self.pcm, np.zeros(int(self.tail_silence_s * SAMPLE_RATE), dtype=np.float32)])
        t0 = time.perf_counter()
        for i in range(0, len(data), CHUNK):
            if not self.active:
                return
            if self.realtime:
                # a chunk becomes available when its last sample would have been recorded
                due = t0 + min(len(data), i + CHUNK) / SAMPLE_RATE
                delay = due - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
            self._push(data[i:i + CHUNK])
        self._push(None)
        self.active = False
