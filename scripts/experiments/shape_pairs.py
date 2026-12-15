# SPDX-License-Identifier: Apache-2.0
"""where the adjective check's "same shape" thresholds come from. thirteen kinds of shape, each drawn alone at
seven sizes (filled and outlined where that makes sense, at two sub-pixel offsets), then every pair is scored the
two ways lookalike.py scores them. twins = same kind, strangers = different kind.

  python scripts/experiments/shape_pairs.py
"""
import collections
import itertools
import math
import sys

import numpy as np
from PIL import Image, ImageDraw

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
import lookalike_sweep as S  # noqa: E402
from pawdive.perception import lookalike as L  # noqa: E402

SS = 4
TILE, INK = (38, 34, 46), (241, 238, 245)


def draw(kind, size, outline=False, tile=TILE, ink=INK, off=(0.0, 0.0)):
    n = 120
    im = Image.new("RGB", (n * SS, n * SS), tile)
    d = ImageDraw.Draw(im)
    c = ((n / 2 + off[0]) * SS, (n / 2 + off[1]) * SS)
    s = size / 2 * SS
    w = max(SS, int(round(2 * SS * size / 40)))
    if kind == "star":
        S.star(d, c, s, fill=None if outline else ink, outline=ink, w=w)
    elif kind == "moon":
        S.crescent(im, d, c, s, tile, fill=None if outline else ink, outline=ink, w=w)
    elif kind == "heart":
        S.heart(d, c, s, ink)
    elif kind == "bell":
        S.bell(d, c, s * 0.9, ink)
    elif kind == "paw":
        S.paw(d, c, s, ink)
    elif kind == "circle":
        d.ellipse((c[0] - s, c[1] - s, c[0] + s, c[1] + s), fill=None if outline else ink, outline=ink, width=w)
    elif kind == "square":
        d.rectangle((c[0] - s, c[1] - s, c[0] + s, c[1] + s), fill=None if outline else ink, outline=ink, width=w)
    elif kind == "round_square":
        d.rounded_rectangle((c[0] - s, c[1] - s, c[0] + s, c[1] + s), s * 0.35, fill=None if outline else ink, outline=ink, width=w)
    elif kind == "triangle":
        d.polygon([(c[0], c[1] - s), (c[0] + s, c[1] + s * 0.8), (c[0] - s, c[1] + s * 0.8)], fill=ink)
    elif kind == "diamond":
        d.polygon([(c[0], c[1] - s), (c[0] + s, c[1]), (c[0], c[1] + s), (c[0] - s, c[1])], fill=ink)
    elif kind == "drop":
        d.ellipse((c[0] - s * 0.7, c[1] - s * 0.3, c[0] + s * 0.7, c[1] + s), fill=ink)
        d.polygon([(c[0], c[1] - s), (c[0] + s * 0.62, c[1] + s * 0.1), (c[0] - s * 0.62, c[1] + s * 0.1)], fill=ink)
    elif kind == "folder":
        d.rectangle((c[0] - s, c[1] - s * 0.5, c[0] + s, c[1] + s * 0.7), fill=ink)
        d.rectangle((c[0] - s, c[1] - s * 0.75, c[0] - s * 0.2, c[1] - s * 0.5), fill=ink)
    elif kind == "cloud":
        for dx, dy, r in ((-0.5, 0.2, 0.5), (0.0, -0.15, 0.6), (0.5, 0.2, 0.5)):
            d.ellipse((c[0] + (dx - r) * s, c[1] + (dy - r) * s, c[0] + (dx + r) * s, c[1] + (dy + r) * s), fill=ink)
        d.rectangle((c[0] - s * 0.5, c[1] + s * 0.2, c[0] + s * 0.5, c[1] + s * 0.7), fill=ink)
    return np.asarray(im.resize((n, n), Image.LANCZOS))


KINDS = ["star", "moon", "heart", "bell", "paw", "circle", "square", "round_square", "triangle", "diamond", "drop", "folder", "cloud"]
OUTLINED = {"star", "moon", "circle", "square", "round_square"}
SIZES = [16, 20, 24, 30, 38, 48, 60]


def blob_of(rgb):
    bg = L._background(rgb, 60, 60)
    bl = L._blobs(rgb, bg)
    if not bl:
        return None
    return max(bl, key=lambda b: b.w * b.h)


def build():
    out = []
    for kind in KINDS:
        for size in SIZES:
            for outline in ((False, True) if kind in OUTLINED else (False,)):
                for off in ((0.0, 0.0), (0.4, 0.3)):
                    rgb = draw(kind, size, outline, off=off)
                    b = blob_of(rgb)
                    if b is not None:
                        out.append((kind, size, outline, rgb, b))
    return out


FAMILY = {"round_square": "square", "folder": "square"}     # a square, a rounded square and a folder are all boxes


def main() -> None:
    items = [(FAMILY.get(k, k), s, o, r, b) for k, s, o, r, b in build()]
    same, diff = [], []
    for (k1, s1, o1, _, b1), (k2, s2, o2, _, b2) in itertools.combinations(items, 2):
        if max(s1, s2) / min(s1, s2) > 3.4:
            continue
        squeezed = L._same_shape(b1, b2)
        if k1 == k2 and squeezed == 0:
            continue            # same family, different proportions (folder vs square): never comparable, not a miss
        row = (squeezed, L._redrawn(b1, b2) if squeezed >= L.WORTH_REDRAWING else 0.0, L._dead_ringer(b1, b2, squeezed), k1, s1, k2, s2)
        (same if k1 == k2 else diff).append(row)
    kept, false = sum(1 for x in same if x[2]), [x for x in diff if x[2]]
    print(f"{len(same)} twin pairs, {len(diff)} stranger pairs")
    print(f"twins that pass: {kept}/{len(same)} ({kept / len(same):.1%})")
    print(f"strangers that pass: {len(false)}", collections.Counter(tuple(sorted((x[3], x[5]))) for x in false).most_common(5))
    print(f"strangers, best squeezed score {max(x[0] for x in diff):.3f}, best redrawn score {max(x[1] for x in diff):.3f}")
    print("twins that don't pass, by (kind, smaller size):", collections.Counter((x[3], min(x[4], x[6])) for x in same if not x[2]).most_common(8))


if __name__ == "__main__":
    main()
