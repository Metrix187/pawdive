# Architecture

PawDive is one Python process plus two child processes it owns: the `llama-server` that hosts the
vision model, and (in fixture mode) the fixture window. Everything talks over in-process calls or
loopback HTTP.

## The shape of it

```
                    ┌──────────────── overlay (Qt, main thread) ───────────────┐
                    │ state · pinned window · command box · mic · confirm · STOP│
                    └───────┬───────────────────────────────▲──────────────────┘
        typed text / button │                               │ events (state, action, confirm, stopped)
                            ▼                               │
  mic ─► audio queue ─► streaming ASR ─► final transcript ─►┤
                                                            │
                                         ┌──────────────────┴─────────────────┐
                                         │            Controller              │
                                         │  state machine · task loop (async) │
                                         └───┬───────────┬───────────┬────────┘
                                 observe     │           │ plan      │ act
                 ┌───────────────────────────▼──┐   ┌────▼─────┐  ┌──▼────────────────────────┐
                 │ Perception                   │   │ Router   │  │ Gate ─► Executor ─► Verify │
                 │ capture loop · change detect │   │ fast │VLM│  │  ▲          │              │
                 │ UI Automation snapshots      │   └──────┴───┘  │  │       SendInput / UIA   │
                 └──────────────────────────────┘        │        └──┼────────────────────────┘
                                                         ▼           │
                                              llama-server (CUDA) ───┘ proposals only
                                              127.0.0.1, offline

            Stop controller (epoch + inhibit flag) is read by Gate, Executor and every SendInput.
            Global hotkey thread ──► Stop controller, independent of everything above.
```

## Pieces

### State machine (`core/state.py`)

Ten states: `DISARMED`, `READY`, `LISTENING`, `OBSERVING`, `PLANNING`, `AWAITING_CONFIRMATION`,
`EXECUTING`, `VERIFYING`, `PAUSED`, `ERROR`. The transition table is explicit and small. Three
transitions (`DISARMED→READY`, `PAUSED→READY`, `ERROR→READY`) are marked user-only and raise if
anything but a user action asks for them. Capture is allowed only in armed states, the microphone
only in `LISTENING`. Every armed state can go to `PAUSED`, `ERROR` or `DISARMED`; the halted states
have no path back into work.

### Stop (`policy/stop.py`, `platform/windows.py`)

An integer epoch and an inhibit flag. Arming increments the epoch and clears the flag. Stop sets
the flag and increments the epoch under one lock, then takes the input lock (to wait out a
`SendInput` that already passed its guard), releases held keys and buttons, and calls listeners
that cancel inference and halt the state machine. Guards are closures over the epoch they were
created in, so nothing created before a stop can ever pass again, even after a rearm.

The hotkey lives on its own thread with its own Win32 message loop (`RegisterHotKey`). It
timestamps the message when it takes it off the queue; that is the "app receipt" time the stop
latency numbers are measured from.

### Perception (`perception/`, `core/world.py`)

- **Capture**: `mss` grabs the pinned window's client rectangle at 15 fps on a background thread
  into a latest-only slot. Consumers never queue behind old frames. Only runs while armed. The
  last frame is dropped on stop.
- **Change detection**: frames are stride-sampled to a 192x108 grid and diffed. Cost is well under
  a millisecond. The overlay's rectangle is masked (and the overlay is excluded from capture at the
  OS level), so PawDive's own UI can't look like a screen change. The detector's generation counter
  is what verification waits on, instead of sleeping.
- **UI Automation**: a dedicated COM thread walks the pinned window and its popups into an
  immutable snapshot (role, name, rectangle, state, patterns) with a bounded element count and a
  timeout. Snapshots have ids; an element reference is only valid against the snapshot it came from.

- **Screen text** (`perception/text.py`): `Windows.Media.Ocr` on the parts of the frame UIA has
  no names for, at two zoom levels. Used to find a painted label the user named, and by the gate
  to read what a nameless control says before it gets pressed. CPU only, tens of milliseconds.

`Observer.observe()` bundles a frame, a UIA snapshot, the window's identity and the foreground
window into a `WorldState` with an observation id and a timestamp.

### Intent parser and router (`core/intents.py`, `core/router.py`)

The parser turns text into steps with a small set of regular rules (click, double-click,
right-click, hover, drag, toggle, select, type, scroll, menu, key, focus) and splits chains on
"then" / "and". Anything it can't parse with
confidence becomes a single `free` step for the model, whole. It is deliberately not clever.

The router maps a step plus a world state to one of: `fast` (a concrete action built from UIA
data), `visual` (needs the model), `ask` (ambiguous, ask the user), `noop` (already true) or
`fail`. Exact name matches win; otherwise all words must match; ties ask instead of guessing.
For spoken commands only, a near-miss on a name is accepted when it is clearly the closest
(similarity ≥ 0.78 with a margin over the runner-up), because recognisers mishear names.
Typing never goes to the model: text goes only into an edit field UIA can vouch for.

When UIA has no match, the controller tries the **text tier** before the model: it reads the
UIA-blind regions (`blind_rects`: unnamed leaf panes and icon-only buttons) and looks for the
user's words. One exact place wins; two is ambiguous and goes to the model; a risky label is
refused. Requests that are plainly about a picture ("icon", "circle") skip it (D31).

### Vision path (`models/`)

`LlamaServer` starts `llama-server` with the selected GGUF and its matching vision projector,
all layers on the GPU, one slot, temperature 0, host prompt cache disabled (so latency numbers
aren't flattered by cached screens). `LlamaVisionProvider` sends one request at a time over
loopback HTTP with streaming, and can cancel by closing the socket.

`templates.py` holds the per-family prompt formats (the Qwen3-VL / GUI-Owl `computer_use` tool
call on a 0..1000 grid, and MAI-UI's `<answer>` coordinate format) and the parser that turns
model text into a neutral `ModelReply` with coordinates normalised to 0..1. The user's words are
the only instruction text in the prompt. The reply is then mapped to window pixels and to a typed
action; nothing else from the model's text survives.

Two modes: `ground` (point at one thing, used for visual steps of parsed commands) and `agent`
(pick the next action for a free-form request, with a short history of PawDive's own earlier
actions).

In `ground` mode there are two kinds of look (D30). If the request doesn't name a labelled
control and the window has a UIA-blind region, the model is shown only that region, upscaled to
576 image tokens: a **focused look**, one inference. Otherwise it gets the whole window at 1024
tokens and a **second look**: the same instruction asked again on a crop (half the width and
height, or a full-width strip if the window is taller than it is wide, D44) centred on the first answer, with the zoomed answer being the one used (D22).

Pointing questions are **prefilled**: the request ends with the start of the assistant's tool
call already written, so the model only has to produce two numbers. Arming a session sends one
throwaway pointing question to warm the model up; its answer is logged and dropped.

Before a visual proposal is used, the controller checks the screen area it points at hasn't
changed since the screenshot the model saw. If it has, the proposal is discarded and it looks again.

### Adjective check (`perception/lookalike.py`)

A 2B model is good at "which thing is a star" and noticeably worse at "which of these two stars
is the yellow one". So when the command carries a word that can be checked against pixels (a
colour, big/small, solid/hollow) and the model answers with a click, the answer gets a second
opinion from plain image arithmetic on the same frame the model saw (D38):

1. cut the shape under the model's point out of its background (ink = pixels unlike the local
   background; ink within a few pixels of other ink is one shape, so a paw's five pads count once);
2. find its twins: other shapes on screen with the same silhouette, holes filled so an outline
   and a filled copy still match. Two comparisons, because they fail on different things: both
   squeezed into a 20x20 box, and the bigger one redrawn at the smaller one's size (small icons
   aren't shrunk big icons, their gaps smear shut);
3. if the model's shape contradicts the words (a blue heart for "the red heart") and exactly one
   roughly-alike shape fits them, the click moves there. If the model's shape may be right and
   the question is only size, it takes a dead ringer of the same colour that is clearly (1.3x)
   bigger or smaller to take the click away.

It only ever moves a click between shapes that look alike, and the bar is higher for overriding
an answer that could be right than for replacing one that can't be. No adjective, no twins, two
twins that both fit, or nothing to cut out: the model's point stands. It costs about 50 ms on a
full window and the log records the outcome, the time and how many twins there were, never the
words. Where the thresholds come from: `scripts/experiments/shape_pairs.py` and
`lookalike_sweep.py` (drawn shapes, nothing from the fixture).

### Gate, executor, verifier (`policy/gate.py`, `core/executor.py`, `core/verify.py`)

Described in detail in [SECURITY.md](../SECURITY.md). The gate returns allow, deny or confirm. The
executor serialises dispatches, re-checks stop and foreground before each input event, and logs
every native event with the proposal id and epoch that caused it. The verifier checks an
expectation attached by the router (toggle state, selection, field value, focus, popup opened or
closed, or "this area changed") against fresh observations, waking on change-detector generations
with a deadline. Step results are `verified`, `failed` or `unknown`.

A task ends as `success` only if every step was verified against control state. If every step
was verified but one of them was a model-pointed click (whose only possible check is "the screen
changed there"), the task ends as `unconfirmed`: the click did something, and PawDive doesn't
claim to know it was the right thing. `unknown` means it acted and saw no effect at all.

### Controller (`core/controller.py`)

Owns the pieces and runs the task loop on an asyncio thread, with blocking work (UIA, inference,
input) on small thread pools so a stop is never waiting behind them. One task at a time; a new
command supersedes the running one. Each task has a wall-clock budget, a step budget, per-state
deadlines and a no-progress detector for the free-form loop. It emits UI events to subscribers
and structured events to the log.

**Three kinds of task that send nothing.** A *show* step ("show me X", "where is X") is routed
like a click, then turned into a display-only annotation; the overlay draws a ring for four
seconds, amber if only the model vouches for the spot. A *dry run* does everything up to and
including the gate for each step, emits a `would` event with the spot, and stops there; a step
whose follow-up depends on it having happened (typing after focusing a field) says so instead of
guessing. And a task whose confirmation the user turns down ends as `declined`.

### MCP server (`mcp.py`)

`python -m pawdive mcp` runs the normal app and hands the process's real stdin/stdout to a small
JSON-RPC server (stdout is re-pointed at stderr for everything else first, so a stray print can't
corrupt the protocol). Line-delimited JSON-RPC 2.0, four methods (`initialize`, `ping`,
`tools/list`, `tools/call`), four tools. Tool calls that wait on a task run on their own thread so
`pawdive_stop` can always get in. Requests enter through `Controller.submit(text, "mcp")`, which
is the only door there is. When the client hangs up, the app exits.

### Voice (`voice/`)

Audio sources (microphone via `sounddevice`, or a WAV replayed at real-time pace for tests) push
100 ms chunks into a bounded queue that drops the oldest chunk under pressure. `StreamingAsr`
wraps a sherpa-onnx streaming Zipformer transducer on the CPU with endpoint detection. Partials go
to the overlay for display. Only a final transcript (endpoint, or push-to-talk release) is
submitted, as source `voice`. The pipeline closes the audio source whenever the state machine
leaves `LISTENING`.

### Overlay (`ui/overlay.py`)

A frameless always-on-top Qt tool window. Controller and voice events arrive through a queued
signal so all widget work stays on the UI thread. It holds the single approval token. It and the
click highlight ring are excluded from capture (`SetWindowDisplayAffinity`), with the mask
rectangle as a fallback. Keyboard: Enter sends, Esc stops, Alt+A arms, Alt+M toggles the mic, Alt+D toggles dry run.

### Event log (`core/log.py`)

Append-only JSON lines with monotonic timestamps and sequence numbers. Sanitising happens inside
the logger, not at call sites: content-bearing keys are reduced to length and hash, bytes to a
count. Tests and benches read this log to prove what was, and wasn't, dispatched.

## Threads

| thread | job |
|---|---|
| main | Qt event loop (overlay) |
| `pawdive-loop` | asyncio task loop |
| executor pool (1) | input dispatch, serialised |
| io pool | UIA snapshots, gate evaluation, verification |
| inference pool (1) | the blocking HTTP call to the model server |
| capture | frame grabbing and change detection |
| UIA | COM apartment for UI Automation |
| hotkey | `RegisterHotKey` message loop |
| voice, audio | recogniser loop, audio callback |
| llama log reader | drains the model server's output |

## Why these choices

Recorded with their trade-offs in [DECISIONS.md](../DECISIONS.md): llama.cpp over a Python
inference stack, a 2B-class model, the candidate bake-off and its selection rule, accessibility
first and vision second, epoch-based stop, the closed action schema, push-to-talk, and what was
left out.
