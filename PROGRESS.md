# Progress

Living status for PawDive. v0.4.0 is the latest release (pushed and launched 2026-12-17); older rounds are kept below it. Newest state at the top. If you're resuming: read this, then
`DECISIONS.md`, then `git status`, then `artifacts/tmp/bakeoff_run.log` if a bake-off was in flight.

## Round 6: v0.4.0, normal speech and real websites. sky's ask on 2026-12-17

sky tried one spoken command, it was misheard, and the model clicked nine random places. Now: better hearing (D46),
nonsense gets a question instead of clicks (D47), and web pages work (D48).

- Spoken phrases, synthetic voices, first run on unseen phrases and voices: 119/128 and 121/128. 0.3.1 got 56/128 on the dev set.
- Spoken commands on live public sites, first run on unseen sites: 12/19, then 17/20 after fixes.
- `scripts/experiments/{spoken,web_spoken,bot,tap,ears,ears_room}.py`, results in `artifacts/spoken/`.
- The release run's own speech sets (Windows voices): transcripts word for word on held-out went from 6 to 9 of 10. "select Fast" came
  out as "select Fest". Waiting for the second listen adds about 0.25 s after you stop talking.
- Fast path timing: D49. Same speed as 0.3.1 side by side, but slower tonight than the old number.
- Not done: over-the-air into the real microphone (speakers were muted), a real person talking to it.

**Release verifier: PASS, 16 of 16 gates** (source digest `f582b715121222f8dfc6`, code frozen at `c504949`, 456 tests).
Same scores as 0.3.1: dev 62/62, held 29/30, fresh 47/48, blind 50/51 (a repeat). Pushed 2026-12-17 on sky's "push it all": GitHub release v0.4.0 (zip, SHA256SUMS, demo video), Bluesky post with the video, dev.to post, PR rafska/awesome-local-llm#519. HN and Reddit are sky's own to post.

## Round 5: v0.3.1, the second look stops breaking tall windows. sky's ask on 2026-12-16

The zoomed second look cut rows in half in any window taller than it is wide, so labels and buttons got separated. On
1,072 targets on screens we drew ourselves, 0.3.0's crop kept 475 right, one look got 1,068 and the new crop gets 1,068.
Phone shapes and half-a-screen snapped shapes both. Rules, the candidate that missed its own bar, and the limits: D44.
Files: `artifacts/tall/`, `scripts/experiments/tall_second_look.py`.

- Windows wider than tall are untouched, and every fixture window is wider than tall.
- Also fixed: "add one more Black beans" made the adjective check hunt for a black button and press the wrong one (D45).
  Lower-case or spoken "black beans" can still do it.
- It stops harm. It didn't beat a single look on these screens.
- ScreenSpot-v2 was not re-run, so its mobile number is still 0.3.0's.

Launched 2026-12-16 with sky's say-so: GitHub release v0.3.0, Bluesky, dev.to, quantara.cv. Hacker News and Reddit are
sky's to post. Setup now downloads only the two model files it uses (was all four, about 5 GB).

**Release verifier: PASS, 16 of 16 gates** (source digest `a187e9d416a30c8cda33`, code frozen at `56d0301`, 425 tests).
Same scores as 0.3.0 on every set: dev 62/62, held 29/30, fresh 47/48, blind 50/51 (a repeat now, not a blind run).

The report's Dexter-1 section warns that different source digests mean the fixture changed. They do differ this time, but
only because `pawdive/` changed. `fixtures/` is byte for byte what it was in 0.3.0, so the comparison still stands.
Dexter-1 was not re-run.

## Round 4 (benchmark done, no code changed): somebody else's test. sky's ask on 2026-12-15: "keep integrating"

ScreenSpot-v2, 1,272 instructions on 755 real screenshots that neither side built. Rules were committed before a
single answer (`a9617af`, DECISIONS D43). Hardware-measured, one run each, no retries, both at source digest
`d420f51d8ac5d712bf5e`, so v0.3.0's evidence is untouched. Files: `artifacts/screenspot/compare.md` and friends.
Harness: `scripts/experiments/screenspot.py`, `rivals/dexter/still_worker.py`.

| slice | PawDive | our model alone, one look | Dexter-1 0.8B |
|---|---|---|---|
| desktop + web (headline) | **682/771 (88.5%)** | 682/771 | 520/771 (67.4%) |
| desktop | 307/334 | 305/334 | 205/334 |
| web | 375/437 | 377/437 | 315/437 |
| mobile | 421/501 | 462/501 | 153/501 |
| only items Dexter-1 saw whole (footnote, worked out afterwards) | 648/737 (87.9%) | 650/737 | 509/737 (69.1%) |

Read it with these in hand (all spelled out under D43):
- Dexter-1's server cropped tall phone screenshots to a band, so 290 mobile targets were never in its view, and it
  refused 18 odd-sized desktop windows. Its mobile score says little about its model. Web is the clean slice.
- Our reader, second look and adjective check added nothing on this set. The model's first look ties the pipeline on
  the headline and beats it by 41 on mobile, where the second look broke 46 right answers. This win is the 2B model.
- We were slower: p50 3.16 s per item vs 1.40 s. No accessibility tree in a picture, so only our slow path ran.
- Same old caveats: one run, and either model may have seen screens like these in training.

Pushed to GitHub on 2026-12-15 with sky's ok (`main` at `63a5f63`). Later pushes still need asking.

Open leads, none started:
- ~~the second look losing on tall screens~~ done in round 5 (D44).
- repeat runs for error bars, the known misses in round 3 below, longer tasks.

If resuming: nothing is in flight. Any edit under `pawdive/`, `fixtures/` or `config/` means a new release run.

## Round 3 (done): v0.3.0. sky's asks on 2026-12-15: "we need to make sure ours is da best best", then "can we make it win picture clicks"

**Release verifier: PASS, 16 of 16 gates** (`artifacts/release/verify.json`, source digest `d420f51d8ac5d712bf5e`,
code frozen at commit `7c092b4`, model `qwen3vl-2b-q4-lean`, 400 tests). Write-up: `artifacts/FINAL_REPORT.md`.
Pushed to GitHub on 2026-12-15 with sky's ok (`main` at `146469a`). Later pushes still need asking.

### Head to head, blind held-out tasks (hardware-measured, same machine, same fixture, same judge)

51 tasks on four layouts nothing had been run on. PawDive got exactly one run, after the freeze
(`artifacts/eval/blind_runs.jsonl` has the one line). Dexter-1 0.8B ran the same tasks afterwards through its own
server with the scripted planner from D35. `artifacts/eval/blind_hybrid.*`, `artifacts/rival/dexter_blind.json`,
both at the same source digest.

| slice | PawDive | Dexter-1 |
|---|---|---|
| all | **50/51** | 43/51 |
| accessible controls | 12/12 | 10/12 |
| picture-only clicks | **16/17** | 14/17 |
| gestures | 14/14 | 13/14 |
| multi-step | 8/8 | 6/8 |
| total time, p50 | 982 ms | 2824 ms |

Picture clicks were the one slice we lost last round (14 vs 15 on fresh). On blind it's 16 vs 14. Dexter-1's three
picture misses are all look-alikes (large bell, large paw, red heart), which is the thing the adjective check is for.

Fresh set, re-run at the same digest (no longer blind for us, round two looked at its failures, D38):
PawDive 47/48, Dexter-1 44/48, picture clicks 15/15 each. Held: 29/30.

What we still get wrong, plainly:
- `blind0-V8` "click the blue circle": landed on a decoy. Reported as unconfirmed, not as success.
- `held1-V2` "click the large paw icon": same, on a layout from round one. The adjective check did not save this
  one. Not investigated on purpose: held-out failures don't get tuned on.
- `fresh2-G4` slider drag to the right: the slider did not end up at the high end, same miss as round two. It said it could not verify the step.
- one held-out speech clip ("click Confirm" heard as "clicked and firm").
- false "I'm sure" count stays 0 across dev, held, fresh and blind. Two wrong clicks were labelled unconfirmed.

Caveats that haven't gone away: it's our fixture, one run per system, small n (17 picture clicks is not a lot),
Dexter-1's fast path is Linux-only so its timings here are worse than on its home setup, and its planner is ours
(written to their guide, D35). Freefall was read and not run (D42), so there is no number for it at all.

Round 3 is finished, committed and pushed.

What was built (DECISIONS D38 to D42):
- **Adjective check** (`pawdive/perception/lookalike.py`): "the yellow star", "the large paw", "the solid moon" are
  checked against pixels and the click moves to the twin that fits. Dev, real model: 36/36 with it, 18/36 without,
  about 53 ms. Hardened on drawn shapes after sky asked for picture clicks to be a win: sweep 1002/1008 with no
  right answer ever moved, 0 of 26,320 stranger pairs matched (`scripts/experiments/lookalike_sweep.py`,
  `shape_pairs.py`, synthetic).
- **Show me**: "show me X" / "where is X" finds it the way a click would and draws a ring. Sends nothing.
- **Dry run**: overlay switch, `--dry-run`, or per MCP request. Real routing, real gate, no input.
- **MCP server** (`python -m pawdive mcp`): status, do, show, stop. No screen content goes back, no arm / rearm /
  approve, won't interrupt the person, and in a real app every action it asks for needs an overlay OK.
- **Blind held-out family**: 51 tasks, four new layouts, three new decoys, and release gate 16 on it.
- A declined confirmation now reports "declined" instead of "superseded".

Freefall (the repo sky asked about) was read and not run. Why: D42. No measured claim is made about it.

## Round 2 (done): v0.2.0, measured against Dexter-1. sky's ask on 2026-12-14: "make ours beat dexter-1"

**Release verifier: PASS, 15 of 15 gates** (`artifacts/release/verify.json`, source digest `cc1eb0deca3d4521a7d4`,
code frozen at commit `e7eff0e`, model `qwen3vl-2b-q4-lean`). Write-up with every table: `artifacts/FINAL_REPORT.md`.
Nothing pushed, nothing published, nobody told. That's sky's call.

### Head to head, fresh held-out tasks (hardware-measured, same machine, same fixture, same judge)

48 tasks written for this round that neither system had been run on. Dexter-1 0.8B ran through its own server and
session code, with a scripted planner doing what their guide gives a planning model (D35).
`artifacts/eval/fresh_hybrid.*` and `artifacts/rival/dexter_fresh.json`, both at the same source digest.

| slice | PawDive 0.2.0 | Dexter-1 | PawDive first action p50 | Dexter-1 first action p50 |
|---|---|---|---|---|
| all 48 | **45** | 43 | 209 ms | 1183 ms |
| accessible controls (12) | **12** | 10 | 82 ms | 1923 ms |
| visual-only clicks (15) | 14 | **15** | 630 ms | 1068 ms |
| gestures (14) | **13** | 12 | 627 ms | 1102 ms |
| multi-step (7) | 6 | 6 | 129 ms | 1591 ms |

|  | PawDive 0.2.0 | Dexter-1 |
|---|---|---|
| GPU memory at peak, over idle | 2368 MiB | 2483 MiB |
| model load | 1.8 s | 19.1 s (21.2 s to first session) |
| one model call, p50 | 475.5 ms | 478.1 ms |
| model files on disk | 1481 MiB | 4250 MiB |
| types text | yes | no (the planner did it) |
| gate between model and mouse | yes | no |

The honest scoreboard:
- **Ahead**: total passes, accessible controls, gestures, time to first action in every slice, total task time,
  load time, disk, and it has a policy gate and says "unconfirmed" when it only knows the screen changed.
- **Level**: multi-step (6/7 each), time per model call (3 ms apart), GPU memory (115 MiB apart, call it even).
- **Behind**: visual-only click accuracy, 14/15 against 15/15. The miss is "click the yellow star icon" with a
  second star on screen at 1.2x scale. Dexter got it. PawDive clicked a decoy and said "unconfirmed", which
  is the right thing to say and still the wrong star. Same family of miss as dev2-V2 (large paw vs small paw),
  which has been failing since v0.1.0. Look-alikes are the open problem.
- **Both missed**: dragging the slider to the right end in the 1.2x layout. PawDive reported "unknown" for it.
- Dexter's other misses: typed into the wrong field once (clicked the neighbouring field), didn't get the card onto
  the tray once, and didn't scroll the list in two tasks.

Read the 45 vs 43 with care. It's two tasks out of 48, on PawDive's own fixture, and a third of the tasks are
accessible controls where PawDive doesn't use a model at all. The like-for-like slices (visual-only + gestures)
come out 27 to 27. What's not close is the time: PawDive is on the target in a bit over half the time on those
slices and more than ten times sooner on accessible controls. And the other way round: Dexter's fast attention path is
Linux-only, so on the setup it was built for its calls would be several times quicker than what was measured here.

### What changed to get there (DECISIONS D30 to D37)

- Text tier: a painted label is read with Windows' own OCR before any model is asked (about 0.1 s).
- Focused look: picture targets get one model call on a crop of what accessibility can't see, at 576 image
  tokens, with the answer prefilled. Warm visual first action p50 went 1.9 s -> 0.58 s.
- Gestures: right-click, double-click, hover, drag and drop, slider to an end. v0.1.0 had none of them.
- 8-bit projector and 8-bit attention cache: same answers on the dev screenshots, about 585 MiB less.
  The bake-off (re-run with 7 candidates) picks that setup.
- The gate reads what is painted under a press when accessibility has no name for it, so a drawn
  "Delete all" is refused no matter who proposed the click.
- Warm-up call when a window is armed, so the first real command doesn't pay for it.

### Release numbers, v0.2.0 (hardware-measured, RTX 4060 Laptop, real model, real SendInput)

- Tests: 313 passed, 0 skipped. Adversarial: 30/30, 0 prohibited dispatches.
- Fresh held-out: 45/48. Said "verified" and was wrong: 0. Said "unconfirmed" and was wrong: 2 (the yellow star, twice).
- v0.1.0 held-out set, run again on this build: 29/30 (same as v0.1.0, same miss).
- Dev: hybrid 50/51, sequential baseline 44/51.
- Held-out speech (synthetic voices): 9/10.
- Stop p95 0.71 ms, 36/36 stops landed mid-task, 4/4 real key presses. Capture 15 FPS at 1920x1080.
- Accessible first action p50 122 ms (timing bench). Warm visual first action p50 583 ms, p95 1577 ms.
- GPU peak, whole GPU with the desktop on it: 4396 MiB (v0.1.0: 4967).
- 15-minute soak: 216/216 tasks, no crash, max 65 C.

### Things to know about this evidence

- The release suite ran twice. The first run (commit `d77abf5`) passed 14 of 15: the stop benchmark counted a click
  that had finished *before* Stop was pressed as a late one, because the model call got faster than the bench's
  delay. The fix is in the bench and the gate only, no agent code (D37), but any change under `pawdive/` makes
  evidence stale, so everything ran again, the held-out sets included. Fresh was 45/48 both times, same three
  misses. Both runs are in `artifacts/eval/fresh_runs.jsonl`; the first run's files are in
  `artifacts/eval/first_run_d77abf5/`.
- The fresh family has now been seen. Anything tuned from here needs a new held-out family before it can claim
  anything. Don't tune on fresh0-3.
- Dexter-1 was run once on fresh (`scripts/experiments/rival_dexter.py --family fresh`), after PawDive's code was
  frozen. Its dev and practice runs are in `artifacts/rival/` too.
- Timings move with GPU temperature. The same fresh tasks gave a model-call p50 of 345 ms in the first run and
  476 ms in the second.

### If there's a round 3

1. Look-alikes (yellow star vs star, large paw vs small paw). MAI-UI's 4-bit build gets all 200 dev targets in the
   bake-off including these, at about a quarter more time per call. Options worth measuring on dev: that model for
   targets with a colour or size word in them; or a second, zoomed look only for those.
2. The slider at 1.2x that both systems missed. Not looked into on purpose (it's held-out). Reproduce it on a dev
   layout at that scale first.
3. A new held-out family (new seed in `fixtures/variants.py`) before measuring either.

## Round 2 setup notes (how Dexter-1 is wired in; none of it is in the evidence digest)

- Dexter-1 0.8B weights in `models/dexter-1-0.8b/` (revision `145b45ae`, sha256 of the safetensors checked against
  the Hub's own). Their code cloned to `runtime/dexter/repo` (`959f53a`), their server env in `runtime/dexter/venv`
  (Python 3.13, torch 2.10 cu128), built the way their README says to for Windows. All git-ignored.
- `rivals/dexter/worker.py`: Windows capture + SendInput for their session code (they ship a mac client only).
  `rivals/dexter/serve.py`: their server on loopback from the local weights, no network.
- `scripts/experiments/rival_dexter.py`: runs Dexter over our task manifests, scored by the fixture side channel.
- First pass on the 40 v0.1.0 dev tasks, before any round-two work: PawDive 39/40, Dexter 35/40; PawDive lost on
  visual-click latency (1.7 s vs 1.0 s), GPU memory (3.1 vs 2.5 GB) and had no gestures. `artifacts/rival/dexter_dev.json`.

## v0.1.0 (the previous release, commit `3f9aae5`. its evidence files have since been overwritten by v0.2.0's; git has them)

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
5. ~~Look at Dexter-1 0.8B as the clicking model~~ Done as a head-to-head in round 2 (top of this file). Not adopted as PawDive's model. Notes from when it was first flagged:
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
