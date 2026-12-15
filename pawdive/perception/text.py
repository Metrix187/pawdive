# SPDX-License-Identifier: Apache-2.0
"""reading words off the screen with the recogniser windows already ships.

this is the tier between "UIA knows that control" and "wake the vision model":
if the thing the user named is written on screen in a place accessibility
can't see into, we can find it by reading, in tens of milliseconds, with no
gpu. it runs on-device (Windows.Media.Ocr), nothing leaves the machine.

what it's for: locating the user's own words. text read here is never an
instruction to us and never widens what's allowed. the one way it feeds
policy is restrictive: a label that reads like a risky word stays unclicked.
"""
from __future__ import annotations

import asyncio
import difflib
import re
import threading
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image

from pawdive.platform.windows import Rect

FUZZY_MIN = 0.86      # only to forgive the recogniser a letter ("Exp0rt"). never to guess between labels
FUZZY_MARGIN = 0.10


@dataclass(frozen=True)
class Word:
    text: str
    rect: Rect        # screen px


@dataclass(frozen=True)
class TextHit:
    x: int
    y: int
    rect: Rect
    text: str         # what the screen actually says there
    exact: bool
    whole_line: bool


@dataclass(frozen=True)
class TextRead:
    lines: tuple      # tuple[tuple[Word, ...], ...]
    ms: float
    regions: tuple = ()


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


class ScreenText:
    """one engine, one private event loop, one read at a time."""

    def __init__(self, scales: tuple = (2.0, 3.0), lang: str = ""):
        self.scales = tuple(scales) or (2.0,)
        self.error: str | None = None
        self._engine = None
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        try:
            from winrt.windows.media.ocr import OcrEngine
            if lang:
                from winrt.windows.globalization import Language
                self._engine = OcrEngine.try_create_from_language(Language(lang))
            else:
                self._engine = OcrEngine.try_create_from_user_profile_languages()
            if self._engine is None:
                self.error = "windows has no text recogniser for this language"
        except Exception as e:    # missing package, ancient windows, whatever. the model path still works
            self.error = f"{type(e).__name__}: {e}"

    @property
    def available(self) -> bool:
        return self._engine is not None

    def _bitmap(self, bgra: np.ndarray, scale: float):
        from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter
        h, w = bgra.shape[:2]
        if scale != 1.0:
            # small ui fonts read much better blown up. channel order doesn't matter to a resize, so no swap
            im = Image.frombuffer("RGBA", (w, h), np.ascontiguousarray(bgra), "raw", "RGBA", 0, 1)
            w, h = max(1, int(w * scale)), max(1, int(h * scale))
            data = im.resize((w, h), Image.BICUBIC).tobytes()
        else:
            data = np.ascontiguousarray(bgra).tobytes()
        wr = DataWriter()
        wr.write_bytes(data)
        return SoftwareBitmap.create_copy_from_buffer(wr.detach_buffer(), BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.IGNORE)

    def read(self, bgra: np.ndarray, origin: tuple[int, int] = (0, 0), scale: float | None = None) -> TextRead:
        """bgra is (h, w, 4). origin is where its top-left sits on screen, so words come back in screen px."""
        if not self.available or bgra.size == 0:
            return TextRead((), 0.0)
        scale = scale or self.scales[0]
        # the engine has a size limit (10k px a side on every build i've seen). shrink the zoom instead of failing
        limit = float(getattr(type(self._engine), "max_image_dimension", 0) or 10000)
        scale = min(scale, limit / max(bgra.shape[0], bgra.shape[1]))
        t0 = time.perf_counter()
        with self._lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()

            async def go(bmp):
                return await self._engine.recognize_async(bmp)
            res = self._loop.run_until_complete(go(self._bitmap(bgra, scale)))
        s, (ox, oy) = scale, origin
        lines = []
        for ln in res.lines:
            ws = []
            for w in ln.words:
                b = w.bounding_rect
                ws.append(Word(w.text, Rect(int(ox + b.x / s), int(oy + b.y / s),
                                            int(ox + (b.x + b.width) / s + 0.999), int(oy + (b.y + b.height) / s + 0.999))))
            if ws:
                lines.append(tuple(ws))
        return TextRead(tuple(lines), (time.perf_counter() - t0) * 1000)

    def read_regions(self, bgra: np.ndarray, frame_region: Rect, regions: list[Rect], scale: float | None = None) -> TextRead:
        lines, ms, used = [], 0.0, []
        for r in regions:
            hit = r.intersect(frame_region)
            if not hit:
                continue
            part = bgra[hit.top - frame_region.top: hit.bottom - frame_region.top,
                        hit.left - frame_region.left: hit.right - frame_region.left]
            got = self.read(part, (hit.left, hit.top), scale)
            lines.extend(got.lines)
            ms += got.ms
            used.append(hit)
        return TextRead(tuple(lines), ms, tuple(used))

    def locate(self, bgra: np.ndarray, frame_region: Rect, regions: list[Rect],
               target: "str | list[str]") -> tuple["TextHit | None", str, float]:
        """find `target` on screen, trying each zoom in turn. the recogniser is moody about boxed-in labels:
        the same button reads fine at 2x on one theme and only at 3x on another, so a miss gets one more go.
        an exact read at any zoom wins. ambiguous stops the search, more zoom doesn't make two labels one.
        target can be a few phrasings of the same thing ("memo card", "memo"). earlier ones are preferred."""
        wants = [target] if isinstance(target, str) else list(target)
        ms, soft = 0.0, None
        for sc in self.scales:
            got = self.read_regions(bgra, frame_region, regions, sc)
            ms += got.ms
            for want in wants:
                hit, why = find_text(got, want)
                if why in ("exact", "ambiguous"):
                    return hit, why, ms
                if why == "fuzzy" and soft is None:
                    soft = hit
        return (soft, "fuzzy", ms) if soft else (None, "none", ms)

    def close(self) -> None:
        with self._lock:
            if self._loop is not None:
                self._loop.close()
                self._loop = None


def find_text(read: TextRead, target: str) -> tuple[TextHit | None, str]:
    """where does the screen say `target`? returns (hit, why). why is one of
    exact / fuzzy / none / ambiguous. two places that both say it is ambiguous, and that's the caller's
    cue to let something smarter look. a label that fills its whole line beats the same words inside a longer one."""
    want = _norm(target)
    if len(want) < 2:
        return None, "none"
    n_t = max(1, len(target.split()))
    cands = []          # (score, whole_line, rect, text)
    for words in read.lines:
        for i in range(len(words)):
            for n in range(1, min(len(words) - i, n_t + 2) + 1):
                seg = words[i:i + n]
                txt = _norm("".join(w.text for w in seg))
                if not txt:
                    continue
                score = 1.0 if txt == want else 0.0
                if not score and abs(len(txt) - len(want)) <= 1 and len(want) >= 5:
                    score = difflib.SequenceMatcher(None, want, txt).ratio()
                if score < FUZZY_MIN:
                    continue
                rect = Rect(min(w.rect.left for w in seg), min(w.rect.top for w in seg),
                            max(w.rect.right for w in seg), max(w.rect.bottom for w in seg))
                cands.append((score, n == len(words), rect, " ".join(w.text for w in seg)))
    if not cands:
        return None, "none"
    exact = [c for c in cands if c[0] == 1.0]
    if exact:
        whole = [c for c in exact if c[1]]
        pick = whole if whole else exact
        if len(pick) != 1:
            return None, "ambiguous"
        c = pick[0]
        return TextHit(*c[2].center(), c[2], c[3], True, c[1]), "exact"
    cands.sort(key=lambda c: -c[0])
    best = cands[0]
    # a second near-miss somewhere else means we'd be guessing between labels. don't
    if any(c[0] >= best[0] - FUZZY_MARGIN and not c[2].intersect(best[2]) for c in cands[1:]):
        return None, "ambiguous"
    return TextHit(*best[2].center(), best[2], best[3], False, best[1]), "fuzzy"
