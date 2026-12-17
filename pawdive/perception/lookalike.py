# SPDX-License-Identifier: Apache-2.0
"""the adjective check: "the yellow star", "the large paw", "the hollow circle".

a small model is good at finding *a* star and bad at caring which one. so when
the user's words carry a colour, a size or filled/hollow, we don't take the
model's point on faith. we cut out the shape it pointed at, find the other
shapes on screen with the same outline, and let the adjective pick between
them. plain pixel arithmetic, no second model call, about 50 ms on a full window.

it only ever works on flat shapes over a flat background, which is what icons
are. anything it can't cut out cleanly, it leaves alone: the model's answer
stands and nothing here has an opinion.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image

_COLOUR = re.compile(r"\b(red|orange|yellow|green|blue|purple|violet|pink|white|black|gr[ae]y)\b", re.I)
_BIG = re.compile(r"\b(large|larger|largest|big|bigger|biggest|huge)\b", re.I)
_SMALL = re.compile(r"\b(small|smaller|smallest|tiny|little)\b", re.I)
_SOLID = re.compile(r"\b(filled|filled-in|solid)\b", re.I)
_HOLLOW = re.compile(r"\b(hollow|outline|outlined|empty|unfilled)\b", re.I)

# degrees on the hue wheel. they overlap on purpose: where orange ends and yellow starts is a matter of opinion
_HUES = {"red": [(338, 360), (0, 16)], "orange": [(12, 42)], "yellow": [(36, 72)], "green": [(72, 170)],
         "blue": [(190, 262)], "purple": [(255, 300)], "violet": [(255, 300)], "pink": [(295, 352)]}

FG_DIFF = 36          # a pixel is "ink" if any channel is this far off the local background
# how alike two silhouettes have to be. there are two ways of comparing (_same_shape squeezes both into one box,
# _redrawn shrinks the big one to the small one's size), and they fail on different things, so a pair counts as
# dead ringers if either is sure or both are fairly sure. the numbers come from thirteen kinds of drawn shape at
# 16 to 60 px: about 26,000 pairs of strangers, none of which pass, and 3,700 pairs of twins, 93% of which do.
# the nearest strangers are small bells, circles and clouds at 0.883 squeezed and 0.900 redrawn
SAME_SHAPE = 0.89     # squeezed, sure
SAME_REDRAWN = 0.91   # redrawn, sure
BOTH_FAIRLY = (0.87, 0.89)   # squeezed and redrawn, both at once
ROUGHLY_SAME = 0.78   # squeezed. close enough when the thing pointed at is certainly wrong anyway
WORTH_REDRAWING = 0.70
ROUGHLY_SAME = 0.78   # close enough, when the thing pointed at is certainly wrong anyway
SIZE_GAP = 1.3        # "large" has to be at least this much larger than the runner-up, or we don't touch it
MAX_REACH = 40        # how far from the model's point the nearest ink may be
MAX_SIDE = 220        # bigger than this and it's a panel, not an icon
GLUE_PX = 4           # ink within twice this many pixels of other ink belongs to the same shape
SAME_INK = 70         # for size words: the twin has to be the same colour too, give or take this per channel


@dataclass(frozen=True)
class Blob:
    left: int
    top: int
    right: int       # exclusive
    bottom: int
    ink: int                         # pixels of actual ink
    filled: int                      # pixels of the silhouette with its holes closed
    rgb: tuple[int, int, int]        # the middle colour of the ink
    shape: np.ndarray                # 20x20 bool, the closed silhouette squeezed square
    closed: np.ndarray | None = None  # the closed silhouette at its real size
    contrast: float = 255.0          # how far its ink sits from the background

    @property
    def w(self) -> int:
        return self.right - self.left

    @property
    def h(self) -> int:
        return self.bottom - self.top

    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2


@dataclass(frozen=True)
class Pick:
    point: tuple[int, int]
    outcome: str         # none | no_shape | kept | confirmed | moved
    why: str = ""
    ms: float = 0.0
    candidates: int = 0


def _unname(phrase: str) -> str:
    """blank out capitalised words past the first. "add one more Black beans" is asking for beans, not for a black
    button, and taking it literally pressed the wrong plus (D45). a phrase in all caps is just someone shouting."""
    return phrase if phrase.isupper() else re.sub(r"(?<=\s)[\"'(]?[A-Z][a-z]+\b", "_", phrase)


def qualifier(phrase: str) -> dict:
    """what the words ask for beyond the noun. empty dict = nothing for us to check."""
    phrase = _unname(phrase.strip())
    q: dict = {}
    m = _COLOUR.search(phrase)
    if m:
        q["colour"] = m.group(1).lower().replace("gray", "grey")
    if _BIG.search(phrase):
        q["size"] = "big"
    elif _SMALL.search(phrase):
        q["size"] = "small"
    if _SOLID.search(phrase):
        q["fill"] = "solid"
    elif _HOLLOW.search(phrase):
        q["fill"] = "hollow"
    return q


# ---------------------------------------------------------------- cutting shapes out
def _runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """every horizontal run of True, row-major: (row, start, end-exclusive)."""
    h, w = mask.shape
    pad = np.zeros((h, w + 2), np.int8)
    pad[:, 1:-1] = mask
    d = np.diff(pad, axis=1)
    rows, starts = np.nonzero(d == 1)
    _, ends = np.nonzero(d == -1)
    return rows, starts, ends


def _components(mask: np.ndarray) -> tuple[list[list[int]], tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """8-connected components as lists of run indices. union-find over runs, so the python loop is per run and
    not per pixel, which is the difference between 5 ms and 500."""
    rows, starts, ends = _runs(mask)
    n = len(rows)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    first = np.searchsorted(rows, np.arange(mask.shape[0] + 1))
    S, E = starts.tolist(), ends.tolist()
    for r in range(1, mask.shape[0]):
        i, i_end, j, j_end = int(first[r - 1]), int(first[r]), int(first[r]), int(first[r + 1])
        while i < i_end and j < j_end:
            if E[i] < S[j]:
                i += 1
            elif E[j] < S[i]:
                j += 1
            else:
                a, b = find(i), find(j)
                if a != b:
                    parent[b] = a
                if E[i] < E[j]:
                    i += 1
                else:
                    j += 1
    groups: dict[int, list[int]] = {}
    for k in range(n):
        groups.setdefault(find(k), []).append(k)
    return list(groups.values()), (rows, starts, ends)


def _close_holes(m: np.ndarray) -> np.ndarray:
    """fill whatever the ink fences in. a ring becomes a disc, so an outlined star and a solid one compare as equals."""
    h, w = m.shape
    pad = np.zeros((h + 2, w + 2), bool)
    pad[1:-1, 1:-1] = m
    outside = np.zeros_like(pad)
    outside[0, :] = outside[-1, :] = outside[:, 0] = outside[:, -1] = True
    free = ~pad
    while True:
        grown = outside.copy()
        grown[1:, :] |= outside[:-1, :]
        grown[:-1, :] |= outside[1:, :]
        grown[:, 1:] |= outside[:, :-1]
        grown[:, :-1] |= outside[:, 1:]
        grown &= free
        if (grown == outside).all():
            break
        outside = grown
    return ~outside[1:-1, 1:-1]


def _fatten(m: np.ndarray, r: int) -> np.ndarray:
    """grow the ink by r pixels every way, so bits that nearly touch come out as one piece."""
    wide = m.copy()
    for s in range(1, r + 1):
        wide[:, s:] |= m[:, :-s]
        wide[:, :-s] |= m[:, s:]
    out = wide.copy()
    for s in range(1, r + 1):
        out[s:, :] |= wide[:-s, :]
        out[:-s, :] |= wide[s:, :]
    return out


def _blobs(rgb: np.ndarray, bg: np.ndarray) -> list[Blob]:
    diff = np.abs(rgb.astype(np.int16) - bg.astype(np.int16)).max(axis=2)
    ink = diff > FG_DIFF
    # a paw is five pads and a bell has a clapper. anything whose ink sits within a few pixels of each other is one
    # thing. it has to be the ink that's close, not the boxes around it: by boxes, a tile's border is "touching" the
    # icon inside it, and then the tile next door, and then the lot
    comps, (rows, starts, ends) = _components(_fatten(ink, GLUE_PX))
    found = []
    for runs in comps:
        r = rows[runs]
        l, t, rr, b = int(starts[runs].min()), int(r.min()), int(ends[runs].max()), int(r.max()) + 1
        if rr - l > MAX_SIDE + 2 * GLUE_PX or b - t > MAX_SIDE + 2 * GLUE_PX:
            continue        # the page itself, a panel, a frame round everything. not a shape
        m = np.zeros((b - t, rr - l), bool)
        for k in runs:
            m[rows[k] - t, starts[k] - l: ends[k] - l] = True
        m &= ink[t:b, l:rr]
        if int(m.sum()) < 6:
            continue
        # where the shape starts and stops is decided by its solid ink. the faint row of antialiasing at an edge comes
        # and goes with where the shape happens to sit on the pixel grid, and a box that includes it one time and not
        # the next makes two copies of one shape look less alike than they are
        d = diff[t:b, l:rr]
        core = m & (d > 0.5 * float(np.percentile(d[m], 90)))
        ys, xs = np.nonzero(core if int(core.sum()) >= 6 else m)
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
        if x1 - x0 < 6 or y1 - y0 < 6:
            continue
        found.append((l + x0, t + y0, l + x1, t + y1, m[y0:y1, x0:x1]))

    def frames(a, others) -> bool:
        """a thin line round something else: a tile's border, the pill round a label. what's inside it is the shape."""
        if a[4].sum() >= 0.22 * (a[2] - a[0]) * (a[3] - a[1]):
            return False
        return any(o is not a and a[0] <= (o[0] + o[2]) / 2 < a[2] and a[1] <= (o[1] + o[3]) / 2 < a[3]
                   and (o[2] - o[0]) * (o[3] - o[1]) < (a[2] - a[0]) * (a[3] - a[1]) for o in others)

    out = []
    for f in found:
        if frames(f, found):
            continue
        l, t, r, b, m = f
        closed = _close_holes(m)
        px = rgb[t:b, l:r][m]
        shape = np.asarray(Image.fromarray((closed * 255).astype(np.uint8)).resize((20, 20), Image.BILINEAR)) > 127
        far = np.abs(px.astype(np.int16) - bg.astype(np.int16)).max(axis=1)
        out.append(Blob(l, t, r, b, int(m.sum()), int(closed.sum()), tuple(int(v) for v in np.median(px, axis=0)), shape,
                        closed, float(np.percentile(far, 90))))
    return out


def _background(rgb: np.ndarray, x: int, y: int, reach: int = 64) -> np.ndarray:
    """the most common colour around the point. coarse buckets, so antialiasing doesn't split the vote."""
    win = rgb[max(0, y - reach): y + reach, max(0, x - reach): x + reach].reshape(-1, 3)
    keys = (win >> 3).astype(np.int32)
    flat = (keys[:, 0] << 10) | (keys[:, 1] << 5) | keys[:, 2]
    vals, counts = np.unique(flat, return_counts=True)
    top = flat == vals[counts.argmax()]
    return np.median(win[top], axis=0).astype(np.uint8)


# ---------------------------------------------------------------- the adjectives
def _hsv(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    r, g, b = (c / 255.0 for c in rgb)
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d == 0:
        h = 0.0
    elif mx == r:
        h = (60 * ((g - b) / d)) % 360
    elif mx == g:
        h = 60 * ((b - r) / d) + 120
    else:
        h = 60 * ((r - g) / d) + 240
    return h, (0.0 if mx == 0 else d / mx), mx


def is_colour(rgb: tuple[int, int, int], name: str) -> bool:
    h, s, v = _hsv(rgb)
    if name == "white":
        return v > 0.82 and s < 0.16
    if name == "black":
        return v < 0.22
    if name == "grey":
        return s < 0.14 and 0.22 <= v <= 0.82
    if s < 0.25 or v < 0.25:
        return False
    return any(lo <= h <= hi for lo, hi in _HUES.get(name, []))


def _same_shape(a: Blob, b: Blob) -> float:
    ra, rb = a.w / a.h, b.w / b.h
    if not (0.72 <= ra / rb <= 1.39):
        return 0.0
    union = (a.shape | b.shape).sum()
    return float((a.shape & b.shape).sum() / union) if union else 0.0


def _redrawn(a: Blob, b: Blob) -> float:
    """the second opinion for small things. a 20 px paw isn't a shrunk 44 px paw: at that size the gaps between
    the toes smear shut, and squeezing both into the same box makes them look like different animals. so shrink the
    big one the way a renderer would, cut it out the way we cut things out, and compare pixel for pixel."""
    if a.closed is None or b.closed is None:
        return 0.0
    big, small = (a, b) if a.closed.size >= b.closed.size else (b, a)
    h, w = small.closed.shape
    cover = np.asarray(Image.fromarray((big.closed * 255).astype(np.uint8)).resize((w, h), Image.BOX)).astype(np.float32) / 255
    again = _close_holes(cover > min(0.5, FG_DIFF / max(1.0, small.contrast)))
    union = (again | small.closed).sum()
    return float((again & small.closed).sum() / union) if union else 0.0


def _dead_ringer(a: Blob, b: Blob, squeezed: float) -> bool:
    if squeezed >= SAME_SHAPE:
        return True
    if squeezed < WORTH_REDRAWING:
        return False
    again = _redrawn(a, b)
    return again >= SAME_REDRAWN or (squeezed >= BOTH_FAIRLY[0] and again >= BOTH_FAIRLY[1])


def _fits(b: Blob, q: dict) -> bool | None:
    """does this one shape answer to the colour / fill words on its own? None = the words don't say."""
    verdicts = []
    if "colour" in q:
        verdicts.append(is_colour(b.rgb, q["colour"]))
    if "fill" in q:
        solid = b.ink / max(1, b.filled)
        verdicts.append(solid >= 0.75 if q["fill"] == "solid" else solid <= 0.55)
    return all(verdicts) if verdicts else None


def pick(rgb: np.ndarray, point: tuple[int, int], phrase: str) -> Pick:
    """rgb: HxWx3 uint8 of whatever part of the screen the target can be in. point: (x, y) in that image, where the
    model said. returns where to actually press, in the same coordinates."""
    t0 = time.perf_counter()
    q = qualifier(phrase)

    def done(pt, outcome, why="", n=0) -> Pick:
        return Pick(pt, outcome, why, (time.perf_counter() - t0) * 1000, n)

    if not q:
        return done(point, "none")
    H, W = rgb.shape[:2]
    x, y = min(W - 1, max(0, int(point[0]))), min(H - 1, max(0, int(point[1])))
    blobs = _blobs(rgb, _background(rgb, x, y))
    if not blobs:
        return done(point, "no_shape", "nothing to cut out here")

    def reach(b: Blob) -> float:
        dx = max(b.left - x, 0, x - (b.right - 1))
        dy = max(b.top - y, 0, y - (b.bottom - 1))
        return (dx * dx + dy * dy) ** 0.5

    mine = min(blobs, key=lambda b: (reach(b), b.w * b.h))
    if reach(mine) > MAX_REACH:
        return done(point, "no_shape", "the model pointed at empty space")
    like = {id(b): _same_shape(mine, b) for b in blobs if b is not mine
            and 0.3 <= b.w / mine.w <= 3.4 and 0.3 <= b.h / mine.h <= 3.4}
    ok = _fits(mine, q)
    if ok is False:
        # the model pointed at something the words rule out (a blue heart for "the red heart"). it's wrong already,
        # so a fairly-alike shape that does fit is worth moving to
        twins = [b for b in blobs if id(b) in like and (like[id(b)] >= ROUGHLY_SAME or _dead_ringer(mine, b, like[id(b)]))]
        pool = [b for b in twins if _fits(b, q)]
        if not pool:
            return done(point, "kept", "it doesn't look like what was asked for, and nothing else does either", len(twins))
    else:
        # the shape under the point may well be right, and all that's left to argue about is size. only a dead
        # ringer gets to take the click off it: a bell is not to lose to a big round button
        twins = [b for b in blobs if id(b) in like and _dead_ringer(mine, b, like[id(b)])]
        if "size" in q and "colour" not in q:
            # "the large paw" is about paws. same ink, or it isn't one of them
            twins = [b for b in twins if max(abs(c1 - c2) for c1, c2 in zip(b.rgb, mine.rgb)) <= SAME_INK]
        pool = [mine] + [b for b in twins if ok is None or _fits(b, q)]
    if "size" in q and len(pool) > 1:
        order = sorted(pool, key=lambda b: b.filled, reverse=(q["size"] == "big"))
        best, next_ = order[0], order[1]
        ratio = (best.filled / max(1, next_.filled)) if q["size"] == "big" else (next_.filled / max(1, best.filled))
        if ratio < SIZE_GAP:
            return done(point, "kept", "the look-alikes are all about the same size", len(twins))
        chosen = best
    elif ok is False:
        if len(pool) != 1:
            return done(point, "kept", f"{len(pool)} other shapes fit the words, not guessing", len(twins))
        chosen = pool[0]
    else:
        chosen = mine
    if chosen is mine:
        return done(point, "confirmed" if (ok or "size" in q and twins) else "kept", "the shape under the point fits the words", len(twins))
    return done(chosen.center(), "moved", "same shape, and this one fits the words", len(twins))
