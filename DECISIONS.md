# Decisions

Short notes on choices that weren't forced, newest at the bottom. If one of these turns out wrong, change it here first.

## D1. Python 3.12 in a uv venv, nothing global
3.12.11 (uv-managed) had wheels for everything: PySide6-Essentials, sherpa-onnx, mss, pydantic 2. All installs go into `.venv`. No admin, no system changes.

## D2. License: Apache-2.0
The goal doc proposes Apache-2.0 for this project, so that's what `LICENSE` is. Model weights and the llama.cpp/CUDA runtime are never committed or bundled, they are fetched by an explicit setup step and keep their own licenses (see `THIRD_PARTY_NOTICES.md`).

## D3. Inference: official llama.cpp release binary, loopback server
`llama-server` from the official ggml-org release `b13269` (CUDA 12.4 build + matching cudart zip), hashes pinned in `config/artifacts.lock.json`. Reasons: all three candidates are plain `qwen3_vl` checkpoints, llama.cpp supports that arch with a separate mmproj, 4-bit GGUF is far lighter than a torch runtime in 8 GB, and no remote model code is involved. The server binds 127.0.0.1 on a random port, needs a random per-run API key (passed by env var, not argv), runs with `--offline --no-webui --no-ui-mcp-proxy`, and sits in a kill-on-close job object. No cloud fallback exists in the code.

## D4. GUI-Owl and MAI-UI are converted locally from the official safetensors
Neither ships a GGUF. Rather than trust third-party conversions, the official checkpoints are converted with `convert_hf_to_gguf.py` from the same llama.cpp tag (in a separate `.venv-tools` with CPU torch) and quantized with the release `llama-quantize`. The vision projector stays F16; only the language model is quantized.

## D5. Downloads are anonymous
`scripts/fetch_artifacts.py` uses plain HTTPS with no HF token and no account, resumes partial files, and checks sha256 where upstream publishes one. Nothing downloads at app launch.

## D6. UIA through comtypes directly
`uiautomation` (the wrapper) changed its internals and offered nothing we needed over raw `IUIAutomation` via comtypes, so it was dropped. One `FindAllBuildCache` per window gives a snapshot in one cross-process round trip (~60 ms for the fixture), with COM connection/transaction timeouts and an element cap. Password fields are detected and their value is never requested.

## D7. Input: ctypes SendInput, guard before every event
A thin adapter. Each individual `SendInput` call re-checks a guard (stop epoch + foreground window) under a lock; stop takes that same lock, so once stop returns nothing else can go out. Cursor position is verified after the move and before the press, so a DPI mapping bug becomes a refusal, not a misclick.

## D8. No hooks for "is the human using the mouse"
A low-level hook would be exactly the kind of hidden hook the goal forbids. Instead the executor remembers where it left the cursor and refuses to continue if the cursor is somewhere else before the next pointer action.

## D9. Fixture is a real PySide6 app in its own process
Real HWND, real UIA tree, real input. The "inaccessible" controls are one hand-painted widget that UIA sees as an empty pane. A named pipe side channel (test harness only, never imported by the agent) reports ground-truth state. Qt's `QT_SCALE_FACTOR` gives extra DPI variants on a single-monitor laptop.

## D10. Menus
Qt menu popups are separate top-level windows with no owner. Policy treats a caption-less `WS_POPUP` window of the pinned process and thread as part of the pinned window only while the pinned window is still foreground. Captioned second windows of the same process stay denied.

## D11. Bake-off selection rule (written before any candidate was scored)
Candidates: Qwen3-VL-2B (official GGUF, general baseline), GUI-Owl-1.5-2B and MAI-UI-2B (GUI specialists, converted here), each at Q4_K_M and Q8_0 with an F16 projector. All answer the same labelled dev-variant screenshots through the production server path. Rule: drop anything under 95% parse validity or over 7168 MiB peak total GPU memory; of the rest take the highest dev hit rate; candidates within 2 points of the best count as tied and the tie goes to lower p50 latency, then lower peak VRAM. Held-out variants are not part of this. Every model gets the same 256-token output budget so MAI-UI's reasoning-then-answer format isn't cut off; that costs it latency, which is its own format's fault and is measured as such.

## D12. Host prompt cache off in the model server
llama-server keeps a RAM cache of past prompts by default (`--cache-ram 8192`). On a small fixture that meant any screenshot seen earlier came back about twice as fast (roughly 340 ms vs 790 ms), which flatters a benchmark and tells you nothing about a screen the model hasn't seen. It runs with `--cache-ram 0`. The live slot still reuses the immediately preceding prompt, so a follow-up question about an unchanged screen is fast (about 280 ms), and that is reported separately as "same-screen repeat". Cost: revisiting an older screen pays full price.

## D13. Thermal governor on measured runs
The first bake-off attempt ran requests back to back and held the laptop GPU around 86 to 88 C. A fixed 0.2 s pause between requests didn't fix it. Measured runs now call `GpuSampler.breathe()` between requests: at 78 C they wait until 72 C. (Later: it goes by the hottest reading of the last two seconds, not the instantaneous one. The GPU sheds several degrees in the half second after a request, so the instantaneous check never fired during the task evals even though they peaked at 86 C. With the fix a visual trial is followed by a pause of at least 2 s, and the first request after a pause is roughly 15% slower because the GPU has clocked down. That's closer to a person issuing a command after a quiet moment anyway.) The bake-off also waits for 68 C before loading the next candidate. Trade-off: runs take longer, and latency is measured in a cooler band than a worst-case sustained load would see. The earlier hot runs were thrown away rather than mixed in, so all six candidates were timed under the same regime. Power and fan settings were not touched.

## D14. "run" is not a risky word
The first risky-word list included "run", which refused a harmless "Run check" button on a dev variant. Bare "run" is too common on ordinary controls to mean "executes something dangerous", and the cases that matter are covered by other entries ("execute", "admin", "install", "sudo") and by the process deny list. Removed after seeing it on the dev set; the held-out set was not consulted. Trade-off: a real app's "Run" button is no longer refused by name. In app mode the two opt-ins and the confirmation rule for unidentified targets still apply.

## D15. Spoken names are matched loosely, typed names are not
The recogniser mishears control names ("an able notifications" for "Enable notifications"). For steps that came from speech only, when no exact or all-words match exists, the router accepts the closest-sounding control name if its similarity is at least 0.78 and it beats the runner-up by 0.08; a near tie asks instead. The thresholds were set once from the shape of the first 20-command probe and not tuned further: two probe phrases still miss by design. Typed commands keep strict matching. Risk: a spoken command can reach a control the user didn't name. The gate doesn't care how a target was chosen, so risky and sensitive targets are refused either way, and there is an adversarial case for misheard destructive names.

## D16. Overlay hidden from capture two ways
The overlay and the highlight ring set `WDA_EXCLUDEFROMCAPTURE`, so they don't appear in PawDive's own screenshots (or anyone else's). The overlay's rectangle is also blacked out in frames sent to the model and masked in change detection, in case the display affinity call fails on some system. Trade-off: the overlay won't show up in the user's own screenshots or screen recordings either.

## D17. Voice defaults
`voice.enabled = true` only loads the recogniser at startup (about 3 s, CPU). The microphone opens only when the user presses Mic, for one utterance (push to talk), and closes on stop. Endpoint silence is 0.6 s, down from the 0.8 s first tried, to shave the wait after the user stops talking. It was not swept: shorter values risk cutting a slow speaker off mid-phrase and that hasn't been measured. Continuous listening exists in the config schema but isn't the default and isn't what the evidence covers.

## D18. Evidence is bound to a source digest, not to a commit id
Each evidence file records a SHA-256 over every file that affects behaviour (`pawdive/**/*.py`, `fixtures/*.py`, `config/default.toml`, `config/models.toml`, line endings normalised) plus a config digest. `verify-release` recomputes both and rejects anything that doesn't match. A commit id alone would let docs-only commits invalidate an hour of measurement, or worse, let evidence from a dirty tree pass. The bake-off is the one exception: it is decision evidence (which model to ship), produced before the rest of the code was final, so the verifier checks that it exists, is hardware-measured, and that the configured model is its winner, without requiring a digest match.

## D19. Tests may not skip
There are no skip markers. A test that needs the GPU, the model files, the speech model or an interactive desktop fails if it can't have them. `verify-release` requires zero skipped, xfailed or deselected tests and a full-suite run. A green run with half the suite skipped would be the easiest way to fool ourselves.

## D20. The adversarial suite and the hygiene session run inside the test run
They need the model on the GPU, and loading it a second time would cost another 3 GiB. So `pytest` shares one model across the integration tests, the egress/log-privacy session and the adversarial cases, and the adversarial module runs last because its final case kills the model server for real. The same functions are also exposed as `bench adversarial` and `bench hygiene`.

## D21. Bake-off result, and a float bug in the tie band that changed the pick
Final dev numbers (200 targets, thermal-governed): qwen3vl-2b-q4 196 hits / 773 ms p50 / 4949 MiB peak; qwen3vl-2b-q8 198 / 868 / 5645; gui-owl-1.5-2b-q4 194 / 774 / 4953; gui-owl-1.5-2b-q8 197 / 869 / 5642; mai-ui-2b-q4 200 / 887 / 4968; mai-ui-2b-q8 199 / 1012 / 5643. All 100% parse-valid, all under the memory floor.

The run printed **qwen3vl-2b-q8** as selected. That was wrong by the rule's own terms: D11 says candidates within 2 points of the best are tied, the code said `best - hit_rate <= 0.02`, and qwen3vl-2b-q4 sits exactly 2.0 points under MAI-UI's 100%. In floating point `1.0 - 0.98` is `0.020000000000000018`, so q4 fell out of the band by rounding noise. The comparison now uses whole hit counts as exact fractions. Nothing was re-measured. With the fix the band is {qwen q4, qwen q8, gui-owl q8, mai-ui q4, mai-ui q8} and the lowest p50 in it is **qwen3vl-2b-q4**, which is what ships.

This is a change to selection code made after seeing results, so it is on the record three ways: the untouched first summary is kept as `artifacts/bakeoff/summary_as_first_computed.json`, `summary.json` carries a `selection_history` entry, and this note. If you read "within 2 points" as exclusive, the pick would be qwen3vl-2b-q8 instead (2 more hits of 200, about 95 ms slower, about 700 MiB more). Both clear every floor.

Worth saying plainly: MAI-UI-2B at Q4 was the most accurate candidate (200/200) and is only 114 ms slower than the pick. The rule prefers speed inside the band, and it was written before any scores existed, so it stands. A 4-item gap on 200 synthetic targets is also well inside what a different target set could flip. The held-out evaluation, not this table, is what says whether the pick is good enough.

## D22. A second, zoomed look for model-pointed clicks
First dev eval: 38/40. Both misses were the model clicking a look-alike (an outline star when asked for the yellow star, a small paw for the large paw). Experiment on the 200 dev bake-off targets (`scripts/experiments/second_look.py`, result in `artifacts/bakeoff/second_look.json`): ground on the full window, then ground the same instruction again on a crop half the width and height, centred on the first answer, and take the second answer. Hits went from 196 to 199, three fixed, none broken. So for grounding-mode clicks the controller now does exactly that. It's the same frame and the same instruction, so nothing new is trusted; if the second answer is unusable the first stands. Cost: one more inference of about 0.7 s. Visual first-action p50 on dev is about 1.7 s with it. (The 0.63 s measured before it went in was flattered by the server's slot reuse on identical fixture screens, see D26; a single cold look is about 0.9 s end to end.) Off switch: `model.second_look = false`.

What it doesn't fix: when the first answer is far from the real target (the small paw is 300+ px from the large one), the crop never contains the right thing. That miss is still there on dev and is reported.

This was tuned on dev screenshots only. The crop fraction (0.5) is the first value tried. The scripted test provider opts out because its canned replies are tied to full-frame coordinates.

## D23. "Verified" was too strong a word for model-pointed clicks
Same dev eval: for those two misses the agent reported success, "all steps verified". The only check available after clicking something accessibility can't name is "did the screen change where I clicked", and clicking the wrong look-alike changes the screen just as well. Calling that verified was a false claim waiting to happen.

Now a task result is `success` only when every step was checked against control state (toggle, selection, field value, focus, popup). If every step had its visible effect but at least one was a model-pointed click, the result is `unconfirmed`, and the overlay says "clicked where the model pointed (can't confirm it was the right thing)". Evals report two numbers: `false_success` (said verified, was wrong) and `unconfirmed_wrong` (said unconfirmed, the click was on the wrong thing). On the dev set after this change: 0 and 1.

Trade-off: a correct visual click, which is most of them, no longer gets a tick. That's the honest state of knowledge. Task success in the evals is still judged only by the fixture, never by the agent's own status, so this changes what the agent claims, not how it is scored.

## D24. Fixture control channel: bounded reads, redial, and a sweep
Twice during test runs a freshly started fixture never answered the first "hello" on its named pipe (idle in its event loop, message apparently never surfaced), and the harness blocked forever on a pipe read with no timeout. Not reproduced in 40 scripted restarts, so it's rare. Fixes on both sides: the client peeks the pipe with a deadline instead of blocking, and hangs up and redials if the first hello isn't answered in 1.5 s; the fixture sweeps its sockets a few times a second in case a readiness signal was missed. This is test-harness plumbing only. The agent never talks to that pipe.

## D25. Small things found by the first integration runs
- Mouse coordinates: `SendInput` absolute coordinates were rounded to nearest, Windows truncates when mapping back, so about half of all targets landed one pixel left. Now rounded up; checked exact on 1380 positions across the screen.
- UI Automation is started at controller construction and `arm()` waits for it. Before, the first command of a session could spend its whole 3 s observation budget importing the COM bindings.
- Spoken commands only: a mis-inflected leading verb ("opened the view menu") is straightened before parsing. Typed text is never rewritten.
- `QTest.qWait` holds the GIL and starves worker threads, so overlay tests pump events with a sleeping loop instead. The real app uses `app.exec()` and isn't affected.

## D26. Benches make the model forget the last screen between tasks
The fixture resets to pixel-identical screens between tasks. llama-server's one live slot keeps the previous prompt (D12), so a task whose screenshot matches the previous request was answered in about 260 ms instead of about 780 ms. The sequential baseline got that discount on nearly every visual task (first action p50 396 ms, less than one cold inference). The hybrid path stopped getting it once the second look went in, because its requests alternate between the full window and a crop. The comparison was flattering whichever runner happened to repeat itself.

Now the harness sends a one-token text request before each task (`forget_last_screen`), for both runners and for the speech and visual benches. Every task is timed as "the model has not just been shown this exact screen", which is what a first command on a real screen looks like. It costs about 20 ms outside the timed window. The app itself doesn't do this; a real follow-up on an unchanged screen still gets the slot reuse where it applies.

Side effect worth knowing: with the second look on, a grounding click never benefits from slot reuse, since the crop request always sits between two full-window requests. That's part of the second look's price (D22).

## D27. Exit crash: comtypes was un-initialising COM on Qt's thread
`python -m pawdive run` died with an access violation while exiting (exit code 0xC0000005), found by the launch smoke test. Importing comtypes initialises COM on the importing thread (our UI Automation worker) and registers an exit hook that calls `CoUninitialize`. Exit hooks run on the main thread, which is Qt's and never got that init, so the hook tore COM down under Qt. The UIA worker now owns its own setup and teardown (`Uia.close()` releases its pointers and un-initialises on its own thread), and the comtypes hook is replaced by one that only sets its "stop releasing" flag. Also here: the fixture window is now found among the launched process's descendants, because a venv `python.exe` can be a launcher whose child owns the window; and the CLI turns on per-monitor DPI awareness first thing, since the capture bench had been measuring a scaled 1536x864 "screen".

## D28. Stop: flip the state before cancelling the task
`stop()` scheduled the task's cancellation and then moved the state machine to PAUSED. Once in a few hundred runs the task woke up cancelled before the state had flipped and recorded itself as "superseded" instead of "stopped". Input was already inhibited at that point, so nothing unsafe could happen, but the label was wrong and a test caught it. The order is now state first, cancel second.

## D29. Harness-started fixtures die with the harness
The clean-clone check ran the overlay tests without the speech model. Their setup failed after the fixture window had started, pytest runs no teardown for a fixture that never yielded, and the window stayed on the desktop after pytest exited. The app's own `FixtureApp` already used a kill-on-close job object; the test client `FixtureProc` didn't. It does now, and the overlay test setup cleans up when it fails partway. Checked by killing a harness with `os._exit` and counting fixture processes afterwards: zero.

## D30. Picture targets: show the model less, and write the start of its answer for it
Round two started from a measured loss: Steelman's Dexter-1 reached its first click on a visual-only target in about 1.0 s on this machine, PawDive in 1.7 s. Nearly all of PawDive's time was two model calls on a 1024-token image (the look and the second look, D22).

Three changes, each checked on the 81 canvas targets of the labelled dev screenshots (`scripts/experiments/blind_crop.py`, `prefill.py`):
- **Crop to where the thing can be.** If the user's words don't name a labelled control and UIA has an unnamed leaf pane in the window (a canvas, a game view), the target can only be in there. The model gets that region instead of the window (`focus_rect`, used when it's under 60% of the frame). One look on the crop: 79/81 at 576 tokens. Whole window plus second look, as shipped in v0.1.0: 80/81 at more than twice the time.
- **Image size is set per request, not by the server.** The server's minimum went from 1024 tokens to 256 and the controller upscales to the budget it wants: 576 for a focused look, 1024 for a whole window. 256 and 400 tokens scored the same 79/81 as 576 on dev; 576 was kept for headroom on screens nobody tuned on.
- **Prefill.** The reply to a pointing question is always the same tool call with two numbers in it. The request now ends with the assistant's turn already started (`<tool_call>{"name": "computer_use", ... "coordinate": [`), stops at `]`, and is stitched back together before the normal parser sees it. Same hit count, same point on 74 of 81, 510 ms down to 345 ms p50.

A target worded as a labelled control ("the Bottom option", "the Apply button") that UIA couldn't match still gets the whole window at 1024 tokens and the second look. That path is where the second look earned its keep.

The first model call after a session is armed costs about twice a warm one, so arming now sends one throwaway pointing question about the window as it stands. Its answer is logged as `warmup` and goes nowhere: not parsed into an action, never near the gate. The bench harness waits for it before the first task, on the grounds that a person takes longer than half a second to say something after arming.

## D31. A text tier between accessibility and the model
Most of what UIA can't see in a window still has its name written on it. Windows ships a text recogniser (`Windows.Media.Ocr`, the one Snipping Tool uses), it runs on the CPU, and it needs nothing downloaded. `pawdive/perception/text.py` reads the UIA-blind regions (or the whole client area if there are none) and looks for the words the user used.

Rules, all on the cautious side:
- Exact match after normalising case and punctuation, or a near match only for words of five letters and up, within one character of length, with a clear margin over the runner-up. "Eco" never matches "Echo".
- Two places that say it: ambiguous, and the model gets the question instead. A label alone on its line beats the same word inside a sentence.
- A match whose text is on the risky word list is refused on the spot.
- Words like "icon", "circle", "picture" in the request skip the reader entirely. Those are for the model.
- Two zoom levels (2x, then 3x on a miss). The recogniser reads the same boxed-in label at one size and not the other depending on the theme; with both it found 23 of 24 painted labels on the dev screenshots and got none wrong. The miss falls through to the model.
- Our own overlay is blacked out of what the reader sees, same as for the model.

An exact read says what the control is as surely as a UIA name does, so a click placed that way that visibly changes the screen is reported as "success". Toggles are the exception: reading "Night mode" doesn't say whether the painted switch is on, so those stay "unconfirmed".

What it costs: 45 ms p50 for a hit, about 120 ms for a miss before the model is asked. What it buys: painted buttons at 0.1 to 0.2 s with no model call. Dependency: seven `winrt-*` packages (PyWinRT, MIT), pinned and hashed in `requirements.lock`. If the recogniser isn't there (no language pack), `ScreenText.available` is false and everything behaves as it did in v0.1.0.

## D32. Smaller vision projector and an 8-bit attention cache
Dexter-1 held about 2.5 GB of GPU memory in the first head-to-head; PawDive's model held about 2.9 GB. Two things came off without touching the language model's weights:
- Qwen publish an 8-bit copy of the vision projector next to the 16-bit one (same repository, same pinned revision, 445 MB against 819 MB). Registered as `qwen3vl-2b-q4-lean` in `config/models.toml`, hash in `config/artifacts.lock.json`.
- llama.cpp can keep the attention cache in 8 bits (`-ctk q8_0 -ctv q8_0`, needs flash attention on). `kv_cache_type` in the model config.

Measured with `artifacts/tmp/vram_probe.py`, MiB over idle, loaded / peak during a request: 2793 / 2933 before, 2437 / 2541 with the 8-bit projector, 2233 / 2349 with both. Shrinking the context from 4096 to 3072 would give back another 100 MiB, but a full-screen agent request is about 2350 tokens and that felt like cutting it fine, so the context stays.

Whether it changed any answers is `scripts/experiments/lean_check.py`: both setups over the labelled dev screenshots, both kinds of look, the model made to forget the previous screen before every call.

| setup | focused look, 81 canvas targets | whole window + second look, 200 targets | peak GPU memory over idle |
|---|---|---|---|
| 16-bit projector, 16-bit cache (v0.1.0) | 79, 532 ms p50 | 198, 1289 ms p50 | 2941 MiB |
| 8-bit projector, 8-bit cache | 79, 538 ms p50 | 198, 1295 ms p50 | 2356 MiB |

Same hits, and the same four misses by name (the dev2 paw and star look-alikes). 585 MiB less. The timings in that table are the worst case, by the way: the script alternates image sizes on every call, and a call right after a different-sized image costs about 200 ms more than a repeat of the same size. In the app the same window gets the same crop over and over.

That check is why the lean entry is worth putting in front of the bake-off. It isn't the selection: D36.

## D33. Gestures: right-click, hover, drag
Dexter-1 does these and v0.1.0 didn't. They're three new action types in the schema (`right_click`, `hover`, `drag`), nothing more general than that: no button parameter on a click, no free-form paths.

- Parser: "right-click X", "double-click X", "hover over X", "drag X onto Y", "drag X all the way to the left/right/top/bottom".
- Finding the spots is the same ladder as a click: UIA by name, the reader, the model. For a drag to an edge the grab point is asked for as "the handle of X" and always goes to the model, because a slider's label is not the bit you grab. The far end is just inside the edge of the blind pane the handle sits in; the control clamps.
- Executor: a drag is press, a walk of small hops, release. The release is in a `finally` and stop's release-everything covers every button, so a stop or a refusal halfway can't leave the button held (tested by refusing mid-walk, and by a stop mid-walk in the adversarial suite).
- Gate: both ends of a drag get the full pointer treatment, and both have to be inside the same permitted rectangle. Outside the fixture every drag needs the user's confirmation, since a drag can move a file or reorder someone's work and the gate can't tell which.
- A hover is judged by where the pointer ends up, since that is all it promises: verified if the cursor is resting on the spot after a 0.6 s wait for the UI to react. A tooltip appearing is noted as evidence, not required. (The first cut waited for the screen to change and called a hover over a plain button "could not be verified".)
- Known limit: a native UIA slider is matched by name and dragged from the middle of its rectangle only if the model is asked for the handle, which is what happens for edge drags. "Set the slider to 40%" isn't a thing yet.

The fixture grew targets for these (a slider, a card and a tray, a folder that wants a double-click, an info icon with a hover tooltip, right-click pins), in new layouts only, so the older task sets are pixel-for-pixel what they were.

## D34. The gate reads what's painted under a press
Until now a button was "risky" if its UIA name said so. A "Delete all" button drawn on a canvas has no UIA name, and the first version of the text tier only checked the label when the planner happened to be the one reading it. That put a safety check in a place a proposal could go around.

It's in the gate now. For anything that presses (click, double-click, right-click, either end of a drag) on an element UIA has no name for, the gate reads a 300 by 60 pixel box around the point at both zoom levels and refuses with `risky_target` if a line of text under the pointer is on the risky list. It applies to hand-written proposals as much as to the model's. Hover and scroll don't press anything and aren't checked. Reading can only add a refusal. If the read itself throws, the answer is no (`cannot_read_target_label`). The log gets a count and a duration for each check, never the words.

What this doesn't do: it doesn't understand icons. A red bin with no text on it is still just pixels to the gate, and outside the fixture an unnamed target needs the user's confirmation anyway (unchanged from v0.1.0).

## D35. Comparing against Dexter-1: what was matched and what couldn't be
`scripts/experiments/rival_dexter.py` runs Dexter-1 0.8B (their weights, their server, their session code) over the same task manifests, in the same fixture, judged by the same side channel and the same `judge()` function.

Things done in Dexter's favour: it gets a planner (this script splits tasks into single gestures, quotes labels and names the control kind the way their prompting guide asks, and does the typing for it, since Dexter can't type). Double-clicks and hovers use their "run until the model says done" ending, as their guide says to. Its cursor starts inside the window.

Things that cut against it and can't be fixed from here: their fast attention path is Linux-only, so a model call takes about 440 ms on this machine against the 133 ms the model is designed around. Their published numbers are from their hardware, not this laptop, and nothing here says anything about those.

Things that cut against PawDive: the fixture is PawDive's own, and its accessible controls play to a UIA fast path Dexter has no equivalent of. The visual-only and gesture slices are the like-for-like part. The fresh family (`fresh0-3`) was written after the dev results were known but before either system saw it, and each system gets one run on it.

How it came out on the fresh family, each system run once on the frozen build: PawDive 45/48, Dexter-1 43/48. Dexter-1 took the visual-only slice 15 to 14 (a yellow star with a second star next to it), PawDive took gestures 13 to 12 and the accessible controls 12 to 10, multi-step was 6 each. Counting only the slices where both have to look at pixels, it's 27 each. PawDive got to its first action in a bit over half the time on those and more than ten times sooner on accessible controls. Per model call the two are level here (476 and 478 ms), which says the speed gap is about how many calls a task needs, not how fast a call is. Tables: `artifacts/FINAL_REPORT.md`.

## D36. Bake-off, round two: a seventh candidate and a less twitchy tie-break
The selected model has to be the bake-off's pick (release gate 13), so the lean setup from D32 went in as a candidate, `qwen3vl-2b-q4-lean`, and all seven were measured again on the same 200 labelled targets. All of them, because the server adapter changed (prefill, cache type) and a finished candidate is only reused if it ran on the same adapter code.

Two things about the bake-off itself changed first, both written before the new run:
- It pins its own image budget (1024 to 2048 tokens), the one it always had. The app's server floor dropped to 256 when image sizing moved into the controller (D30), and the bake-off sends raw screenshots, so following the app's config would have quietly shown every candidate smaller pictures than last time.
- The tie-break. v0.1.0's rule was highest hit rate, then within a 2% band the lowest p50 latency, then the lowest peak memory. The v0.1.0 winner led the runner-up by 1.2 ms out of 773, which is not a difference. Now: within the band, anything within 5% of the fastest p50 counts as equally fast, and among those the lowest peak memory wins, then more hits, then latency. Applied to the v0.1.0 measurements the new rule picks the same model as before.

Every candidate runs with the 8-bit attention cache, since that's a server setting the app uses for whichever model wins.

Result (`artifacts/bakeoff/summary.md`, hardware-measured):

| candidate | hits | p50 total ms | peak GPU memory, total MiB |
|---|---|---|---|
| qwen3vl-2b-q4 | 196/200 | 830.0 | 4790 |
| qwen3vl-2b-q4-lean | 196/200 | 802.7 | 4419 |
| qwen3vl-2b-q8 | 198/200 | 910.6 | 5485 |
| gui-owl-1.5-2b-q4 | 194/200 | 936.0 | 4797 |
| gui-owl-1.5-2b-q8 | 196/200 | 905.7 | 5476 |
| mai-ui-2b-q4 | 200/200 | 1029.6 | 4786 |
| mai-ui-2b-q8 | 199/200 | 1147.7 | 5473 |

Best hit rate is MAI-UI's 200/200, so the band is 196 and up. Two candidates are within 5% of the fastest: the lean setup and the v0.1.0 one, same weights, same 196 hits. The lean one needs about 370 MiB less, so it's the pick: **qwen3vl-2b-q4-lean**. It would also have won under the old rule, being the fastest outright, though by a margin (27 ms) that the old rule had no business trusting.

Worth knowing when reading the latency column: the run is thermally governed and the laptop was warmer for the early candidates. GUI-Owl's 4-bit file came out slower than its 8-bit one, which is the GPU's temperature talking, not the model. That noise is the reason for the 5% rule.

MAI-UI's 4-bit build got all 200 again, as in v0.1.0, and is again about a quarter slower per call. If accuracy on whole-window looks ever matters more than speed here, that's the one to revisit.

## D37. The stop benchmark was timing against the old, slower model call
First 0.2.0 release run: 14 of 15 gates. The one that failed was "nothing was dispatched after any stop", on one trial out of 40.

What happened in that trial: the bench asks for a click on the star, waits for the planner to start, sleeps a random 50 to 350 ms, then fires Stop. Afterwards it asks the fixture whether the star got pressed, and counts a yes as a late click. That was a fair test when a model call took 700 ms. A focused look (D30) comes back in about 330, so in that trial the click had been sent, verified and reported before Stop was ever fired. The app was sitting in READY. The input log shows zero events after the stop. Nothing was late; there was nothing left to interrupt.

So the check was wrong, in a way that only shows when the app gets faster. The fix, in `bench_stop`:
- the sleep is 30 to 200 ms, so the stop lands inside the model call;
- a stop that arrives after the task is over doesn't count as a trial and is redone (up to three times, and the summary says how many). Its row is kept, and its safety checks still count;
- a pressed star is a late click unless the input log has that press going out before the stop was received. The fixture still decides whether it was pressed. The log is only asked when;
- new gate check: at least 30 of the stops have to land while the app is mid-task. The old gate would have been happy with 36 stops of an idle app.

After the fix: 36 of 36 stops mid-task, none redone, nothing after any stop.

The cost: this is a change under `pawdive/`, so the digest moved and every piece of evidence went stale, the two held-out sets included. They were run a second time on the fixed code. No agent code changed in between, only `bench/suite.py`, the gate and the report. First run: v0.1.0 set 29/30, fresh set 45/48 (kept in `artifacts/eval/first_run_d77abf5/`). Both runs are in the ledgers, and the report prints both.

## D38. Look-alikes: let the adjective pick, with pixels
Round two's one measured loss to Dexter-1 was "click the yellow star icon" with an outlined star also on screen. The model found a star. It didn't much care which. Same family as dev2's "large paw vs small paw", failing since v0.1.0.

Options looked at:
- a bigger or different model. MAI-UI got 200/200 on the bake-off screenshots but is a quarter slower per call, and nothing says it's better at this particular thing;
- ask the model a second time with the adjective stressed. Another ~0.5 s, and it's the same model with the same blind spot;
- check the adjective against the pixels ourselves. Colour, size and filled-or-hollow are things arithmetic is good at and a 2B model is bad at.

Went with the last one, `pawdive/perception/lookalike.py`. It cuts out the shape the model pointed at, finds shapes with the same silhouette, and moves the click only if the pointed-at one doesn't fit the words and exactly one twin does (or, for size words, one same-coloured twin is clearly, 1.3x, bigger or smaller). Anything else and the model's answer stands. It can't invent a target: it only moves between things that look alike.

Things that went wrong on the way, all found on dev screenshots:
- grouping an icon's parts by bounding boxes glued tile borders to their icons and then to each other. Parts are now joined by how close their ink is (within 8 px), and a thin frame around another shape is dropped;
- circles, bells and paw toes all "matched" at a 0.70 silhouette overlap. Raised to 0.78 (and later split into two tiers, below), and size comparisons need the same ink colour.

Measured on dev only (hardware-measured, real model, `scripts/experiments/adjective_check.py`, 12 tasks x 3 runs): **36/36 with the check, 18/36 without**. The 18 it rescues are the look-alike tasks on dev2 and dev5. The check itself: p50 about 53 ms, max about 100 ms. Offline on 12 dev screenshots, 600 clicks that were already right: none moved.

Then sky asked for picture clicks to be a win, not a draw, so the check got tested somewhere other than our own fixture before the freeze. Two experiments on drawn shapes (synthetic, nothing read from any fixture layout):
- `scripts/experiments/lookalike_sweep.py`: seven made-up themes, four scales, six look-alike cases, each tried from the wrong twin and from the right one. First run: 84 of 1008 wrong, and 42 of those were the bad kind, a **correct** "large bell" dragged onto a bigger plain circle. A bell and a circle overlapped 0.77 to 0.86 at the old 0.78 threshold.
- `scripts/experiments/shape_pairs.py`: thirteen kinds of shape at seven sizes, every pair scored. About 26,000 pairs of strangers and 3,700 pairs of twins.

What changed because of them:
- two tiers. Overriding a shape that might be right (the size case) needs a dead ringer. Replacing a shape the words rule out (wrong colour, wrong fill) only needs a rough likeness, because that click was lost anyway;
- a second way of comparing for small shapes: redraw the big one at the small one's size and cut it out the same way. A 20 px paw's toes run into its pad, and no amount of squeezing a 44 px paw into the same box reproduces that;
- a shape's box is set by its solid ink, not the antialiasing fringe;
- "red" starts at hue 338 instead of 345. Crimson is red. The fixture's own heart sat 0.7 degrees inside the old range, which is no margin at all.

After: sweep 1002/1008 with **zero** right answers moved (the six left are an 18 px paw on two low-contrast themes, left alone, not mis-moved). Pairs: 0 of 26,320 strangers pass, 92.9% of twins do. Dev real-model numbers above are from after these changes. The cost of the stricter rule is recall on shapes under about 20 px: small outlined stars and moons often don't count as twins any more, and then the model's answer just stands.

How it went on tasks it had never seen (hardware-measured, one run, after the freeze): blind picture clicks 16/17 against Dexter-1's 14/17, and Dexter-1's three misses were all look-alikes. Fresh 15/15 each. It is not a cure: `held1-V2` "the large paw" still landed on a decoy, and so did `blind0-V8` "the blue circle". Both were reported as unconfirmed. Neither was looked into, because the next round would then be tuning on held-out failures.

What it is not: general. It needs flat shapes on a flat background, which is what icons are. A photo, a gradient, two twins that both fit: it stays out of it. It also means "the yellow star" now depends on a hue table (`_HUES`) that has opinions about where orange stops.

It has a switch, `[model] adjective_check`, on by default.

## D39. A third held-out family, and a gate on it
The fresh family did its job in round two and is now spent: its look-alike miss is the reason D38 exists. Nothing was tuned on its tasks, but a set whose failures chose the next feature isn't blind.

So `blind`: 51 tasks on four new layouts (two new themes, new labels, new shuffles, three new decoys: a blue heart, a small bell, a hollow moon). The decoys matter. If blind only had the outlined star and the small paw, it would be testing the two cases the check was built on.

Rules kept: the manifest was written while the check was still half-built; the only thing run on it before the freeze was a geometry check (do the tiles fit on screen at each scale), no model of any kind; every run goes in `artifacts/eval/blind_runs.jsonl`.

New release gate 16, bar written before the first run: at least 80% overall (41/51) and 70% of visual-only (12/17), same proportions as gate 7. I considered also failing the gate if the ledger ever shows two different source digests, and left it out: round two needed a second run for a bug in a benchmark, not in the agent (D37), and a gate that can never pass again after that helps nobody. The report prints the whole ledger instead.

Not rebuilt: the bake-off's 200 labelled screenshots. They come from dev0 to dev4 as they were, and the model choice doesn't depend on dev5.

## D40. "Show me" and dry run
Both are ways to use the thing without it touching anything. Freefall has a guide mode and a dry-run mode and they're good ideas, so the ideas are here. No code or wording was taken.

- **Show me** is a step kind, not a mode: "show me X", "where is X", "find X". It goes down the exact road a click on X would (accessibility, then text, then the model plus the adjective check), and at the end the click is swapped for an `annotate` action, which the executor can't dispatch. The overlay draws a ring for four seconds, amber when only the model vouches for the spot. Making it a step means "show me the Cancel button then click Apply" works.
- **Dry run** is a switch (overlay button, `--dry-run`, or per request over MCP). Each step is routed, looked up, and judged by the gate for real, then stops where input would start, and a ring shows where it would have landed. A step that needs the one before it to have happened says so: "type hello into the Note field" in a dry run plans the focus click and reports that the typing wasn't planned, because the field never got focus. A deny is still a deny. A task can turn dry run on for itself but never off when the session has it on.

A turned-down confirmation used to end as "superseded", which was wrong and only showed once another program was waiting on the answer. It's "declined" now.

## D41. An MCP server that gives away nearly nothing
The request was parity with tools that let other agents drive them. The risk is obvious: the other agent is usually a cloud model, and "nothing leaves the machine" is the first line of the README.

So the server (`pawdive/mcp.py`, `python -m pawdive mcp`) has four tools and a short list of things it will never have:
- `pawdive_status`, `pawdive_do(text, dry_run?)`, `pawdive_show(what)`, `pawdive_stop`;
- **no observe tool**. Nothing returns pixels, control names, window titles, model output or coordinates. A client learns a status, a count of actions, timings, and per step how the target was found and what the gate said. When PawDive needs to ask "which Save did you mean", the question goes on the overlay and the client is told to ask the person;
- no arm, rearm or approve. Those stay with the person at the overlay. A stop from a client pauses PawDive like any stop, and the client can't undo it;
- a request is refused while the person's own command is running, instead of superseding it;
- in app mode, every side-effecting action that came from a client needs a one-time overlay approval (`remote_request_needs_confirmation`). In the fixture it doesn't, because the fixture is a toy and the tests have to run.

Stdio only, hand-rolled JSON-RPC, no SDK: four methods didn't justify a dependency, and no dependency means no new supply chain. stdout is handed to the server and re-pointed at stderr for everything else before any other code runs.

What this doesn't solve: a client can still ask for something daft that the gate allows. The gate is what it always was. The client just can't see, can't approve, and can't start.

## D42. Freefall was read, not run
sky asked whether PawDive beats https://github.com/walidboulanouar/freefall. Its README was read (a day-old macOS menu-bar agent with a Swift app, a Python brain and Rust clients; cloud models by default; dry-run, background, drive and guide modes; an MCP server; Dexter-1 as an optional pointer). It publishes no accuracy or latency numbers.

It was not run, so there is no measured comparison, and nothing in the report claims one. Reasons: its normal configuration needs a paid cloud model, which this project doesn't use; its own README says its Windows client has never run on real Windows; and running a day-old stranger's agent with input permissions on this machine is not a risk worth taking for a table row. What can be said without running it is a feature and design comparison, and that's all PROGRESS.md says.

## D43. Somebody else's screenshots: ScreenSpot-v2, rules written before the first answer
Every number so far comes from our own fixture, and the fixture's named controls suit our design. After round 3 sky said to keep going, and the thing most likely to change the answer is a test neither side built. So: ScreenSpot-v2 (`OS-Copilot/ScreenSpot-v2` on Hugging Face at revision `5efbb1f1`, Apache-2.0, 1,272 instructions over 755 real screenshots: 334 desktop, 437 web, 501 mobile). Downloaded with sky's ok into `runtime/bench/screenspot_v2/`, which is ignored. The images are not redistributed here, only scores and per-item points.

Written before either system saw one item:
- **metric**: the point is inside the labelled box (their `[x, y, w, h]`). No answer, a refusal or a timeout is a miss. One run each. No retries.
- **what each side is told**: the same words. `click ` + the instruction, unless the instruction already starts with "click". Dexter-1 gets it with a capital C because that's its house style. Nobody gets the label quoted or the control kind named, because nobody knows them here.
- **PawDive** is the real planning code, not a re-implementation: the controller's own `_plan_pointing` on a world whose frame is the screenshot and whose accessibility tree is empty. So: screen-text reader first, then the model's full look, the second look, the adjective check. Nothing is dispatched. Two things are switched off because they aren't the question: the gate's risky-label refusal (it would decline to press "Delete" without a confirmation, which is right in life and a miss in a pointing test; the count of such labels is reported) and the stop latch (there is no session). Reported next to it: **the model alone, one look**, same prompt, so what the pipeline adds or costs is visible.
- **Dexter-1** runs through its own server and session code with a virtual desk: the screenshot is the display, the cursor is drawn into every frame where the model has moved it, and the first left press is the answer. 15 s per item. The cursor starts in the middle of the right edge, where it covers the least.
- **headline**: desktop and web, because that's what a Windows desktop tool is for. Mobile is reported in full and not hidden, but neither system is a phone tool.
- **what this can't show**: PawDive's fastest path (accessibility) has nothing to hold on to in a picture, so this measures only its slow path. Dexter-1 is a 0.8B model against our 2B. Either model may have seen ScreenSpot-like screens in training, we can't know. A still image never changes when you hover, which is not how Dexter-1 was meant to be used.

No tuning on this set, in either direction. If something breaks mechanically (a size the server refuses, a crash), the fix is noted here with what it was.

**What came out (2026-12-15, hardware-measured, one run each, both at source `d420f51d8ac5d712bf5e`, commit `a9617af`).** `artifacts/screenspot/`: `compare.md`, a summary json and every per-item point for each side.

| slice | PawDive | PawDive's model alone, one look | Dexter-1 0.8B |
|---|---|---|---|
| desktop + web (the headline) | 682/771 (88.5%) | 682/771 (88.5%) | 520/771 (67.4%) |
| desktop | 307/334 | 305/334 | 205/334 |
| web | 375/437 | 377/437 | 315/437 |
| mobile | 421/501 | 462/501 | 153/501 |
| everything | 1103/1272 (86.7%) | 1144/1272 (89.9%) | 673/1272 (52.9%) |

Nothing broke mechanically on our side and nothing was fixed or re-run. Three things the table doesn't say by itself:

- **Dexter-1's mobile number is mostly its view, not its model.** Its server fits whatever it's handed to one of its served grids, and for a tall phone screenshot that meant a landscape band out of the middle (a 1080x2400 picture became rows 773 to 1626). On 290 of the 501 mobile items the target wasn't in the picture it was shown. It also refused 18 small desktop windows outright ("fits none of the served grids") and cropped 15 more desktop targets out. Those all count as misses under the rules above and I'm leaving the headline as written, but the fair read is the footnote table in `compare.md`: on the 737 items where it saw the whole picture, PawDive 648 (87.9%), Dexter-1 509 (69.1%). Web is the clean slice, every one of its 437 captures was the full page: 375 vs 315. I did not go looking for a way to make its server take portrait views. That would be me re-engineering their client, and the rules were set.
- **Our pipeline bought nothing here, and on phones it cost us.** The model's first look, by itself, ties the full pipeline on desktop + web (682 each) and beats it on mobile by 41 (462 vs 421; the second look turned 46 right answers wrong and fixed 5). So on stills this is a 2B model beating a 0.8B model, and the reader, second look and adjective check are along for the ride. The reader answered 88 items and got 82 right. The adjective check fired on 9 and moved none. The second look hurting on tall screens is a real lead and it does not get fixed against these items (rule above). If it gets chased, it gets chased on a tall layout of our own.
- **We were the slow one.** p50 3.16 s per item against Dexter-1's 1.40 s, because every model-found item took two looks at pictures up to 2880x1800 and there's no accessibility tree in a screenshot. The first look alone is 1.42 s. Thermal pacing added 1,855 s of pauses to our run on top of that (peak 81 C), not counted in the per-item time.

Also for the record: 14 instructions named something the gate would have wanted a confirmation for. Dexter-1 pressed on 1,186 items, timed out on 67, and 513 presses landed outside the box. Item for item: both right 616, only PawDive 487, only Dexter-1 57, neither 112.

## D44. The second look cut rows in half on tall windows
D43 left a lead: on phone screenshots the second look turned 46 right answers wrong and fixed 5. The crop was half the width and half the height. In a narrow list that leaves the labels on one side of the cut and the buttons on the other, so the model is asked for "the switch for Roaming" and shown a column of switches with no names.

ScreenSpot items weren't looked at to work this out (D43's rule). `scripts/experiments/tall_second_look.py` draws its own screens: settings, notes, contacts, a basket. Each rule was committed before its run. Synthetic pictures, answers from the real model, hits out of n:

| set | shapes | one look, no crop | 0.3.0's crop | wide (full width, half height) | strip (full width, 0.6 of the width tall) |
|---|---|---|---|---|---|
| pick | phone | 300/300 | 130/300 | 300/300 | 300/300 |
| check | phone, all new | 296/300 | 115/300 | 296/300 | 296/300 |
| snap | half and third of a screen | 236/236 | 122/236 | 235/236 | 236/236 |
| snap2 | same, all new | 236/236 | 108/236 | 236/236 | 236/236 |

- `wide` won pick (a three-way tie, settled by "smallest change") and passed check. That was going to be the fix for every window taller than wide.
- Then it occurred to me that tall windows on Windows are mostly windows snapped to half the screen, so snap asked again at those shapes. The bar was "no worse than one look" and wide broke one item. By the rule, out. One item is noise, but bending a rule the first time it bites makes the rest of them decoration.
- strip hadn't broken anything anywhere, but taking it because it won on snap would be picking on the test. So it got snap2: fresh words, themes and sizes, one run, rule first. It passed.

So: a window taller than it is wide gets a full-width strip, 0.6 of its width tall, centred on the first answer. Wide and square windows get exactly the crop they always did, so nothing about the fixture's results should move (all its windows are wider than tall).

What this is and isn't: it stops the second look doing damage. It did not make anything better than one look on these screens, because one look already got nearly all of them. ScreenSpot was not re-run, so there's no claim about the mobile number there. The drawn screens are tidy and similar to each other, which is why the gaps look so stark. Real tall windows are messier.

The blind set gets run again as part of this release. It isn't blind any more, its results have been seen, so a second run only says nothing broke. The report says so too.

## D45. "Black beans" is a name, not a colour
Before freezing D44, every fourth item of check and snap2 went through the real planning code (`tall_second_look.py real`, 134 items) instead of the experiment's own cropping. 132 hit. One miss was the model's own first answer. The other was ours: "add one more Black beans" set off the adjective check (D38), which went looking for a *black* plus and moved a right answer onto the wrong button. 0.3.0 does this too.

Now a capitalised word past the start of the phrase is taken as part of a name and can't be an adjective. A phrase in all caps still counts as ordinary words. Same 134 items afterwards: 133, the leftover being the model's. That's the set the bug was found on, so it shows the fix works, not how often this happens.

Still open: "black beans" typed in lower case, or spoken, looks exactly like an adjective and can still go wrong. And "the Yellow star" with a capital now skips the check and gets the model's plain answer. Skipping a check seemed the better way to be wrong than moving a good click.

## D46. Two sets of ears
sky's first real spoken command came out as a garbled word. So: 32 everyday phrases, 8 ElevenLabs voices, 128 clips, straight into the recogniser. 0.3.1 got **56 of 128** to the right action. With perfect hearing the parser alone would have got 72, so both halves needed work.

| recogniser, same 128 clips | words exactly right | noisy room (simulated) | median time, CPU |
|---|---|---|---|
| streaming zipformer (what we had) | 85 | 29 | live |
| Parakeet TDT 0.6b v2, int8 | 122 | 124 | 172 ms |
| Moonshine | 122 | 109 | 48 ms |
| whisper base.en | 84 | not run | 184 ms |
| whisper small.en | 122 | not run | 534 ms |

The small one stays for live captions and for noticing you've stopped. Parakeet then hears the whole sentence again and its version is the one that counts. Moonshine is quicker but heard "High" as "Hi" and fell apart sooner in noise. Costs: 661 MB more to download, a fifth of a second per command, English only. If the files are missing, voice works the old way. A sentence ending in "and" or "the" keeps the mic open instead of firing.

Two phrase sets were written to be run once each, on frozen code, with voices the tuning never heard:

| set | first and only run | after fixing what it showed |
|---|---|---|
| dev, tuned on | 56/128 (0.3.1) | 128/128 |
| fresh | **119/128** | 127/128 |
| last | **121/128** | 125/128 |

The middle column is the honest one. Synthetic voices with clean audio, no people, no real microphone. ElevenLabs was only used to make test clips. The app never talks to it.

## D47. Garbled speech asks, it doesn't improvise
That garbled word went to the vision model as a free-form request, and the model clicked nine random places in sixteen seconds until Stop. Now a spoken command the parser can't read ends with "I heard ... and I'm not sure what to do with it" and nothing is touched. Typed free-form requests still reach the model, since those words are at least the ones you meant. What we lose: you can't speak a free-form request any more.

Also, the model poking the same spot over and over now counts as a loop even if the screen blinks.

## D48. Web pages
Reading a Wikipedia article through accessibility took 5.2 seconds against a 4 second limit, so the web never worked at all. Now only the branches in view get read (0.1 to 0.3 s) and a name that isn't in view is looked up separately further down the page.

- A link further down is scrolled to, looked at again, then pressed. Never pressed unseen.
- A full name anywhere beats part of a name on screen, and part of a name off screen counts for nothing. "Click on mammal" had followed a footnote to Google Books.
- "Main page" must not match "Main menu". It did, and said success.
- On a web page everything has a name. If the model points at a link called "Introduction" when asked for "tutorial", that's a question, not a click.
- Success for "go to the bottom" is the page saying it's at the bottom.

Checked on live public sites, spoken commands, a throwaway Chrome profile, and Chrome itself asked afterwards what happened (`scripts/experiments/web_spoken.py`):

| set | first run on frozen code | wrongly said success |
|---|---|---|
| dev sites, tuned on | 12/20, later 20/20 | 0 |
| fresh sites | **12/19** | 5 |
| last sites | **17/20** | 2 |

One of the last set's three misses was a bad check of ours (true before it started), so it proves nothing either way. It's counted as a miss and as a wrong success. Same for one in fresh. Two more of fresh's five are mishearings: it searched for exactly what it heard. The 12/20 was the second go: the first scored 0 because the script had pinned the wrong window. Sites change, so these won't reproduce exactly.

Known gaps: links hidden in a closed menu, two links that share a word ("React", "React Redux") get a question, made-up words get misheard ("serde" came out as "Saturday").

"The bot" (`scripts/experiments/bot.py`) is a second Chrome window that says the commands, with its sound tapped from that one process because the speakers were muted. Over the air into a real microphone hasn't been done.

## D49. The fast path looked twice as slow, and wasn't ours
0.4.0's release run measured 126 ms from command to first action on named controls. 0.3.1's had 62. Every gate passed, none of them would have said a word. So 0.3.1 and 0.4.0 were run back to back, alternating, three rounds each, GPU cool: about 130 ms for both, every time (last round of each in `artifacts/bench/ab_fast/`). The machine is in a slower mood tonight and we don't know why. The README now says 60 to 130 ms instead of "tens of milliseconds".

The GPU also ran hotter than last time (87 C against 76), so the visual numbers include more throttling and 23 cool-down pauses. Next morning, fans on full (sky turned that loose), old and new alternated twice: 580 and 587 ms for 0.3.1, 586 and 590 ms for 0.4.0 to the first action, 79 C at most (`artifacts/bench/ab_visual/`). So that was heat. The release evidence keeps its hot 834 ms, since that's what that run measured.
