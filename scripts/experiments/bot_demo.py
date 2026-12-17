# SPDX-License-Identifier: Apache-2.0
"""records the bot talking pawdive through a couple of real websites.  bot_demo.py [out.mp4]

nothing here is staged after the fact: the clip plays in one chrome window, pawdive hears it from there, and drives the
other one with the real mouse and keyboard. one take, no cuts. the voice track is laid back under the picture at the moment
each clip played, because the speakers might be muted. a plain sheet sits behind the windows so nobody's desktop is in shot.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from pawdive.config import ROOT
from scripts.experiments.bot import OUT, Bot
from scripts.experiments.spoken import WAV as PHRASES
from scripts.experiments.spoken import clips
from scripts.experiments.web_spoken import BOOKS, WAV, WIKI, Devtools, app_cfg, find_window, start_chrome, tasks

SHEET = """
import sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget
a = QApplication([]); w = QWidget(None, Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.Tool)
w.setStyleSheet('background:#1b0a13'); w.setGeometry(a.primaryScreen().geometry()); w.show(); a.exec()
"""
FILM = [("goto", WIKI + "Red_panda"), "Scroll down.", "Click on Himalayas.", "Go back.", "Search for giant pandas.", "Go to the bottom of the page.",
        "Scroll back up to the top.", ("goto", BOOKS), "Can you open the mystery section for me?", "Click next."]
CHECKS = {"Scroll down.": "scrollY > 100", "Click on Himalayas.": "/Himalayas/.test(location.href)", "Go back.": "/Red_panda/.test(location.href)",
          "Search for giant pandas.": "/giant.panda/i.test(decodeURIComponent(location.href))",
          "Go to the bottom of the page.": "scrollY + innerHeight > document.documentElement.scrollHeight - 300", "Scroll back up to the top.": "scrollY < 5",
          "Can you open the mystery section for me?": "/mystery/.test(location.href)", "Click next.": "/page-2/.test(location.href)"}


def clip(said: str) -> tuple[Path, str]:
    for t in tasks("dev"):
        if t["said"] == said:
            return WAV / f"{t['id']}.wav", t["voice"]
    c = next(c for c in clips("dev") if c["said"] == said)
    return PHRASES / f"{c['id']}.wav", c["voice"]


def main(out: Path) -> None:
    from pawdive.core.controller import Controller
    from pawdive.core.log import EventLog
    from pawdive.core.world import WindowPin
    from pawdive.platform import windows as W
    from pawdive.runtime import build_provider
    from pawdive.voice.asr import StreamingAsr
    from pawdive.voice.pipeline import VoicePipeline
    W.enable_dpi_awareness()
    cfg = app_cfg()
    provider = build_provider(cfg)
    sheet = subprocess.Popen([sys.executable, "-c", SHEET])
    time.sleep(1.5)
    bot = Bot(pos="1172,20", size="345,500")
    chrome = start_chrome("1135,780")
    dt = Devtools()
    hwnd = find_window(chrome.pid)
    log = EventLog(OUT / "bot_demo_events.jsonl", keep_content=True)
    ctl = Controller(cfg, provider, log)
    pipe = VoicePipeline(ctl, StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s), make_source=lambda: bot.source(False))
    raw, rows, film = ROOT / "artifacts" / "tmp" / "bot_demo_raw.mp4", [], None
    note = lambda s: bot.dt.js(f"v.textContent={json.dumps(s)}")  # noqa: E731
    try:
        W.bring_to_foreground(hwnd)
        ctl.arm(WindowPin.from_hwnd(hwnd, "app"), app_opt_in=True)
        dt.goto(FILM[0][1])
        bot.dt.js("t.textContent='a synthetic voice, talking to PawDive'")
        film = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", "30", "-offset_x", "0", "-offset_y", "0", "-video_size", "1920x1016",
                                 "-draw_mouse", "1", "-i", "desktop", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(raw)],
                                stdin=subprocess.PIPE)
        while not raw.is_file() or raw.stat().st_size == 0:
            time.sleep(0.02)
        t0 = time.monotonic()
        time.sleep(2)
        for step in FILM[1:]:
            if isinstance(step, tuple):
                dt.goto(step[1])
                W.bring_to_foreground(hwnd)
                continue
            wav, voice = clip(step)
            n, pipe.last_handle = len(pipe.finals), None
            pipe.start_listening()
            at = time.monotonic() - t0
            bot.say(wav, step, voice)
            end = time.monotonic() + 15
            while time.monotonic() < end and (len(pipe.finals) == n or pipe.last_handle is None):
                time.sleep(0.01)
            res = pipe.last_handle.wait(60) if pipe.last_handle else None
            ok, end = False, time.monotonic() + 6
            while time.monotonic() < end and not ok:
                ok = dt.js(CHECKS[step]) is True
                time.sleep(0.1)
            ms = round(res.ms_to_first_action) if res and res.ms_to_first_action else None
            note(f"PawDive: {res.status if res else 'heard nothing'}, {ms} ms to first action")
            rows.append({"said": step, "voice": voice, "heard": pipe.finals[-1].text if len(pipe.finals) > n else None, "status": res.status if res else None,
                         "ms_to_first_action": ms, "really_happened": ok, "played_at_s": round(at, 2), "wav": str(wav)})
            print("ok  " if ok else "FAIL", rows[-1]["said"], rows[-1]["status"], ms, flush=True)
            time.sleep(1.6)
        time.sleep(1.5)
    finally:
        if film:
            film.communicate(b"q", timeout=20)
        pipe.close()
        ctl.shutdown()
        log.close()
        bot.close()
        try:
            dt.call("Browser.close")
        except Exception:
            chrome.terminate()
        sheet.terminate()
    inputs = [x for r in rows for x in ("-i", r["wav"])]
    lanes = "".join(f"[{i + 1}]adelay={int(r['played_at_s'] * 1000)}:all=1[a{i}];" for i, r in enumerate(rows))
    mix = "".join(f"[a{i}]" for i in range(len(rows))) + f"amix=inputs={len(rows)}:normalize=0[a]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), *inputs, "-filter_complex", lanes + mix, "-map", "0:v", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", str(out)], check=True)
    for r in rows:
        r.pop("wav")
    (OUT / "bot_demo.json").write_text(json.dumps({"what": "the recorded demo. synthetic voices, tapped from chrome, live public sites, one take", "rows": rows}, indent=1), encoding="utf-8")
    print(f"{sum(r['really_happened'] for r in rows)}/{len(rows)} -> {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT / "bot_demo.mp4")
