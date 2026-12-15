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
