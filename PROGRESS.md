# Progress

Living status for PawDive v0.1.0. Newest state at the top. If you're resuming: read this, then
`DECISIONS.md`, then `git status`, then `artifacts/tmp/bakeoff_run.log` if a bake-off was in flight.

## Where things stand

**Code: written end to end. Measured evidence: bake-off done, first integration test runs under way,
nothing else measured against the final code yet.** No release gate is green yet, because gates are judged only from
evidence produced by the final, committed source (`python -m pawdive verify-release`).

| milestone | state |
|---|---|
| 1. Preflight, fixture, capture / input / DPI / focus / stop proven | done |
| 2. Local vision slice (llama.cpp CUDA, 3 model families, 6 candidates on disk) | done |
| 2c. Model bake-off, 200 labelled targets x 6 candidates | done, qwen3vl-2b-q4 selected |
| 3. Continuous agent: world state, change detection, UIA routing, async pipeline, verification, limits, fast path, sequential baseline | code done, dev eval pending |
| 4. Voice + overlay: streaming ASR, push to talk, overlay, confirmations, highlight | code done, integration tests written, not yet run |
| 5. Hardening: 26 adversarial cases, no-egress + log-privacy session, license review | code and docs done, not yet run |
| 6. Benchmarks, held-out eval, soak, package, verify-release, final report | harness done, runs pending |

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
- `tests/` 228 tests: 142 unit (pass), 86 integration / overlay / voice / model / adversarial
  (written, first full run pending the GPU being free).
- `scripts/` setup, launch, model download, benchmark, release (PowerShell) plus the Python
  helpers they call. `requirements.lock` is hash-pinned.
- Docs: README, SECURITY, PRIVACY, THIRD_PARTY_NOTICES, architecture, benchmark protocol,
  release checklist.

## Next, in order

1. ~~Bake-off finishes: apply D11, set `[model].selected`.~~ done
2. `python -m pawdive doctor`.
3. First full `pytest` run. Fix what it finds. (Known unknowns: fixture command arg names used by
   a few adversarial cases, Esc-shortcut activation in the overlay test, UIA role of the canvas for
   the confirmation tests.)
4. Dev eval (hybrid, sequential), dev speech set, timing benches. Fix on dev only.
5. Freeze code, commit, `scripts\release.ps1` once (includes the held-out sets and the 15 min soak).
6. `artifacts/FINAL_REPORT.md`: PASS or BLOCKED, from `artifacts/release/verify.json`.

## Known issues and open questions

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
