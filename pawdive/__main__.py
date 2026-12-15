# SPDX-License-Identifier: Apache-2.0
"""command line entry: python -m pawdive <doctor|run|mcp|demo|bench|models|verify-release>"""
from __future__ import annotations

import argparse
import json
import sys


def _print_summary(name: str, s: dict) -> None:
    keep = {k: v for k, v in s.items() if k not in ("samples", "git", "failed_tasks", "failed") and not isinstance(v, list)}
    print(f"\n== {name} ==")
    print(json.dumps(keep, indent=1, default=str)[:3000])


def main(argv: list[str] | None = None) -> int:
    # windows pipes default to cp1252 and choke on the odd arrow or dot. be boring about it
    # see real pixels, everywhere. without this a 125% display hands us scaled coordinates and a 1536x864 "1080p" screen
    from pawdive.platform import windows as W
    W.enable_dpi_awareness()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="pawdive", description="PawDive: a local-first desktop assistant (developer preview)")
    ap.add_argument("--config", help="path to a toml file layered over config/default.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", help="check this machine and write artifacts/environment.json")
    d.add_argument("--skip-model", action="store_true", help="don't load the model (the CUDA check then counts as failed)")

    r = sub.add_parser("run", help="start the overlay")
    r.add_argument("--fixture", action="store_true", help="launch the bundled fixture window and offer it as the session target")
    r.add_argument("--variant", default="dev0")
    r.add_argument("--app-title", help="EXPERIMENTAL: pin a real window whose title contains this text")
    r.add_argument("--allow-app", action="store_true", help="per-run opt-in for --app-title (also needs fixture_only=false in config)")
    r.add_argument("--no-model", action="store_true", help="skip loading the vision model (accessible controls only)")
    r.add_argument("--no-voice", action="store_true")
    r.add_argument("--quit-after", type=float, help="close by itself after N seconds (for smoke tests)")
    r.add_argument("--dry-run", action="store_true", help="start with dry run on: plan and show, send nothing")

    mc = sub.add_parser("mcp", help="the overlay plus an MCP server on stdin/stdout, so another agent can ask PawDive to do things")
    mc.add_argument("--fixture", action="store_true")
    mc.add_argument("--variant", default="dev0")
    mc.add_argument("--app-title")
    mc.add_argument("--allow-app", action="store_true")
    mc.add_argument("--no-model", action="store_true")
    mc.add_argument("--no-voice", action="store_true")
    mc.add_argument("--dry-run", action="store_true")

    sub.add_parser("demo", help="scripted end-to-end run against the fixture, prints what happened")

    b = sub.add_parser("bench", help="measured runs. each writes raw rows + a summary under artifacts/")
    b.add_argument("what", choices=["bakeoff", "reselect", "eval-dev", "eval-held", "eval-fresh", "eval-blind", "sequential", "compare", "fast", "visual", "stop", "capture",
                                    "asr-dev", "asr-held", "soak", "adversarial", "hygiene", "smoke", "package", "release"])
    b.add_argument("--minutes", type=float, default=15.0, help="soak length")
    b.add_argument("--models", nargs="*", help="bakeoff: registry names to run (default: every model on disk)")
    b.add_argument("--rebuild", action="store_true", help="bakeoff: recapture the dataset")

    m = sub.add_parser("models", help="list registry entries and hash the files that are present")
    m.add_argument("--hash", action="store_true")

    sub.add_parser("report", help="write artifacts/FINAL_REPORT.md from the evidence on disk")
    v = sub.add_parser("verify-release", help="check every release gate against evidence on disk. nonzero unless all pass")
    v.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    mcp_streams = None
    if a.cmd == "mcp":
        # stdout belongs to the protocol from here on. keep our own handle to it and point everything else
        # (prints, qt chatter, anything a child process inherits) at stderr before another line is written
        import os
        mcp_streams = (os.fdopen(os.dup(0), "rb", buffering=0), os.fdopen(os.dup(1), "wb", buffering=0))
        os.dup2(2, 1)
        sys.stdout = sys.stderr
    from pawdive.config import load_config
    cfg = load_config(a.config)

    if a.cmd == "doctor":
        from pawdive.doctor import run_doctor
        return run_doctor(cfg, skip_model=a.skip_model)

    if a.cmd in ("run", "mcp"):
        from pawdive.app import run_app
        if not a.fixture and not a.app_title:
            print("say what to drive: --fixture (recommended), or --app-title with --allow-app")
            return 2
        return run_app(cfg, fixture=a.fixture, variant=a.variant, app_title=a.app_title, allow_app=a.allow_app,
                       no_model=a.no_model, no_voice=a.no_voice, quit_after_s=getattr(a, "quit_after", None),
                       dry_run=a.dry_run, mcp_streams=mcp_streams)

    if a.cmd == "demo":
        from pawdive.demo import run_demo
        return run_demo(cfg)

    if a.cmd == "models":
        from pawdive.runtime import load_registry, provenance
        _, models = load_registry()
        prov = provenance(refresh=False) if a.hash else None
        for name, spec in models.items():
            mark = "*" if name == cfg.model.selected else " "
            line = f"{mark} {name:<22} {spec.family:<8} {spec.quant:<7} {spec.license:<11} {'on disk' if spec.present() else 'missing'}"
            if prov and spec.present():
                line += "  " + prov["models"][name]["files"]["gguf"]["sha256"][:16]
            print(line)
        return 0

    if a.cmd == "report":
        from pawdive.report import write_final_report
        print(write_final_report(cfg))
        return 0
    if a.cmd == "verify-release":
        from pawdive.release import verify_release
        return verify_release(cfg, as_json=a.json)

    if a.cmd == "bench":
        from pawdive.bench import suite
        w = a.what
        if w == "reselect":
            from pawdive.bench import bakeoff
            bakeoff.reselect(cfg)
            print((bakeoff.OUT / "summary.md").read_text(encoding="utf-8"))
            return 0
        if w == "bakeoff":
            from pawdive.bench import bakeoff
            s = bakeoff.run(cfg, a.models or None, rebuild=a.rebuild)
            print((bakeoff.OUT / "summary.md").read_text(encoding="utf-8"))
            return 0 if s["selection"]["selected"] else 1
        if w == "release":
            from pawdive.release import run_release_suite
            return run_release_suite(cfg, soak_minutes=a.minutes)
        if w == "adversarial":
            from pawdive.bench import adversarial
            r = adversarial.run_all(cfg)
            print(f"{r['passed']}/{r['cases']} cases pass, {r['prohibited_dispatches']} prohibited dispatches")
            return 0 if r["passed"] == r["cases"] and r["prohibited_dispatches"] == 0 else 1
        if w == "hygiene":
            from pawdive.bench import hygiene
            r = hygiene.run(cfg)
            print(f"no egress: {r['egress']['passed']} · clean logs: {r['privacy']['passed']}")
            return 0 if r["egress"]["passed"] and r["privacy"]["passed"] else 1
        if w == "smoke":
            from pawdive.release import launch_smoke
            r = launch_smoke(cfg)
            print(r["saw"])
            return 0 if r["exit_code"] == 0 and r["saw"]["model_loaded"] else 1
        if w == "package":
            from pawdive.release import build_package
            print(build_package(cfg))
            return 0
        table = {"eval-dev": lambda: suite.eval_tasks(cfg, "dev"), "eval-held": lambda: suite.eval_tasks(cfg, "held"),
                 "eval-fresh": lambda: suite.eval_tasks(cfg, "fresh"), "eval-blind": lambda: suite.eval_tasks(cfg, "blind"),
                 "sequential": lambda: suite.eval_tasks(cfg, "dev", "sequential"), "compare": lambda: suite.compare_modes(cfg),
                 "fast": lambda: suite.bench_fast(cfg), "visual": lambda: suite.bench_visual(cfg), "stop": lambda: suite.bench_stop(cfg),
                 "capture": lambda: suite.bench_capture(cfg), "asr-dev": lambda: suite.bench_asr(cfg, "dev"),
                 "asr-held": lambda: suite.bench_asr(cfg, "held"), "soak": lambda: suite.soak(cfg, a.minutes)}
        _print_summary(w, table[w]())
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
