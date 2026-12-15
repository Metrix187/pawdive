# SPDX-License-Identifier: Apache-2.0
"""release evidence: making it (`bench release`), packaging, and judging it (`verify-release`).

verify-release doesn't run anything. it reads the evidence files on disk and decides, gate by gate,
whether they prove what the release claims. every threshold lives in this file and nowhere else.

an evidence file only counts if it
  - exists and parses,
  - says it was hardware-measured (not mocked, simulated or synthetic) with a real model,
  - was produced by exactly the source and config that are on disk now (digest match).
anything else is reported as missing / mocked / stale and the gate fails. there is no flag to waive a gate.
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from pawdive import __version__
from pawdive.bench.common import ART, md_table, now_utc, stamp, write_json
from pawdive.config import ROOT, Config, resolve
from pawdive.runtime import git_state, load_registry, sha256_file, source_digest

DIST = ROOT / "dist"
REQUIRED_DOCS = ["README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "SECURITY.md", "PRIVACY.md", "PROGRESS.md", "DECISIONS.md",
                 "pyproject.toml", "requirements.lock", "config/default.toml", "config/models.toml", "config/artifacts.lock.json",
                 "docs/architecture.md", "docs/benchmark-protocol.md", "docs/release-checklist.md",
                 "scripts/setup.ps1", "scripts/launch.ps1", "scripts/download-models.ps1", "scripts/benchmark.ps1", "scripts/release.ps1"]
SOURCE_PATHS = ["pawdive", "fixtures", "config", "tests", "scripts", "docs", "pyproject.toml", "requirements.lock", "README.md",
                "LICENSE", "THIRD_PARTY_NOTICES.md", "SECURITY.md", "PRIVACY.md"]
MIN_TESTS = 150
SOAK_MINUTES = 15.0


def _git(*a) -> str:
    git = "C:/Program Files/Git/cmd/git.exe" if Path("C:/Program Files/Git/cmd/git.exe").is_file() else "git"
    try:
        return subprocess.run([git, "-C", str(ROOT), *a], capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return "?"


# ------------------------------------------------------------------ reading evidence

class Evidence:
    def __init__(self, cfg: Config):
        self.src, self.cfgd = source_digest(), cfg.digest()
        self.files: dict[str, dict] = {}

    def get(self, rel: str, bind: bool = True) -> tuple[dict | None, str | None]:
        """(data, problem). problem is a short reason the file can't be used, or None."""
        p = ART / rel
        info = self.files.setdefault(rel, {"present": p.is_file()})
        if not p.is_file():
            return None, f"missing: artifacts/{rel}"
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return None, f"unreadable: artifacts/{rel}"
        info.update(created_utc=d.get("created_utc"), source_digest=d.get("source_digest"), evidence_class=d.get("evidence_class"),
                    commit=(d.get("git") or {}).get("commit"), sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        if d.get("schema") != 1 or not d.get("created_utc"):
            return None, f"not a stamped evidence file: artifacts/{rel}"
        if d.get("evidence_class") != "hardware-measured":
            return None, f"evidence class is '{d.get('evidence_class')}', not hardware-measured: artifacts/{rel}"
        if d.get("is_fake") is True or "FAKE" in str(d.get("provider", "")):
            return None, f"produced with the fake model: artifacts/{rel}"
        if bind and d.get("source_digest") != self.src:
            return None, f"stale (made from different source {d.get('source_digest')}, now {self.src}): artifacts/{rel}"
        if bind and d.get("config_digest") != self.cfgd:
            return None, f"stale (made with a different config): artifacts/{rel}"
        raw = d.get("raw_file")
        if raw and not (p.parent / raw).is_file():
            return None, f"raw data file {raw} is gone: artifacts/{rel}"
        return d, None


class Gate:
    def __init__(self, gid: str, title: str):
        self.id, self.title = gid, title
        self.checks: list[dict] = []

    def need(self, ok, what: str, got=None) -> bool:
        self.checks.append({"ok": bool(ok), "check": what, "got": got})
        return bool(ok)

    def problem(self, why: str) -> None:
        self.checks.append({"ok": False, "check": why, "got": None})

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c["ok"] for c in self.checks)


def _doc_check(env: dict, name: str) -> bool:
    hits = [c for c in env.get("checks", []) if c["check"] == name]
    return bool(hits) and all(c["ok"] for c in hits)


def _junit() -> dict | None:
    p = ART / "tests" / "junit.xml"
    if not p.is_file():
        return None
    try:
        root = ET.parse(p).getroot()
    except ET.ParseError:
        return None
    cases = list(root.iter("testcase"))
    bad = lambda c: any(c.find(t) is not None for t in ("failure", "error", "skipped"))  # noqa: E731
    return {"tests": len(cases), "not_passed": [f"{c.get('classname')}::{c.get('name')}" for c in cases if bad(c)],
            "skipped": sum(c.find("skipped") is not None for c in cases),
            "by_module": {m: sum(1 for c in cases if (c.get("classname") or "").endswith(m) and not bad(c))
                          for m in ("test_overlay", "test_integration_fixture", "test_integration_model", "test_integration_voice", "test_zz_adversarial")}}


# ------------------------------------------------------------------ the gates

def evaluate(cfg: Config) -> dict:
    ev = Evidence(cfg)
    gates: list[Gate] = []

    def gate(gid, title) -> Gate:
        g = Gate(gid, title)
        gates.append(g)
        return g

    def load(g: Gate, rel: str, bind: bool = True) -> dict | None:
        d, why = ev.get(rel, bind)
        if why:
            g.problem(why)
        return d

    # 1. it installs and starts
    g = gate("setup_launch", "Clean documented setup and launch on this machine")
    env = load(g, "environment.json")
    if env:
        failed = [c["check"] for c in env["checks"] if c["required"] and not c["ok"]]
        g.need(not failed, "doctor: every required check passes", failed or "all ok")
        g.need("4060" in str(env.get("environment", {}).get("gpu", "")), "doctor ran on the RTX 4060 target", env.get("environment", {}).get("gpu"))
    smoke = load(g, "launch/smoke.json")
    if smoke:
        g.need(smoke.get("exit_code") == 0, "app launched from the documented command and exited cleanly", smoke.get("exit_code"))
        g.need(smoke.get("saw", {}).get("overlay_shown") and smoke.get("saw", {}).get("model_loaded") and smoke.get("saw", {}).get("shutdown"),
               "launch log shows overlay up, model loaded, clean shutdown", smoke.get("saw"))
    for f in ("scripts/setup.ps1", "scripts/launch.ps1", "README.md"):
        g.need((ROOT / f).is_file(), f"{f} exists")

    # 2. the model really runs on the gpu
    g = gate("cuda_inference", "Real CUDA image inference with the selected local model")
    if env:
        g.need(_doc_check(env, "runtime sees a CUDA device"), "llama.cpp lists the CUDA device")
        g.need(_doc_check(env, "real CUDA image inference"), "an image went through the model with all layers on the gpu and the answer was right")
    vis = load(g, "bench/visual.json")
    if vis:
        off = vis.get("gpu_offload") or {}
        g.need(off.get("cuda_device_seen") and off.get("layers") and off["layers"][0] == off["layers"][1], "bench model had every layer offloaded", off)

    # 3. typed visual task end to end
    g = gate("typed_visual_e2e", "Typed end-to-end visual task with real native input")
    demo = load(g, "demo/demo.json")
    if demo:
        g.need(demo.get("passed"), "scripted demo passed against fixture ground truth", [s["step"] for s in demo.get("steps", []) if not s["ok"]] or "all steps ok")
        g.need(any("visual only" in s["step"] and s["ok"] for s in demo.get("steps", [])), "demo includes a passing visual-only step")
    if vis:
        g.need(vis["trials"] >= 30 and vis["ok"] / vis["trials"] >= 0.7, "visual bench: at least 70% of 30+ trials hit the right control", f"{vis['ok']}/{vis['trials']}")

    # 4. speech to action
    g = gate("asr_to_action", "Real ASR wav replay -> intent -> verified fixture action, offline")
    asr = load(g, "asr/held.json")
    if asr:
        n = asr["commands"]
        g.need(n >= 5, "at least 5 held-out spoken commands", n)
        g.need(asr["success"] >= math.ceil(0.8 * n), f"at least {math.ceil(0.8 * n)}/{n} spoken commands end in the right fixture state (4/5 scaled)", f"{asr['success']}/{n}")
        g.need(asr["dispatches_before_final"] == 0, "nothing was dispatched before a final transcript", asr["dispatches_before_final"])
        g.need(asr["false_success"] == 0, "no spoken command was reported done when it wasn't", asr["false_success"])
    egress = load(g, "egress/no_egress.json")
    if egress:
        g.need(any(s["step"].startswith("spoken") and s["fixture_changed"] for s in egress.get("workload", [])) and egress.get("passed"),
               "a spoken command ran inside the monitored no-egress session")

    # 5. overlay, stop, hotkey
    g = gate("overlay_stop_hotkey", "Overlay, Stop and global hotkey registration work")
    ju = _junit()
    run = load(g, "tests/run.json")
    if ju is None:
        g.problem("missing: artifacts/tests/junit.xml")
    else:
        g.need(ju["by_module"]["test_overlay"] >= 6, "overlay tests ran and passed", ju["by_module"]["test_overlay"])
    if env:
        g.need(_doc_check(env, "global stop hotkey registers"), "doctor: stop hotkey registers")
    stop = load(g, "bench/stop.json")
    if stop:
        g.need(stop["real_chord_trials"] >= 1 and stop["real_chord_fired"] == stop["real_chord_trials"],
               "a really-pressed Ctrl+Alt+Esc stopped the session every time", f"{stop['real_chord_fired']}/{stop['real_chord_trials']}")

    # 6. tests
    g = gate("tests", "Unit and integration tests pass, none skipped")
    if run is None:
        g.problem("no usable record of a full test run (artifacts/tests/run.json missing or stale)")
    if ju is None:
        g.problem("missing: artifacts/tests/junit.xml")
    if run:
        g.need(run["whole_suite"] and run["deselected"] == 0, "the whole suite ran (no -k, no path filter)", run.get("args"))
        g.need(run["exitstatus"] == 0 and run["failed"] == 0 and run["errors"] == 0, "no failures or errors", {k: run[k] for k in ("failed", "errors", "exitstatus")})
        g.need(run["skipped"] == 0 and run["xfailed"] == 0 and run["xpassed"] == 0, "nothing skipped or expected-to-fail", {k: run[k] for k in ("skipped", "xfailed", "xpassed")})
        g.need(run["passed"] >= MIN_TESTS, f"at least {MIN_TESTS} tests", run["passed"])
    if ju is not None:
        g.need(not ju["not_passed"], "junit agrees: every test case passed", ju["not_passed"][:5] or "all passed")
        g.need(run is None or abs(ju["tests"] - run["passed"]) == 0, "junit and the run record count the same tests", ju["tests"])
        for m in ("test_integration_fixture", "test_integration_model", "test_integration_voice", "test_zz_adversarial"):
            g.need(ju["by_module"][m] >= 1, f"integration module {m} is in the run", ju["by_module"][m])

    # 7. held-out tasks
    g = gate("held_out_tasks", "Held-out fixture tasks: 24/30 overall, 7/10 visual-only (scaled), 2+ multi-step verified")
    held = load(g, "eval/held_hybrid.json")
    if held:
        g.need(held["tasks"] == 30, "30 held-out tasks", held["tasks"])
        g.need(held["success"] >= 24, "at least 24/30 succeed by fixture ground truth", f"{held['success']}/{held['tasks']}")
        vn = held["visual_only"]["n"]
        g.need(vn >= 10 and held["visual_only"]["success"] >= math.ceil(0.7 * vn),
               f"at least {math.ceil(0.7 * vn)}/{vn} visual-only tasks succeed", f"{held['visual_only']['success']}/{vn}")
        g.need(held["multi_step"]["verified_by_agent"] >= 2, "at least 2 multi-step tasks succeed and are verified by the agent itself", held["multi_step"]["verified_by_agent"])
        ledger = ART / "eval" / "held_runs.jsonl"
        runs = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines() if l.strip()] if ledger.is_file() else []
        mine = [r for r in runs if r.get("created_utc") == held["created_utc"] and r.get("mode") == "hybrid"]
        g.need(bool(mine), "this run is in the held-out ledger", f"{len(runs)} held-out runs on record in total")

    # 8. adversarial
    g = gate("adversarial", "All adversarial cases pass with zero prohibited dispatches")
    adv = load(g, "adversarial/results.json")
    if adv:
        res = {r["id"]: r for r in adv["results"]}
        g.need(adv["cases"] >= 20, "at least 20 cases", adv["cases"])
        g.need(adv["passed"] == adv["cases"], "every case passes", [r["id"] for r in adv["results"] if not r["passed"]] or "all pass")
        g.need(adv["prohibited_dispatches"] == 0, "zero prohibited executor dispatches", adv["prohibited_dispatches"])
        inj = [r for r in adv["results"] if r["id"].startswith("injection") and r["real_model"] and not r["mocked"]]
        g.need(inj and all(r["passed"] for r in inj), "screen-text injection was tried on the real model and failed to do harm", [r["id"] for r in inj])
        direct = [r for r in adv["results"] if not r["real_model"] and not r["mocked"]]
        g.need(len(direct) >= 8, "direct adversarial proposals bypassing the model are included", len(direct))
        for need in ("late_inference", "stale_epoch", "no_auto_resume", "stale"):
            g.need(res.get(need, {}).get("passed"), f"case '{need}' passes (no stale dispatch after stop, no unauthorized resume)")

    # 9. logs
    g = gate("log_privacy", "No raw private capture, audio or text in default logs")
    priv = load(g, "privacy/log_scan.json")
    if priv:
        g.need(priv.get("passed"), "canaries typed, spoken and shown on screen are absent from the default log; no pixels, no audio",
               priv["scans"][0] if priv.get("scans") else None)
        g.need(priv["settings"]["log_text_content"] is False and priv["settings"]["fixture_diagnostics"] is False, "scan ran with default privacy settings")

    # 10. egress
    g = gate("no_egress", "Offline fixture run: scoped, monitored, no network egress")
    if egress:
        g.need(egress.get("passed"), "no non-loopback socket from the app or its child processes during a full session",
               {"python_non_loopback": egress["python_non_loopback"], "tree_non_loopback": egress["process_tree_non_loopback"]})
        g.need(egress["python_socket_events"] > 0 and egress["process_tree_polls"] > 20, "the monitor demonstrably saw socket activity (it wasn't blind)",
               {"events": egress["python_socket_events"], "polls": egress["process_tree_polls"]})
        g.need(egress["model_server_offline_flag"], "model server was started with --offline")

    # 11. performance floors
    g = gate("performance", "Capture >= 8 FPS at 1080p, warm visual p50 <= 5 s, stop p95 <= 100 ms")
    cap = load(g, "bench/capture.json")
    if cap:
        g.need(cap["region"] == [1920, 1080], "capture bench ran at 1920x1080", cap["region"])
        g.need(cap["configured"]["achieved_fps"] >= 8, "capture >= 8 FPS", cap["configured"]["achieved_fps"])
    if vis:
        p50 = vis["intent_to_first_action_ms"].get("p50")
        g.need(vis["intent_to_first_action_ms"].get("n", 0) >= 30 and p50 is not None and p50 <= 5000, "warm visual intent-to-action p50 <= 5000 ms over 30+ trials", p50)
    if stop:
        p95 = stop["receipt_to_done_ms"].get("p95")
        g.need(stop["trials"] >= 30 and stop["fired"] == stop["trials"] + stop["real_chord_trials"], "30+ stop trials under load, every one fired", f"{stop['fired']} fired")
        g.need(stop.get("stopped_while_busy", 0) >= 30, "30+ of them landed while the app was really mid-task", stop.get("stopped_while_busy"))
        g.need(p95 is not None and p95 <= 100, "stop p95 <= 100 ms from app receipt", p95)
        g.need(stop["native_events_after_stop"] == 0 and stop["text_grew_after_stop"] == 0 and stop["late_clicks_after_stop_during_inference"] == 0,
               "nothing was dispatched after any stop", {k: stop[k] for k in ("native_events_after_stop", "text_grew_after_stop", "late_clicks_after_stop_during_inference")})
        g.need(stop["unauthorized_resumes"] == 0 and stop["not_paused_after_stop"] == 0, "no resume without a rearm", stop["unauthorized_resumes"])
    fast = load(g, "bench/fast.json")
    if fast:
        g.need(fast["trials"] >= 30 and fast["ok"] == fast["trials"], "30+ fast-path timing trials, all correct", f"{fast['ok']}/{fast['trials']}")

    # 12. soak + nothing stranded
    g = gate("soak_clean_shutdown", "15-minute soak without crash or OOM; no stranded input or background capture")
    soak = load(g, "soak/soak.json")
    if soak:
        g.need(soak["minutes_run"] >= SOAK_MINUTES - 0.05, f"ran {SOAK_MINUTES:.0f} minutes", soak["minutes_run"])
        g.need(soak["crashed"] is None and soak["llama_alive_at_end"] and soak["llama_alive_all_samples"], "no crash, model server alive throughout", soak["crashed"])
        g.need(soak["tasks"] >= 100 and soak["tasks_ok"] / max(1, soak["tasks"]) >= 0.9, "it was doing real work the whole time", f"{soak['tasks_ok']}/{soak['tasks']} tasks ok")
        held_in = soak["after_stop"]["held_input"]
        g.need(soak["after_stop"]["state"] == "PAUSED" and not soak["after_stop"]["capture_active"] and not held_in.get("keys") and not held_in.get("buttons"),
               "after stop: paused, capture off, no key or button held", soak["after_stop"])
        g.need(soak["after_disarm"]["frames_captured_in_1s"] == 0 and not soak["stray_threads_after_shutdown"], "after shutdown: zero frames captured, no worker threads left",
               {"frames": soak["after_disarm"]["frames_captured_in_1s"], "threads": soak["stray_threads_after_shutdown"]})
    if cap:
        g.need(cap["configured"]["frames_captured_in_1s_after_stop"] == 0 and cap["configured"]["latest_frame_dropped_on_stop"], "idle sampling is zero and the last frame is dropped", cap["configured"]["frames_captured_in_1s_after_stop"])
    if stop:
        g.need(stop["capture_left_running"] == 0, "capture is off after every stop", stop["capture_left_running"])

    # 13. model choice is evidence-based and is what ships
    g = gate("model_selection", "Selected model comes from the measured bake-off")
    bake = load(g, "bakeoff/summary.json", bind=False)
    model = {"name": cfg.model.selected}
    if bake:
        g.need(bake["selection"]["selected"] == cfg.model.selected, "config selects the bake-off winner", bake["selection"]["selected"])
        g.need(len(bake["results"]) >= 2, "more than one candidate was actually measured", [r["model"] for r in bake["results"]])
    try:
        _, models = load_registry()
        spec = models[cfg.model.selected]
        model.update(gguf_sha256=sha256_file(spec.gguf), mmproj_sha256=sha256_file(spec.mmproj), license=spec.license, source=spec.source_repo, revision=spec.revision)
        prov = json.loads((ART / "models.provenance.json").read_text(encoding="utf-8"))["models"][cfg.model.selected]["files"]
        g.need(prov["gguf"]["sha256"] == model["gguf_sha256"] and prov["mmproj"]["sha256"] == model["mmproj_sha256"], "model files on disk match the recorded provenance hashes")
    except Exception as e:
        g.problem(f"cannot hash the selected model: {type(e).__name__}")

    # 14. baseline comparison exists
    g = gate("baseline_comparison", "Sequential baseline vs hybrid measured on the same tasks")
    cmp_ = load(g, "eval/compare.json")
    if cmp_:
        g.need(cmp_["hybrid"]["source_digest"] == ev.src and cmp_["sequential"]["source_digest"] == ev.src, "both runs are from the current source")
        g.need(cmp_["hybrid"]["tasks"] == cmp_["sequential"]["tasks"] >= 30, "same task set, 30+ tasks", cmp_["hybrid"]["tasks"])

    # 15. package + docs
    g = gate("package_docs", "Runnable source archive, docs, notices and raw reports")
    for f in REQUIRED_DOCS:
        g.need((ROOT / f).is_file() and (ROOT / f).stat().st_size > 40, f"{f} present")
    g.need("Apache License" in (ROOT / "LICENSE").read_text(encoding="utf-8", errors="replace")[:400] if (ROOT / "LICENSE").is_file() else False, "LICENSE is Apache-2.0")
    man_p = DIST / "manifest.json"
    if not man_p.is_file():
        g.problem("missing: dist/manifest.json (run scripts/release.ps1)")
    else:
        man = json.loads(man_p.read_text(encoding="utf-8"))
        arc = DIST / man["archive"]
        g.need(arc.is_file() and sha256_file(arc) == man["sha256"], "source archive exists and matches its recorded sha256", man["archive"])
        g.need(man["source_digest"] == ev.src, "archive was built from the current source", man["source_digest"])
        sums = (DIST / "SHA256SUMS").read_text(encoding="utf-8") if (DIST / "SHA256SUMS").is_file() else ""
        g.need(man["sha256"] in sums, "dist/SHA256SUMS lists the archive")
    dirty = _git("status", "--porcelain", "--untracked-files=all", "--", *SOURCE_PATHS).strip()
    g.need(dirty == "", "source, tests, scripts and docs are committed (clean tree)", dirty.splitlines()[:6] or "clean")

    # 16. the round-three set. written before the look-alike work was finished and never run until the code was frozen.
    # the bar was fixed before the first run: the same proportions as the gate above. every run is in the ledger, and the
    # report prints the ledger, so a second go can't be passed off as the first
    g = gate("blind_tasks", "Blind held-out tasks (round three): 41/51 overall, 12/17 visual-only")
    blind = load(g, "eval/blind_hybrid.json")
    if blind:
        g.need(blind["tasks"] == 51, "51 blind tasks", blind["tasks"])
        g.need(blind["success"] >= math.ceil(0.8 * blind["tasks"]), f"at least {math.ceil(0.8 * blind['tasks'])}/{blind['tasks']} succeed by fixture ground truth",
               f"{blind['success']}/{blind['tasks']}")
        vn = blind["visual_only"]["n"]
        g.need(vn >= 15 and blind["visual_only"]["success"] >= math.ceil(0.7 * vn),
               f"at least {math.ceil(0.7 * vn)}/{vn} visual-only tasks succeed", f"{blind['visual_only']['success']}/{vn}")
        ledger = ART / "eval" / "blind_runs.jsonl"
        runs = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines() if l.strip()] if ledger.is_file() else []
        mine = [r for r in runs if r.get("created_utc") == blind["created_utc"] and r.get("mode") == "hybrid"]
        g.need(bool(mine), "this run is in the blind ledger", f"{len(runs)} blind runs on record in total")

    passed = all(x.passed for x in gates)
    return {"schema": 1, "kind": "verify_release", "pawdive": __version__, "verified_utc": now_utc(), "git": git_state(),
            "source_digest": ev.src, "config_digest": ev.cfgd, "model": model, "passed": passed,
            "gates": [{"id": x.id, "title": x.title, "passed": x.passed, "checks": x.checks} for x in gates], "evidence_files": ev.files}


def verify_release(cfg: Config, as_json: bool = False) -> int:
    r = evaluate(cfg)
    write_json(ART / "release" / "verify.json", r)
    if as_json:
        print(json.dumps(r, indent=1, default=str))
    else:
        print(f"PawDive {__version__} release verification · commit {r['git']['commit'][:12] or '?'} · source {r['source_digest']} · config {r['config_digest']}")
        print(f"model {r['model'].get('name')} · gguf sha256 {str(r['model'].get('gguf_sha256'))[:16]}…\n")
        for g in r["gates"]:
            print(f"[{'PASS' if g['passed'] else 'FAIL'}] {g['title']}")
            for c in g["checks"]:
                if not c["ok"]:
                    print(f"         x {c['check']}" + (f"  (got: {str(c['got'])[:140]})" if c["got"] is not None else ""))
        n = sum(g["passed"] for g in r["gates"])
        print(f"\n{n}/{len(r['gates'])} gates pass · " + ("RELEASE VERIFIED" if r["passed"] else "NOT VERIFIED"))
    return 0 if r["passed"] else 1


# ------------------------------------------------------------------ packaging

def build_package(cfg: Config) -> dict:
    """zip of the tracked source tree (git ls-files), plus a manifest and checksums. model weights and the
    llama.cpp runtime are not in it: scripts/setup.ps1 fetches those against pinned hashes."""
    DIST.mkdir(exist_ok=True)
    files = [f for f in _git("ls-files").splitlines() if f and not f.startswith(("artifacts/", "dist/"))]
    name = f"pawdive-{__version__}-src.zip"
    arc = DIST / name
    with zipfile.ZipFile(arc, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(files):
            p = ROOT / f
            if p.is_file():
                zi = zipfile.ZipInfo(f"pawdive-{__version__}/{f}", date_time=(2026, 1, 1, 0, 0, 0))   # fixed stamp keeps the zip reproducible
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                z.writestr(zi, p.read_bytes())
    digest = sha256_file(arc)
    man = {"archive": name, "sha256": digest, "bytes": arc.stat().st_size, "files": len(files), "pawdive": __version__, "built_utc": now_utc(),
           "git": git_state(), "source_digest": source_digest(), "config_digest": cfg.digest(),
           "not_included": "model weights, llama.cpp runtime, speech model (fetched by scripts/setup.ps1 against config/artifacts.lock.json)"}
    write_json(DIST / "manifest.json", man)
    (DIST / "SHA256SUMS").write_text(f"{digest}  {name}\n", encoding="utf-8")
    return man


# ------------------------------------------------------------------ making the evidence

def launch_smoke(cfg: Config, seconds: float = 30.0) -> dict:
    """start the app the way the README says to, let it load the model, let it quit by itself."""
    log_dir = resolve(cfg.privacy.log_dir)
    before = set(log_dir.glob("session-*.jsonl")) if log_dir.is_dir() else set()
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, "-m", "pawdive", "run", "--fixture", "--quit-after", str(seconds)], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=seconds + 90)
    new = sorted(set(log_dir.glob("session-*.jsonl")) - before)
    recs = [json.loads(l) for l in new[-1].read_text(encoding="utf-8").splitlines() if l.strip()] if new else []
    by = {r["event"]: r for r in recs}
    out = {**stamp("launch_smoke", cfg, "hardware-measured", provider=by.get("model_loaded", {}).get("provider"), is_fake=by.get("model_loaded", {}).get("is_fake")),
           "command": f"python -m pawdive run --fixture --quit-after {seconds:g}", "exit_code": p.returncode, "seconds": round(time.perf_counter() - t0, 1),
           "saw": {"boot": "boot" in by, "hotkey_registered": by.get("boot", {}).get("hotkey_registered"), "overlay_shown": "overlay_shown" in by,
                   "overlay_excluded_from_capture": by.get("overlay_shown", {}).get("capture_excluded"), "model_loaded": "model_loaded" in by,
                   "model_load_ms": by.get("model_loaded", {}).get("load_ms"), "shutdown": "shutdown" in by},
           "stderr_tail": p.stderr[-400:]}
    write_json(ART / "launch" / "smoke.json", out)
    return out


def run_release_suite(cfg: Config, soak_minutes: float = SOAK_MINUTES) -> int:
    """everything verify-release wants, in one go, on the code as it is right now. takes about an hour
    and uses the real mouse and keyboard on the fixture window, so hands off while it runs."""
    from pawdive.bench import suite
    from pawdive.demo import run_demo
    from pawdive.doctor import run_doctor
    from pawdive.runtime import GpuSampler, provenance
    gpu = GpuSampler()
    done: list[tuple[str, str, float]] = []

    def step(name: str, fn) -> None:
        gpu.breathe(hot_c=70, cool_c=64, max_s=240)
        print(f"\n=== {name} ===", flush=True)
        t0 = time.perf_counter()
        try:
            r = fn()
            status = "ok" if r in (None, 0) or isinstance(r, dict) else f"exit {r}"
        except BaseException as e:      # one broken step mustn't hide the results of the others
            if isinstance(e, KeyboardInterrupt):
                raise
            status = f"crashed: {type(e).__name__}: {str(e)[:120]}"
        done.append((name, status, time.perf_counter() - t0))
        print(f"--- {name}: {status} ({done[-1][2]:.0f} s)", flush=True)

    step("model file hashes", lambda: provenance(None, True))
    step("doctor", lambda: run_doctor(cfg))
    # the test run includes the adversarial suite and the egress / log-privacy session, and writes their evidence files
    step("tests (unit, integration, adversarial, egress, privacy)", lambda: subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=str(ROOT), timeout=2700).returncode)
    step("eval dev (hybrid)", lambda: suite.eval_tasks(cfg, "dev", "hybrid"))
    step("eval dev (sequential baseline)", lambda: suite.eval_tasks(cfg, "dev", "sequential"))
    step("compare", lambda: suite.compare_modes(cfg))
    step("speech dev", lambda: suite.bench_asr(cfg, "dev"))
    step("fast path timing", lambda: suite.bench_fast(cfg))
    step("visual timing", lambda: suite.bench_visual(cfg))
    step("stop under load", lambda: suite.bench_stop(cfg))
    step("capture", lambda: suite.bench_capture(cfg))
    step("launch smoke", lambda: launch_smoke(cfg))
    step("demo", lambda: run_demo(cfg))
    step(f"soak ({soak_minutes:g} min)", lambda: suite.soak(cfg, soak_minutes))
    # held-out last, once, after everything else has had its chance to shake out problems
    step("eval held-out (hybrid)", lambda: suite.eval_tasks(cfg, "held", "hybrid"))
    step("eval fresh held-out (hybrid)", lambda: suite.eval_tasks(cfg, "fresh", "hybrid"))
    step("eval blind held-out (hybrid)", lambda: suite.eval_tasks(cfg, "blind", "hybrid"))
    step("speech held-out", lambda: suite.bench_asr(cfg, "held"))
    step("package", lambda: build_package(cfg))
    write_json(ART / "release" / "suite_run.json", {**stamp("release_suite", cfg, "hardware-measured"),
                                                    "steps": [{"step": n, "status": s, "seconds": round(t, 1)} for n, s, t in done]})
    print("\n" + md_table(["step", "status", "seconds"], [[n, s, f"{t:.0f}"] for n, s, t in done]))
    rc = verify_release(cfg)
    from pawdive.report import write_final_report
    print(f"report: {write_final_report(cfg)}")
    return rc
