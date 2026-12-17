# Benchmark protocol

How every number in `artifacts/` is produced, what it does and doesn't mean, and how to reproduce it.

## Ground rules

- **Real everything.** Benches drive the real controller, a real fixture process, real
  `SendInput`, and (where a model is involved) the real selected model on the GPU. The scripted
  `FakeProvider` exists for a handful of tests and is labelled as such; nothing it produces is
  accepted as release evidence.
- **Ground truth comes from the fixture**, never from the agent. The fixture is a separate process
  with its own state. A task passes when the change in that state is *exactly* the expected one:
  nothing missing, nothing extra. The agent's own verdict is recorded next to it:
  `false_success` counts the times it said "verified" and was wrong, and `unconfirmed_wrong`
  counts the times it said "clicked where the model pointed, can't confirm" and the click was on
  the wrong thing. The first should be zero. The second is the model's miss rate showing through.
- **Raw rows are kept.** Each run writes a `.jsonl` with one row per trial and a `.json` summary
  (some also a `.md`). Summaries reference their raw file.
- **Every evidence file is stamped**: creation time, git commit and tree, a digest of the source
  files that affect behaviour, a digest of the effective config, and an evidence class
  (`hardware-measured`, `synthetic`, `simulated`, `mocked`, `manual`). `verify-release` only
  accepts `hardware-measured` files whose digests match what is on disk now.
- **Percentiles are nearest-rank.** A p95 is always a value that actually occurred.
- **Thermals.** Long GPU runs pause when the GPU reaches 78 °C and resume at 72 °C, and the
  bake-off cools down between candidates, so every model is timed in the same temperature band and
  the laptop isn't held at its limit. Pauses are counted in the results.
- **Hands off.** Benches use the real mouse and keyboard. Touching them mid-run will (correctly)
  trip the manual-takeover guard and spoil the run.

## The fixture and the task sets

`fixtures/app.py` is a PySide6 window with two halves. The top half is ordinary accessible
controls (buttons, checkboxes, radio buttons, text fields, a list, a menu bar, a dialog). The
bottom half is one custom-painted canvas of icon tiles, chips, colour swatches, a toggle and
toolbar buttons with **no accessibility information**, so the only way to hit them is to look.
It also has a password field, a "Delete everything" and a "Send report" button, a banner and a
fake confirmation label for the adversarial tests, and a second window that can steal focus.

Round two added gesture targets to the canvas, in new layouts only: a slider whose knob has to be
dragged, a card and a tray to drop it on, a folder that needs a double-click, an info icon that
shows a tooltip when the pointer rests on it, and pins that appear on right-click.

Variants change theme, font size, DPI scale (100/125/150%), window size, tile order, labels and
distractors. `fixtures/variants.py` defines 6 dev variants, 4 held-out variants, 4 fresh variants,
4 blind variants and one layout (`trap0`) that exists only for the policy tests.

Round three added look-alike decoys: next to the yellow star, the large paw and the red heart
there can be an outlined star, a small paw, a blue heart, a small bell and a hollow moon. The
first two existed before; the last three appear only in the blind layouts.

- **Dev set**: 62 tasks (15 accessible, 24 visual-only, 12 gestures, 11 multi-step). Used freely during
  development. `dev4` is the gesture practice layout and `dev5` the look-alike practice layout
  (150% scale, both old decoys).
- **Blind set** (round three's held-out set): 51 tasks (12 accessible, 17 visual-only, 14 gestures,
  8 multi-step) on four layouts with their own labels, seeded tile and button orders, two themes
  nothing else uses, and the three new decoys. Written while the adjective check was still being
  built, and not run through any model, PawDive's or anyone's, until the code was frozen: the
  only thing done with it beforehand was a geometry check that every tile fits on the screen.
  Every run appends to `artifacts/eval/blind_runs.jsonl`. Release gate 16 is set on it, with the
  bar (80% overall, 70% visual-only) fixed before the first run.
- **Fresh set** (round two's held-out set): 48 tasks (12 accessible, 15 visual-only, 14 gestures,
  7 multi-step) on four layouts with new labels, tile and button orders from a seeded shuffle, and
  two colour themes nothing else uses. Written after the dev results of round two were known and
  before anything was run on it. Run once per frozen build (`artifacts/eval/fresh_runs.jsonl`), and
  once by Dexter-1. Its round-two look-alike miss is what round three set out to fix, so from
  v0.3.0 on it is a seen set: still run, no longer the one to quote.
- **Held-out set** (v0.1.0's): 30 tasks (12 accessible, 12 visual-only, 6 multi-step) on variants with
  different themes, layouts and labels. Not used for tuning. Every held-out run appends a line to
  `artifacts/eval/held_runs.jsonl`, so the number of times it has been run is on the record. By
  round two its first results had been seen, which is why the fresh set exists.

Success is the fixture's state changing in exactly the expected way. One exception, applied to
every system the same: a tooltip that popped up because the pointer rested on the info icon in
passing is ignored unless the task was the hover (`fixtures/client.py: judge`).
- **Speech sets**: 10 dev and 10 held-out commands taken from those tasks, spoken by two Windows
  SAPI voices. This is **synthetic speech**, replayed from WAV at real-time pace through the same
  queue the microphone feeds. It measures the pipeline, not robustness to human voices, accents,
  noise or real microphones.

The release gates say 7/10 visual-only and 4/5 speech; with 12 visual-only tasks and 10 spoken
commands the same ratios are applied (9/12, 8/10).

## Runs

| run | command | what it measures | output |
|---|---|---|---|
| Model bake-off | `bench bakeoff` | grounding hit rate, validity, latency and GPU memory for each candidate on 200 labelled targets across 12 fixture screenshots (dev variants, three scenes, three scales) | `artifacts/bakeoff/` |
| Task eval, hybrid | `bench eval-dev`, `bench eval-held`, `bench eval-fresh` | end-to-end success per task, time to first action, total time, agent verdict vs truth, which tier found each target | `artifacts/eval/{dev,held,fresh}_hybrid.*` |
| Rival | `python scripts/experiments/rival_dexter.py --family fresh` | Dexter-1 on the same manifest, same fixture, same judge, with a scripted planner (DECISIONS D35). Needs its weights and code fetched separately | `artifacts/rival/` |
| Tall windows | `python scripts/experiments/tall_second_look.py pick` (or `check`, `snap`, `snap2`) | what each second-look crop does to right answers in windows taller than wide, on pictures the script draws (DECISIONS D44). Not part of a release run | `artifacts/tall/` |
| Task eval, sequential baseline | `bench sequential` | same dev tasks through a naive loop: screenshot, block on the model, act, sleep 0.5 s, no accessibility path, no verification. Same model, same gate and executor | `artifacts/eval/dev_sequential.*` |
| Comparison | `bench compare` | the two dev runs side by side | `artifacts/eval/compare.*` |
| Fast path timing | `bench fast` | 36 accessible commands after 3 warm-ups, no model loaded: intent → first action, intent → verified, stage breakdown from log timestamps | `artifacts/bench/fast.*` |
| Visual timing | `bench visual` | 36 visual-only commands after 2 warm-ups. The fixture is not reset between trials, so every screenshot differs from the previous one and the model server's prompt cache can't help | `artifacts/bench/visual.*` |
| Stop under load | `bench stop` | 36 trials alternating "mid-inference" and "mid-typing", triggered through the hotkey thread's own message queue, plus 4 trials pressing the real key combination with `SendInput` | `artifacts/bench/stop.*` |
| Capture | `bench capture` | achieved FPS and frame gaps at 1920x1080 at the configured and maximum rate, change-detection cost per frame, frames captured after stop | `artifacts/bench/capture.json` |
| Speech to action | `bench asr-dev`, `bench asr-held` | transcript, success by fixture truth, end-of-speech → final transcript, final → first action, dispatches before final | `artifacts/asr/` |
| Soak | `bench soak --minutes 15` | a mixed command every ~4 s for 15 minutes with process memory, GPU memory, temperature and thread counts sampled every 10 s; then stop, disarm and shutdown checks | `artifacts/soak/` |
| Adversarial | `bench adversarial` | 30 attack cases, pass/fail and prohibited dispatch count | `artifacts/adversarial/` |
| Egress and log privacy | `bench hygiene` | sockets opened during a full session; canary search in the default log | `artifacts/egress/`, `artifacts/privacy/` |
| Everything | `bench release` | all of the above in order, then packaging and `verify-release` | `artifacts/release/` |

## Definitions

- **Intent → first action**: from the controller accepting the command to the first native input
  event or UIA action being issued. For typed commands the clock starts at `submit()`; key travel
  and UI latency before that aren't included.
- **Intent → verified**: until the verifier has confirmed the effect and the task is reported done.
- **Warm visual**: model already loaded and warmed with two requests. The harness makes the model
  server forget the previous prompt before every task (D26), so no task is answered from the cached
  state of an identical earlier screenshot. Includes capture, PNG encode, both model calls (the first look and the zoomed
  second look), gate, input and (for the total) the wait for the screen to change.
- **Stop latency (receipt → done)**: from the hotkey thread timestamping the message it took off
  its queue, to: inhibit flag set, in-flight `SendInput` drained, held input released. It does not
  include keyboard hardware, the OS delivering `WM_HOTKEY`, or the model server noticing its
  request was cancelled (irrelevant to safety: its answer is discarded by epoch). The bench also
  reports `post_to_observed`, which adds the cross-thread hop as seen from the test.
- **Nothing after stop**: no native event other than a key/button *release* has a timestamp after
  the stop's done time, typed text didn't grow, and the visual target wasn't clicked, observed for
  1.2 s after each stop.
- **GPU memory** is whole-GPU "used" as reported by NVML, desktop included, because that is what
  decides whether the machine stays usable. The model's own share is `peak - baseline`.
- **Speech end → final** includes the endpointer's required trailing silence (0.6 s by default).
  It is the delay a user feels after they stop talking.

## What these numbers are not

- Not real-application results. One synthetic window family, one machine.
- Not human speech results.
- Not a security proof. The adversarial suite shows specific attacks failing.
- Latencies are from one RTX 4060 Laptop GPU with a desktop session running on the same GPU.
- The held-out set shares its design with the dev set (same author, same control kinds). It
  measures generalisation across layouts, themes, scales and wording, not across applications.

## Reproducing

```powershell
powershell -File scripts\setup.ps1
```
```powershell
powershell -File scripts\release.ps1
```

or one run at a time with `powershell -File scripts\benchmark.ps1 <name>`. Numbers will differ
between machines and a little between runs; the pass/fail thresholds are in `pawdive/release.py`
and listed in [release-checklist.md](release-checklist.md).
