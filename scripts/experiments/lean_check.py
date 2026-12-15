# dev-set check behind D32: does the lean setup (8-bit projector, 8-bit kv cache) point at the same things
# as the fat one? both looks the controller does: the focused one on the canvas, and whole-window + second look.
# usage: python scripts/experiments/lean_check.py <model-name> <kv: f16|q8_0>   (repo root, PYTHONPATH=.)
import io, json, sys
from PIL import Image
from pawdive.config import load_config
from pawdive.models.base import ModelRequest
from pawdive.models.llama import LlamaServer, LlamaVisionProvider
from pawdive.runtime import GpuSampler, load_registry, resolve

cfg = load_config()
name, kv = sys.argv[1], sys.argv[2]
D = "artifacts/bakeoff/dataset/"
lab = json.load(open(D + "labels.json", encoding="utf-8"))
shots = {s["id"]: Image.open(D + s["file"]).convert("RGB") for s in lab["shots"]}
CANVAS = json.load(open("artifacts/tmp/canvas_rects.json"))
rt, models = load_registry(); spec = models[name]
gpu = GpuSampler(0.1); idle = gpu.read()[0]
srv = LlamaServer(resolve(rt["exe"]), spec.gguf, spec.mmproj, ctx=cfg.model.ctx, gpu_layers=cfg.model.gpu_layers,
                  image_max_tokens=cfg.model.image_max_tokens, image_min_tokens=cfg.model.image_min_tokens, kv_cache_type=kv)
srv.start()
prov = LlamaVisionProvider(srv, spec.family, name, 30)


def sized(im, tok):
    if im.size[0] * im.size[1] >= tok * 1024 * 0.97:
        return im
    k = (tok * 1024 / (im.size[0] * im.size[1])) ** 0.5
    return im.resize((max(32, round(im.size[0] * k / 32) * 32), max(32, round(im.size[1] * k / 32) * 32)), Image.BICUBIC)


def ground(im, text, tok):
    prov.forget_last_screen()
    s = sized(im, tok)
    b = io.BytesIO(); s.save(b, "PNG", compress_level=1)
    r = prov.infer(ModelRequest(text, b.getvalue(), s.size, "ground", (), 96, prefill=True))
    return ((r.point[0] * im.size[0], r.point[1] * im.size[1]) if r.ok and r.point else None), r.total_ms or 0.0


hit = lambda p, bb: bool(p) and bb[0] <= p[0] < bb[2] and bb[1] <= p[1] < bb[3]
inside = lambda bb, c: bb[0] >= c[0] - 2 and bb[1] >= c[1] - 2 and bb[2] <= c[2] + 2 and bb[3] <= c[3] + 2
res = {"model": name, "kv": kv, "focus": [0, 0], "full2": [0, 0], "focus_miss": [], "full2_miss": []}
tf, t2 = [], []
with gpu:
    for it in lab["items"]:
        im = shots[it["shot"]]; W, H = im.size; c = CANVAS[it["shot"].split("-")[0]]
        if inside(it["bbox"], c):
            box = (max(0, c[0] - 6), max(0, c[1] - 6), min(W, c[2] + 6), min(H, c[3] + 6))
            q, ms = ground(im.crop(box), it["instruction"], cfg.model.focus_tokens)
            ok = hit((q[0] + box[0], q[1] + box[1]) if q else None, it["bbox"])
            res["focus"][0] += ok; res["focus"][1] += 1; tf.append(ms)
            if not ok: res["focus_miss"].append(it["id"])
        p, ms = ground(im, it["instruction"], cfg.model.look_tokens)
        if p:
            cw, ch = W // 2, H // 2
            x0 = min(max(int(p[0] - cw / 2), 0), W - cw); y0 = min(max(int(p[1] - ch / 2), 0), H - ch)
            z, ms2 = ground(im.crop((x0, y0, x0 + cw, y0 + ch)), it["instruction"], cfg.model.look_tokens)
            ms += ms2
            if z: p = (z[0] + x0, z[1] + y0)
        ok = hit(p, it["bbox"])
        res["full2"][0] += ok; res["full2"][1] += 1; t2.append(ms)
        if not ok: res["full2_miss"].append(it["id"])
        gpu.breathe()
p50 = lambda xs: round(sorted(xs)[len(xs) // 2], 1)
res.update(focus_ms_p50=p50(tf), full2_ms_p50=p50(t2), gpu_peak_over_idle_mib=round(gpu.peak_mib() - idle))
prov.close()
print(json.dumps(res))
with open("artifacts/tmp/lean_check.jsonl", "a") as f:
    f.write(json.dumps(res) + "\n")
