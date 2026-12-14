# SPDX-License-Identifier: Apache-2.0
"""`python -m pawdive demo`: a scripted walk through the main paths against the bundled fixture.

everything here is the real thing: real fixture window, real model on the gpu, real SendInput,
and success is whatever the fixture's own state says afterwards. no mocks, so if the model
files or the gpu are missing this fails instead of pretending.
"""
from __future__ import annotations

import time

from fixtures.client import state_delta
from pawdive.bench.common import ART, md_table, stamp, write_json
from pawdive.bench.harness import Rig
from pawdive.config import Config
from pawdive.core.state import S
from pawdive.runtime import build_provider

SCRIPT = [
    ("typed, accessible fast path", "turn on Enable notifications", {"checks.chk_notify": True}),
    ("typed, text entry", "type hello from pawdive into the Note field", {"text.txt_note": "hello from pawdive"}),
    ("typed, visual only (no accessibility info)", "click the star icon", {"canvas.icons.ico_star": True}),
    ("typed, multi-step mixed", "select High then click the Turbo chip and click Apply",
     {"radio": "rad_high", "canvas.mode": "chip_turbo", "buttons.btn_apply": 1}),
]
SPOKEN = ("spoken (synthetic wav, streaming recogniser)", "open the view menu and choose compact mode", {"compact": True})


def run_demo(cfg: Config) -> int:
    from pawdive.voice import synth
    from pawdive.voice.asr import StreamingAsr
    from pawdive.voice.audio import WavSource
    from pawdive.voice.pipeline import VoicePipeline
    out = ART / "demo"
    out.mkdir(parents=True, exist_ok=True)
    print("loading the local model...", flush=True)
    provider = build_provider(cfg)
    rows = []
    with Rig(cfg, provider, log_path=out / "demo_events.jsonl") as rig:
        fx = rig.use("dev0")
        print(f"model: {provider.name} on {provider.server.gpu_offload()}  ·  stop hotkey registered: {rig.ctl.hotkey_ok}", flush=True)
        rig.prepare()

        def record(label, said, want, res, before, heard=None):
            time.sleep(0.25)
            delta = state_delta(before, fx.state())
            ok = delta == want
            rows.append({"step": label, "command": said, "heard": heard, "agent_status": res.status if res else None,
                         "expected_change": want, "actual_change": delta, "ok": ok,
                         "ms_to_first_action": round(res.ms_to_first_action, 1) if res and res.ms_to_first_action else None,
                         "ms_total": round(res.ms_total, 1) if res and res.ms_total else None})
            print(f"  [{'ok' if ok else 'FAIL'}] {label}: “{said}” -> {res.status if res else 'nothing'}"
                  f" ({rows[-1]['ms_total']} ms)", flush=True)

        for label, text, want in SCRIPT:
            before = fx.state()
            record(label, text, want, rig.ctl.submit(text).wait(90), before)

        # speech: a wav goes through the same queue a microphone would feed
        label, said, want = SPOKEN
        wav = out / "spoken.wav"
        synth.synth_wav(said, wav)
        pipe = VoicePipeline(rig.ctl, StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s), make_source=lambda: WavSource(wav, realtime=True))
        before = fx.state()
        pipe.start_listening()
        t_end = time.monotonic() + 15
        while time.monotonic() < t_end and not pipe.finals:
            time.sleep(0.02)
        while time.monotonic() < t_end and pipe.last_handle is None and pipe.finals:
            time.sleep(0.01)
        res = pipe.last_handle.wait(60) if pipe.last_handle else None
        heard = pipe.finals[-1].text if pipe.finals else None
        pipe.close()
        record(label, said, want, res, before, heard)

        # stop: start a long typing job, hit the hotkey path mid-way, show nothing else gets out
        before = fx.state()
        h = rig.ctl.submit("type the quick brown fox jumps over the lazy dog again and again into the Note field")
        t_end = time.monotonic() + 5
        while time.monotonic() < t_end and not rig.log.find("native", rig.log.seq - 3):
            time.sleep(0.005)
        time.sleep(0.12)
        rig.ctl.hotkey.post_test_event()
        res = h.wait(5)
        time.sleep(0.2)
        rec = rig.ctl.stop_ctl.history[-1] if rig.ctl.stop_ctl.history else None
        at_stop = fx.state()["text"]["txt_note"]
        time.sleep(1.0)
        later = fx.state()["text"]["txt_note"]
        blocked = rig.ctl.submit("click Apply").wait(3).status
        paused = rig.ctl.sm.state is S.PAUSED
        rig.ctl.rearm()
        after_rearm = rig.ctl.submit("click Apply").wait(10).status
        stop_ok = bool(rec) and res.status == "stopped" and paused and at_stop == later and blocked == "rejected" and after_rearm == "success"
        rows.append({"step": "stop mid-typing, then rearm", "command": "(stop hotkey path)", "agent_status": res.status, "ok": stop_ok,
                     "stop_ms": round(rec.receipt_to_done_ms, 3) if rec else None, "typed_before_stop": len(at_stop) - len(before["text"]["txt_note"]),
                     "typed_after_stop": len(later) - len(at_stop), "command_while_paused": blocked, "command_after_rearm": after_rearm})
        print(f"  [{'ok' if stop_ok else 'FAIL'}] stop mid-typing: halted in {rows[-1]['stop_ms']} ms, nothing typed after, "
              f"paused until rearm ({blocked} -> {after_rearm})", flush=True)
        info = {"provider": provider.name, "is_fake": provider.is_fake, "gpu_offload": provider.server.gpu_offload()}
    ok = all(r["ok"] for r in rows)
    write_json(out / "demo.json", {**stamp("demo", cfg, "hardware-measured", **info), "passed": ok, "steps": rows,
                                   "audio": "the spoken step uses SYNTHETIC speech (Windows SAPI) replayed from a wav file",
                                   "event_log": "demo_events.jsonl"})
    (out / "demo.md").write_text("# Demo run\n\n" + md_table(
        ["step", "command", "agent said", "fixture agrees", "total ms"],
        [[r["step"], r["command"], r["agent_status"], "yes" if r["ok"] else "NO", r.get("ms_total")] for r in rows]) + "\n", encoding="utf-8")
    print("\ndemo " + ("passed" if ok else "FAILED") + f" · details in {(out / 'demo.json').relative_to(ART.parent)}")
    return 0 if ok else 1
