# Progress

Living status for PawDive v0.1.0. Newest state at the top. If you're resuming: read this, then
`DECISIONS.md`, then `git status`, then `artifacts/tmp/bakeoff_run.log` if a bake-off was in flight.

## Where things stand

**Release verifier: PASS, 15 of 15 gates** (`artifacts/release/verify.json`, source digest `48e3429ea719f71314ba`,
code frozen at commit `3f9aae5`). Full write-up: `artifacts/FINAL_REPORT.md`.

One release run was made on the frozen code (`python -m pawdive bench release`, about 35 minutes). The held-out
sets were run exactly once, inside that run (`artifacts/eval/held_runs.jsonl` has one line).

| milestone | state |
|---|---|
| 1. Preflight, fixture, capture / input / DPI / focus / stop proven | done |
| 2. Local vision slice, 6 candidates, bake-off | done, qwen3vl-2b-q4 selected (D21) |
| 3. Continuous agent: world state, change detection, UIA routing, async pipeline, verification, limits, fast path, sequential baseline | done |
| 4. Voice + overlay | done |
| 5. Hardening: 26 adversarial cases, no-egress + log-privacy session, license review | done, 26/26, 0 prohibited dispatches |
| 6. Benchmarks, held-out eval, soak, package, verify-release, final report | done |

### Release numbers (hardware-measured, RTX 4060 Laptop, real model, real SendInput)

- Tests: 235 passed, 0 skipped.
- Held-out tasks: 29/30. Accessible 12/12, visual-only 11/12, multi-step 6/6 (4 of them verified by the agent itself).
  Said "verified" and was wrong: 0. Said "unconfirmed" and the click was on the wrong thing: 1.
- Held-out speech (synthetic voices, wav replay): 9/10 end in the right state, 0 dispatches before a final transcript.
- Dev tasks: hybrid 39/40, sequential baseline 33/40.
- Stop p95 1.4 ms from receipt (36 trials under load, 4/4 real key presses). Capture 15 FPS at 1920x1080.
- Fast path first action p50 120 ms. Warm visual first action p50 1.9 s, p95 2.0 s. GPU peak 4967 MiB.
- 15-minute soak: 217/217 tasks, no crash, nothing held, capture off after stop.

### What did not go well (all of this is in the report too)

- `held1-V2` "click the large paw icon": the model clicked the small paw. Known from dev, not fixed.
- Held-out speech: "click Confirm" was heard as "clicked and firm", fell through to the model, and the model clicked
  an unrelated toolbar button. Reported as unconfirmed, but it is a wrong click caused by a mishearing. See SECURITY.md.
- Engineering target missed: end of speech to final transcript p95 is 1.5 s against a 750 ms target (0.6 s of that
  is the endpointer's silence wait).
- On visual-only tasks the hybrid path's first action is slower than the sequential baseline (1.7 s vs 1.0 s) because
  of the second look. It wins on accuracy (16/17 vs 15/17 dev) and everywhere accessibility info exists.
- `FINAL_REPORT.md` has one rendering bug ("Held-out failures: None (None)"), corrected by a hand-written block that
  is labelled as such. The generator fix is queued: `pawdive/report.py` is inside the digest the evidence is bound to,
  so fixing it now would have needed a second held-out run.
- Clean-clone setup was checked without re-downloading the 3 GB of weights (`artifacts/setup/setup_check.json`).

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

## Next (after this release)

1. Fix the report generator's held-out failure line (`failed_tasks` keys), rerun evidence when there's another reason to.
2. Read spoken free-form requests back before acting, or refuse them when no control name matched.
3. Look-alike targets far from the first guess (the paw case): needs more than a crop around the first answer.
4. Human speech and a live microphone. Real-application mode on something disposable.
5. Look at Dexter-1 0.8B as the clicking model (noted 2026-12-14, sky's pointer, nothing downloaded or run yet).
   - Where: https://huggingface.co/SteelmanLabs/Dexter-1-0.8B, code at github.com/Steelman-Labs/dexter,
     announced in https://x.com/steelmanlabs/status/2132577009947553846 ("let us know if you're building
     an open source version of Skydive").
   - What it is, per its own model card: Apache-2.0, 0.8B parameters, safetensors, released 2026-12-10,
     built on Holo-3.1-0.8B / Qwen 3.5 0.8B. A vision-language-action model: one short instruction in,
     then it watches the screen as video and moves the cursor itself, a new prediction about every 133 ms,
     with a done / in progress / impossible status. Its input already includes a zoomed crop around the
     cursor and a frame from 200 ms earlier, which is the closed-loop version of our second look (D22).
   - Why it matters here: it's aimed at exactly our weak spots (look-alike targets, 1.7 s visual clicks).
   - Open questions before any bake-off: the card says "4090-class GPU" and 700 ms+ per step is already
     too slow for it, so does it hold its step rate on an 8 GB 4060 Laptop next to the desktop. It runs
     through its own server and drives the mouse directly, so every state it emits would have to go
     through our gate, executor and stop path instead. No GGUF route that I know of; two community
     quantizations exist, unchecked. Its benchmark numbers are the vendor's, with a GPT planner on top.
   - Not done and not mine to do: replying to that post or telling anyone about PawDive. That's sky's call.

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
