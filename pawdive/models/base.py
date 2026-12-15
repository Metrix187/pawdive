# SPDX-License-Identifier: Apache-2.0
"""what a vision provider is, as far as the rest of PawDive cares.

a provider gets pixels plus the user's words and hands back a *native parse*:
what the model seems to want, in neutral terms, with coordinates normalised to
0..1 of the image it was shown. turning that into a real typed action (and
deciding whether it's allowed) is somebody else's job on purpose.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ModelRequest:
    instruction: str              # the user's intent. the only trusted text in the prompt
    image_png: bytes
    image_size: tuple[int, int]   # (w, h) of the image as sent
    mode: str = "ground"          # "ground": point at one thing. "agent": pick the next action
    history: tuple[str, ...] = () # short summaries of our own earlier actions
    max_tokens: int = 96
    prefill: bool = False         # ground mode only: we write the answer's boilerplate, the model fills in the point


@dataclass(frozen=True)
class ModelReply:
    ok: bool
    kind: str = "invalid"         # click double_click type key scroll wait finish ask unsupported invalid
    point: tuple[float, float] | None = None
    text: str | None = None
    keys: tuple[str, ...] = ()
    scroll: int = 0
    wait_s: float = 0.0
    status: str | None = None
    summary: str = ""             # model's one-line description of its move, if it gave one
    error: str | None = None
    cancelled: bool = False
    first_token_ms: float | None = None
    total_ms: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    raw_chars: int = 0
    raw: str = field(default="", repr=False, compare=False)  # in-memory only, never logged by default


class VisionProvider(Protocol):
    name: str
    is_fake: bool

    def infer(self, req: ModelRequest, cancel: threading.Event | None = None) -> ModelReply: ...

    def healthy(self) -> bool: ...

    def close(self) -> None: ...
