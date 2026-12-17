# SPDX-License-Identifier: Apache-2.0
"""a little chrome window that says commands out loud, so the real microphone has something to hear.

    bot.py hear dev|fresh|last [tag] [--every N] [--mic]

chrome plays the clip, and the app's recogniser and parser do the rest. normally the sound is tapped on its way out of that
one chrome window, so it works at 1am with the speakers muted. --mic does it the honest way, through the speakers and across
the desk into the real microphone. nothing the mic hears is saved, only the words it turned into.
--every 4 plays one take of each phrase instead of four.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from pawdive.config import ROOT, load_config

OUT = ROOT / "artifacts" / "spoken"
PAGE = """<!doctype html><meta charset=utf-8><title>the bot</title>
<style>body{margin:0;height:100vh;display:grid;place-content:center;gap:14px;text-align:center;background:#2e0f1e;color:#fff3f6;font:600 22px/1.35 Georgia,serif;padding:0 20px}
i{width:54px;height:54px;border-radius:50%;background:#d6336c;margin:auto;transition:transform .12s}i.on{transform:scale(1.35)}small{font:13px monospace;opacity:.7}</style>
<i id=d></i><div id=t>...</div><small id=v>synthetic voice</small>
<script>let a=new Audio(),done=true;a.onended=()=>{done=true;d.className=''};
function say(src,text,voice){done=false;t.textContent='\\u201c'+text+'\\u201d';v.textContent=voice+', synthetic voice';d.className='on';a.src=src;return a.play().then(()=>'ok',e=>{done=true;return String(e)})}</script>"""


class Bot:
    def __init__(self, pos: str = "1180,20", size: str = "340,420"):
        from scripts.experiments.web_spoken import CHROME, Devtools
        home = ROOT / "runtime" / "webtest"
        home.mkdir(parents=True, exist_ok=True)
        (home / "bot.html").write_text(PAGE, encoding="utf-8")
        self.p = subprocess.Popen([CHROME, f"--user-data-dir={home / 'bot'}", "--remote-debugging-port=9334", "--no-first-run", "--no-default-browser-check",
                                   "--disable-sync", "--autoplay-policy=no-user-gesture-required", f"--window-position={pos}", f"--window-size={size}",
                                   f"--app={(home / 'bot.html').as_uri()}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.dt = Devtools(9334)
        time.sleep(1.5)

    def say(self, wav: Path, text: str, voice: str) -> None:
        got = self.dt.call("Runtime.evaluate", expression=f"say({json.dumps(wav.as_uri())},{json.dumps(text)},{json.dumps(voice)})", awaitPromise=True, returnByValue=True)
        if got.get("result", {}).get("value") != "ok":
            raise RuntimeError(f"chrome wouldn't play it: {got}")

    def source(self, mic: bool, device=None):
        from pawdive.voice.audio import MicSource
        from scripts.experiments.tap import ProcessTap
        return MicSource(device) if mic else ProcessTap(self.p.pid)

    def close(self) -> None:
        try:
            self.dt.call("Browser.close")
        except Exception:
            self.p.terminate()


def hear(family: str, tag: str, every: int, real: bool) -> None:
    from pawdive.voice.asr import ASR_NAME, StreamingAsr
    from scripts.experiments.spoken import WAV, became, clips, pretend_world
    cfg = load_config()
    asr, world, bot, rows = StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s), pretend_world(), Bot(), []
    try:
        for c in clips(family)[::every]:
            mic, finals = bot.source(real, cfg.voice.device or None), []
            asr.reset()
            mic.start()
            bot.say(WAV / f"{c['id']}.wav", c["said"], c["voice"])
            end = time.monotonic() + 12
            while time.monotonic() < end and not finals:
                chunk = mic.read(0.1)
                if chunk is None:
                    break
                if chunk is not False:
                    finals += [e.text for e in asr.feed(chunk) if e.kind == "final"]
            # a command that got cut in two leaves its other half hanging here
            while bot.dt.js("done") is False:
                time.sleep(0.05)
            mic.stop()
            time.sleep(0.4)
            heard = finals[0] if finals else ""
            got = became(heard, world)
            rows.append({"id": c["id"], "voice": c["voice"], "said": c["said"], "heard": heard, "got": got, "want": c["want"], "ok": got == [tuple(w) for w in c["want"]]})
            print(f"{'ok  ' if rows[-1]['ok'] else 'FAIL'} {c['voice']:<13} {c['said']!r} heard {heard!r}" + ("" if rows[-1]["ok"] else f" -> {got}"), flush=True)
    finally:
        bot.close()
    how = "through the laptop speakers into the laptop microphone, one quiet room" if real else "tapped digitally from that chrome window. no air, no microphone"
    print(f"\n{family} [{tag}] {'out loud' if real else 'tapped'}: {sum(r['ok'] for r in rows)}/{len(rows)}")
    (OUT / f"{'aloud' if real else 'tapped'}_{family}_{tag}.json").write_text(json.dumps({
        "what": f"synthetic ElevenLabs voices played by chrome, {how}. no human either way",
        "asr": ASR_NAME, "right": sum(r["ok"] for r in rows), "clips": len(rows), "rows": rows}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    real = "--mic" in sys.argv
    a = [x for x in sys.argv[1:] if x != "--mic"]
    n = 1
    if "--every" in a:
        i = a.index("--every")
        n = int(a[i + 1])
        del a[i:i + 2]
    hear(a[1], a[2] if len(a) > 2 else "now", n, real)
