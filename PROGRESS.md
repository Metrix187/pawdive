# Progress

Living status for PawDive v0.1.0. Newest state at the top. If you're resuming: read this, then
`DECISIONS.md`, then `git status`, then `artifacts/tmp/bakeoff_run.log` if a bake-off was in flight.

## Where things stand

**Code works end to end on the dev sets. Release evidence has not been produced yet**: gates are
judged only from a run on the final, committed source (`scripts/release.ps1`, about an hour), and the
held-out sets have not been run at all.

| milestone | state |
|---|---|
| 1. Preflight, fixture, capture / input / DPI / focus / stop proven | done |
| 2. Local vision slice, 6 candidates, bake-off | done, qwen3vl-2b-q4 selected (D21) |
| 3. Continuous agent: world state, change detection, UIA routing, async pipeline, verification, limits, fast path, sequential baseline | done, dev eval 39/40 |
| 4. Voice + overlay | done, integration tests green |
| 5. Hardening: 26 adversarial cases, no-egress + log-privacy session, license review | done on dev: 26/26, 0 prohibited dispatches |
| 6. Benchmarks, held-out eval, soak, package, verify-release, final report | dev benches done, release run pending |

### Dev numbers so far (debugging runs, NOT release evidence)

- Tests: 235 pass, none skipped (unit, integration, overlay, voice, real model, adversarial, egress, privacy).
- Dev tasks, hybrid: 39/40. Accessible 15/15, visual-only 16/17, multi-step 8/8. Said "verified" and
  was wrong: 0. Said "unconfirmed" and the click was on the wrong thing: 1 (small paw vs large paw).
- Dev tasks, sequential baseline: 33/40 (12/15, 15/17, 6/8).
- First action p50: about 90 ms accessible, about 1.7 to 2.0 s visual (two model calls). Sequential: about 0.9 s for everything.
- Speech dev set (synthetic voices): 9/10. The miss is a mishearing ("select hot").
- Fast path 36/36, visual bench 36/36, stop p95 1.4 ms from receipt, capture 15 FPS at 1920x1080.
- Launch smoke, demo, 2-minute soak, package: all fine.
- Doctor: all required checks ok, 29/29 layers on CUDA.

Found and fixed on the way (DECISIONS D22 to D28): look-alike misses (second look), "verified" claimed for
model-pointed clicks (now "unconfirmed"), unfair cache discount in the baseline comparison, a crash on exit,
a stop/cancel label race, the thermal governor not firing, and `.gitignore` swallowing `pawdive/models/`.

### Bake-off (done, prompt cache off, thermal-governed)

| model | hits /200 | valid | p50 ms | peak GPU MiB |
|---|---|---|---|---|
| qwen3vl-2b-q4 (**selected**) | 196 | 100% | 773 | 4949 |
| qwen3vl-2b-q8 | 198 | 100% | 868 | 5645 |
| gui-owl-1.5-2b-q4 | 194 | 100% | 774 | 4953 |
| gui-owl-1.5-2b-q8 | 197 | 100% | 869 | 5642 |
| mai-ui-2b-q4 | 200 | 100% | 887 | 4968 |
| mai-ui-2b-q8 | 199 | 100% | 1012 | 5643 |

Full table in `artifacts/bakeoff/summary.md`. The pick changed once after a float bug in the tie band was fixed; read D21 in `DECISIONS.md`.

## What exists

- `pawdive/` core (state machine, controller, parser, router, executor, verifier, log), policy
  (schema, gate, stop), perception (capture, change, UIA), models (llama.cpp adapter, templates,
  test-only fake), voice (ASR, audio, pipeline, SAPI synth for test audio), ui (overlay),
  platform (Win32), bench (bake-off, evals, timing benches, soak, adversarial, hygiene),
  `doctor`, `demo`, `release` (suite runner, packager, verifier), CLI.
- `fixtures/` test window, 8 variants, 40 dev + 30 held-out tasks, 10 + 10 speech commands.
- `tests/` 235 tests, all passing: unit, integration, overlay, voice, real model, adversarial.
- `scripts/` setup, launch, model download, benchmark, release (PowerShell) plus the Python
  helpers they call. `requirements.lock` is hash-pinned.
- Docs: README, SECURITY, PRIVACY, THIRD_PARTY_NOTICES, architecture, benchmark protocol,
  release checklist.

## Next, in order

1. Commit. Clean-clone install check (`artifacts/setup/`), then `scripts/setup.ps1` on the real tree.
2. `scripts/release.ps1` once, hands off for about an hour (held-out sets, 15 min soak, package, verify).
3. `python -m pawdive report` writes `artifacts/FINAL_REPORT.md` from the evidence. PASS or BLOCKED.
4. Commit the evidence.

## Known issues and open questions

- The selected model still picks the small paw when asked for the large one on the dev2 variant. The second look
  (D22) can't help when the first answer is far from the target. Reported as unconfirmed, not verified (D23).
- A fixture start very rarely failed to answer its first control message. Client redials now (D24).

- Real-app mode is implemented behind two opt-ins and is untested against any real application.
- Speech evidence uses synthetic SAPI voices. No human speech, no real microphone in the loop.
  A microphone is present on this machine but nothing here records from it unattended.
- Stop latency is measured from the hotkey thread's receipt. Keyboard and OS delivery time before
  that isn't measured.
- The no-egress check is scoped to PawDive's process tree (audit hook + socket table polling).
- GPU ran hot (86-88 C) during the first unthrottled bake-off attempts; those runs were discarded
  and a temperature governor was added (D13).

## Blockers

None. Hardware, driver, CUDA runtime, model files, speech model and an interactive desktop session
are all present.

## Environment (verified)

MSI Katana 15 B13VFK · RTX 4060 Laptop GPU 8 GB (driver 621.14) · i7-13620H · 64 GB RAM ·
Windows 11 build 26320 · 1920x1080 at 125% · single display · AC power · Python 3.12.11 (uv venv)
· llama.cpp b13269 CUDA 12.4 · sherpa-onnx 2.0.4. Full detail lands in `artifacts/environment.json`
when the doctor runs.
