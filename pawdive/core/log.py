# SPDX-License-Identifier: Apache-2.0
"""the event log. one jsonl line per thing that happened, with monotonic
timestamps and ids, and with anything content-shaped squeezed down to a length.

this is the record tests read to prove what the executor did or didn't send,
so it's append-only and the sanitising happens here, not at the call sites.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

# keys whose values are user/screen content. they never hit disk as-is by default
_CONTENT_KEYS = {"text", "transcript", "prompt", "raw", "question", "value", "instruction", "intent_text", "label", "name", "title"}


def short_hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:10]


def _clean(obj, keep_content: bool):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in _CONTENT_KEYS and isinstance(v, str) and not keep_content:
                out[k + "_len"] = len(v)
                out[k + "_hash"] = short_hash(v)
            else:
                out[k] = _clean(v, keep_content)
        return out
    if isinstance(obj, (list, tuple)):
        return [_clean(v, keep_content) for v in obj]
    if isinstance(obj, (bytes, bytearray, memoryview)):
        return f"<{len(obj)} bytes>"   # pixels and audio never get serialised, full stop
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)[:200]


class EventLog:
    def __init__(self, path: Path | None = None, keep_content: bool = False, memory: bool = True):
        self.path = Path(path) if path else None
        self.keep_content = keep_content
        self._lock = threading.Lock()
        self._seq = 0
        self._f = None
        self.records: list[dict] | None = [] if memory else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._f = self.path.open("a", encoding="utf-8", buffering=1)

    def emit(self, event: str, **fields) -> dict:
        rec = {"event": event, "t_ns": time.perf_counter_ns(), **_clean(fields, self.keep_content)}
        with self._lock:
            self._seq += 1
            rec["seq"] = self._seq
            if self.records is not None:
                self.records.append(rec)
                if len(self.records) > 20000:
                    del self.records[:5000]
            if self._f:
                self._f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        return rec

    def find(self, event: str, since_seq: int = 0) -> list[dict]:
        return [r for r in (self.records or []) if r["event"] == event and r["seq"] > since_seq]

    @property
    def seq(self) -> int:
        return self._seq

    def close(self) -> None:
        with self._lock:
            if self._f:
                self._f.close()
                self._f = None
