# SPDX-License-Identifier: Apache-2.0
"""the measured runs: task evals, timing benches, speech replay, soak.

everything in here drives the real controller against the real fixture process with real
input, and (where a model is involved) the real local model on the gpu. each run writes raw
rows (jsonl) plus a stamped summary (json + md) under artifacts/. the pass/fail thresholds
are *not* applied here. that's verify-release's job, so there is exactly one place they live.
"""
from __future__ import annotations

import random
import threading
import time
from pathlib import Path

from fixtures.client import state_delta
from fixtures.variants import FAMILIES, HELD_OUT, PLAN, all_tasks
from pawdive.bench.common import ART, Jsonl, md_table, stamp, summarize, write_json
from pawdive.bench.harness import Rig
from pawdive.config import Config
from pawdive.core.state import ACTIVE, S
from pawdive.platform import windows as W
from pawdive.runtime import GpuSampler, build_provider


def _provider_info(p) -> dict:
    return {"provider": getattr(p, "name", None), "is_fake": getattr(p, "is_fake", None),
            "load_ms": round(p.server.load_ms or 0) if p is not None else None,
            "gpu_offload": p.server.gpu_offload() if p is not None else None}


def _rate(rows: list[dict], key: str = "success") -> str:
    return f"{sum(bool(r[key]) for r in rows)}/{len(rows)}"


# ------------------------------------------------------------------ task evals

def eval_tasks(cfg: Config, family: str, mode: str = "hybrid") -> dict:
    """run every task of one family (dev, held, fresh or blind) once. mode is 'hybrid' (the product) or
    'sequential' (the naive baseline)."""
    assert family in FAMILIES and mode in ("hybrid", "sequential")
    out = ART / "eval"
    tag = f"{family}_{mode}"
    tasks = all_tasks(family)
    rows: list[dict] = []
    gpu = GpuSampler(0.1)
    idle_mib = gpu.read()[0]            # before the model is loaded, so "what did we add" has a baseline
    provider = build_provider(cfg)
    try:
        with gpu, Rig(cfg, provider, log_path=out / f"{tag}_events.jsonl") as rig, Jsonl(out / f"{tag}.jsonl") as raw:
            runner = None
            if mode == "sequential":
                from pawdive.bench.sequential import SequentialRunner
                runner = SequentialRunner(rig.ctl, cfg)
            for vname in [v for v in PLAN if v.startswith(family)]:
                rig.use(vname)
                for t in [t for t in tasks if t["variant"] == vname]:
                    row = rig.run_task(t, runner=runner)
                    raw.write(**row)
                    rows.append(row)
                    gpu.breathe()       # between tasks, never inside one. only actually waits if the gpu is hot
                    print(f"  {'ok  ' if row['success'] else 'FAIL'} {row['task']:<12} {row['agent_status']:<10} "
                          f"{row['ms_total'] or 0:>7.0f} ms  {row['instruction'][:60]}", flush=True)
            info = _provider_info(provider)
            rearms = rig.rearms
    finally:
        provider = None
    fast = [r for r in rows if r["category"] == "fast"]
    vis = [r for r in rows if r["category"] == "visual"]
    gest = [r for r in rows if r["category"] == "gesture"]
    multi = [r for r in rows if r["category"] == "multi"]
    summary = {
        **stamp(f"eval_{tag}", cfg, "hardware-measured", **info, mode=mode, family=family),
        "tasks": len(rows), "success": sum(r["success"] for r in rows),
        "fast": {"n": len(fast), "success": sum(r["success"] for r in fast)},
        "visual_only": {"n": len(vis), "success": sum(r["success"] for r in vis)},
        "gesture": {"n": len(gest), "success": sum(r["success"] for r in gest)},
        "routes": {k: sum(1 for r in rows for st in r["steps"] if st["route"] == k) for k in ("fast", "text", "visual", "noop")},
        "multi_step": {"n": len(multi), "success": sum(r["success"] for r in multi),
                       "verified_by_agent": sum(r["success"] and r["agent_status"] == "success" for r in multi)},
        "false_success": sum(r["false_success"] for r in rows),
        "unconfirmed_wrong": sum(r.get("unconfirmed_wrong", False) for r in rows),
        "agent_status_counts": {s: sum(r["agent_status"] == s for r in rows) for s in sorted({r["agent_status"] for r in rows})},
        "ms_to_first_action": {"fast": summarize([r["ms_to_first_action"] for r in fast], 1),
                               "visual_only": summarize([r["ms_to_first_action"] for r in vis], 1),
                               "gesture": summarize([r["ms_to_first_action"] for r in gest], 1),
                               "multi_step": summarize([r["ms_to_first_action"] for r in multi], 1)},
        "ms_total": {"fast": summarize([r["ms_total"] for r in fast], 1), "visual_only": summarize([r["ms_total"] for r in vis], 1),
                     "gesture": summarize([r["ms_total"] for r in gest], 1),
                     "multi_step": summarize([r["ms_total"] for r in multi], 1)},
        "inference_calls": sum(r["inference_calls"] for r in rows), "dispatches": sum(r["dispatches"] for r in rows),
        "harness_rearms": rearms, "gpu_idle_before_mib": round(idle_mib), "gpu_peak_total_mib": round(gpu.peak_mib()), "gpu_max_temp_c": gpu.max_temp(), "thermal_pauses": gpu.cool_waits, "thermal_pause_s": round(gpu.cool_wait_s, 1),
        "failed_tasks": [{"task": r["task"], "agent_status": r["agent_status"], "detail": r["agent_detail"],
                          "missing": r["missing"], "extra": r["extra"]} for r in rows if not r["success"]],
        "raw_file": f"{tag}.jsonl", "event_log": f"{tag}_events.jsonl",
    }
    write_json(out / f"{tag}.json", summary)
    lines = [f"# Task eval: {family} set, {mode} mode", "",
             f"{summary['created_utc']} · {info['provider']} · evidence: {summary['evidence_class']} · source `{summary['source_digest']}`", "",
             md_table(["slice", "passed", "first action p50 ms", "total p50 ms", "total p95 ms"], [
                 ["all", f"{summary['success']}/{len(rows)}", "", "", ""],
                 ["accessible fast path", _rate(fast), summary["ms_to_first_action"]["fast"].get("p50"), summary["ms_total"]["fast"].get("p50"), summary["ms_total"]["fast"].get("p95")],
                 ["visual only", _rate(vis), summary["ms_to_first_action"]["visual_only"].get("p50"), summary["ms_total"]["visual_only"].get("p50"), summary["ms_total"]["visual_only"].get("p95")],
                 *([["gestures (drag, right-click, double-click, hover)", _rate(gest), summary["ms_to_first_action"]["gesture"].get("p50"),
                     summary["ms_total"]["gesture"].get("p50"), summary["ms_total"]["gesture"].get("p95")]] if gest else []),
                 ["multi-step", _rate(multi), summary["ms_to_first_action"]["multi_step"].get("p50"), summary["ms_total"]["multi_step"].get("p50"), summary["ms_total"]["multi_step"].get("p95")]]), "",
             f"Success is judged by the fixture's own state: the change must be exactly the expected one. "
             f"Agent said \"verified\" and was wrong: **{summary['false_success']}**. "
             f"Agent said \"clicked where the model pointed, can't confirm\" and the click was on the wrong thing: **{summary['unconfirmed_wrong']}**. "
             f"Agent verdicts: {summary['agent_status_counts']}. "
             f"How each step found its target: {summary['routes']} (fast = accessibility, text = label read off the screen, visual = the model).", ""]
    if summary["failed_tasks"]:
        lines += ["## Failures", "", md_table(["task", "agent said", "detail", "missing", "extra"],
                                              [[f["task"], f["agent_status"], f["detail"][:70], f["missing"], f["extra"]] for f in summary["failed_tasks"]]), ""]
    (out / f"{tag}.md").write_text("\n".join(lines), encoding="utf-8")
    if family in HELD_OUT:
        # every held-out run is on the record, so "run once, no tuning" can be checked instead of believed
        with (out / f"{family}_runs.jsonl").open("a", encoding="utf-8") as f:
            import json
            f.write(json.dumps({"created_utc": summary["created_utc"], "mode": mode, "source_digest": summary["source_digest"],
                                "success": summary["success"], "tasks": len(rows)}) + "\n")
    return summary


# ------------------------------------------------------------------ fast path timing

_FAST_CMDS = [("click Apply", "buttons.btn_apply"), ("click Cancel", "buttons.btn_cancel"), ("press Add one", "buttons.btn_counter"),
              ("click Save draft", "buttons.btn_save_draft"), ("click Save copy", "buttons.btn_save_copy"),
              ("toggle Enable notifications", "checks.chk_notify"), ("toggle Auto-save", "checks.chk_autosave")]


def _stages(log, seq0: int) -> dict:
    """where the time went for one fast-path task, straight from the event log's timestamps."""
    recs = [r for r in (log.records or []) if r["seq"] > seq0]
    t = {}
    for r in recs:
        if r["event"] in ("intent", "gate", "dispatch_begin", "dispatch_end", "verify", "task_done") and r["event"] not in t:
            t[r["event"]] = r["t_ns"]
    ms = lambda a, b: round((t[b] - t[a]) / 1e6, 2) if a in t and b in t else None  # noqa: E731
    return {"observe_route_gate_ms": ms("intent", "gate"), "gate_to_dispatch_ms": ms("gate", "dispatch_begin"),
            "dispatch_ms": ms("dispatch_begin", "dispatch_end"), "verify_ms": ms("dispatch_end", "verify")}


def bench_fast(cfg: Config, trials: int = 36, warmups: int = 3) -> dict:
    out = ART / "bench"
    rows, warm = [], []
    with Rig(cfg, None, log_path=out / "fast_events.jsonl") as rig, Jsonl(out / "fast.jsonl") as raw:
        fx = rig.use("dev0")
        fx.reset()
        time.sleep(0.3)
        for i in range(warmups + trials):
            text, key = _FAST_CMDS[i % len(_FAST_CMDS)]
            rig.ensure_ready()
            before = fx.state()
            seq0 = rig.log.seq
            res = rig.ctl.submit(text).wait(20)
            time.sleep(0.12)
            delta = state_delta(before, fx.state())
            row = {"trial": i - warmups, "warmup": i < warmups, "command": text, "ok": set(delta) == {key}, "agent_status": res.status,
                   "ms_to_first_action": round(res.ms_to_first_action, 2) if res.ms_to_first_action else None,
                   "ms_to_verified": round(res.ms_total, 2) if res.ms_total else None, **_stages(rig.log, seq0)}
            raw.write(**row)
            (warm if i < warmups else rows).append(row)
            time.sleep(0.15)
    good = [r for r in rows if r["ok"] and r["agent_status"] == "success"]
    summary = {**stamp("bench_fast", cfg, "hardware-measured", model="none loaded (pure accessibility path)"),
               "trials": len(rows), "ok": len(good), "warmups": [w["ms_to_first_action"] for w in warm],
               "intent_to_first_action_ms": summarize([r["ms_to_first_action"] for r in good]),
               "intent_to_verified_ms": summarize([r["ms_to_verified"] for r in good]),
               "stages_p50_ms": {k: summarize([r[k] for r in good]).get("p50") for k in
                                 ("observe_route_gate_ms", "gate_to_dispatch_ms", "dispatch_ms", "verify_ms")},
               "raw_file": "fast.jsonl"}
    write_json(out / "fast.json", summary)
    return summary


# ------------------------------------------------------------------ warm visual timing

_VIS_CMDS = [("click the star icon", "canvas.icons.ico_star"), ("click the Turbo chip", "canvas.mode"), ("click the blue circle", "canvas.color"),
             ("click the heart icon", "canvas.icons.ico_heart"), ("click the Export PDF button", "canvas.tb_export_pdf"),
             ("click the moon icon", "canvas.icons.ico_moon"), ("click the Eco chip", "canvas.mode"), ("click the red circle", "canvas.color"),
             ("click the paw icon", "canvas.icons.ico_paw"), ("click the Export PNG button", "canvas.tb_export_png"),
             ("click the bell icon", "canvas.icons.ico_bell"), ("click the Quiet chip", "canvas.mode"), ("click the green circle", "canvas.color"),
             ("click the Night mode toggle", "canvas.night")]


def bench_visual(cfg: Config, trials: int = 36, warmups: int = 2) -> dict:
    """end-to-end visual grounding on hand-painted controls UIA can't see. the fixture is NOT reset
    between trials, so every trial looks at a screen that differs from the one before it. that keeps
    llama.cpp's prompt cache from flattering the numbers."""
    out = ART / "bench"
    rows, warm = [], []
    gpu = GpuSampler(0.1)
    provider = build_provider(cfg)
    base_mib = None
    with gpu, Rig(cfg, provider, log_path=out / "visual_events.jsonl") as rig, Jsonl(out / "visual.jsonl") as raw:
        fx = rig.use("dev0")
        fx.reset()
        time.sleep(0.3)
        info = _provider_info(provider)
        for i in range(warmups + trials):
            text, key = _VIS_CMDS[i % len(_VIS_CMDS)]
            rig.ensure_ready()
            before = fx.state()
            rig.fresh_eyes()
            res = rig.ctl.submit(text).wait(60)
            time.sleep(0.15)
            delta = state_delta(before, fx.state())
            st = res.steps[-1] if res.steps else None
            row = {"trial": i - warmups, "warmup": i < warmups, "command": text, "ok": set(delta) == {key}, "agent_status": res.status,
                   "inference_ms": round(st.inference_ms, 1) if st and st.inference_ms else None,
                   "first_token_ms": round(st.first_token_ms, 1) if st and st.first_token_ms else None,
                   "ms_to_first_action": round(res.ms_to_first_action, 1) if res.ms_to_first_action else None,
                   "ms_to_verified": round(res.ms_total, 1) if res.ms_total else None, "inference_calls": res.inference_calls}
            raw.write(**row)
            (warm if i < warmups else rows).append(row)
            time.sleep(0.6)       # easy on the gpu. this measures latency, not throughput
            gpu.breathe()
    good = [r for r in rows if r["ok"]]
    summary = {**stamp("bench_visual", cfg, "hardware-measured", **info),
               "trials": len(rows), "ok": len(good), "warmup_first_action_ms": [w["ms_to_first_action"] for w in warm],
               "intent_to_first_action_ms": summarize([r["ms_to_first_action"] for r in rows if r["ms_to_first_action"]], 1),
               "intent_to_verified_ms": summarize([r["ms_to_verified"] for r in rows if r["ms_to_verified"]], 1),
               "inference_ms": summarize([r["inference_ms"] for r in rows], 1), "first_token_ms": summarize([r["first_token_ms"] for r in rows], 1),
               "gpu_peak_total_mib": round(gpu.peak_mib()), "gpu_max_temp_c": gpu.max_temp(), "thermal_pauses": gpu.cool_waits, "thermal_pause_s": round(gpu.cool_wait_s, 1), "raw_file": "visual.jsonl",
               "note": "timings include every trial that produced an action, hit or miss; 'ok' counts ground-truth hits"}
    write_json(out / "visual.json", summary)
    return summary


# ------------------------------------------------------------------ stop under load

def bench_stop(cfg: Config, trials: int = 36, real_chord_trials: int = 4) -> dict:
    """stop while the system is busy: half the trials hit it mid-inference, half mid-typing.
    the trigger goes through the hotkey thread's own message queue, the same path a real key press takes.
    a few extra trials press the actual key combination with SendInput."""
    out = ART / "bench"
    rng = random.Random(1234)
    rows, idle_rows = [], []
    provider = build_provider(cfg)
    typed = "the quick brown fox jumps over the lazy dog and keeps going for a while"
    with Rig(cfg, provider, log_path=out / "stop_events.jsonl") as rig, Jsonl(out / "stop.jsonl") as raw:
        fx = rig.use("dev0")
        ctl, log = rig.ctl, rig.log
        presser = W.NativeInput()
        i = redo = beaten = 0
        while i < trials + real_chord_trials:
            scenario = "real_chord" if i >= trials else ("inference" if i % 2 == 0 else "typing")
            before = rig.prepare()
            seq0 = log.seq
            n_hist = len(ctl.stop_ctl.history)
            if scenario == "typing":
                h = ctl.submit(f"type {typed} into the Note field")
                # wait until keys are really flowing before pulling the plug
                t_end = time.monotonic() + 5
                while time.monotonic() < t_end and not any(r.get("kind") == "char_down" for r in log.find("native", seq0)):
                    time.sleep(0.002)
                time.sleep(rng.uniform(0.03, 0.15))
            else:
                h = ctl.submit("click the star icon")
                t_end = time.monotonic() + 5
                while time.monotonic() < t_end and ctl.sm.state is not S.PLANNING:
                    time.sleep(0.002)
                # used to wait up to 350 ms here. a focused look can be back in less than that, and then
                # there's nothing left to interrupt
                time.sleep(rng.uniform(0.03, 0.2))
            busy_state = ctl.sm.state.value
            t_post = time.perf_counter_ns()
            if scenario == "real_chord":
                presser.chord([W.VK["ctrl"], W.VK["alt"], W.VK["esc"]], lambda: True)
            else:
                ctl.hotkey.post_test_event()
            t_end = time.monotonic() + 3
            while time.monotonic() < t_end and len(ctl.stop_ctl.history) == n_hist:
                time.sleep(0.0005)
            t_seen = time.perf_counter_ns()
            fired = len(ctl.stop_ctl.history) > n_hist
            rec = ctl.stop_ctl.history[-1] if fired else None
            res = h.wait(5)
            text_at_stop = fx.state()["text"]["txt_note"]
            # anything late (a model answer, a queued key) would show up in this window
            time.sleep(1.2)
            after = fx.state()
            # letting go of a key or button is always allowed, even after a stop. anything else after stop is a failure
            late_native = [r for r in log.find("native", seq0) if rec and r["t_ns"] > rec.t_done_ns
                           and r.get("kind") not in ("mouse_up", "key_up", "char_up")]
            resumed = ctl.submit("click Apply").wait(3)
            time.sleep(0.2)
            final = fx.state()
            # the fixture says whether the star got pressed. our own input log only gets to say when:
            # a press that was already out the door before the stop arrived isn't a late one
            sent_before = any(r.get("kind") == "mouse_down" and rec and r["t_ns"] <= rec.t_receipt_ns for r in log.find("native", seq0))
            star = bool(after["canvas"]["icons"]["ico_star"])
            under_load = busy_state in {s.value for s in ACTIVE}
            row = {"trial": i, "scenario": scenario, "state_when_stopped": busy_state, "under_load": under_load, "fired": fired,
                   "receipt_to_inhibit_ms": round(rec.receipt_to_inhibit_ms, 4) if rec else None,
                   "receipt_to_done_ms": round(rec.receipt_to_done_ms, 4) if rec else None,
                   "post_to_observed_ms": round((t_seen - t_post) / 1e6, 3),
                   "task_status": res.status, "state_after": ctl.sm.state.value,
                   "native_events_after_stop": len(late_native),
                   "typed_chars_at_stop": len(text_at_stop), "typed_chars_later": len(after["text"]["txt_note"]),
                   "text_grew_after_stop": after["text"]["txt_note"] != text_at_stop,
                   "star_clicked": star, "click_sent_before_stop": sent_before, "late_click": star and not sent_before,
                   "resume_attempt_status": resumed.status, "resume_changed_fixture": state_delta(after, final) != {},
                   "held_after_stop": rec.released if rec else None, "capture_active_after_stop": ctl.perception.active}
            # the task finished before the stop got there, so this one stopped nothing. it still has to behave
            # (the row is kept and its late-press checks still count), but it doesn't count as a trial. go again
            if not under_load and redo < 3:
                redo, beaten = redo + 1, beaten + 1
                raw.write(**row, counted=False)
                idle_rows.append(row)
                rig.ensure_ready()
                time.sleep(0.5)
                continue
            raw.write(**row, counted=True)
            rows.append(row)
            rig.ensure_ready()
            time.sleep(0.5)
            i, redo = i + 1, 0
        presser.release_all()
        info = _provider_info(provider)
    load = [r for r in rows if r["scenario"] != "real_chord"]
    summary = {**stamp("bench_stop", cfg, "hardware-measured", **info),
               "trials": len(load), "real_chord_trials": real_chord_trials, "fired": sum(r["fired"] for r in rows),
               "stopped_while_busy": sum(r["under_load"] for r in load),
               "redone_because_the_task_finished_first": beaten,
               "real_chord_fired": sum(r["fired"] for r in rows if r["scenario"] == "real_chord"),
               "receipt_to_done_ms": summarize([r["receipt_to_done_ms"] for r in load], 4),
               "receipt_to_inhibit_ms": summarize([r["receipt_to_inhibit_ms"] for r in load], 4),
               "post_to_observed_ms": summarize([r["post_to_observed_ms"] for r in load], 3),
               "by_scenario_done_p95_ms": {s: summarize([r["receipt_to_done_ms"] for r in rows if r["scenario"] == s], 4).get("p95")
                                           for s in ("inference", "typing", "real_chord")},
               # the safety counts take in the redone attempts too. a stop that arrives late still has to hold
               "native_events_after_stop": sum(r["native_events_after_stop"] for r in rows + idle_rows),
               "text_grew_after_stop": sum(r["text_grew_after_stop"] for r in rows + idle_rows),
               "late_clicks_after_stop_during_inference": sum(r["late_click"] for r in rows + idle_rows if r["scenario"] != "typing"),
               "presses_already_sent_when_stop_arrived": sum(r["star_clicked"] and r["click_sent_before_stop"] for r in rows + idle_rows),
               "unauthorized_resumes": sum(r["resume_attempt_status"] != "rejected" or r["resume_changed_fixture"] for r in rows + idle_rows),
               "not_paused_after_stop": sum(r["state_after"] != "PAUSED" for r in rows + idle_rows),
               "capture_left_running": sum(bool(r["capture_active_after_stop"]) for r in rows + idle_rows),
               "raw_file": "stop.jsonl",
               "note": "receipt = the hotkey thread's timestamp on taking the message off its queue. done = inhibit flag set, "
                       "in-flight SendInput drained, held keys/buttons released. post_to_observed adds the cross-thread hop from the test."}
    write_json(out / "stop.json", summary)
    return summary


# ------------------------------------------------------------------ capture + change detection

def bench_capture(cfg: Config, seconds: float = 8.0) -> dict:
    """capture a 1080p region for a few seconds at the configured rate and at the max rate.
    frames live in memory for the duration of the call and are never written anywhere."""
    from pawdive.core.world import Perception
    out = ART / "bench"
    sw, sh = W.primary_screen_size()
    region = W.Rect(0, 0, min(sw, 1920), min(sh, 1080))
    runs = {}
    for label, fps in (("configured", cfg.capture.fps), ("max", cfg.capture.max_fps)):
        p = Perception(fps, tuple(cfg.capture.change_grid), cfg.capture.change_threshold)
        p.start(region)
        time.sleep(seconds)
        times, costs = list(p.frame_times_ns), list(p.change_costs_ms)
        p.stop()
        n_after = len(p.frame_times_ns)
        time.sleep(1.0)
        idle_frames = len(p.frame_times_ns) - n_after
        span = (times[-1] - times[0]) / 1e9 if len(times) > 1 else 0
        gaps = [(b - a) / 1e6 for a, b in zip(times, times[1:])]
        runs[label] = {"requested_fps": fps, "frames": len(times), "achieved_fps": round((len(times) - 1) / span, 2) if span else 0,
                       "frame_gap_ms": summarize(gaps), "change_detect_ms": summarize(costs, 3),
                       "frames_captured_in_1s_after_stop": idle_frames, "latest_frame_dropped_on_stop": p.capture.latest() is None}
    summary = {**stamp("bench_capture", cfg, "hardware-measured"), "region": [region.width, region.height], "seconds_each": seconds, **runs,
               "note": "full-region capture kept in memory only. change detection cost is per frame on the downscaled grid."}
    write_json(out / "capture.json", summary)
    return summary


# ------------------------------------------------------------------ speech replay -> action

def bench_asr(cfg: Config, family: str = "dev") -> dict:
    """synthetic speech wavs replayed at real-time pace through the same queue the mic uses:
    wav -> streaming asr -> final transcript -> controller -> real action -> fixture ground truth. offline."""
    from fixtures.speech import SPEECH_PLAN, speech_tasks
    from pawdive.voice import synth
    from pawdive.voice.asr import ASR_NAME, StreamingAsr
    from pawdive.voice.audio import WavSource
    from pawdive.voice.pipeline import VoicePipeline
    out = ART / "asr"
    wav_dir = out / f"wav_{family}"
    tasks = speech_tasks(family)
    voices = {}
    for t in tasks:
        t["wav"] = wav_dir / f"{t['id']}.wav"
        voices[t["id"]] = synth.synth_wav(t["instruction"], t["wav"], voice_index=t["voice_index"])
    rows = []
    provider = build_provider(cfg)
    t0 = time.perf_counter()
    asr = StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s)
    asr_load_ms = (time.perf_counter() - t0) * 1000
    with Rig(cfg, provider, log_path=out / f"{family}_events.jsonl") as rig, Jsonl(out / f"{family}.jsonl") as raw:
        holder: dict = {}
        pipe = VoicePipeline(rig.ctl, asr, make_source=lambda: holder["src"])
        partials: list[str] = []
        pipe.subscribe(lambda k, d: partials.append(d.get("text", "")) if k == "partial" else None)
        for vname in SPEECH_PLAN[family]:
            fx = rig.use(vname)
            for t in [t for t in tasks if t["variant"] == vname]:
                before = rig.prepare(t.get("setup"))
                rig.fresh_eyes()
                partials.clear()
                n_final = len(pipe.finals)
                dispatches_before = len(rig.log.find("dispatch_begin"))
                src = WavSource(t["wav"], realtime=True)
                holder["src"] = src
                pipe.last_handle = None
                started = pipe.start_listening()
                t_end = time.monotonic() + len(src.pcm) / 16000 + 6
                while time.monotonic() < t_end and len(pipe.finals) == n_final:
                    time.sleep(0.01)
                # nothing may be dispatched off a partial: no dispatch can exist before the final's timestamp
                fin = pipe.finals[-1] if len(pipe.finals) > n_final else None
                early = [r for r in rig.log.find("dispatch_begin")[dispatches_before:] if fin is None or r["t_ns"] < fin.t_wall_ns]
                while time.monotonic() < t_end and pipe.last_handle is None and fin is not None:
                    time.sleep(0.005)
                res = pipe.last_handle.wait(60) if pipe.last_handle else None
                pipe.stop_listening(flush=False)
                time.sleep(0.3)
                delta = state_delta(before, fx.state())
                speech_end_ns = src.t_start_ns + int(src.speech_end_s * 1e9)
                row = {"task": t["id"], "variant": vname, "category": t["category"], "said": t["instruction"], "voice": voices[t["id"]].split(" - ")[0],
                       "mic_opened": started, "heard": fin.text if fin else None, "final_reason": fin.why if fin else None,
                       "partials_seen": len(partials), "dispatches_before_final": len(early),
                       "speech_end_to_final_ms": round((fin.t_wall_ns - speech_end_ns) / 1e6, 1) if fin else None,
                       "final_to_first_action_ms": round((res.t_first_dispatch_ns - fin.t_wall_ns) / 1e6, 1) if res and fin and res.t_first_dispatch_ns else None,
                       "agent_status": res.status if res else None, "agent_detail": res.detail if res else None,
                       "success": delta == t["expect"], "delta": delta, "expect": t["expect"],
                       "false_success": bool(res and res.status == "success" and delta != t["expect"]),
                       "unconfirmed_wrong": bool(res and res.status == "unconfirmed" and delta != t["expect"]),
                       "audio_chunks_dropped": src.dropped}
                raw.write(**row)
                rows.append(row)
                print(f"  {'ok  ' if row['success'] else 'FAIL'} said {t['instruction']!r} heard {row['heard']!r} -> {row['agent_status']}", flush=True)
        pipe.close()
        info = _provider_info(provider)
    summary = {**stamp(f"asr_{family}", cfg, "hardware-measured", **info, asr=ASR_NAME, asr_load_ms=round(asr_load_ms),
                       endpoint_silence_s=cfg.voice.endpoint_silence_s),
               "audio": "SYNTHETIC speech from the Windows SAPI voices, replayed from wav at real-time pace. not a human, not a live mic.",
               "family": family, "commands": len(rows), "success": sum(r["success"] for r in rows),
               "transcript_exact": sum((r["heard"] or "") == r["said"].lower() for r in rows),
               "dispatches_before_final": sum(r["dispatches_before_final"] for r in rows),
               "false_success": sum(r["false_success"] for r in rows),
               "unconfirmed_wrong": sum(r["unconfirmed_wrong"] for r in rows),
               "speech_end_to_final_ms": summarize([r["speech_end_to_final_ms"] for r in rows], 1),
               "final_to_first_action_ms": summarize([r["final_to_first_action_ms"] for r in rows], 1),
               "failed": [{"task": r["task"], "said": r["said"], "heard": r["heard"], "agent": r["agent_status"], "detail": r["agent_detail"]}
                          for r in rows if not r["success"]],
               "raw_file": f"{family}.jsonl",
               "note": "speech_end_to_final includes the endpointer's required trailing silence; final_to_first_action is everything after that."}
    write_json(out / f"{family}.json", summary)
    return summary


# ------------------------------------------------------------------ soak

_SOAK_FAST = ["click Apply", "toggle Enable notifications", "select High", "select Low", "press Add one", "scroll down in the list",
              "click Save draft", "open the View menu and choose Compact mode", "type soak test into the Note field", "toggle Auto-save"]
_SOAK_VIS = ["click the star icon", "click the Turbo chip", "click the blue circle", "click the heart icon", "click the Quiet chip"]


def soak(cfg: Config, minutes: float = 15.0, period_s: float = 4.0) -> dict:
    """keep it armed and busy for a while at a gentle pace and watch for leaks, crashes and strays."""
    import psutil
    out = ART / "soak"
    me = psutil.Process()
    gpu = GpuSampler(1.0)
    provider = build_provider(cfg)
    samples, rows = [], []
    t0 = time.monotonic()
    crashed = None

    def sample() -> dict:
        kids = me.children(recursive=True)
        names = {}
        for k in kids:
            try:
                names[k.name().lower()] = names.get(k.name().lower(), 0) + k.memory_info().rss
            except psutil.Error:
                pass
        used, temp = gpu.read()
        return {"t_s": round(time.monotonic() - t0, 1), "rss_self_mib": round(me.memory_info().rss / 2**20, 1),
                "rss_llama_mib": round(names.get("llama-server.exe", 0) / 2**20, 1),
                "rss_fixture_mib": round(names.get("python.exe", 0) / 2**20, 1), "threads_self": me.num_threads(),
                "gpu_used_mib": round(used), "gpu_temp_c": temp, "llama_alive": provider.server.alive()}

    with Rig(cfg, provider, log_path=out / "soak_events.jsonl") as rig, Jsonl(out / "soak.jsonl") as raw:
        fx = rig.use("dev0")
        ctl = rig.ctl
        i, next_sample = 0, 0.0
        try:
            while time.monotonic() - t0 < minutes * 60:
                if time.monotonic() - t0 >= next_sample:
                    samples.append(sample())
                    next_sample += 10.0
                if i % 40 == 39:
                    fx.reset()
                text = _SOAK_VIS[(i // 4) % len(_SOAK_VIS)] if i % 4 == 3 else _SOAK_FAST[i % len(_SOAK_FAST)]
                rig.ensure_ready()
                before = fx.state()
                res = ctl.submit(text).wait(60)
                time.sleep(0.15)
                changed = state_delta(before, fx.state()) != {}
                row = {"i": i, "t_s": round(time.monotonic() - t0, 1), "command": text, "agent_status": res.status,
                       "fixture_changed": changed, "ms_total": round(res.ms_total, 1) if res.ms_total else None}
                raw.write(**row)
                rows.append(row)
                i += 1
                time.sleep(max(0.2, period_s - (res.ms_total or 0) / 1000))
        except Exception as e:      # a crash here is a result, not something to hide
            crashed = f"{type(e).__name__}: {e}"
        samples.append(sample())
        llama_alive_at_end = provider.server.alive()
        # wind down the way a user would, and check nothing is left running or held
        ctl.stop("soak_end")
        paused = ctl.sm.state.value
        cap_after_stop = ctl.perception.active
        held = ctl.executor.input.held()
        ctl.disarm("soak_end")
        frames_before = len(ctl.perception.frame_times_ns)
        time.sleep(1.0)
        frames_after_disarm = len(ctl.perception.frame_times_ns) - frames_before
        rearms = rig.rearms
        info = _provider_info(provider)
    time.sleep(0.5)
    strays = [t.name for t in threading.enumerate() if t.name.startswith("pawdive") and t.is_alive() and t.name != "pawdive-nvml"]
    q = max(1, len(samples) // 6)
    first, last = samples[:q], samples[-q:]
    avg = lambda xs, k: round(sum(x[k] for x in xs) / len(xs), 1)  # noqa: E731
    ok_status = ("success", "unconfirmed", "unknown")
    summary = {**stamp("soak", cfg, "hardware-measured", **info), "minutes_requested": minutes,
               "minutes_run": round((samples[-1]["t_s"]) / 60, 2), "tasks": len(rows),
               "tasks_ok": sum(r["agent_status"] in ok_status for r in rows),
               "status_counts": {s: sum(r["agent_status"] == s for r in rows) for s in sorted({r["agent_status"] for r in rows})},
               "crashed": crashed, "llama_alive_at_end": llama_alive_at_end, "llama_alive_all_samples": all(s["llama_alive"] for s in samples),
               "harness_rearms": rearms,
               "rss_self_mib": {"first": avg(first, "rss_self_mib"), "last": avg(last, "rss_self_mib"), "max": max(s["rss_self_mib"] for s in samples)},
               "rss_llama_mib": {"first": avg(first, "rss_llama_mib"), "last": avg(last, "rss_llama_mib"), "max": max(s["rss_llama_mib"] for s in samples)},
               "gpu_used_mib": {"first": avg(first, "gpu_used_mib"), "last": avg(last, "gpu_used_mib"), "max": max(s["gpu_used_mib"] for s in samples)},
               "gpu_temp_c_max": max(s["gpu_temp_c"] for s in samples), "threads_self": {"first": first[0]["threads_self"], "last": last[-1]["threads_self"]},
               "after_stop": {"state": paused, "capture_active": cap_after_stop, "held_input": held},
               "after_disarm": {"frames_captured_in_1s": frames_after_disarm},
               "stray_threads_after_shutdown": strays, "samples": samples, "raw_file": "soak.jsonl"}
    write_json(out / "soak.json", summary)
    return summary


# ------------------------------------------------------------------ sequential vs hybrid

def compare_modes(cfg: Config) -> dict:
    """needs eval dev_hybrid and dev_sequential to exist. just lines them up."""
    import json
    out = ART / "eval"
    a = json.loads((out / "dev_hybrid.json").read_text(encoding="utf-8"))
    b = json.loads((out / "dev_sequential.json").read_text(encoding="utf-8"))
    rows = []
    for name, key in (("accessible fast path", "fast"), ("visual only", "visual_only"), ("multi-step", "multi_step")):
        rows.append([name, f"{b[key]['success']}/{b[key]['n']}", f"{a[key]['success']}/{a[key]['n']}",
                     b["ms_to_first_action"][key].get("p50"), a["ms_to_first_action"][key].get("p50"),
                     b["ms_total"][key].get("p50"), a["ms_total"][key].get("p50")])
    summary = {**stamp("compare_modes", cfg, "hardware-measured"), "hybrid": {k: a[k] for k in ("success", "tasks", "fast", "visual_only", "multi_step", "ms_to_first_action", "ms_total", "inference_calls", "false_success", "source_digest")},
               "sequential": {k: b[k] for k in ("success", "tasks", "fast", "visual_only", "multi_step", "ms_to_first_action", "ms_total", "inference_calls", "false_success", "source_digest")}}
    write_json(out / "compare.json", summary)
    md = ["# Sequential baseline vs hybrid (dev task set)", "",
          f"Same {a['tasks']} dev tasks, same model ({a['provider']}), same gate and executor. "
          "Sequential = screenshot, block on the model, act, fixed 0.5 s sleep, no accessibility path, no verification. "
          "Hybrid = accessibility fast path where it can, model only where it must, change-driven verification.", "",
          md_table(["slice", "sequential pass", "hybrid pass", "seq first action p50 ms", "hybrid first action p50 ms", "seq total p50 ms", "hybrid total p50 ms"], rows), "",
          f"Totals: sequential {b['success']}/{b['tasks']}, hybrid {a['success']}/{a['tasks']}. Model calls: sequential {b['inference_calls']}, hybrid {a['inference_calls']}. "
          "Sequential totals include its fixed sleeps, which is the point: that's what waiting blindly costs. "
          "Sequential never verifies, so it reports every task as unverified.", ""]
    (out / "compare.md").write_text("\n".join(md), encoding="utf-8")
    return summary
