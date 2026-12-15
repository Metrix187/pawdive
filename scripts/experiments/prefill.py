# dev-set experiment: the grounding answer is ~30 tokens of boilerplate around two numbers. if we write the
# boilerplate for the model and let it fill in the numbers, how much time comes back, and do the numbers change?
# usage: python scripts/experiments/prefill.py [tokens]   (repo root, PYTHONPATH=.)
import base64, http.client, io, json, re, sys, time
from PIL import Image
from pawdive.config import load_config
from pawdive.models.base import ModelRequest
from pawdive.models.llama import LlamaServer, LlamaVisionProvider
from pawdive.models.templates import build_messages
from pawdive.runtime import load_registry, resolve

cfg = load_config()
D = "artifacts/bakeoff/dataset/"
lab = json.load(open(D + "labels.json", encoding="utf-8"))
shots = {s["id"]: Image.open(D + s["file"]).convert("RGB") for s in lab["shots"]}
CANVAS = json.load(open("artifacts/tmp/canvas_rects.json"))
TOK = int(sys.argv[1]) if len(sys.argv) > 1 else 576
inside = lambda bb, c: bb[0] >= c[0] - 2 and bb[1] >= c[1] - 2 and bb[2] <= c[2] + 2 and bb[3] <= c[3] + 2
items = [i for i in lab["items"] if inside(i["bbox"], CANVAS[i["shot"].split("-")[0]])]
rt, models = load_registry(); spec = models[cfg.model.selected]
srv = LlamaServer(resolve(rt["exe"]), spec.gguf, spec.mmproj, ctx=cfg.model.ctx, gpu_layers=cfg.model.gpu_layers,
                  image_max_tokens=2048, image_min_tokens=64)
srv.start()
prov = LlamaVisionProvider(srv, spec.family, cfg.model.selected, 30)
HEAD = '<tool_call>\n{"name": "computer_use", "arguments": {"action": "left_click", "coordinate": ['


def sized(im):
    k = (TOK * 1024 / (im.size[0] * im.size[1])) ** 0.5
    w, h = max(32, round(im.size[0] * k / 32) * 32), max(32, round(im.size[1] * k / 32) * 32)
    return im.resize((w, h), Image.BICUBIC)


def png(im):
    b = io.BytesIO(); im.save(b, "PNG", compress_level=1); return b.getvalue()


def ask(im, text, prefill):
    prov.forget_last_screen()
    req = ModelRequest(text, png(im), im.size, "ground", (), 96)
    msgs = build_messages(spec.family, req)
    body = {"messages": msgs, "temperature": 0.0, "max_tokens": 96, "seed": 42, "cache_prompt": True}
    if prefill:
        body["messages"] = msgs + [{"role": "assistant", "content": HEAD}]
        body.update(max_tokens=14, stop=["]"])
    t = time.perf_counter()
    c = http.client.HTTPConnection(srv.host, srv.port, timeout=30)
    c.request("POST", "/v1/chat/completions", body=json.dumps(body).encode(),
              headers={"Content-Type": "application/json", "Authorization": f"Bearer {srv.api_key}"})
    r = c.getresponse(); raw = r.read(); c.close()
    ms = (time.perf_counter() - t) * 1000
    if r.status != 200:
        return None, ms, raw[:200].decode("utf-8", "replace"), None
    j = json.loads(raw)
    out = j["choices"][0]["message"]["content"]
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", out if prefill else out.split("coordinate")[-1])
    pt = (float(m[1]) / 1000 * im.size[0], float(m[2]) / 1000 * im.size[1]) if m else None
    return pt, ms, out, j.get("usage")


res = {False: [0, []], True: [0, []]}
same = 0
for n, it in enumerate(items):
    full = shots[it["shot"]]; c = CANVAS[it["shot"].split("-")[0]]
    box = (max(0, c[0] - 6), max(0, c[1] - 6), min(full.size[0], c[2] + 6), min(full.size[1], c[3] + 6))
    crop = full.crop(box); im = sized(crop); k = crop.size[0] / im.size[0], crop.size[1] / im.size[1]
    got = {}
    for pre in (False, True):
        pt, ms, out, usage = ask(im, it["instruction"], pre)
        if n == 0:
            print("prefill" if pre else "plain", repr(out)[:160], usage, round(ms))
        p = (pt[0] * k[0] + box[0], pt[1] * k[1] + box[1]) if pt else None
        bb = it["bbox"]
        res[pre][0] += bool(p) and bb[0] <= p[0] < bb[2] and bb[1] <= p[1] < bb[3]
        res[pre][1].append(ms); got[pre] = p
    same += bool(got[False] and got[True]) and abs(got[False][0] - got[True][0]) < 3 and abs(got[False][1] - got[True][1]) < 3
prov.close()
p50 = lambda xs: round(sorted(xs)[len(xs) // 2], 1)
print(json.dumps({"tokens": TOK, "items": len(items), "plain_hits": res[False][0], "plain_ms_p50": p50(res[False][1]),
                  "prefill_hits": res[True][0], "prefill_ms_p50": p50(res[True][1]), "same_point": same}))
