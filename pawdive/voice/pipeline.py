# SPDX-License-Identifier: Apache-2.0
"""mic -> streaming asr -> final transcript -> controller.

rules this file exists to enforce:
  - the mic is off until the user turns it on, and off again the moment the session stops
  - partial transcripts go to listeners (the overlay) and nowhere near the executor
  - exactly one thing can submit an intent from speech: a final transcript
  - if audio dies (unplugged, permission pulled) listening ends and the user is told
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from pawdive.core.controller import Controller, TaskHandle
from pawdive.core.state import S
from pawdive.voice.asr import AsrEvent, StreamingAsr
from pawdive.voice.audio import AudioError, MicSource, _Source


class VoicePipeline:
    def __init__(self, ctl: Controller, asr: StreamingAsr, make_source: Callable[[], _Source] | None = None):
        self.ctl, self.asr = ctl, asr
        self._make_source = make_source or (lambda: MicSource(ctl.cfg.voice.device or None))
        self._src: _Source | None = None
        self._thread: threading.Thread | None = None
        self._run = threading.Event()
        self._flush = threading.Event()
        self._listeners: list[Callable[[str, dict], None]] = []
        self.last_final: AsrEvent | None = None
        self.last_handle: TaskHandle | None = None
        self.finals: list[AsrEvent] = []
        ctl.subscribe(self._on_ctl)

    def subscribe(self, fn: Callable[[str, dict], None]) -> None:
        self._listeners.append(fn)

    def _emit(self, kind: str, **data) -> None:
        for fn in list(self._listeners):
            try:
                fn(kind, data)
            except Exception:
                pass

    @property
    def listening(self) -> bool:
        return self._run.is_set()

    def _on_ctl(self, kind: str, data: dict) -> None:
        # stop, pause, error, disarm: the mic goes with them. no listening in the background
        if kind == "state" and data.get("new") in ("PAUSED", "ERROR", "DISARMED") and self.listening:
            self.stop_listening(flush=False, why="session halted")

    def start_listening(self) -> bool:
        """explicit user action (mic button / push-to-talk down)."""
        if self.listening:
            return True
        if not self.ctl.begin_listening():
            self._emit("voice_error", message=f"can't listen while {self.ctl.sm.state.value}")
            return False
        try:
            self._src = self._make_source()
            self._src.start()
        except AudioError as e:
            self.ctl.end_listening()
            self.ctl.log.emit("voice_error", error=str(e))
            self._emit("voice_error", message=str(e))
            return False
        self.asr.reset()
        self._flush.clear()
        self._run.set()
        self._thread = threading.Thread(target=self._loop, name="pawdive-voice", daemon=True)
        self._thread.start()
        self.ctl.log.emit("voice_on", source=type(self._src).__name__)
        self._emit("voice", on=True)
        return True

    def stop_listening(self, flush: bool = True, why: str = "user") -> None:
        """push-to-talk released (flush=True: what was said counts) or mic switched off / session halted."""
        if not self.listening:
            return
        if flush:
            self._flush.set()
        self._run.clear()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(2.0)
        self.ctl.log.emit("voice_off", why=why)
        self._emit("voice", on=False, why=why)

    def _loop(self) -> None:
        src = self._src
        try:
            while self._run.is_set():
                if not self.ctl.sm.mic_allowed():
                    break
                chunk = src.read(0.1)
                if chunk is False:
                    continue
                if chunk is None:
                    if src.error:
                        self.ctl.log.emit("voice_error", error=src.error)
                        self._emit("voice_error", message=src.error)
                    break
                for ev in self.asr.feed(chunk):
                    self._handle(ev)
                    if ev.kind == "final" and self.ctl.cfg.voice.mode == "push_to_talk":
                        # one utterance per press. the mic doesn't stay hot waiting for more
                        self._run.clear()
                        break
            if self._flush.is_set() and self.ctl.sm.state is S.LISTENING:
                for ev in self.asr.flush():
                    self._handle(ev)
        finally:
            self._run.clear()
            src.stop()
            self._src = None
            self.ctl.end_listening()
            self._emit("voice", on=False, why="ended")

    def _handle(self, ev: AsrEvent) -> None:
        if ev.kind == "partial":
            # display only. this text has not been agreed to by anyone yet
            self._emit("partial", text=ev.text)
            return
        self.last_final = ev
        self.finals.append(ev)
        self.ctl.log.emit("asr_final", transcript=ev.text, audio_s=ev.audio_s, why=ev.why, t_final_ns=ev.t_wall_ns)
        self._emit("final", text=ev.text)
        if self.ctl.sm.state not in (S.LISTENING, S.READY):
            return
        t0 = time.perf_counter_ns()
        self.last_handle = self.ctl.submit(ev.text, source="voice")
        self.ctl.log.emit("voice_intent", intent_id=self.last_handle.result.intent_id, final_to_submit_ms=(time.perf_counter_ns() - t0) / 1e6)

    def close(self) -> None:
        self.stop_listening(flush=False, why="shutdown")
