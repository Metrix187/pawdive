# SPDX-License-Identifier: Apache-2.0
"""the interactive app: overlay + controller + local model + (optionally) voice.

`python -m pawdive run --fixture` lands here. by default the only thing it will drive is the
bundled fixture window, which it starts itself. real-app mode exists but is experimental, off
in the default config, and needs an explicit flag on top of that.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time

from pawdive.config import ROOT, Config, resolve
from pawdive.core.controller import Controller
from pawdive.core.log import EventLog
from pawdive.core.world import WindowPin
from pawdive.platform import windows as W


class FixtureApp:
    """the fixture as a plain child process. no side channel here: the app sees it like any other window."""

    def __init__(self, variant: dict | None = None, pos: tuple[int, int] = (40, 8)):
        self._job = W.KillOnExitJob()
        self.proc = subprocess.Popen([sys.executable, "-m", "fixtures.app", "--pos", f"{pos[0]},{pos[1]}",
                                      "--variant", json.dumps(variant or {})], cwd=str(ROOT),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._job.add(self.proc)
        self.hwnd = self._find_window()

    def _find_window(self, timeout: float = 15.0) -> int:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("the fixture app exited before showing a window")
            for pid in self._pids():
                for h in W.top_level_windows(pid):
                    wi = W.window_info(h)
                    if wi and wi.visible and wi.title == "PawDive Fixture":
                        return h
            time.sleep(0.05)
        raise TimeoutError("fixture window never showed up")

    def _pids(self) -> list[int]:
        # a venv's python.exe can be a tiny launcher that starts the real interpreter as its child, so the window
        # belongs to a descendant of the process we started, not to that process itself. descendants only:
        # that's what makes this "the fixture we launched" and not just some window with the right title
        import psutil
        try:
            return [self.proc.pid] + [c.pid for c in psutil.Process(self.proc.pid).children(recursive=True)]
        except psutil.Error:
            return [self.proc.pid]

    def pin(self) -> WindowPin:
        return WindowPin.from_hwnd(self.hwnd, "fixture", trusted_fixture=True)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def find_app_window(title_part: str) -> WindowPin | None:
    """real-app mode: the first visible top-level window whose title contains the text."""
    want = title_part.lower()
    for h in W.top_level_windows(None):
        wi = W.window_info(h)
        if wi and wi.visible and not wi.minimized and want in wi.title.lower() and "pawdive" not in wi.title.lower():
            return WindowPin.from_hwnd(h, "app")
    return None


def run_app(cfg: Config, fixture: bool = True, variant: str = "dev0", app_title: str | None = None, allow_app: bool = False,
            no_model: bool = False, no_voice: bool = False, quit_after_s: float | None = None, dry_run: bool = False,
            mcp_streams: tuple | None = None) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from pawdive.ui.overlay import Overlay, place_top_right

    if app_title and (cfg.session.fixture_only or not allow_app):
        print("real-app mode is off. it needs session.fixture_only = false in config/local.toml AND --allow-app on this run.")
        return 2

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(True)
    log = EventLog(resolve(cfg.privacy.log_dir) / f"session-{time.strftime('%Y%m%d-%H%M%S')}.jsonl",
                   keep_content=cfg.privacy.log_text_content)
    ctl = Controller(cfg, None, log)
    ctl.dry_run = dry_run
    fx: FixtureApp | None = None
    voice = None
    ov = None
    try:
        if fixture and not app_title:
            from fixtures.variants import fixture_variant_arg
            fx = FixtureApp(fixture_variant_arg(variant))

        def pick() -> WindowPin | None:
            if fx is not None:
                return fx.pin()
            return find_app_window(app_title) if app_title else None

        if cfg.voice.enabled and not no_voice:
            try:
                from pawdive.voice.asr import StreamingAsr
                from pawdive.voice.pipeline import VoicePipeline
                voice = VoicePipeline(ctl, StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s))
            except Exception as e:      # missing speech model shouldn't take typed mode down with it
                log.emit("voice_unavailable", error=str(e)[:200])

        ov = Overlay(ctl, cfg, pick, voice, model_label="loading…" if not no_model else "none (fast path only)",
                     app_opt_in=bool(app_title and allow_app))
        place_top_right(ov)
        ov.show()

        if not no_model:
            def load() -> None:
                try:
                    from pawdive.runtime import build_provider
                    prov = build_provider(cfg)
                    ctl.provider = prov
                    off = prov.server.gpu_offload()
                    where = "CUDA" if off.get("cuda_device_seen") else "cpu?"
                    log.emit("model_loaded", provider=prov.name, is_fake=prov.is_fake, load_ms=round(prov.server.load_ms or 0), gpu_offload=off)
                    ov.bridge.event.emit("model", {"label": f"{prov.name} · llama.cpp · {where} · loaded in {prov.server.load_ms:.0f} ms"})
                except Exception as e:
                    log.emit("model_unavailable", error=str(e)[:200])
                    ov.bridge.event.emit("model", {"label": f"unavailable ({str(e)[:80]}). typed fast-path commands still work"})
            ov.bridge.event.connect(lambda k, d: ov.set_model_label(d["label"]) if k == "model" else None)
            threading.Thread(target=load, name="pawdive-model-load", daemon=True).start()

        if mcp_streams is not None:
            # another agent on the other end of a pipe. the overlay stays: it's where the person starts the session,
            # says yes or no, and stops things. when the client hangs up, so do we
            from pawdive.mcp import McpServer
            ov.bridge.event.connect(lambda k, d: app.quit() if k == "mcp_closed" else None)
            McpServer(ctl, mcp_streams[0], mcp_streams[1], on_close=lambda: ov.bridge.event.emit("mcp_closed", {})).start()
            ov._hint("an MCP client is connected. it can ask for things; starting, approving and rearming stay with you")
        if quit_after_s:
            QTimer.singleShot(int(quit_after_s * 1000), app.quit)
        rc = app.exec()
        return int(rc)
    finally:
        if voice is not None:
            voice.close()
        ctl.shutdown()
        if fx is not None:
            fx.close()
        # take the windows down by hand, in order, while the QApplication is still alive. leaving it to
        # interpreter shutdown tears things down in whatever order it likes and that ended in an access violation
        if ov is not None:
            ov.close()
            ov.deleteLater()
        app.processEvents()
        ov = None
        app.processEvents()
        log.close()
