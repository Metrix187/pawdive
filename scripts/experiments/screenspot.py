# SPDX-License-Identifier: Apache-2.0
"""ScreenSpot-v2: screenshots nobody here made, for PawDive and for Dexter-1. rules in DECISIONS D43.

  python scripts/experiments/screenspot.py pawdive
  python scripts/experiments/screenspot.py dexter
  python scripts/experiments/screenspot.py report

pawdive: the controller's own planning code (reader, model look, second look, adjective check) on a
world whose frame is the screenshot. nothing is dispatched. next to it, the model alone with one look.
dexter: its own server and session code driving a pretend desk (rivals/dexter/still_worker.py).

the pictures live in runtime/bench/screenspot_v2/ (ignored, fetch them yourself, see D43). what gets
written here is points and scores, not pictures. rows are flushed as they come, and a rerun picks up
where the last one stopped: every item still gets answered exactly once.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pawdive.bench.common import ART, md_table, stamp, summarize, write_json  # noqa: E402
from pawdive.config import load_config  # noqa: E402
from pawdive.runtime import GpuSampler  # noqa: E402

DATA = ROOT / "runtime" / "bench" / "screenspot_v2"
OUT = ART / "screenspot"
PARTS = ("desktop", "web", "mobile")
REVISION = "5efbb1f1b5463a575f2eb7bc30fe29e49c15f93c"


def items(parts: tuple[str, ...]) -> list[dict]:
    out = []
    for part in parts:
        rows = json.loads((DATA / "dl" / f"screenspot_{part}_v2.json").read_text(encoding="utf-8"))
        for i, r in enumerate(rows):
            out.append({"id": f"{part}-{i:04d}", "part": part, "type": r["data_type"], "source": r["data_source"],
                        "img": r["img_filename"], "instruction": r["instruction"].strip(), "bbox": [int(v) for v in r["bbox"]]})
    return out


def words(instruction: str) -> str:
    return instruction if instruction.lower().startswith("click ") else f"click {instruction}"


def inside(pt, bbox) -> bool:
    x, y, w, h = bbox
    return pt is not None and x <= pt[0] < x + w and y <= pt[1] < y + h


def done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


class Tap:
    """sits in front of the model and keeps every answer, so the first look can be scored on its own"""

    def __init__(self, inner):
        self.inner, self.replies = inner, []

    def infer(self, req, cancel=None):
        r = self.inner.infer(req, cancel)
        self.replies.append(r)
        return r

    def __getattr__(self, name):
        return getattr(self.inner, name)


def run_pawdive(todo: list[dict], raw: Path) -> dict:
    from pawdive.core.controller import Controller, StepRecord, TaskHandle, TaskResult
    from pawdive.core.intents import Step, _tidy_target
    from pawdive.core.log import EventLog
    from pawdive.core.world import WorldState
    from pawdive.models.base import ModelRequest
    from pawdive.perception.capture import Frame
    from pawdive.platform import windows as W
    from pawdive.runtime import build_provider

    cfg = load_config()
    extra: dict = {}
    with GpuSampler() as gpu:
        base_mib, _ = gpu.read()
        tap = Tap(build_provider(cfg))
        ctl = Controller(cfg, provider=tap, log=EventLog(memory=False), require_hotkey=False)
        try:
            # two things off, both said out loud in D43: the gate's "that label looks risky" refusal, and the
            # stop latch, which is born shut and only opens for a real session
            risky_seen = [0]
            really = ctl.gate.risky_text

            def never(text: str) -> bool:
                risky_seen[0] += bool(really(text))
                return False

            ctl.gate.risky_text = never
            ctl.stop_ctl.arm()

            class Still:
                world = None

                def observe(self):
                    return self.world

            still = Still()
            ctl.observer = still
            shown, bgra = None, None
            with raw.open("a", encoding="utf-8", buffering=1) as f:
                for n, it in enumerate(todo):
                    if it["img"] != shown:
                        rgb = np.asarray(Image.open(DATA / "images" / it["img"]).convert("RGB"))
                        bgra = np.ascontiguousarray(np.dstack([rgb[:, :, ::-1], np.full(rgb.shape[:2], 255, np.uint8)]))
                        shown = it["img"]
                    h_px, w_px = bgra.shape[:2]
                    box = W.Rect(0, 0, w_px, h_px)
                    win = W.WindowInfo(0, 0, 0, "", "", box, box, "", 0, False, True, False, 96)
                    world = WorldState(n + 1, n + 1, time.perf_counter_ns(), win, 0, (), (w_px, h_px), 1, 1.0, None,
                                       Frame(n + 1, time.perf_counter_ns(), box, bgra))
                    still.world = world
                    ask = words(it["instruction"])
                    step = Step("click", target=_tidy_target(it["instruction"]), raw=ask)
                    h = TaskHandle(TaskResult(n + 1, "bench", t_intent_ns=time.perf_counter_ns()))
                    h.epoch = ctl.stop_ctl.epoch
                    ctl._current = h
                    rec = StepRecord(0, "click")
                    tap.replies.clear()
                    t0 = time.perf_counter()
                    pt, kind, err = None, "", None
                    try:
                        route, _ = asyncio.run_coroutine_threadsafe(ctl._plan_pointing(h, step, world, [], rec),
                                                                    ctl._loop).result(120)
                        kind = route.kind
                        a = route.action or {}
                        if route.kind == "fast" and "x" in a and "y" in a:
                            pt = [int(a["x"]), int(a["y"])]
                    except Exception as e:      # a model that falls over is a miss, and gets written down as one
                        err = f"{type(e).__name__}: {e}"[:200]
                    wall = (time.perf_counter() - t0) * 1000
                    calls = len(tap.replies)
                    # the model alone, one look. if the pipeline asked the model at all, that was its first answer.
                    # if the reader got there first, ask now, the same way the pipeline would have
                    if tap.replies:
                        first = tap.replies[0]
                    else:
                        png, size = ctl._encode(world, None, cfg.model.look_tokens)
                        first = tap.inner.infer(ModelRequest(ask, png, size, "ground", (), cfg.model.max_output_tokens, prefill=True))
                    alone = ([round(first.point[0] * w_px), round(first.point[1] * h_px)]
                             if first.ok and first.kind in ("click", "double_click") and first.point else None)
                    row = {"id": it["id"], "part": it["part"], "type": it["type"], "source": it["source"], "img": it["img"],
                           "instruction": it["instruction"], "bbox": it["bbox"], "size": [w_px, h_px],
                           "point": pt, "hit": inside(pt, it["bbox"]), "route": kind, "error": err,
                           "found_by": rec.found_by or ("model" if calls else ""), "adjective": rec.adjective,
                           "model_calls": calls, "text_ms": round(rec.text_ms, 1) if rec.text_ms is not None else None,
                           "inference_ms": round(rec.inference_ms, 1) if rec.inference_ms is not None else None,
                           "wall_ms": round(wall, 1),
                           "alone_point": alone, "alone_hit": inside(alone, it["bbox"]),
                           "alone_ms": round(first.total_ms, 1) if first.total_ms else None}
                    f.write(json.dumps(row) + "\n")
                    if (n + 1) % 50 == 0:
                        print(f"  {n + 1}/{len(todo)}", flush=True)
                    gpu.breathe()
            extra = {"provider": tap.inner.name, "risky_labels_seen": risky_seen[0], "gpu_baseline_mib": round(base_mib),
                     "gpu_peak_total_mib": round(gpu.peak_mib()), "gpu_max_temp_c": gpu.max_temp(),
                     "thermal_pauses": gpu.cool_waits, "thermal_pause_s": round(gpu.cool_wait_s, 1)}
        finally:
            ctl.shutdown()
            tap.inner.close()
    return extra


def run_dexter(todo: list[dict], raw: Path) -> dict:
    import rival_dexter as RD

    class StillDexter(RD.Dexter):
        WORKER = "still_worker.py"

    extra: dict = {}
    with GpuSampler() as gpu:
        base_mib, _ = gpu.read()
        dx = StillDexter()
        try:
            with raw.open("a", encoding="utf-8", buffering=1) as f:
                for n, it in enumerate(todo):
                    w_px, h_px = Image.open(DATA / "images" / it["img"]).size
                    start = [w_px - 12, h_px // 2]
                    ask = words(it["instruction"])
                    ask = ask[:1].upper() + ask[1:]
                    res = dx.call(timeout=60.0, cmd="item", image=str(DATA / "images" / it["img"]), instruction=ask,
                                  start=start, timeout_s=15.0)
                    press = next((p for p in res.get("trace", {}).get("presses", []) if p["button"] == "left"), None)
                    pt = [press["x"], press["y"]] if press else None
                    row = {"id": it["id"], "part": it["part"], "type": it["type"], "source": it["source"], "img": it["img"],
                           "instruction": it["instruction"], "bbox": it["bbox"], "size": [w_px, h_px],
                           "point": pt, "hit": inside(pt, it["bbox"]), "how": res.get("how"), "error": res.get("error"),
                           "capture": res.get("capture"), "press_ms": press["ms"] if press else None,
                           "wall_ms": res.get("wall_ms"), "model_calls": res.get("model_calls"),
                           "model_ms_p50": res.get("model_ms_p50"), "frames": res.get("frames"),
                           "presses": len(res.get("trace", {}).get("presses", [])), "end_pos": res.get("end_pos")}
                    f.write(json.dumps(row) + "\n")
                    if (n + 1) % 50 == 0:
                        print(f"  {n + 1}/{len(todo)}", flush=True)
                    gpu.breathe()
            extra = {"rival": {"model": "Dexter-1 0.8B", "code": "Steelman-Labs/dexter@959f53a",
                               "client": "rivals/dexter/still_worker.py (their session code, a pretend desk, no input sent)"},
                     "load_s": dx.load_s, "ready_s": dx.ready_s, "gpu_baseline_mib": round(base_mib),
                     "gpu_peak_total_mib": round(gpu.peak_mib()), "gpu_max_temp_c": gpu.max_temp(),
                     "thermal_pauses": gpu.cool_waits, "thermal_pause_s": round(gpu.cool_wait_s, 1)}
        finally:
            dx.close()
    return extra


def score(rows: list[dict], key: str = "hit") -> dict:
    def cell(rs):
        return {"n": len(rs), "hits": sum(bool(r[key]) for r in rs), "rate": round(sum(bool(r[key]) for r in rs) / len(rs), 4) if rs else None}

    out = {"all": cell(rows), "desktop_and_web": cell([r for r in rows if r["part"] in ("desktop", "web")])}
    for part in PARTS:
        rs = [r for r in rows if r["part"] == part]
        if rs:
            out[part] = {**cell(rs), "text": cell([r for r in rs if r["type"] == "text"]), "icon": cell([r for r in rs if r["type"] == "icon"])}
    return out


def summarise(system: str, raw: Path, extra: dict, cfg) -> dict:
    rows = [json.loads(line) for line in raw.read_text(encoding="utf-8").splitlines() if line.strip()]
    s = {**stamp(f"screenspot_v2_{system}", cfg, "hardware-measured"), "dataset": {"repo": "OS-Copilot/ScreenSpot-v2", "revision": REVISION,
         "license": "apache-2.0"}, "system": system, "items": len(rows), "scores": score(rows), "answered": sum(r["point"] is not None for r in rows),
         "wall_ms": summarize([r["wall_ms"] for r in rows if r.get("wall_ms")], 1), "raw_file": raw.name, **extra}
    if system == "pawdive":
        s["model_alone_one_look"] = score(rows, "alone_hit")
        s["found_by"] = {k: sum(r["found_by"] == k for r in rows) for k in sorted({r["found_by"] for r in rows})}
        s["found_by_text_hits"] = sum(r["hit"] for r in rows if r["found_by"] == "text")
        s["adjective"] = {k: sum(r["adjective"] == k for r in rows) for k in sorted({r["adjective"] for r in rows}) if k}
        s["alone_ms"] = summarize([r["alone_ms"] for r in rows if r.get("alone_ms")], 1)
    else:
        s["how"] = {k: sum(r["how"] == k for r in rows) for k in sorted({str(r["how"]) for r in rows})}
        s["capture_is_whole_picture"] = sum(bool(r["capture"]) and r["capture"][2:] == r["size"] for r in rows)
        s["target_outside_capture"] = sum(bool(r["capture"]) and not (
            r["capture"][0] <= r["bbox"][0] + r["bbox"][2] / 2 < r["capture"][0] + r["capture"][2]
            and r["capture"][1] <= r["bbox"][1] + r["bbox"][3] / 2 < r["capture"][1] + r["capture"][3]) for r in rows)
    return s


def seen_whole() -> list[str]:
    # added after the scores were in, so it's a footnote and not the headline.
    # dexter's server picks its own view, and on tall phone shots it kept a
    # band out of the middle. a miss on a button it was never shown says
    # nothing about the model, so here's the same count on the items where
    # its capture was the whole picture (give or take 4 px).
    def load(name):
        return [json.loads(line) for line in (OUT / name).read_text(encoding="utf-8").splitlines() if line.strip()]

    ours = {r["id"]: r for r in load("pawdive.jsonl")}
    theirs = load("dexter.jsonl")

    def whole(r):
        cap = r["capture"]
        return bool(cap) and abs(cap[2] - r["size"][0]) <= 4 and abs(cap[3] - r["size"][1]) <= 4

    def in_view(r):
        cap, (x, y, w, h) = r["capture"], r["bbox"]
        return bool(cap) and cap[0] <= x + w / 2 < cap[0] + cap[2] and cap[1] <= y + h / 2 < cap[1] + cap[3]

    def cell(hits, n):
        return f"{hits}/{n} ({hits / n:.1%})" if n else "n/a"

    rows = []
    for label, parts in (("desktop", ("desktop",)), ("web", ("web",)), ("mobile", ("mobile",)), ("everything", PARTS)):
        rs = [r for r in theirs if r["part"] in parts]
        ok = [r for r in rs if whole(r)]
        rows.append([label, f"{len(ok)} of {len(rs)}",
                     cell(sum(ours[r["id"]]["hit"] for r in ok), len(ok)),
                     cell(sum(ours[r["id"]]["alone_hit"] for r in ok), len(ok)),
                     cell(sum(r["hit"] for r in ok), len(ok)),
                     str(sum(r["how"] == "error" for r in rs)),
                     str(sum(bool(r["capture"]) and not in_view(r) for r in rs))])
    return ["## Only the items where Dexter-1 was shown the whole picture", "",
            "Worked out after the scores were in (see the results note under D43), so treat it as a footnote. "
            "Same answers as above, nothing was re-run.", "",
            md_table(["slice", "items it saw whole", "PawDive", "PawDive's model alone", "Dexter-1 0.8B",
                      "views its server refused", "targets outside its view"], rows), ""]


def report() -> str:
    p = json.loads((OUT / "pawdive.json").read_text(encoding="utf-8"))
    d = json.loads((OUT / "dexter.json").read_text(encoding="utf-8"))

    def c(s, *path):
        for k in path:
            s = s.get(k, {})
        return f"{s['hits']}/{s['n']} ({s['rate']:.1%})" if s.get("n") else "n/a"

    rows = []
    for label, path in (("desktop + web (headline)", ("desktop_and_web",)), ("desktop", ("desktop",)), ("desktop, text", ("desktop", "text")),
                        ("desktop, icon", ("desktop", "icon")), ("web", ("web",)), ("web, text", ("web", "text")), ("web, icon", ("web", "icon")),
                        ("mobile", ("mobile",)), ("mobile, text", ("mobile", "text")), ("mobile, icon", ("mobile", "icon")), ("everything", ("all",))):
        rows.append([label, c(p["scores"], *path), c(p["model_alone_one_look"], *path), c(d["scores"], *path)])
    md = ["# ScreenSpot-v2, hardware-measured, one run each", "",
          f"Dataset `OS-Copilot/ScreenSpot-v2` at `{REVISION[:8]}`. Rules: DECISIONS.md D43. PawDive source `{p['source_digest']}`, "
          f"Dexter-1 run at source `{d['source_digest']}`.", "",
          md_table(["slice", "PawDive (reader + model + second look + adjective check)", "PawDive's model alone, one look", "Dexter-1 0.8B"], rows), "",
          f"PawDive time per item p50 {p['wall_ms'].get('p50')} ms, Dexter-1 {d['wall_ms'].get('p50')} ms (to the end of its click).",
          f"PawDive found {p['found_by'].get('text', 0)} items by reading the screen ({p['found_by_text_hits']} of them right) and the rest with the model.",
          f"Dexter-1 pressed something on {d['answered']} of {d['items']} items; endings: {d['how']}.", ""]
    md += seen_whole()
    text = "\n".join(md)
    (OUT / "compare.md").write_text(text, encoding="utf-8")
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("system", choices=("pawdive", "dexter", "report"))
    ap.add_argument("--parts", default=",".join(PARTS))
    ap.add_argument("--smoke", type=int, default=0, help="first N items per part, written to artifacts/tmp, scores nothing")
    a = ap.parse_args()
    if a.system == "report":
        print(report())
        return
    todo = items(tuple(a.parts.split(",")))
    if a.smoke:
        todo = [it for part in PARTS for it in [x for x in todo if x["part"] == part][:a.smoke]]
        raw = ART / "tmp" / f"screenspot_smoke_{a.system}.jsonl"
        raw.unlink(missing_ok=True)
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        raw = OUT / f"{a.system}.jsonl"
        have = done_ids(raw)
        todo = [it for it in todo if it["id"] not in have]
    print(f"{a.system}: {len(todo)} items to go", flush=True)
    extra = (run_pawdive if a.system == "pawdive" else run_dexter)(todo, raw) if todo else {}
    s = summarise(a.system, raw, extra, load_config())
    if not a.smoke:
        write_json(OUT / f"{a.system}.json", s)
    print(json.dumps({k: v for k, v in s.items() if k in ("items", "scores", "model_alone_one_look", "answered", "wall_ms", "found_by",
                                                            "adjective", "how", "capture_is_whole_picture", "target_outside_capture")}, indent=1))


if __name__ == "__main__":
    main()
