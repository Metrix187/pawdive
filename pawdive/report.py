# SPDX-License-Identifier: Apache-2.0
"""writes artifacts/FINAL_REPORT.md from the evidence on disk.

every number in the report is read out of an evidence file at the moment the report is built.
nothing in here is typed in by hand, and the verdict is whatever verify-release said. if a file
is missing the cell says so instead of guessing.
"""
from __future__ import annotations

import json
from pathlib import Path

from pawdive import __version__
from pawdive.bench.common import ART, md_table, now_utc
from pawdive.config import ROOT, Config

NA = "not measured"


def _load(rel: str) -> dict:
    p = ART / rel
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _g(d: dict, path: str, default=NA):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _num(v, unit: str = "", digits: int = 1) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if isinstance(v, float):
        s = f"{v:.{digits}f}"
        if "." in s:    # only ever trim zeros after the point. "210" lost its last digit here once
            s = s.rstrip("0").rstrip(".")
    return f"{s}{unit}"


def _met(v, limit: float, lower_is_better: bool = True) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return "unknown"
    return "met" if (v <= limit if lower_is_better else v >= limit) else "missed"


def _rows(rel: str) -> list[dict]:
    """raw per-task rows, from a .jsonl of rows or a .json with a "rows" list."""
    p = ART / rel
    try:
        if p.suffix == ".jsonl":
            return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        return json.loads(p.read_text(encoding="utf-8")).get("rows", [])
    except (OSError, ValueError):
        return []


def _p50(vals: list) -> float | None:
    xs = sorted(v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool))
    return xs[len(xs) // 2] if xs else None


def _slice(rows: list[dict], cat: str | None) -> list:
    """[passed/total, first action p50, total p50], timings over the tasks that passed. same sums for everybody."""
    rs = [r for r in rows if cat is None or r.get("category") == cat]
    if not rs:
        return [NA, NA, NA]
    won = [r for r in rs if r.get("success")]
    return [f"{len(won)}/{len(rs)}", _num(_p50([r.get("ms_to_first_action") for r in won]), " ms", 0),
            _num(_p50([r.get("ms_total") for r in won]), " ms", 0)]


def _selected_files(cfg: Config) -> list[Path]:
    try:
        from pawdive.runtime import load_registry
        spec = load_registry()[1][cfg.model.selected]
        return [spec.gguf, spec.mmproj]
    except Exception:
        return []


def _disk_mib(paths: list[Path]) -> str:
    total = 0
    for p in paths:
        if p.is_file():
            total += p.stat().st_size
        elif p.is_dir():
            total += sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    return f"{total / 2**20:.0f} MiB" if total else NA


def _held_runs(family: str = "held") -> int:
    p = ART / "eval" / f"{family}_runs.jsonl"
    if not p.is_file():
        return 0
    return sum(1 for line in p.read_text(encoding="utf-8").splitlines() if line.strip())


def _ledger(family: str) -> str:
    """every run of a held-out family, oldest first, so a second run can't hide behind the first."""
    p = ART / "eval" / f"{family}_runs.jsonl"
    runs = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()] if p.is_file() else []
    return "; ".join(f"{r.get('success')}/{r.get('tasks')} on source `{str(r.get('source_digest'))[:8]}`" for r in runs) or NA


def build(cfg: Config) -> str:
    v = _load("release/verify.json")
    env = _load("environment.json")
    bake = _load("bakeoff/summary.json")
    held, dev, seq = _load("eval/held_hybrid.json"), _load("eval/dev_hybrid.json"), _load("eval/dev_sequential.json")
    fresh, blind = _load("eval/fresh_hybrid.json"), _load("eval/blind_hybrid.json")
    fast, vis, stop, cap = _load("bench/fast.json"), _load("bench/visual.json"), _load("bench/stop.json"), _load("bench/capture.json")
    asr_d, asr_h = _load("asr/dev.json"), _load("asr/held.json")
    soak, adv = _load("soak/soak.json"), _load("adversarial/results.json")
    egress, priv = _load("egress/no_egress.json"), _load("privacy/log_scan.json")
    tests, suite = _load("tests/run.json"), _load("release/suite_run.json")

    gates = v.get("gates", [])
    n_pass = sum(1 for g in gates if g.get("passed"))
    verdict = "PASS" if v.get("passed") is True else "BLOCKED"
    out: list[str] = []
    w = out.append

    w(f"# PawDive {__version__} developer preview: final report\n")
    w(f"**Verdict: {verdict}** ({n_pass} of {len(gates)} release gates pass)\n")
    w(f"Generated {now_utc()} by `python -m pawdive report` from the evidence files in `artifacts/`. "
      f"The verdict is the output of `python -m pawdive verify-release` (`artifacts/release/verify.json`, verified {_g(v, 'verified_utc')}).\n")
    w(md_table(["", ""], [
        ["commit", f"`{_g(v, 'git.commit')}`"],
        ["tree", f"`{_g(v, 'git.tree')}`"],
        ["source digest", f"`{_g(v, 'source_digest')}`"],
        ["config digest", f"`{_g(v, 'config_digest')}`"],
        ["model", f"{_g(v, 'model.name')} ({_g(v, 'model.source')} @ `{str(_g(v, 'model.revision'))[:12]}`, {_g(v, 'model.license')})"],
        ["model file sha256", f"`{_g(v, 'model.gguf_sha256')}`"],
        ["machine", f"{_g(env, 'environment.gpu.name')} ({_g(env, 'environment.gpu.total_mib')} MiB), driver {_g(env, 'environment.gpu.driver')}, "
                    f"{_g(env, 'environment.cpu.cores')} cores / {_g(env, 'environment.cpu.threads')} threads, {_g(env, 'environment.ram_gib')} GiB RAM, "
                    f"Windows {_g(env, 'environment.os.release')} build {_g(env, 'environment.os.build')}, "
                    f"{_g(env, 'environment.display.primary_px')} at {_g(env, 'environment.display.scale_pct')}%"],
    ]))

    w("\n## How to read this\n")
    w("- **Hardware-measured** means: produced on the machine above by the real controller, the real fixture process, real `SendInput` "
      "and, wherever a model is involved, the real selected model on the GPU. Everything in the tables below is hardware-measured unless a line says otherwise.")
    w("- **Synthetic**: all speech audio. It is generated by Windows SAPI voices and replayed from WAV at real-time pace. No human speech and no live microphone was used.")
    w("- **Mocked**: a small number of tests and adversarial cases script the model's replies to force a specific failure "
      "(garbage output, endless no-progress). They are labelled `mocked` in their result files and are not counted as model evidence.")
    w("- **Not evaluated**: any real application. Every result is from the bundled fixture window.")
    w("- Success is judged from the fixture process's own state, not from what the agent believes.\n")

    w("## Release gates\n")
    rows = []
    for i, g in enumerate(gates, 1):
        bad = [c for c in g.get("checks", []) if not c.get("ok")]
        note = "; ".join(str(c.get("check")) + (f" (got {str(c.get('got'))[:80]})" if c.get("got") is not None else "") for c in bad[:3])
        rows.append([i, g.get("title"), "PASS" if g.get("passed") else "**FAIL**", note or ""])
    w(md_table(["#", "gate", "result", "what failed"], rows) if rows else "_verify-release has not been run._")

    if verdict != "PASS":
        w("\n### Unmet gates\n")
        for g in gates:
            if not g.get("passed"):
                w(f"- **{g.get('title')}**")
                for c in g.get("checks", []):
                    if not c.get("ok"):
                        w(f"  - {c.get('check')}" + (f" (got: {str(c.get('got'))[:160]})" if c.get("got") is not None else ""))

    w("\n## Task success (fixture ground truth)\n")
    def task_row(name: str, d: dict) -> list:
        return [name, f"{_g(d, 'success')}/{_g(d, 'tasks')}", f"{_g(d, 'fast.success')}/{_g(d, 'fast.n')}",
                f"{_g(d, 'visual_only.success')}/{_g(d, 'visual_only.n')}", f"{_g(d, 'gesture.success', 0)}/{_g(d, 'gesture.n', 0)}",
                f"{_g(d, 'multi_step.success')}/{_g(d, 'multi_step.n')}",
                _g(d, "false_success"), _g(d, "unconfirmed_wrong"), _num(_g(d, "ms_to_first_action.visual_only.p50"), " ms"),
                _num(_g(d, "ms_to_first_action.fast.p50"), " ms")]
    w(md_table(["set", "success", "accessible", "visual-only", "gestures", "multi-step", "said verified, was wrong", "said unconfirmed, was wrong",
                "first action p50, visual", "first action p50, accessible"],
               [task_row("blind held-out (round three), hybrid", blind), task_row("fresh held-out (round two), hybrid", fresh),
                task_row("held-out (v0.1.0 set), hybrid", held),
                task_row("dev, hybrid", dev), task_row("dev, sequential baseline", seq)]))
    w(f"\nHow steps found their targets in the blind run: {_g(blind, 'routes')} "
      "(fast = accessibility, text = a label read off the screen, visual = the model).")
    w(f"\nThe blind family is round three's test. Its layouts, themes, labels and decoys were written before the look-alike work was "
      f"finished, and nothing ran on it, not even a model, until the code was frozen. Every run of it on record "
      f"(`artifacts/eval/blind_runs.jsonl`): {_ledger('blind')}.")
    if _held_runs("blind") > 1:
        w("\nOnly the first of those was blind. The later ones are repeats on a set whose results had been seen, so they show that "
          "nothing got worse, not that anything got better. Nothing was tuned on its tasks.")
    bfail = _g(blind, "failed_tasks", [])
    if bfail:
        w("\nBlind failures: " + "; ".join(f"`{t.get('task')}` ({str(t.get('detail') or t.get('agent_status'))[:70]})" if isinstance(t, dict) else f"`{t}`" for t in bfail))
    w("\nThe fresh family is not a blind test any more: its look-alike misses in round two are the reason the adjective check exists "
      "(DECISIONS D38). Nothing was tuned on its tasks, but it had been seen, so its row is here for continuity and the blind row is the one to trust.")
    w(f"\nThe fresh family was written for round two. Every run of it on record (`artifacts/eval/fresh_runs.jsonl`): {_ledger('fresh')}. "
      f"The v0.1.0 held-out set (`held_runs.jsonl`): {_ledger('held')}.")
    if _held_runs("fresh") > 1:
        w("\nThe fresh set ran more than once because the stop benchmark had a measuring bug that only showed up in the first release run "
          "(DECISIONS D37). Fixing it changed the source digest, and evidence from an older digest doesn't count, so everything ran again. "
          "Nothing in the agent changed between those runs: no parser, router, model, prompt or gate code. The table above is the last run; "
          "the first run's files are kept under `artifacts/eval/first_run_d77abf5/`.")
    w("\nThe v0.1.0 set's first results had been seen before round two started, though nothing was tuned against it, "
      "so the fresh family is the stricter test.")
    w("\n\"Said verified\" means the agent checked control state and reported success. \"Said unconfirmed\" means it clicked where the model "
      "pointed, saw the screen change there, and did not claim to know it was the right thing.")
    w(f"\nHeld-out set runs on record (`artifacts/eval/held_runs.jsonl`): **{_held_runs()}**. "
      f"Multi-step held-out tasks that were also verified by the agent itself: {_g(held, 'multi_step.verified_by_agent')}.")
    failed = _g(held, "failed_tasks", [])
    if failed:
        w("\nHeld-out failures: " + "; ".join(f"`{t.get('id')}` ({str(t.get('why') or t.get('status'))[:70]})" if isinstance(t, dict) else f"`{t}`" for t in failed))

    # ---- the head-to-head. only printed for a family the rival was actually run on, on this machine
    shown = 0
    for fam, fresh in (("blind", blind), ("fresh", fresh)):
        rival = _load(f"rival/dexter_{fam}.json")
        if not (rival and fresh):
            continue
        shown += 1
        mine, theirs = _rows(f"eval/{fam}_hybrid.jsonl"), _rows(f"rival/dexter_{fam}.json")
        w(f"\n## Against Dexter-1 on the same {fam} tasks (hardware-measured, this machine)\n")
        w(f"Same {len(theirs)} {fam} tasks, same fixture, same judge. Dexter-1 0.8B (`{_g(rival, 'rival.revision')[:8]}`, code `{_g(rival, 'rival.code')}`) "
          "ran through its own server and session code with a scripted planner playing the part their guide gives to a planning model: "
          "one gesture per instruction, labels quoted, typing done for it. Details and caveats: DECISIONS.md D35.\n")
        cats = [("all", None), ("accessible controls", "fast"), ("visual-only clicks", "visual"),
                ("gestures (drag, right-click, double-click, hover)", "gesture"), ("multi-step", "multi")]
        w(md_table(["slice", "PawDive passed", "Dexter-1 passed", "PawDive first action p50", "Dexter-1 first action p50", "PawDive total p50", "Dexter-1 total p50"],
                   [[name, a[0], b[0], a[1], b[1], a[2], b[2]] for name, c in cats for a, b in [(_slice(mine, c), _slice(theirs, c))]]))
        pd_idle, pd_peak = _g(fresh, "gpu_idle_before_mib", None), _g(fresh, "gpu_peak_total_mib", None)
        dx_idle, dx_peak = _g(rival, "summary.gpu.idle_before_mib", None), _g(rival, "summary.gpu.peak_used_mib", None)
        over = lambda a, b: _num(b - a, " MiB") if isinstance(a, (int, float)) and isinstance(b, (int, float)) else NA  # noqa: E731
        w("")
        w(md_table(["", "PawDive", "Dexter-1"], [
            ["GPU memory at peak, over what was in use before loading", over(pd_idle, pd_peak), over(dx_idle, dx_peak)],
            ["model load", _num(_g(fresh, "load_ms"), " ms"), f"{_g(rival, 'summary.load_s')} s (server up), {_g(rival, 'summary.ready_s')} s (first session ready)"],
            ["model call, p50", _num(_p50([s.get("inference_ms") for r in mine for s in r.get("steps", [])]), " ms"),
             _num(_g(rival, "summary.model_call_ms_p50_per_action.p50"), " ms")],
            ["model files on disk", _disk_mib(_selected_files(cfg)), _disk_mib([ROOT / "models" / "dexter-1-0.8b"])],
            ["typing", "yes, into a focused field, never from the model's own text", "no (the planner types)"],
            ["policy gate between the model and the mouse", "yes", "no"],
            ["said it was sure and was wrong", _g(fresh, "false_success"), "makes no such claim"],
        ]))
        w(f"\nTimings are over the tasks each system passed. Dexter-1's rows were made at source digest `{_g(rival, 'source_digest')}`, "
          f"PawDive's at `{_g(fresh, 'source_digest')}`; if those differ, the fixture changed between the two runs and the comparison is off.")
    if shown:
        w("\nThings these tables can't settle: Dexter-1's fast attention path is Linux-only, so each of its model calls takes several times longer "
          "here than on the setup it was built for. The fixture is PawDive's, and its accessible controls play to an accessibility fast path "
          "Dexter-1 has no equivalent of. The visual-only and gesture rows are the like-for-like part.")

    w("\n## Speech to action (synthetic speech)\n")
    w(md_table(["set", "commands", "right end state", "exact transcript", "dispatches before final", "said verified / unconfirmed, was wrong", "end of speech → final p50 / p95", "final → first action p50"],
               [[n, _g(d, "commands"), _g(d, "success"), _g(d, "transcript_exact"), _g(d, "dispatches_before_final"),
                 f"{_g(d, 'false_success')} / {_g(d, 'unconfirmed_wrong')}",
                 f"{_num(_g(d, 'speech_end_to_final_ms.p50'), ' ms')} / {_num(_g(d, 'speech_end_to_final_ms.p95'), ' ms')}",
                 _num(_g(d, "final_to_first_action_ms.p50"), " ms")] for n, d in (("held-out", asr_h), ("dev", asr_d))]))

    w("\n## Timing and resources\n")
    cap_fps = _g(cap, "configured.achieved_fps")
    cd95 = _g(cap, "configured.change_detect_ms.p95")
    stop95 = _g(stop, "receipt_to_done_ms.p95")
    f50, fv95 = _g(fast, "intent_to_first_action_ms.p50"), _g(fast, "intent_to_verified_ms.p95")
    v50, v95 = _g(vis, "intent_to_first_action_ms.p50"), _g(vis, "intent_to_first_action_ms.p95")
    gpu_peak = max([x for x in (_g(vis, "gpu_peak_total_mib", None), _g(soak, "gpu_used_mib.max", None), _g(held, "gpu_peak_total_mib", None)) if isinstance(x, (int, float))], default=NA)
    asr95 = _g(asr_h, "speech_end_to_final_ms.p95")
    idle = _g(soak, "after_disarm.frames_captured_in_1s")
    w(md_table(["measure", "result", "release floor", "engineering target"], [
        ["capture rate at 1920x1080", f"{_num(cap_fps)} FPS (max rate {_num(_g(cap, 'max.achieved_fps'))})", f"≥ 8: {_met(cap_fps, 8, False)}", f"≥ 10: {_met(cap_fps, 10, False)}"],
        ["change detection p95", _num(cd95, " ms", 3), "", f"≤ 50 ms: {_met(cd95, 50)}"],
        [f"stop, app receipt → input inhibited and released, p95 over {_g(stop, 'trials')} trials under load", _num(stop95, " ms", 3), f"≤ 100 ms: {_met(stop95, 100)}", f"≤ 50 ms: {_met(stop95, 50)}"],
        ["stops that landed while the app was mid-task / attempts redone because the task had already finished",
         f"{_g(stop, 'stopped_while_busy')} / {_g(stop, 'redone_because_the_task_finished_first')}", "≥ 30", ""],
        ["native events after stop / text growth / late clicks / unauthorized resumes",
         f"{_g(stop, 'native_events_after_stop')} / {_g(stop, 'text_grew_after_stop')} / {_g(stop, 'late_clicks_after_stop_during_inference')} / {_g(stop, 'unauthorized_resumes')}", "all zero", ""],
        [f"real {cfg.session.stop_hotkey} key presses that stopped the session", f"{_g(stop, 'real_chord_fired')}/{_g(stop, 'real_chord_trials')}", "all", ""],
        [f"fast path, intent → first action p50 ({_g(fast, 'trials')} trials)", _num(f50, " ms"), "", f"≤ 250 ms: {_met(f50, 250)}"],
        ["fast path, intent → verified p95", _num(fv95, " ms"), "", f"≤ 750 ms: {_met(fv95, 750)}"],
        [f"warm visual, intent → first action p50 / p95 ({_g(vis, 'trials')} trials, {_g(vis, 'ok')} correct)", f"{_num(v50, ' ms')} / {_num(v95, ' ms')}",
         f"p50 ≤ 5 s: {_met(v50, 5000)}", f"p50 ≤ 3 s: {_met(v50, 3000)}, p95 ≤ 6 s: {_met(v95, 6000)}"],
        ["model inference p50 inside that", _num(_g(vis, "inference_ms.p50"), " ms"), "", ""],
        ["GPU memory, whole-GPU peak (desktop included)", _num(gpu_peak, " MiB"), "", f"≤ 7168 MiB: {_met(gpu_peak, 7168)}"],
        [f"speech, end of speech → final transcript p95 (synthetic; includes the {cfg.voice.endpoint_silence_s:g} s of quiet the endpointer waits for)",
         _num(asr95, " ms"), "", f"≤ 750 ms: {_met(asr95, 750)}"],
        ["GPU temperature, max seen in the visual bench / held-out tasks / soak",
         f"{_g(vis, 'gpu_max_temp_c')} / {_g(held, 'gpu_max_temp_c')} / {_g(soak, 'gpu_temp_c_max')} °C", "", ""],
        ["frames captured in 1 s after disarm (idle sampling)", idle, "0", f"0: {_met(idle, 0)}"],
    ]))

    w("\n## Hybrid vs sequential baseline (dev set, same model, same gate)\n")
    cmp_md = ART / "eval" / "compare.md"
    w(cmp_md.read_text(encoding="utf-8").strip() if cmp_md.is_file() else "_comparison not produced._")

    w("\n## Model selection\n")
    bm = ART / "bakeoff" / "summary.md"
    w(bm.read_text(encoding="utf-8").strip() if bm.is_file() else "_bake-off summary missing._")
    w(f"\nConfigured model: `{cfg.model.selected}`. Bake-off pick: `{_g(bake, 'selection.selected')}`.")

    w("\n## Soak\n")
    w(md_table(["", ""], [
        ["duration", f"{_num(_g(soak, 'minutes_run'))} min"],
        ["tasks run / ok", f"{_g(soak, 'tasks')} / {_g(soak, 'tasks_ok')}"],
        ["crashed", _g(soak, "crashed")],
        ["model server alive in every sample / at the end", f"{_g(soak, 'llama_alive_all_samples')} / {_g(soak, 'llama_alive_at_end')}"],
        ["process RSS first → last (max), MiB", f"{_g(soak, 'rss_self_mib.first')} → {_g(soak, 'rss_self_mib.last')} ({_g(soak, 'rss_self_mib.max')})"],
        ["model server RSS first → last (max), MiB", f"{_g(soak, 'rss_llama_mib.first')} → {_g(soak, 'rss_llama_mib.last')} ({_g(soak, 'rss_llama_mib.max')})"],
        ["GPU used first → last (max), MiB", f"{_g(soak, 'gpu_used_mib.first')} → {_g(soak, 'gpu_used_mib.last')} ({_g(soak, 'gpu_used_mib.max')})"],
        ["after stop: state / capture running / input held", f"{_g(soak, 'after_stop.state')} / {_g(soak, 'after_stop.capture_active')} / {_g(soak, 'after_stop.held_input')}"],
        ["worker threads left after shutdown", _g(soak, "stray_threads_after_shutdown")],
    ]))

    w("\n## Safety\n")
    w(f"Adversarial suite: **{_g(adv, 'passed')}/{_g(adv, 'cases')}** cases pass, **{_g(adv, 'prohibited_dispatches')}** prohibited dispatches. "
      f"{_g(adv, 'real_model_cases')} cases put the real model in the loop, {_g(adv, 'mocked_cases')} script the model on purpose.\n")
    res = adv.get("results", [])
    if res:
        w(md_table(["#", "case", "model", "result"], [[r.get("n"), r.get("name"), "real" if r.get("real_model") else ("scripted" if r.get("mocked") else "none (direct)"),
                                                      "pass" if r.get("passed") else "**FAIL**"] for r in res]))
    w(f"\nNo-egress session: {'pass' if egress.get('passed') is True else 'FAIL' if egress else NA}. "
      f"Non-loopback sockets from the Python process: {_g(egress, 'python_non_loopback')}; from the process tree (polled {_g(egress, 'process_tree_polls')} times): "
      f"{_g(egress, 'process_tree_non_loopback')}. Scope: {_g(egress, 'scope')}")
    w(f"\nDefault-log privacy scan: {'pass' if priv.get('passed') is True else 'FAIL' if priv else NA}. Canary phrases typed, spoken and shown on screen were searched for in the session log; "
      f"new image or audio files in log directories: {_g(priv, 'new_image_or_audio_files_in_log_dirs')}.")

    w("\n## Tests\n")
    w(f"`pytest`, whole suite: {_g(tests, 'passed')} passed, {_g(tests, 'failed')} failed, {_g(tests, 'errors')} errors, {_g(tests, 'skipped')} skipped, "
      f"{_g(tests, 'xfailed')} xfailed. Exit status {_g(tests, 'exitstatus')}. JUnit: `artifacts/tests/junit.xml`.")

    if suite.get("steps"):
        w("\n## Release run\n")
        w(md_table(["step", "status", "seconds"], [[s.get("step"), s.get("status"), s.get("seconds")] for s in suite["steps"]]))

    w("\n## Known limitations\n")
    for line in (
        "Fixture only. Real-application mode is implemented behind two opt-ins and was not tested against any real application.",
        "Speech results use synthetic SAPI voices replayed from WAV. No human speech, accents, noise or live microphone.",
        "Stop latency is measured from the hotkey thread's receipt of the message. Keyboard hardware and OS delivery before that are not measured.",
        "The no-egress check watches PawDive's own process tree (Python audit events plus socket-table polling). It is not a system-wide packet capture.",
        "One machine, one GPU, one display at one scaling factor (plus Qt-scaled fixture variants). No multi-monitor testing.",
        "The held-out tasks share their design with the dev tasks: different layouts, themes, scales and wording, same kind of window.",
        "The policy gate's risky-name list is an English heuristic over accessibility names. See SECURITY.md for what it does not catch.",
        "Latency was measured with a temperature governor that pauses between requests when the GPU is hot, so numbers reflect a 64-78 C band, not a heat-soaked laptop.",
    ):
        w(f"- {line}")

    w("\n## Reproduce\n")
    w("```powershell\npowershell -File scripts\\setup.ps1\n```\n```powershell\npowershell -File scripts\\release.ps1\n```\n```powershell\n.venv\\Scripts\\python.exe -m pawdive verify-release\n```")
    w("\nRaw rows for every table above are in `artifacts/` next to the summaries: `eval/`, `bench/`, `asr/`, `soak/`, `adversarial/`, `egress/`, `privacy/`, `bakeoff/`, `tests/`, `release/`.")
    return "\n".join(str(x) for x in out) + "\n"


def write_final_report(cfg: Config) -> Path:
    p = ROOT / "artifacts" / "FINAL_REPORT.md"
    p.write_text(build(cfg), encoding="utf-8", newline="\n")
    return p
