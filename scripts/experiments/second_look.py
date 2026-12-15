# dev-set experiment behind D22: does a second, zoomed-in look fix the look-alike misses without breaking the rest?
# usage: python scripts/experiments/second_look.py [shot-filter] [crop-fraction]   (run from the repo root, PYTHONPATH=.)
import io, json, sys, time
from PIL import Image
from pawdive.config import load_config
from pawdive.models.base import ModelRequest
from pawdive.runtime import GpuSampler, build_provider

cfg = load_config()
D = "artifacts/bakeoff/dataset/"
lab = json.load(open(D + "labels.json", encoding="utf-8"))
shots = {s["id"]: Image.open(D + s["file"]).convert("RGB") for s in lab["shots"]}
only = sys.argv[1] if len(sys.argv) > 1 else ""
items = [i for i in lab["items"] if only in i["shot"]]
FRAC = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
gpu = GpuSampler(0.2)
prov = build_provider(cfg)

def png(im):
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()

def ground(im, text):
    r = prov.infer(ModelRequest(text, png(im), im.size, "ground", (), 256))
    return (r.point[0] * im.size[0], r.point[1] * im.size[1]) if r.ok and r.point else None, r.total_ms

def hit(pt, bb):
    return bool(pt) and bb[0] <= pt[0] < bb[2] and bb[1] <= pt[1] < bb[3]

one = two = 0; fixed = []; broke = []; ms2 = []
with gpu:
    for n, it in enumerate(items):
        im = shots[it["shot"]]; W, H = im.size
        p1, _ = ground(im, it["instruction"])
        h1 = hit(p1, it["bbox"])
        p2 = None
        if p1:
            cw, ch = int(W * FRAC), int(H * FRAC)
            x0 = min(max(int(p1[0] - cw / 2), 0), W - cw); y0 = min(max(int(p1[1] - ch / 2), 0), H - ch)
            q, t = ground(im.crop((x0, y0, x0 + cw, y0 + ch)), it["instruction"])
            ms2.append(t or 0)
            p2 = (q[0] + x0, q[1] + y0) if q else None
        h2 = hit(p2, it["bbox"])
        one += h1; two += h2
        if h2 and not h1: fixed.append(it["id"])
        if h1 and not h2: broke.append((it["id"], it["instruction"]))
        gpu.breathe()
prov.close()
ms2.sort()
print(json.dumps({"items": len(items), "crop_frac": FRAC, "one_pass_hits": one, "two_pass_hits": two, "fixed": fixed, "broke": broke,
                  "second_pass_ms_p50": ms2[len(ms2) // 2] if ms2 else None}, indent=1))
