# dev-set experiment: if the model only gets shown the bit of the window UIA can't see into (the canvas),
# how few image tokens can it get away with, and is the second look still earning its keep?
# usage: python scripts/experiments/blind_crop.py 1024,576,400,256   (repo root, PYTHONPATH=.)
import io, json, sys
from PIL import Image
from pawdive.config import load_config
from pawdive.models.base import ModelRequest
from pawdive.models.llama import LlamaServer, LlamaVisionProvider
from pawdive.runtime import GpuSampler, load_registry, resolve

cfg = load_config()
D = "artifacts/bakeoff/dataset/"
lab = json.load(open(D + "labels.json", encoding="utf-8"))
shots = {s["id"]: Image.open(D + s["file"]).convert("RGB") for s in lab["shots"]}
# canvas rect per variant in client px, measured off the live fixture (artifacts/tmp/canvas_rects.py)
CANVAS = json.load(open("artifacts/tmp/canvas_rects.json"))
PAD = 6


def inside(bb, c):
    return bb[0] >= c[0] - 2 and bb[1] >= c[1] - 2 and bb[2] <= c[2] + 2 and bb[3] <= c[3] + 2


items = [i for i in lab["items"] if inside(i["bbox"], CANVAS[i["shot"].split("-")[0]])]
rt, models = load_registry()
spec = models[cfg.model.selected]


def png(im):
    b = io.BytesIO(); im.save(b, "PNG", compress_level=1); return b.getvalue()


def hit(pt, bb):
    return bool(pt) and bb[0] <= pt[0] < bb[2] and bb[1] <= pt[1] < bb[3]


def p50(xs):
    xs = sorted(xs); return round(xs[len(xs) // 2], 1) if xs else None


out = []
for mn in [int(x) for x in (sys.argv[1] if len(sys.argv) > 1 else "1024").split(",")]:
    srv = LlamaServer(resolve(rt["exe"]), spec.gguf, spec.mmproj, ctx=cfg.model.ctx, gpu_layers=cfg.model.gpu_layers,
                      image_max_tokens=max(mn, cfg.model.image_max_tokens if mn >= 1024 else mn), image_min_tokens=mn)
    srv.start()
    prov = LlamaVisionProvider(srv, spec.family, cfg.model.selected, 30)
    gpu = GpuSampler(0.2)

    def ground(im, text):
        prov.forget_last_screen()       # no free ride from the last question about the same pixels
        r = prov.infer(ModelRequest(text, png(im), im.size, "ground", (), 96))
        return ((r.point[0] * im.size[0], r.point[1] * im.size[1]) if r.ok and r.point else None), r.total_ms or 0.0, r.prompt_tokens

    res = {"image_min_tokens": mn, "items": len(items), "crop1": 0, "crop2": 0, "full2": 0, "miss_crop1": [], "miss_crop2": []}
    t1, t2, tf, toks = [], [], [], []
    with gpu:
        for it in items:
            im = shots[it["shot"]]; c = CANVAS[it["shot"].split("-")[0]]
            box = (max(0, c[0] - PAD), max(0, c[1] - PAD), min(im.size[0], c[2] + PAD), min(im.size[1], c[3] + PAD))
            crop = im.crop(box)
            q, ms, pt = ground(crop, it["instruction"])
            t1.append(ms); toks.append(pt or 0)
            p = (q[0] + box[0], q[1] + box[1]) if q else None
            h1 = hit(p, it["bbox"]); res["crop1"] += h1
            if not h1:
                res["miss_crop1"].append(it["id"])
            # second look inside the crop, half its size, centred on the first answer
            p2 = p
            if q:
                cw, ch = max(96, crop.size[0] // 2), max(96, crop.size[1] // 2)
                x0 = min(max(int(q[0] - cw / 2), 0), crop.size[0] - cw); y0 = min(max(int(q[1] - ch / 2), 0), crop.size[1] - ch)
                z, ms2, _ = ground(crop.crop((x0, y0, x0 + cw, y0 + ch)), it["instruction"])
                t2.append(ms + ms2)
                if z:
                    p2 = (z[0] + x0 + box[0], z[1] + y0 + box[1])
            h2 = hit(p2, it["bbox"]); res["crop2"] += h2
            if not h2:
                res["miss_crop2"].append(it["id"])
            if mn >= 1024:      # what ships today: whole window, then a zoomed second look
                W, H = im.size
                f, msf, _ = ground(im, it["instruction"])
                pf = f
                if f:
                    cw, ch = W // 2, H // 2
                    x0 = min(max(int(f[0] - cw / 2), 0), W - cw); y0 = min(max(int(f[1] - ch / 2), 0), H - ch)
                    z, msz, _ = ground(im.crop((x0, y0, x0 + cw, y0 + ch)), it["instruction"])
                    msf += msz
                    if z:
                        pf = (z[0] + x0, z[1] + y0)
                tf.append(msf); res["full2"] += hit(pf, it["bbox"])
            gpu.breathe()
    res.update(crop1_ms_p50=p50(t1), crop2_ms_p50=p50(t2), full2_ms_p50=p50(tf), prompt_tokens_p50=p50(toks),
               gpu_peak_mib=gpu.peak_mib() if hasattr(gpu, "peak_mib") else None)
    prov.close()
    print(json.dumps(res), flush=True)
    out.append(res)
json.dump(out, open("artifacts/tmp/blind_crop.json", "w"), indent=1)
