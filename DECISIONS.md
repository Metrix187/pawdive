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
