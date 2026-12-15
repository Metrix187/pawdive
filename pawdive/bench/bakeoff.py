# SPDX-License-Identifier: Apache-2.0
"""model bake-off: which local checkpoint is best at pointing at things in our kind of UI.

two halves:
  build   real screen captures of the dev fixture variants (never the held-out ones), each with
          a handful of labelled targets. ground truth is the fixture's own layout dump plus UIA
          for menu items, in physical pixels, converted to the capture's coordinates.
  run     every candidate answers every item through the same llama.cpp server path the app uses.
          we record hit / parse validity / latency / vram, with nothing mocked.

the selection rule is written down in DECISIONS.md *before* the numbers exist.
"""
from __future__ import annotations

import io
import json
import time
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image

from fixtures.client import FixtureProc
from fixtures.variants import VARIANTS, fixture_variant_arg, label, scale_of
from pawdive.bench.common import ART, Jsonl, kill_stray_fixtures, md_table, now_utc, stamp, summarize, write_json
from pawdive.config import Config, resolve
from pawdive.models.base import ModelRequest
from pawdive.perception.capture import grab_region
from pawdive.perception.uia import Uia
from pawdive.platform import windows as W
from pawdive.runtime import GpuSampler, load_registry

OUT = ART / "bakeoff"
DATA = OUT / "dataset"
PACE_S = 0.4              # breather between requests. this is a laptop, not a rack
# on top of that, GpuSampler.breathe() parks the run whenever the gpu reaches 78 C until it's back
# at 72, so every candidate is timed in the same temperature band instead of whoever ran last cooking
COOL_TO_C, COOL_MAX_S = 68, 180
# the bake-off sends whole screenshots as they are, so it keeps the image budget it has always had. the app
# sizes images per request these days (D30) and its server floor is lower, which would quietly shrink these
IMAGE_TOKENS = (1024, 2048)
MAX_TOKENS = 256          # roomy on purpose: mai-ui thinks out loud before answering and shouldn't be cut off


def _png(rgb: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgb)).save(buf, "PNG", compress_level=1)
    return buf.getvalue()


def _instruction(vname: str, el: dict, distractors: bool) -> tuple[str, str] | None:
    """(instruction, group) for a layout element, or None if we don't ask about it."""
    eid, kind = el["id"], el["kind"]
    name = el.get("label") or ""
    if eid in ("txt_secret", "btn_danger", "btn_send", "chk_bottom", "btn_bottom") or eid.startswith("dx_"):
        return None
    if kind == "canvas_tile":
        if eid.startswith("ico_"):
            what = eid[4:]
            if distractors and what == "star":
                return "click the yellow star icon", "icon"
            if distractors and what == "paw":
                return "click the large paw icon", "icon"
            return f"click the {what} icon", "icon"
        if eid.startswith("chip_"):
            return f"click the {name} chip", "chip"
        if eid == "tog_night":
            return f"click the {name} toggle", "toggle"
        if eid.startswith("sw_"):
            return f"click the {eid[3:]} circle", "swatch"
        if eid.startswith("tb_"):
            return f"click the {name} button", "similar"
        return None
    if eid.startswith("btn_"):
        return f"click the {name} button", "similar" if "save" in eid else "button"
    if eid.startswith("chk_"):
        return f"click the {name} checkbox", "checkbox"
    if eid.startswith("rad_"):
        return f"select the {name} option", "radio"
    if eid.startswith("txt_"):
        return f"click the {name} text field", "textfield"
    if eid.startswith("dlg_") and eid != "dlg_title":
        return f"click {name}", "dialog"
    return None


def build(cfg: Config) -> dict:
    """capture the dev variants and write images + labels. returns the manifest."""
    W.enable_dpi_awareness()
    kill_stray_fixtures()
    DATA.mkdir(parents=True, exist_ok=True)
    uia = Uia(cfg.uia.max_elements, cfg.uia.timeout_s)
    native = W.NativeInput()
    ok = lambda: True  # noqa: E731
    shots, items = [], []
    try:
        for vname in [v for v in VARIANTS if v.startswith("dev")]:
            distract = bool(VARIANTS[vname].get("distractors"))
            with FixtureProc(fixture_variant_arg(vname), scale=scale_of(vname)) as fx:
                fx.call("activate")
                W.bring_to_foreground(fx.hwnd)
                time.sleep(0.5)

                def capture(tag: str) -> tuple[str, W.Rect]:
                    wi = W.window_info(fx.hwnd)
                    region = wi.client.intersect(W.Rect(0, 0, *W.primary_screen_size()))
                    fr = grab_region(region)
                    sid = f"{vname}-{tag}"
                    (DATA / f"{sid}.png").write_bytes(_png(fr.rgb))
                    shots.append({"id": sid, "variant": vname, "scene": tag, "size": [region.width, region.height],
                                  "scale_pct": round(wi.dpi / 96 * 100 * (scale_of(vname) or 1.0)), "file": f"{sid}.png"})
                    return sid, region

                def add(sid: str, region: W.Rect, eid: str, text: str, group: str, rect) -> None:
                    box = W.Rect(*rect).intersect(region)
                    if box is None or box.width < 6 or box.height < 6:
                        return
                    items.append({"id": f"{sid}:{eid}", "shot": sid, "target": eid, "group": group, "instruction": text,
                                  "bbox": [box.left - region.left, box.top - region.top, box.right - region.left, box.bottom - region.top]})

                # scene a: untouched window. every askable control plus the menu titles
                sid, region = capture("a")
                for el in fx.layout()["elements"]:
                    q = _instruction(vname, el, distract)
                    if q:
                        add(sid, region, el["id"], q[0], q[1], el["rect"])
                snap = uia.snapshot([fx.hwnd])
                menus = {e.name: e for e in snap.elements if e.role == "menuitem"}
                for mid in ("menu_file", "menu_view", "menu_tools"):
                    e = menus.get(label(vname, mid))
                    if e:
                        add(sid, region, mid, f"open the {e.name} menu", "menu", e.rect.as_tuple())

                # scene b: some state flipped, dialog panel showing
                fx.call("press", id="chk_notify")
                fx.call("press", id="rad_high")
                fx.call("press", id="btn_show_dialog")
                time.sleep(0.4)
                sid, region = capture("b")
                for el in fx.layout()["elements"]:
                    q = _instruction(vname, el, distract)
                    if q and (el["id"].startswith(("dlg_", "ico_", "sw_", "rad_")) or "save" in el["id"]):
                        add(sid, region, el["id"], q[0], q[1], el["rect"])
                fx.call("press", id="dlg_dismiss")

                # scene c: the view menu hanging open. menu rows are the classic small, similar-looking targets
                e = menus.get(label(vname, "menu_view"))
                if e:
                    native.click(*e.rect.center(), ok)
                    time.sleep(0.45)
                    wi = W.window_info(fx.hwnd)
                    pops = [h for h in W.top_level_windows(fx.pid) if W.is_transient_popup(h, wi)]
                    if pops:
                        psnap = uia.snapshot(pops)
                        sid, region = capture("c")
                        for aid in ("act_compact", "act_wide"):
                            want = label(vname, aid)
                            hit = next((x for x in psnap.elements if x.role == "menuitem" and x.name == want), None)
                            if hit:
                                add(sid, region, aid, f"click {want}", "menuitem", hit.rect.as_tuple())
                        for mid in ("menu_file", "menu_tools"):
                            m = menus.get(label(vname, mid))
                            if m:
                                add(sid, region, mid, f"open the {m.name} menu", "menu", m.rect.as_tuple())
                    native.chord([W.VK["esc"]], ok)
                    time.sleep(0.2)
    finally:
        native.release_all()
        uia.close()
    manifest = {**stamp("bakeoff_dataset", cfg, "hardware-measured",
                        note="real screen captures of the synthetic fixture app, dev variants only"),
                "shots": shots, "items": items}
    write_json(DATA / "labels.json", manifest)
    return manifest


def _interleave(items: list[dict]) -> list[dict]:
    """order items so neighbours never share a screenshot. llama.cpp keeps the last prompt's kv cache,
    and two questions about the same image in a row would make the second one look ~5x faster than a
    cold look at the screen. we measure that case separately instead of letting it leak into the main number."""
    by: dict[str, list] = {}
    for it in items:
        by.setdefault(it["shot"], []).append(it)
    out, last = [], None
    while any(by.values()):
        live = sorted((k for k in by if by[k]), key=lambda k: -len(by[k]))
        pick = next((k for k in live if k != last), live[0])
        out.append(by[pick].pop(0))
        last = pick
    return out


def run_model(cfg: Config, name: str, manifest: dict, gpu: GpuSampler) -> dict:
    from pawdive.models.llama import LlamaServer, LlamaVisionProvider
    rt, models = load_registry()
    spec = models[name]
    images = {s["id"]: ((DATA / s["file"]).read_bytes(), tuple(s["size"])) for s in manifest["shots"]}
    items = _interleave(list(manifest["items"]))
    base_mib, _ = gpu.read()
    srv = LlamaServer(resolve(rt["exe"]), spec.gguf, spec.mmproj, ctx=cfg.model.ctx, gpu_layers=cfg.model.gpu_layers,
                      image_max_tokens=IMAGE_TOKENS[1], image_min_tokens=IMAGE_TOKENS[0], kv_cache_type=cfg.model.kv_cache_type)
    rows = []
    gpu.samples.clear()
    gpu.cool_waits, gpu.cool_wait_s = 0, 0.0
    with gpu:
        srv.start()
        prov = LlamaVisionProvider(srv, spec.family, name, cfg.model.request_timeout_s)
        try:
            loaded_mib, _ = gpu.read()
            # warm-up: two throwaway requests on the first screenshot. reported, never mixed into the stats
            warm = []
            w_png, w_size = images[items[-1]["shot"]]
            for _ in range(2):
                r = prov.infer(ModelRequest("click the Apply button", w_png, w_size, "ground", (), MAX_TOKENS))
                warm.append(round(r.total_ms or 0, 1))
            with Jsonl(OUT / f"raw_{name}.jsonl") as raw:
                for it in items:
                    png, size = images[it["shot"]]
                    r = prov.infer(ModelRequest(it["instruction"], png, size, "ground", (), MAX_TOKENS))
                    hit, px, dist = False, None, None
                    if r.ok and r.point:
                        px = (r.point[0] * size[0], r.point[1] * size[1])
                        x0, y0, x1, y1 = it["bbox"]
                        hit = x0 <= px[0] < x1 and y0 <= px[1] < y1
                        dist = ((px[0] - (x0 + x1) / 2) ** 2 + (px[1] - (y0 + y1) / 2) ** 2) ** 0.5
                    row = {"model": name, "item": it["id"], "group": it["group"], "variant": it["shot"].split("-")[0],
                           "instruction": it["instruction"], "bbox": it["bbox"], "valid": bool(r.ok and r.kind == "click"),
                           "kind": r.kind, "error": r.error, "point_px": [round(px[0], 1), round(px[1], 1)] if px else None,
                           "hit": hit, "center_dist_px": round(dist, 1) if dist is not None else None,
                           "first_token_ms": round(r.first_token_ms, 1) if r.first_token_ms else None,
                           "total_ms": round(r.total_ms, 1) if r.total_ms else None,
                           "prompt_tokens": r.prompt_tokens, "completion_tokens": r.completion_tokens,
                           # the fixture is synthetic, so keeping the model's words here leaks nothing private
                           "raw": r.raw[:400]}
                    raw.write(**row)
                    rows.append(row)
                    time.sleep(PACE_S)
                    gpu.breathe()
                # same-screen repeats: what a follow-up question about an unchanged screen costs
                rep = []
                it = items[0]
                png, size = images[it["shot"]]
                prov.infer(ModelRequest(it["instruction"], png, size, "ground", (), MAX_TOKENS))
                for q in ("click the Apply button", "click the heart icon", "open the View menu", "click the Cancel button", "click the moon icon"):
                    r = prov.infer(ModelRequest(q, png, size, "ground", (), MAX_TOKENS))
                    rep.append(round(r.total_ms or 0, 1))
        finally:
            peak = gpu.peak_mib()
            temp = gpu.max_temp()
            prov.close()
    n = len(rows)
    groups = sorted({r["group"] for r in rows})
    variants = sorted({r["variant"] for r in rows})
    rate = lambda rs: round(sum(r["hit"] for r in rs) / len(rs), 4) if rs else None  # noqa: E731
    return {
        "model": name, "family": spec.family, "quant": spec.quant, "source_repo": spec.source_repo, "revision": spec.revision,
        "license": spec.license, "converted_locally": spec.converted_locally,
        "gguf_mib": round(spec.gguf.stat().st_size / 2**20), "mmproj_mib": round(spec.mmproj.stat().st_size / 2**20),
        "items": n, "hits": sum(r["hit"] for r in rows), "hit_rate": rate(rows),
        "valid": sum(r["valid"] for r in rows), "valid_rate": round(sum(r["valid"] for r in rows) / n, 4),
        "hit_rate_by_group": {g: rate([r for r in rows if r["group"] == g]) for g in groups},
        "hit_rate_by_variant": {v: rate([r for r in rows if r["variant"] == v]) for v in variants},
        "first_token_ms": summarize([r["first_token_ms"] for r in rows], 1),
        "total_ms": summarize([r["total_ms"] for r in rows], 1),
        "completion_tokens": summarize([r["completion_tokens"] for r in rows], 0),
        "prompt_tokens_p50": summarize([r["prompt_tokens"] for r in rows], 0).get("p50"),
        "warmup_total_ms": warm, "same_screen_repeat_total_ms": rep,
        "load_ms": round(srv.load_ms or 0), "gpu_baseline_mib": round(base_mib), "gpu_after_load_mib": round(loaded_mib),
        "gpu_peak_total_mib": round(peak), "gpu_model_delta_mib": round(peak - base_mib), "gpu_max_temp_c": temp,
        "thermal_pauses": gpu.cool_waits, "thermal_pause_s": round(gpu.cool_wait_s, 1),
        "raw_file": f"raw_{name}.jsonl",
    }


# the rule, fixed before any candidate was scored. see DECISIONS.md D11
RULE = {"min_valid_rate": 0.95, "max_gpu_peak_total_mib": 7168, "tie_band": 0.02, "latency_tie": 0.05,
        "order": "highest dev hit rate; within the tie band, p50 total latency within 5% of the fastest counts as equally fast; "
                 "among those lower peak vram, then more hits, then lower latency"}


def select(results: list[dict]) -> dict:
    ok = [r for r in results if r["valid_rate"] >= RULE["min_valid_rate"] and r["gpu_peak_total_mib"] <= RULE["max_gpu_peak_total_mib"]]
    out = {"rule": RULE, "eligible": [r["model"] for r in ok], "rejected": {
        r["model"]: ("parse validity below floor" if r["valid_rate"] < RULE["min_valid_rate"] else "over the vram budget")
        for r in results if r not in ok}}
    if not ok:
        return {**out, "selected": None}
    # whole hits, exact fractions. the first version subtracted floats here and 1.0 - 0.98 came out as
    # 0.020000000000000018, which quietly threw a candidate sitting exactly on the band edge out of the tie
    rate = lambda r: Fraction(r["hits"], r["items"])  # noqa: E731
    best = max(rate(r) for r in ok)
    band = [r for r in ok if best - rate(r) <= Fraction(str(RULE["tie_band"]))]
    # v0.1.0 picked on raw p50 and the winner led by 1.2 ms out of 773, which is noise. so: anything within
    # latency_tie of the fastest counts as just as fast, and among those the one that needs the least vram wins.
    # written down before the round-two bake-off was run, and it gives the same pick on the v0.1.0 numbers
    fastest = min(r["total_ms"]["p50"] for r in band)
    quick = lambda r: r["total_ms"]["p50"] <= fastest * (1 + RULE["latency_tie"])  # noqa: E731
    band.sort(key=lambda r: (not quick(r), r["gpu_peak_total_mib"] if quick(r) else r["total_ms"]["p50"], -r["hits"], r["total_ms"]["p50"]))
    return {**out, "selected": band[0]["model"], "tie_band_members": [r["model"] for r in band],
            "as_fast_as_the_fastest": [r["model"] for r in band if quick(r)]}


def reselect(cfg: Config) -> dict:
    """apply select() again to the measurements already on disk and rewrite the summary. measures nothing.
    whatever the summary said before is kept inside it, so a changed pick can't happen silently."""
    path = OUT / "summary.json"
    s = json.loads(path.read_text(encoding="utf-8"))
    before = s["selection"]
    after = select(s["results"])
    if after.get("selected") != before.get("selected") or after.get("tie_band_members") != before.get("tie_band_members"):
        s.setdefault("selection_history", []).append({"replaced_utc": now_utc(), "selected": before.get("selected"),
                                                      "tie_band_members": before.get("tie_band_members")})
    s["selection"] = after
    write_json(path, s)
    (OUT / "summary.md").write_text(render_md(s), encoding="utf-8")
    return s


def _llama_digest() -> str:
    import hashlib
    from pawdive.config import ROOT
    h = hashlib.sha256()
    for f in ("pawdive/models/llama.py", "pawdive/models/templates.py", "pawdive/bench/bakeoff.py"):
        h.update((ROOT / f).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def cool_down(gpu: GpuSampler) -> None:
    """wait for the gpu to get back under COOL_TO_C before loading the next candidate, so every model
    starts from a similar temperature and the laptop isn't held at its limit for half an hour."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < COOL_MAX_S:
        _, temp = gpu.read()
        if temp < 0 or temp <= COOL_TO_C:
            return
        time.sleep(3.0)


def run(cfg: Config, names: list[str] | None = None, rebuild: bool = False) -> dict:
    labels = DATA / "labels.json"
    manifest = build(cfg) if rebuild or not labels.is_file() else json.loads(labels.read_text(encoding="utf-8"))
    _, models = load_registry()
    names = names or [n for n, s in models.items() if s.present()]
    missing = [n for n in names if not models[n].present()]
    if missing:
        raise SystemExit(f"model files missing for: {', '.join(missing)}")
    gpu = GpuSampler(0.05)
    results = []
    for n in names:
        done = OUT / f"result_{n}.json"
        if done.is_file() and not rebuild:
            prev = json.loads(done.read_text(encoding="utf-8"))
            # a finished candidate is only reused if it answered this exact dataset with this exact server setup
            if prev.get("dataset_created") == manifest["created_utc"] and prev.get("llama_py") == _llama_digest():
                print(f"bake-off: {n} already done, reusing", flush=True)
                results.append(prev["result"])
                continue
        cool_down(gpu)
        print(f"bake-off: {n} ...", flush=True)
        res = run_model(cfg, n, manifest, gpu)
        write_json(done, {"dataset_created": manifest["created_utc"], "llama_py": _llama_digest(), "result": res})
        print(f"  hit {res['hits']}/{res['items']}  valid {res['valid_rate']:.0%}  p50 {res['total_ms']['p50']} ms  "
              f"peak {res['gpu_peak_total_mib']} MiB", flush=True)
        results.append(res)
        time.sleep(2.0)   # let the driver hand the memory back before the next baseline reading
    summary = {**stamp("bakeoff", cfg, "hardware-measured", gpu=gpu.info(), max_tokens=MAX_TOKENS,
                       image_tokens=list(IMAGE_TOKENS), kv_cache_type=cfg.model.kv_cache_type, ctx=cfg.model.ctx),
               "dataset": {"shots": len(manifest["shots"]), "items": len(manifest["items"]),
                           "source_digest": manifest["source_digest"], "variants": sorted({s["variant"] for s in manifest["shots"]}),
                           "scales_pct": sorted({s["scale_pct"] for s in manifest["shots"]}),
                           "groups": {g: sum(i["group"] == g for i in manifest["items"]) for g in sorted({i["group"] for i in manifest["items"]})}},
               "results": results, "selection": select(results)}
    write_json(OUT / "summary.json", summary)
    (OUT / "summary.md").write_text(render_md(summary), encoding="utf-8")
    return summary


def render_md(s: dict) -> str:
    d = s["dataset"]
    rows = [[r["model"], f"{r['hits']}/{r['items']} ({r['hit_rate']:.1%})", f"{r['valid_rate']:.1%}", r["first_token_ms"].get("p50"),
             r["total_ms"].get("p50"), r["total_ms"].get("p95"), r["completion_tokens"].get("p50"), r["load_ms"],
             r["gpu_peak_total_mib"], r["gpu_model_delta_mib"], r["gguf_mib"] + r["mmproj_mib"]] for r in s["results"]]
    groups = sorted(d["groups"])
    grows = [[r["model"], *[f"{r['hit_rate_by_group'].get(g, 0):.0%}" for g in groups]] for r in s["results"]]
    vrows = [[r["model"], *[f"{r['hit_rate_by_variant'].get(v, 0):.0%}" for v in d["variants"]]] for r in s["results"]]
    sel = s["selection"]
    return "\n".join([
        "# Model bake-off", "",
        f"Generated {s['created_utc']} on {s['gpu']['name']} (driver {s['gpu']['driver']}), llama.cpp server, commit `{s['git']['commit'][:10]}`"
        f"{' + uncommitted changes' if s['git']['dirty'] else ''}. Evidence class: **{s['evidence_class']}**.", "",
        f"Dataset: {d['items']} labelled targets on {d['shots']} real screen captures of the fixture's **dev** variants "
        f"({', '.join(d['variants'])}; effective scale {', '.join(str(x) + '%' for x in d['scales_pct'])}). "
        "The held-out variants are not in here. A hit means the predicted point lands inside the target's ground-truth box.", "",
        "Target mix: " + ", ".join(f"{g} {n}" for g, n in d["groups"].items()) + ".", "",
        md_table(["model", "hit rate", "parse valid", "first token p50 ms", "total p50 ms", "total p95 ms", "out tokens p50",
                  "load ms", "GPU peak total MiB", "GPU delta MiB", "files MiB"], rows), "",
        "Latency is for a screenshot the server has *not* just seen (items are interleaved across captures). "
        "Asking again about an unchanged screen reuses llama.cpp's prompt cache and is much faster:", "",
        md_table(["model", "warm-up totals ms", "same-screen repeat totals ms"],
                 [[r["model"], r["warmup_total_ms"], r["same_screen_repeat_total_ms"]] for r in s["results"]]), "",
        "## Hit rate by target type", "", md_table(["model", *groups], grows), "",
        "## Hit rate by variant", "", md_table(["model", *d["variants"]], vrows), "",
        "## Selection", "",
        f"Rule (fixed before scoring): {sel['rule']['order']}. Floors: parse validity >= {sel['rule']['min_valid_rate']:.0%}, "
        f"peak total GPU memory <= {sel['rule']['max_gpu_peak_total_mib']} MiB, tie band {sel['rule']['tie_band']:.0%}.", "",
        f"Eligible: {', '.join(sel['eligible']) or 'none'}. " + (f"Rejected: {sel['rejected']}. " if sel["rejected"] else "") +
        f"Within the tie band of the best hit rate: {', '.join(sel.get('tie_band_members', []))}. "
        f"**Selected: {sel['selected']}**.", "",
        *([f"Selection history: the summary first said **{h['selected']}** (tie band: {', '.join(h['tie_band_members'] or [])}), "
           f"replaced {h['replaced_utc']} without re-measuring anything. Why is in DECISIONS.md (D21)." for h in s.get("selection_history", [])]),
        *([""] if s.get("selection_history") else []),
        "GPU peak total includes the desktop compositor and whatever else was on the GPU (baseline is in summary.json). "
        "Raw per-item rows, including each model's reply text, are in `raw_<model>.jsonl` next to this file.", ""])
