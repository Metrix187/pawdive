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
