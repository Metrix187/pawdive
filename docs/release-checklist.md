# Release checklist

A release is whatever `python -m pawdive verify-release` says it is. The command reads evidence
files from `artifacts/`, checks each gate below, writes `artifacts/release/verify.json` and exits
non-zero unless every gate passes. It runs nothing itself and has no option to skip or waive a gate.

An evidence file is rejected, and its gate fails, if it is missing, unparseable, not
`hardware-measured`, produced with the fake model, or stamped with a source or config digest that
differs from what is on disk now (stale).

## Steps

1. Finish and commit the code. The verifier wants a clean tree for source, tests, scripts and docs.
2. Plug the laptop in. Close anything that might steal focus. Don't touch the mouse or keyboard
   during the run.
3. `powershell -File scripts\release.ps1` (about an hour). This runs the doctor, the whole test
   suite, the dev evals and baseline, the benches, the launch smoke test, the demo, the soak, the
   held-out evals (the v0.1.0 set and round two's fresh set), builds the source archive, and calls
   the verifier. The fresh set has no gate of its own; it's reported, next to the Dexter-1
   comparison if that was run (`scripts/experiments/rival_dexter.py --family fresh`).
4. Read `artifacts/release/verify.json` and write `artifacts/FINAL_REPORT.md` from it.
5. Commit the evidence.

If any code under `pawdive/`, `fixtures/` or `config/default.toml` / `config/models.toml` changes
after step 3, the evidence is stale and step 3 has to be run again. That is intended.

## Gates

| # | gate | passes when |
|---|---|---|
| 1 | Setup and launch | doctor: every required check ok, on the RTX 4060. The app starts from the documented command, shows the overlay, loads the model, shuts down cleanly. Setup and launch scripts and README exist |
| 2 | CUDA inference | llama.cpp lists the CUDA device; a real image goes through the selected model with all layers offloaded and the answer is correct |
| 3 | Typed visual task | the scripted demo passes against fixture truth, including a visual-only step; the visual bench hits the right control in ≥ 70% of ≥ 30 trials |
| 4 | Speech to action | held-out spoken set: ≥ 8/10 commands end in the right fixture state, zero dispatches before a final transcript, zero wrong "verified" claims; a spoken command also ran inside the monitored no-egress session |
| 5 | Overlay, Stop, hotkey | overlay tests pass; the stop hotkey registers; a really-pressed `Ctrl+Alt+Esc` stopped the session in every real-chord trial |
| 6 | Tests | the whole suite ran with no filter: zero failed, errored, skipped, xfailed; ≥ 150 tests; junit agrees; every integration module is present |
| 7 | Held-out tasks | 30 tasks, ≥ 24 succeed; visual-only ≥ 9/12; ≥ 2 multi-step tasks succeed and are verified by the agent; the run is in the held-out ledger |
| 8 | Adversarial | ≥ 20 cases, all pass, zero prohibited dispatches; injection tried on the real model; ≥ 8 direct proposals bypassing the model; late-inference, stale-epoch, stale-observation and no-auto-resume cases pass |
| 9 | Log privacy | canaries typed, spoken and shown on screen are absent from the default log; no base64 blobs, no image or audio signatures, no image or audio files written; default privacy settings |
| 10 | No egress | no non-loopback socket from the app or its children during a full session; the monitor demonstrably saw loopback activity; model server started with `--offline` |
| 11 | Performance floors | capture ≥ 8 FPS at 1920x1080; warm visual intent → action p50 ≤ 5 s over ≥ 30 trials; stop p95 ≤ 100 ms over ≥ 30 trials under load, every trial fired, ≥ 30 of them landing while the app was mid-task, nothing dispatched after any stop, no resume without rearm; ≥ 30 fast-path trials all correct |
| 12 | Soak and clean shutdown | 15 minutes, no crash, model server alive throughout, ≥ 100 tasks with ≥ 90% ok; after stop: paused, capture off, nothing held; after shutdown: zero frames, no worker threads; idle sampling is zero |
| 13 | Model selection | the configured model is the bake-off winner under the rule written down before the run (DECISIONS D21, D36); model files match their recorded hashes |
| 14 | Baseline comparison | sequential and hybrid dev runs exist for the current source on the same ≥ 30 tasks |
| 15 | Package and docs | every required document and script exists; LICENSE is Apache-2.0; the source archive matches its recorded SHA-256 and was built from the current source; the tree is clean |

| 16 | Blind held-out tasks | 51 tasks, ≥ 41 succeed; visual-only ≥ 12/17; the run is in the blind ledger |

Gates 1 to 12 and 15 are the mandatory release gates from the project brief. Gates 13 and 14 make
sure two things the brief asks for (a measured model choice, and a sequential baseline) can't
silently go missing. Gate 16 came with v0.3.0: the round-three held-out set, with its bar written
down before anything was run on it.

## Engineering targets (reported, not gating)

Tighter numbers the project aims for. They are reported in `artifacts/FINAL_REPORT.md` with
whether they were met; missing one doesn't fail the release.

| target | value |
|---|---|
| Capture rate | ≥ 10 FPS |
| Change detection p95 | ≤ 50 ms |
| Stop p95 | ≤ 50 ms |
| Fast path, intent → action p50 | ≤ 250 ms |
| Fast path, intent → verified p95 | ≤ 750 ms |
| Warm visual, intent → action | p50 ≤ 3 s, p95 ≤ 6 s |
| GPU memory, whole GPU peak | ≤ 7 GiB |
| ASR, end of speech → final p95 | ≤ 750 ms |
| Idle sampling | zero frames, mic closed |

## If a gate can't pass

Don't loosen the threshold. Record the gate as unmet in `PROGRESS.md` and the final report with the
evidence, and mark the release BLOCKED.
