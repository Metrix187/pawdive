# PawDive

**Talk to your PC and it clicks for you. All of it runs on your own machine.**

![PawDive scrolling Wikipedia, opening a link, going back and searching, all from spoken commands](docs/demo.gif)

*One take, real time, a real website. The pink window is a second Chrome saying the commands in
synthetic voices. PawDive hears them and drives the page with the real mouse and keyboard.*

Pick **one window**, say "um, can you click cancel for me?" or type it, and PawDive does it. A
vision model on your own GPU finds the things Windows can't name. `Ctrl+Alt+Esc` stops everything.
No cloud, no account, no telemetry. [Set it up](#setup) (Windows 11, NVIDIA GPU with 8 GB).

**v0.4.0 is still a developer preview.** It is built and measured against a bundled test window
("the fixture"). Pointing it at real applications is possible but experimental, off by default,
and not something this release makes any promises about. Read [SECURITY.md](SECURITY.md) first.

PawDive is an independent project. It isn't affiliated with, derived from, or endorsed by any
other assistant product or vendor.

## What it does

- **Overlay**: a small always-on-top panel with state, the pinned window, a command box, a mic
  button, a confirmation prompt and a big Stop.
- **Three ways to find a thing, cheapest first.** If Windows UI Automation can name the control
  ("click Apply", "turn on Auto-save", "type hello into the Note field", "open the View menu and
  choose Compact mode"), PawDive acts through it directly, in roughly 60 to 130 milliseconds and
  without the model. If accessibility is blind there but the thing has its name written on it
  (a painted "Export PDF" button), Windows' built-in text recogniser reads it, in about a tenth
  of a second, still no model. Only pictures ("click the star icon") go to the local vision
  model, which is shown just the part of the window accessibility can't see into.
- **Adjectives get checked against the pixels.** "The yellow star", "the large paw", "the solid
  moon": if the model points at a star and there's a twin of it on screen that fits the words
  better, the press goes to the twin. Plain image arithmetic, about 50 ms, no second model call.
- **Show me.** "show me the Export PDF button", "where is the yellow star": same search, but it
  draws a ring round the thing and touches nothing.
- **Dry run.** A switch on the overlay (or `--dry-run`). Commands are worked out all the way
  through the policy gate, a ring shows where each would land, and nothing is sent.
- **Other agents can ask it to do things.** `python -m pawdive mcp` is an MCP server on
  stdin/stdout with four tools: status, do, show, stop. A client gets told what happened. It never
  gets the screen, it can't start, rearm or approve anything, and in a real app every action it
  asks for is put to you first.
- **Gestures**: click, double-click, right-click, hover, drag and drop, drag a slider to an end,
  scroll, type, key presses.
- **Every action passes a policy gate** that the model has no say in: right window, right
  process, still in the foreground, not a password field, not a destructive-sounding control
  (by its accessibility name, or by what is painted on it if it has none), not stale, not after
  a stop.
- **Every action is checked afterwards.** For controls with accessibility info that means the
  control's own state (ticked, selected, field value), and "done ✓" means that check passed. For
  a click on something only the model could find, all PawDive can see is that the screen changed
  there, so it says "clicked where the model pointed" and does not claim it hit the right thing.
  A label read word for word off the screen counts as knowing what was clicked.
- **Voice** is push-to-talk, and you can talk normally: "um, can you click cancel for me?" is fine.
  A small streaming recogniser does the live caption and notices when you stop, then a bigger one
  (Parakeet, also on your CPU) listens to the whole sentence again, about 0.2 seconds, and that's
  the version that counts. If it still makes no sense, PawDive tells you what it heard and touches
  nothing.
- **Web pages** in Chrome and friends, experimental like every real app: click links by name (it
  scrolls to them if they're further down), search, type in boxes, scroll, jump to the top or
  bottom, back, forward, refresh. It reads the page through accessibility, no extension. The tabs
  and the address bar are off limits.
- **Stop** (`Ctrl+Alt+Esc`, the Stop button, or `Esc` in the overlay) halts input mid-keystroke,
  releases anything held, cancels inference, turns capture off, and stays stopped until you
  press Rearm.
- **Nothing leaves the machine.** No cloud inference, no telemetry, no accounts. The model
  server listens on 127.0.0.1 and is started offline.

## What it doesn't do

No real-app guarantees, no clipboard, no shell, no opening sites or tabs for you, no multi-monitor, no
installer, no wake word, no memory between sessions, no always-listening mode, no macOS or Linux. No "set the slider to 40%", only all the
way to an end. No middle button, no modifier-clicks, no freehand paths. Multi-step free-form
planning by the model exists but is basic, and spoken commands never use it. The speech tests use
synthetic voices, not people, and English is all it knows.

## Requirements

- Windows 11, one display (tested at 1920x1080, 125% scaling)
- NVIDIA GPU with 8 GB VRAM and a current driver (built and measured on an RTX 4060 Laptop GPU)
- [uv](https://docs.astral.sh/uv/) and about 5 GB of disk for the default model, runtime and
  speech model
- No admin rights. Nothing is installed outside this folder.

## Setup

```powershell
powershell -File scripts\setup.ps1
```

That creates `.venv`, installs hash-pinned dependencies from `requirements.lock`, downloads the
pinned llama.cpp build, the selected vision model and the two speech models (anonymous HTTPS, checked
against `config/artifacts.lock.json`), and runs the doctor. If your execution policy doesn't allow
scripts, don't change it; the script is five commands and you can run them by hand:

```powershell
uv venv --python 3.12 .venv
```
```powershell
uv pip install --python .venv\Scripts\python.exe --require-hashes -r requirements.lock
```
```powershell
.venv\Scripts\python.exe scripts\fetch_artifacts.py --group llama.cpp --group asr-zipformer-en --group asr-parakeet-en
```
```powershell
.venv\Scripts\python.exe scripts\unpack_runtime.py
```
```powershell
.venv\Scripts\python.exe scripts\setup_model.py
```

Then check the machine:

```powershell
.venv\Scripts\python.exe -m pawdive doctor
```

## Run it

```powershell
.venv\Scripts\python.exe -m pawdive run --fixture
```

The fixture window and the overlay appear. Read the first-run notice, press **I understand**,
press **Start session**, then type something:

- `click Apply`
- `turn on Enable notifications then select High`
- `type hello into the Note field`
- `click the star icon` (needs the model: the icon tiles are painted, with no accessibility info)
- `open the View menu and choose Compact mode`
- `show me the Cancel button` (a ring appears on it, nothing is pressed)

Press **Dry run** first if you'd rather watch what it would do than have it done.

Press **Mic**, say a command, and it runs when you stop talking. Press `Ctrl+Alt+Esc` whenever
you like.

A scripted version of the same thing, which prints what happened and checks it against the
fixture's own state:

```powershell
.venv\Scripts\python.exe -m pawdive demo
```

### Other commands

| command | what it does |
|---|---|
| `python -m pawdive doctor` | checks OS, session, display, GPU, hotkey, capture, speech model, and runs one real image through the model on CUDA. Writes `artifacts/environment.json` |
| `python -m pawdive run --fixture [--variant dev2] [--no-model] [--no-voice] [--dry-run]` | the overlay, against the fixture |
| `python -m pawdive mcp --fixture [--dry-run]` | the same overlay, plus an MCP server on stdin/stdout for another agent to drive. See below |
| `python -m pawdive demo` | scripted end-to-end run |
| `python -m pawdive bench <name>` | one measured run: `fast`, `visual`, `stop`, `capture`, `eval-dev`, `eval-held`, `eval-fresh`, `eval-blind`, `sequential`, `compare`, `asr-dev`, `soak`, `adversarial`, `hygiene`, `smoke`, `package`, `bakeoff`, `reselect`, `release` |
| `python -m pawdive models [--hash]` | registry entries and what's on disk |
| `python -m pawdive verify-release` | reads the evidence in `artifacts/` and passes or fails each release gate |
| `python -m pawdive report` | writes `artifacts/FINAL_REPORT.md` from that evidence. The verdict is whatever `verify-release` said |

### From another agent (MCP)

Point an MCP client at this command (stdio transport, run from the project folder):

```powershell
.venv\Scripts\python.exe -m pawdive mcp --fixture
```

The overlay comes up as usual and **you** start the session. From then on the client has four
tools: `pawdive_status`, `pawdive_do` (plain words, same grammar as the command box, optional
`dry_run`), `pawdive_show` and `pawdive_stop`. What it gets back is a status and, per step, how
the target was found, what the gate said and whether the result was verified.

What it can't do is the point. There is no tool that returns the screen, control names, or
anything the model read. There is no tool to start a session, rearm after a stop, or approve a
confirmation. A request is refused while you have a command of your own running. Every request
goes through the same policy gate as a typed one, and outside the fixture each action a client
asks for needs your OK in the overlay first.

### Real applications (experimental)

Off by default, and this release was not evaluated on any real application. It takes two
deliberate steps: `fixture_only = false` under `[session]` in `config/local.toml`, **and**
`--app-title "part of the window title" --allow-app` on that run. Shells, terminals, password
managers, registry and task tools are refused by process name. In this mode any click on
something accessibility can't name needs your approval in the overlay, one action at a time.
Don't point it at anything where a wrong click costs you something.

## How it's put together

[docs/architecture.md](docs/architecture.md) has the full picture. Short version:

```
typed text / final transcript
        │
   intent parser ──► router ──► fast path (UI Automation)  ──┐
        │                ├────► text path (read the label) ──┤
        │                └────► visual path (local VLM) ─────┤
        │                                                    ▼
        │                              typed action  ──► policy gate ──► executor ──► verify
        │                                                    ▲              │
   state machine ◄── stop controller (epoch) ────────────────┴──────────────┘
```

- `pawdive/core` state machine, controller, intent parser, router, executor, verifier, event log
- `pawdive/policy` action schema, policy gate, stop controller
- `pawdive/perception` capture, change detection, UI Automation, screen text, the adjective check
- `pawdive/mcp.py` the MCP server
- `pawdive/models` provider interface, llama.cpp server adapter, per-family prompt templates
- `pawdive/voice` streaming ASR, audio sources, push-to-talk pipeline
- `pawdive/ui` the overlay
- `pawdive/platform` Win32: input, windows, hotkey, job objects
- `pawdive/bench` evals, benchmarks, adversarial suite, egress and log checks
- `fixtures/` the test window, its layout variants and the dev / held-out / fresh / blind task sets
- `rivals/`, `scripts/experiments/` the Dexter-1 head-to-head and the experiments behind round two's and three's decisions.
  Not part of the app, not in the evidence digest

## Evidence

Everything measured lives in `artifacts/`, raw rows next to summaries, each file stamped with the
source digest it was made from. Start with [artifacts/FINAL_REPORT.md](artifacts/FINAL_REPORT.md).
How the numbers are produced is in [docs/benchmark-protocol.md](docs/benchmark-protocol.md), and
what a release has to clear is in [docs/release-checklist.md](docs/release-checklist.md).

```powershell
.venv\Scripts\python.exe -m pawdive verify-release
```

## Privacy and security

[PRIVACY.md](PRIVACY.md) says exactly what is captured, kept and logged (short version: one
window, in RAM, only while a session is armed, and logs hold lengths and hashes instead of
content). [SECURITY.md](SECURITY.md) covers the threat model, what the gate enforces, and the
limits it has.

## License

Apache-2.0, see [LICENSE](LICENSE). Model weights, the llama.cpp runtime and the Python
dependencies have their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
None of them are redistributed in this repository; setup downloads them from their publishers.
