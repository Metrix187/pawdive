# SPDX-License-Identifier: Apache-2.0
"""does the adjective check hold up away from our own fixture? drawn pictures only: seven made-up themes, four
scales, five kinds of look-alike. each case is tried both ways round: the "model" points at the wrong twin (it
should get moved) and at the right one (it must be left alone). nothing from any fixture layout is read here.

  python scripts/experiments/lookalike_sweep.py
"""
import collections
import itertools
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from pawdive.perception import lookalike as L  # noqa: E402

SS = 4
THEMES = {
    "dark": ((23, 21, 28), (38, 34, 46), (70, 64, 84), (241, 238, 245)),
    "light": ((244, 244, 247), (255, 255, 255), (205, 205, 214), (34, 32, 40)),
    "beige": ((236, 226, 205), (247, 240, 224), (205, 190, 160), (70, 56, 40)),
    "green": ((24, 44, 34), (34, 60, 46), (60, 96, 74), (228, 240, 230)),
    "bluegrey": ((48, 56, 70), (62, 72, 90), (96, 108, 130), (232, 236, 244)),
    "pink": ((60, 30, 44), (84, 44, 62), (130, 76, 100), (255, 234, 243)),
    "midgrey": ((128, 128, 132), (150, 150, 156), (110, 110, 116), (20, 20, 24)),
}
RED, BLUE, YELLOW, PALE = (239, 71, 111), (58, 134, 255), (255, 209, 102), (169, 184, 255)


def star(d, c, r, fill=None, outline=None, w=2):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((c[0] + rad * math.cos(a), c[1] + rad * math.sin(a)))
    if fill:
        d.polygon(pts, fill=fill)
    else:
        d.line(pts + [pts[0], pts[1]], fill=outline, width=w, joint="curve")


def crescent(im, d, c, r, tile, fill=None, outline=None, w=2):
    if fill:
        d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=fill)
        d.ellipse((c[0] - r * 0.45, c[1] - r * 1.1, c[0] + r * 1.35, c[1] + r * 0.7), fill=tile)
    else:
        # outline of the same crescent: draw both arcs, keep only the border of the difference
        m = Image.new("L", im.size, 0)
        md = ImageDraw.Draw(m)
        md.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=255)
        md.ellipse((c[0] - r * 0.45, c[1] - r * 1.1, c[0] + r * 1.35, c[1] + r * 0.7), fill=0)
        a = np.asarray(m) > 0
        inner = a.copy()
        for _ in range(w):
            e = inner.copy()
            e[1:, :] &= inner[:-1, :]; e[:-1, :] &= inner[1:, :]; e[:, 1:] &= inner[:, :-1]; e[:, :-1] &= inner[:, 1:]
            inner = e
        edge = a & ~inner
        arr = np.asarray(im).copy()
        arr[edge] = outline
        im.paste(Image.fromarray(arr))


def heart(d, c, r, fill):
    d.ellipse((c[0] - r, c[1] - r * 0.9, c[0], c[1] + r * 0.1), fill=fill)
    d.ellipse((c[0], c[1] - r * 0.9, c[0] + r, c[1] + r * 0.1), fill=fill)
    d.polygon([(c[0] - r * 0.96, c[1] - r * 0.2), (c[0] + r * 0.96, c[1] - r * 0.2), (c[0], c[1] + r)], fill=fill)


def bell(d, c, s, fill):
    d.pieslice((c[0] - s * 0.8, c[1] - s, c[0] + s * 0.8, c[1] + s * 0.9), 180, 360, fill=fill)
    d.rectangle((c[0] - s * 0.8, c[1] - s * 0.06, c[0] + s * 0.8, c[1] + s * 0.5), fill=fill)
    d.rectangle((c[0] - s * 0.95, c[1] + s * 0.5, c[0] + s * 0.95, c[1] + s * 0.66), fill=fill)
    d.ellipse((c[0] - s * 0.2, c[1] + s * 0.72, c[0] + s * 0.2, c[1] + s * 1.08), fill=fill)


def paw(d, c, k, fill):
    d.ellipse((c[0] - k * 0.62, c[1] + k * 0.35 - k * 0.5, c[0] + k * 0.62, c[1] + k * 0.35 + k * 0.5), fill=fill)
    for dx, dy in ((-0.75, -0.25), (-0.27, -0.72), (0.27, -0.72), (0.75, -0.25)):
        d.ellipse((c[0] + dx * k - k * 0.22, c[1] + dy * k - k * 0.27, c[0] + dx * k + k * 0.22, c[1] + dy * k + k * 0.27), fill=fill)


def board(theme, scale, painter, cols=5, rows=2):
    bg, tile, edge, ink = THEMES[theme]
    tw, th, pad = int(96 * scale), int(76 * scale), int(10 * scale)
    W, H = pad + cols * (tw + pad), pad + rows * (th + pad)
    im = Image.new("RGB", (W * SS, H * SS), bg)
    d = ImageDraw.Draw(im)
    at = {}
    for r in range(rows):
        for c in range(cols):
            x, y = pad + c * (tw + pad), pad + r * (th + pad)
            d.rounded_rectangle((x * SS, y * SS, (x + tw) * SS, (y + th) * SS), 8 * SS, fill=tile, outline=edge, width=SS)
            at[(c, r)] = (x + tw // 2, y + th // 2)
    painter(im, d, {k: (v[0] * SS, v[1] * SS) for k, v in at.items()}, scale * SS, tile, ink)
    small = im.resize((W, H), Image.LANCZOS)
    return np.asarray(small), at


def cases():
    def colour(im, d, at, s, tile, ink):
        heart(d, at[(1, 0)], 20 * s, RED)
        heart(d, at[(3, 1)], 20 * s, BLUE)
        star(d, at[(0, 1)], 22 * s, fill=YELLOW)
        bell(d, at[(4, 0)], 18 * s, ink)
        paw(d, at[(2, 0)], 20 * s, ink)
    yield "red heart", colour, "click the red heart icon", (3, 1), (1, 0)

    def size(im, d, at, s, tile, ink):
        bell(d, at[(0, 0)], 18 * s, ink)
        bell(d, at[(3, 1)], 18 * s * 0.55, ink)
        paw(d, at[(2, 0)], 20 * s, ink)
        d.ellipse((at[(4, 1)][0] - 24 * s, at[(4, 1)][1] - 24 * s, at[(4, 1)][0] + 24 * s, at[(4, 1)][1] + 24 * s), fill=ink)
        heart(d, at[(1, 1)], 20 * s, RED)
    yield "large bell", size, "click the large bell icon", (3, 1), (0, 0)

    def psize(im, d, at, s, tile, ink):
        paw(d, at[(0, 0)], 20 * s, ink)
        paw(d, at[(3, 1)], 20 * s * 0.55, ink)
        bell(d, at[(2, 0)], 18 * s, ink)
        star(d, at[(4, 1)], 22 * s, fill=YELLOW)
    yield "large paw", psize, "click the large paw icon", (3, 1), (0, 0)

    def moon(im, d, at, s, tile, ink):
        crescent(im, d, at[(1, 0)], 20 * s, tile, fill=PALE)
        crescent(im, d, at[(3, 1)], 20 * s, tile, outline=PALE, w=int(round(2 * s)))
        d2 = ImageDraw.Draw(im)
        star(d2, at[(0, 1)], 22 * s, fill=YELLOW)
        bell(d2, at[(4, 0)], 18 * s, ink)
    yield "solid moon", moon, "click the solid moon icon", (3, 1), (1, 0)

    def stars(im, d, at, s, tile, ink):
        star(d, at[(1, 0)], 22 * s, fill=YELLOW)
        star(d, at[(3, 1)], 22 * s, outline=ink, w=int(round(2 * s)))
        heart(d, at[(0, 1)], 20 * s, RED)
        paw(d, at[(4, 0)], 20 * s, ink)
    yield "yellow star", stars, "click the yellow star icon", (3, 1), (1, 0)
    yield "solid star", stars, "click the solid star icon", (3, 1), (1, 0)


def near(p, c, tol):
    return abs(p[0] - c[0]) <= tol and abs(p[1] - c[1]) <= tol



def main() -> None:
    bad = collections.Counter()
    total = 0
    detail = []
    for theme, scale in itertools.product(THEMES, (0.8, 1.0, 1.2, 1.5)):
        for name, painter, phrase, wrong, right in cases():
            rgb, at = board(theme, scale, painter)
            tol = int(16 * scale)
            for jit in ((0, 0), (5, -4), (-6, 3)):
                total += 2
                w = (at[wrong][0] + int(jit[0] * scale), at[wrong][1] + int(jit[1] * scale))
                r = (at[right][0] + int(jit[0] * scale), at[right][1] + int(jit[1] * scale))
                a = L.pick(rgb, w, phrase)
                if not (a.outcome == "moved" and near(a.point, at[right], tol)):
                    bad[(name, "rescue")] += 1
                    detail.append((name, theme, scale, "rescue", a.outcome, a.why, a.candidates))
                b = L.pick(rgb, r, phrase)
                if b.point != r:
                    bad[(name, "broke a right answer")] += 1
                    detail.append((name, theme, scale, "BROKE", b.outcome, b.why, b.candidates))
    print("checks", total, "bad", sum(bad.values()))
    for k, v in sorted(bad.items()):
        print(" ", k, v)
    seen = set()
    for d in detail:
        key = d[:4]
        if key not in seen:
            seen.add(key)
            print("   ", d)


if __name__ == "__main__":
    main()
